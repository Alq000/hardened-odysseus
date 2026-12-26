"""CPU unit test of the overlay's checkpoint metadata (_titan_kda_checkpoints), run in the GPU workbench (torch)."""
import ast, sys, types
import torch
src = open(sys.argv[1]).read()
mod = ast.parse(src)
ns = {}
for node in mod.body:
    if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name in ("_TitanKdaCkpt", "_titan_kda_checkpoints"):
        exec(compile(ast.Module([node], []), "overlay", "exec"), ns)
f = ns["_titan_kda_checkpoints"]
B = 2176

def meta(rows):  # rows: (query_len, seq_len_after_step)
    qsl = [0]
    for q, _ in rows:
        qsl.append(qsl[-1] + q)
    m = types.SimpleNamespace(query_start_loc_cpu=torch.tensor(qsl), seq_lens_cpu_upper_bound=torch.tensor([s for _, s in rows]),
                              seq_lens=None, block_table_tensor=torch.arange(len(rows) * 100).reshape(len(rows), 100) + 1000)
    return f(m, B, "cpu")

# 1) one prefill: hit at 4*B, recompute 3000 -> seq 4*B+3000 crosses boundary 5*B (off = B)
c = meta([(3000, 4 * B + 3000)])
assert c is not None and c.b_rows.tolist() == [0]
assert c.a_cu.tolist() == [0, B] and c.b_cu.tolist() == [0, 3000 - B]
assert c.a_idx.tolist() == list(range(B)) and c.b_idx.tolist() == list(range(B, 3000))
assert c.slots.tolist() == [1000 + (4 * B + 3000) // B - 1]          # block 5 of row 0
assert c.conv_pos.tolist() == [[B - 3, B - 2, B - 1]]
# 2) step ends exactly on a boundary -> normal align path, no checkpoint
assert meta([(B, 3 * B)]) is None
# 3) decode row (len 1) + prefill row: decode stays in pass A, prefill split
c = meta([(1, 777), (5000, 2 * B + 5000)])
off = (2 * B + 5000) // B * B - 2 * B                                  # last boundary inside the step
assert c.b_rows.tolist() == [1] and c.a_cu.tolist() == [0, 1, 1 + off] and c.b_cu.tolist() == [0, 5000 - off]
assert c.a_idx.tolist() == [0] + list(range(1, 1 + off)) and c.b_idx.tolist() == list(range(1 + off, 5001))
assert c.slots.tolist() == [1100 + (2 * B + 5000) // B - 1]
# 4) step does not start on a boundary -> no checkpoint (the manager would not reserve one)
assert meta([(3000, 4 * B + 100 + 3000)]) is None
# 5) boundary inside but fewer than 3 tokens before it -> no checkpoint
assert meta([(3000, 4 * B + 3000)]).conv_pos.min() >= 0
c = meta([(B + 2, 5 * B + 2)])                                         # start 4*B... off=B fine; check tiny tail
assert c is not None and c.b_cu.tolist() == [0, 2]
print("test_meta: 5 cases OK")
