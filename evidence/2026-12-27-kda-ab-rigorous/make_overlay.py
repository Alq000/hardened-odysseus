#!/usr/bin/env python3
"""Internal prefill checkpoints for GLM-5.3's KDA layers (Triton path), as an overlay for MY eval server.

Why: in vLLM's `align` prefix-cache mode a prefill step must end at every 2,176-token block boundary so the KDA
state can be cached there (scheduler._mamba_block_aligned_split). Each extra step re-streams the cold experts:
~4 s per step on titan (evidence/2026-12-26-ttft-block-splits). vLLM skips that split when the model provides
internal prefill checkpoints (MambaSpec.num_prefill_checkpoint_blocks > 0); the core (scheduler, cache manager)
already supports it, only Kimi-K3's flashkda path (SM90+) implements it. This adds it for GLM's Triton path:

  * kda.py: Glm5NextLinearAttention.get_kv_cache_spec sets num_prefill_checkpoint_blocks=1 (env
    TITAN_KDA_PREFILL_CKPT=1, align mode, no speculative decoding - the scheduler disables it with Eagle/MTP).
  * gdn_attn.py: the metadata builder computes, per request, the last block boundary inside this step and its
    checkpoint slot (block seq_len // B - 1, the block the cache manager reserved: _needs_internal_checkpoint).
  * kda.py prefill: the chunk kernel runs on [start, boundary) and [boundary, end); the first part's final state
    and the 3 conv inputs before the boundary are written to the checkpoint slot. The MoE layers still run once.

  make_overlay.py SRC_DIR OUT_DIR   (SRC_DIR holds the image's kda.py as glm5next_kda.py and gdn_attn.py)
Fails loudly if an original changed (SHA-256) or an anchor moved.
"""
import hashlib, os, sys

SRC, OUT = sys.argv[1], sys.argv[2]
EXPECT = {
    "glm5next_kda.py": "9ed6cfa3c56fa20d5613670b1c612e8632ee7cb646eb0df3296fc9eb424481fa",
    "gdn_attn.py": "c65552d9aad86472544033d44ad8a872221a83e6b60ba9918cc049ab0c580c7c",
    "scheduler.py": "0116782bec2d9444fa00115967cabc86604e49bc823dfe2baf1abd0d27b87a3d",
}


def load(name):
    data = open(os.path.join(SRC, name), "rb").read()
    have = hashlib.sha256(data).hexdigest()
    if have != EXPECT[name]:
        sys.exit(f"{name}: not the reviewed original ({have})")
    return data.decode()


def edit(text, anchor, new, name):
    if text.count(anchor) != 1:
        sys.exit(f"{name}: anchor found {text.count(anchor)} times: {anchor[:70]!r}")
    return text.replace(anchor, new)


# ---------------------------------------------------------------- gdn_attn.py: checkpoint metadata
g = load("gdn_attn.py")
g = edit(g, "        attn_metadata = GDNAttentionMetadata(\n",
         "        _titan_ckpt = None\n"
         "        if (\n"
         "            num_prefills > 0\n"
         "            and spec_sequence_masks is None\n"
         "            and getattr(self.kv_cache_spec, \"num_prefill_checkpoint_blocks\", 0) > 0\n"
         "            and self.vllm_config.cache_config.mamba_cache_mode == \"align\"\n"
         "        ):\n"
         "            _titan_ckpt = _titan_kda_checkpoints(m, self.kv_cache_spec.block_size, query_start_loc.device)\n"
         "        attn_metadata = GDNAttentionMetadata(\n", "gdn_attn.py")
g = edit(g, "            token_chunk_offset_ptr=token_chunk_offset_ptr,\n        )\n        return attn_metadata\n",
         "            token_chunk_offset_ptr=token_chunk_offset_ptr,\n        )\n"
         "        attn_metadata.titan_ckpt = _titan_ckpt  # titan: KDA internal prefill checkpoint (or None)\n"
         "        return attn_metadata\n", "gdn_attn.py")
g += '''

class _TitanKdaCkpt:
    """Per step: token index lists of the two kernel passes, their cu_seqlens, the batch rows that have a
    checkpoint, their checkpoint slots and the token positions of the 3 conv inputs before each boundary."""

    __slots__ = ("a_idx", "a_cu", "b_idx", "b_cu", "b_rows", "slots", "conv_pos")


def _titan_kda_checkpoints(m, block_size, device):
    import torch

    qsl = m.query_start_loc_cpu.tolist()
    sl = getattr(m, "seq_lens_cpu_upper_bound", None)
    seq_lens = (sl if sl is not None else m.seq_lens.cpu()).tolist()
    a_idx, b_idx, a_cu, b_cu, b_rows, cols, conv_pos = [], [], [0], [0], [], [], []
    for row in range(len(qsl) - 1):
        qs, qe = qsl[row], qsl[row + 1]
        qlen = qe - qs
        if qlen <= 0:
            a_cu.append(a_cu[-1])
            continue
        seq_len = int(seq_lens[row])
        start = seq_len - qlen
        boundary = seq_len // block_size * block_size
        off = boundary - start
        # same conditions as the cache manager's _needs_internal_checkpoint: the step starts on a block boundary
        # and ends inside a later block; the boundary must leave room for the conv history (3 tokens)
        valid = qlen > 1 and start % block_size == 0 and seq_len % block_size != 0 and 3 <= off < qlen
        if valid:
            a_idx.extend(range(qs, qs + off))
            b_idx.extend(range(qs + off, qe))
            a_cu.append(a_cu[-1] + off)
            b_cu.append(b_cu[-1] + qlen - off)
            b_rows.append(row)
            cols.append(seq_len // block_size - 1)
            conv_pos.append([qs + off - 3, qs + off - 2, qs + off - 1])
        else:
            a_idx.extend(range(qs, qe))
            a_cu.append(a_cu[-1] + qlen)
    if not b_rows:
        return None
    c = _TitanKdaCkpt()
    c.a_idx = torch.tensor(a_idx, dtype=torch.long).to(device, non_blocking=True)
    c.b_idx = torch.tensor(b_idx, dtype=torch.long).to(device, non_blocking=True)
    c.a_cu = torch.tensor(a_cu, dtype=torch.int32).to(device, non_blocking=True)
    c.b_cu = torch.tensor(b_cu, dtype=torch.int32).to(device, non_blocking=True)
    c.b_rows = torch.tensor(b_rows, dtype=torch.long).to(device, non_blocking=True)
    rows_t = torch.tensor(b_rows, dtype=torch.long, device=m.block_table_tensor.device)
    cols_t = torch.tensor(cols, dtype=torch.long, device=m.block_table_tensor.device)
    c.slots = m.block_table_tensor[rows_t, cols_t].to(torch.long)
    c.conv_pos = torch.tensor(conv_pos, dtype=torch.long).to(device, non_blocking=True)
    return c
'''

# ---------------------------------------------------------------- kda.py: spec flag + split prefill
k = load("glm5next_kda.py")
k = edit(k, "    def get_state_shape(\n",
         "    def get_kv_cache_spec(self, vllm_config):\n"
         "        # titan: internal prefill checkpoints (see the overlay's make_overlay.py)\n"
         "        import dataclasses\n"
         "        import os as _os\n"
         "\n"
         "        spec = super().get_kv_cache_spec(vllm_config)\n"
         "        if (\n"
         "            spec is not None\n"
         "            and _os.environ.get(\"TITAN_KDA_PREFILL_CKPT\", \"0\") == \"1\"\n"
         "            and vllm_config.cache_config.mamba_cache_mode == \"align\"\n"
         "            and not vllm_config.speculative_config\n"
         "        ):\n"
         "            spec = dataclasses.replace(spec, num_prefill_checkpoint_blocks=1)\n"
         "        return spec\n"
         "\n"
         "    def get_state_shape(\n", "glm5next_kda.py")
# conv history of the checkpoint: the 3 pre-conv inputs before the boundary, taken before the conv runs
k = edit(k, "            assert qkv_ns is not None\n            qkv_ns = causal_conv1d_fn(\n",
         "            assert qkv_ns is not None\n"
         "            _titan_ck = getattr(attn_metadata_narrowed, \"titan_ckpt\", None)\n"
         "            _titan_hist = qkv_ns.index_select(0, _titan_ck.conv_pos.reshape(-1)).reshape(\n"
         "                _titan_ck.conv_pos.shape[0], 3, qkv_ns.shape[-1]\n"
         "            ) if _titan_ck is not None else None\n"
         "            qkv_ns = causal_conv1d_fn(\n", "glm5next_kda.py")
k = edit(k, "                metadata=attn_metadata_narrowed,\n            ).transpose(0, 1)\n"
            "            q_ns, k_ns, v_ns = qkv_ns.split(self.local_projection_size, dim=-1)\n",
         "                metadata=attn_metadata_narrowed,\n            ).transpose(0, 1)\n"
         "            if _titan_hist is not None:\n"
         "                # conv state slot = the last 3 inputs, oldest first along the time axis\n"
         "                _cs = conv_state[_titan_ck.slots]\n"
         "                if _cs.shape[-1] == 3:\n"
         "                    conv_state[_titan_ck.slots] = _titan_hist.transpose(1, 2).to(conv_state.dtype)\n"
         "                else:\n"
         "                    conv_state[_titan_ck.slots] = _titan_hist.to(conv_state.dtype)\n"
         "            q_ns, k_ns, v_ns = qkv_ns.split(self.local_projection_size, dim=-1)\n", "glm5next_kda.py")
old_call = '''            (
                core_attn_out_non_spec,
                last_recurrent_state,
            ) = chunk_kda_with_fused_gate(
                q=_rearr(q_ns),
                k=_rearr(k_ns),
                v=_rearr(v_ns),
                raw_g=g1_ns,
                # Chunk path wants the pre-sigmoided fp32 beta (its kernels
                # don't sigmoid); beta_ns is raw bf16 from forward.
                beta=_cast_sigmoid(beta_ns.squeeze(0)).unsqueeze(0),
                A_log=self.A_log,
                g_bias=self.dt_bias,
                initial_state=initial_state,
                output_final_state=True,
                use_qk_l2norm_in_kernel=True,
                cu_seqlens=non_spec_query_start_loc,
                safe_gate=safe_gate,
                lower_bound=lower_bound,
            )
'''
new_call = '''            _titan_ck = getattr(attn_metadata_narrowed, "titan_ckpt", None)
            if _titan_ck is None:
                (
                    core_attn_out_non_spec,
                    last_recurrent_state,
                ) = chunk_kda_with_fused_gate(
                    q=_rearr(q_ns),
                    k=_rearr(k_ns),
                    v=_rearr(v_ns),
                    raw_g=g1_ns,
                    # Chunk path wants the pre-sigmoided fp32 beta (its kernels
                    # don't sigmoid); beta_ns is raw bf16 from forward.
                    beta=_cast_sigmoid(beta_ns.squeeze(0)).unsqueeze(0),
                    A_log=self.A_log,
                    g_bias=self.dt_bias,
                    initial_state=initial_state,
                    output_final_state=True,
                    use_qk_l2norm_in_kernel=True,
                    cu_seqlens=non_spec_query_start_loc,
                    safe_gate=safe_gate,
                    lower_bound=lower_bound,
                )
            else:
                # titan: two passes split at each request's last block boundary; the first pass's final
                # state is the boundary checkpoint (written to its slot), the second continues from it.
                _q, _k, _v = _rearr(q_ns), _rearr(k_ns), _rearr(v_ns)
                _b = _cast_sigmoid(beta_ns.squeeze(0)).unsqueeze(0)
                _ia, _ib = _titan_ck.a_idx, _titan_ck.b_idx

                def _pass(idx, init, cu):
                    return chunk_kda_with_fused_gate(
                        q=_q.index_select(1, idx).contiguous(),
                        k=_k.index_select(1, idx).contiguous(),
                        v=_v.index_select(1, idx).contiguous(),
                        raw_g=g1_ns.index_select(1, idx).contiguous(),
                        beta=_b.index_select(1, idx).contiguous(),
                        A_log=self.A_log,
                        g_bias=self.dt_bias,
                        initial_state=init,
                        output_final_state=True,
                        use_qk_l2norm_in_kernel=True,
                        cu_seqlens=cu,
                        safe_gate=safe_gate,
                        lower_bound=lower_bound,
                    )

                _out_a, _st_a = _pass(_ia, initial_state, _titan_ck.a_cu)
                _ck_state = _st_a.index_select(0, _titan_ck.b_rows)
                recurrent_state[_titan_ck.slots] = _ck_state.to(recurrent_state.dtype)
                _out_b, _st_b = _pass(_ib, _ck_state.contiguous(), _titan_ck.b_cu)
                last_recurrent_state = _st_a.clone()
                last_recurrent_state[_titan_ck.b_rows] = _st_b
                core_attn_out_non_spec = _out_a.new_empty(
                    (1, _q.shape[1]) + tuple(_out_a.shape[2:])
                )
                core_attn_out_non_spec[:, _ia] = _out_a
                core_attn_out_non_spec[:, _ib] = _out_b
'''
k = edit(k, old_call, new_call, "glm5next_kda.py")

os.makedirs(OUT, exist_ok=True)
open(os.path.join(OUT, "kda.py"), "w").write(k)
open(os.path.join(OUT, "gdn_attn.py"), "w").write(g)
# ---------------------------------------------------------------- scheduler.py: keep middle chunks block-aligned
# 12-27 A/B: with checkpoints, long uncached prompts got ~20 % slower (55K: 57 -> 68 s). Cause: vLLM lets a
# checkpointed chunk end mid-block (0 -> 8192), and the next chunk, starting mid-block, must stop at the next boundary
# (8192 -> 8704: 512 tokens). So steps alternate 8192 / 512 tokens; every step streams the cold experts once, and a
# 55K prompt needs ~13 steps instead of ~9. Fix: middle chunks stay block-aligned as without checkpoints (6528 each);
# only the prompt's LAST chunk may end mid-block, and that is where the checkpoint saves the extra step.
# Used only with KDA_CKPT=2 (servers/glm53-cc.sh); KDA_CKPT=1 keeps vLLM's scheduler for comparison.
s = load("scheduler.py")
s = edit(s, "        if end < prefill_end and not use_internal_checkpoint:\n",
         "        if end < prefill_end:  # titan: middle chunks stay aligned even with internal checkpoints\n",
         "scheduler.py")
open(os.path.join(OUT, "scheduler.py"), "w").write(s)
print(f"overlay written to {OUT}: kda.py, gdn_attn.py, scheduler.py")
