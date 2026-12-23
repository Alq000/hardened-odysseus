#!/usr/bin/env python3
"""h3img_fetch.py MODELS_DIR [SET] - download a model set for ComfyUI, byte-exact and resumable.

Sets:
  h3image  MiniMax-H3-Image (distilled 6-step image model): Comfy-Org/MiniMax-H3-Image, revision resolved once;
           sizes pinned here, the diffusion model also against the SHA-256 ComfyUI publishes on comfy.org.
  qwen21   Qwen-Image-2.1 (image + editing) with its prompt enhancer: Comfy-Org/Qwen-Image-2.1 at a PINNED commit.
  h3       MiniMax H3 base (image and video with audio): Comfy-Org/MiniMax-H3 at a PINNED commit.
Video sets (titan's video tools; revision resolved once and recorded in SOURCE-<set>.txt):
  sam31    SAM 3.1 (find, cut out and track people/objects by text): Comfy-Org/sam3.1
  wan21    Wan 2.1 text encoder + image encoder (shared by SCAIL-2 and Bernini-R): Comfy-Org/Wan_2.1_ComfyUI_repackaged
  wanx     Wan VAE + the 6-step speed-up LoRAs (lightx2v): Kijai/WanVideo_comfy
  scail2   SCAIL-2 (replace people/animals in a video with a reference character): Comfy-Org/SCAIL-2
  bernini  Bernini-R (edit a video: swap objects with a reference picture): Comfy-Org/Bernini-R
  seedvr2  SeedVR2 7B (video upscaling/restoration to 2K/4K): Comfy-Org/SeedVR2
  h3ref    MiniMax H3 Ref2VA (videos that keep characters from reference pictures): Comfy-Org/MiniMax-H3
  dmad     DMAD 4-step speed LoRA for MiniMax H3 (Kijai's ComfyUI conversion; openjutsu's default): Kijai/MiniMax-H3-experimental
  lvface   LVFace-L (tells people apart by their face across cuts): bytedance-research/LVFace
A file entry "repo/path>local/path" stores the file under another local name (Hugging Face folder layouts differ from
ComfyUI's). Licence texts are saved where the source repo has one.
Every file is checked against the SHA-256 Hugging Face lists for that (immutable) revision. Files of the newer sets
go into a subfolder (diffusion_models/qwen21/..., text_encoders/h3/...) so equal file names cannot collide.
Interrupted downloads continue where they stopped. Nothing is sent but plain GET requests (no token, no cookies)."""
import hashlib, json, os, re, shutil, sys, time, urllib.error, urllib.parse, urllib.request

SETS = {
    "h3image": {"repo": "Comfy-Org/MiniMax-H3-Image", "rev": None, "sub": "",
                "license": ("MiniMaxAI/minimax-h3-image", "LICENSE-MiniMax-H3-Image.txt")},
    "qwen21": {"repo": "Comfy-Org/Qwen-Image-2.1", "rev": "aacf31a6d48e707f352ecba714cee0680da3479b", "sub": "qwen21",
               "license": ("Qwen/Qwen-Image-2.1", "LICENSE-Qwen-Image-2.1.txt"),
               "files": ["diffusion_models/qwen_image_2.1_int8_convrot.safetensors",
                         "text_encoders/qwen3vl_8b_int8_convrot.safetensors",
                         "text_encoders/qwen3.5_9b_qwen_image_2.1_pe_t2i.int8_convrot.safetensors",
                         "vae/qwen_image_2.1_vae_bf16.safetensors"]},
    "h3": {"repo": "Comfy-Org/MiniMax-H3", "rev": "4b53a35191437de05370da548e59aeabe2a5a09a", "sub": "h3",
           "license": ("MiniMaxAI/MiniMax-H3", "LICENSE-MiniMax-H3.txt"),
           "files": ["diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
                     "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
                     "vae/minimax_h3_video_vae_fp16.safetensors",
                     "vae/minimax_h3_audio_vae_fp32.safetensors"]},
}
VIDEO_SETS = {
    "sam31": {"repo": "Comfy-Org/sam3.1", "rev": None, "sub": "", "license": ("Comfy-Org/sam3.1", "LICENSE-SAM.txt"),
              "files": ["checkpoints/sam3.1_multiplex_fp16.safetensors"]},
    "wan21": {"repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged", "rev": None, "sub": "", "license": None,
              "files": ["split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"
                        ">text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
                        "split_files/clip_vision/clip_vision_h.safetensors>clip_vision/clip_vision_h.safetensors"]},
    "wanx": {"repo": "Kijai/WanVideo_comfy", "rev": None, "sub": "", "license": None,
             "files": ["Wan2_1_VAE_bf16.safetensors>vae/Wan2_1_VAE_bf16.safetensors",
                       "Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"
                       ">loras/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
                       "Lightx2v/lightx2v_T2V_14B_cfg_step_distill_v2_lora_rank64_bf16.safetensors"
                       ">loras/lightx2v_T2V_14B_cfg_step_distill_v2_lora_rank64_bf16.safetensors"]},
    "scail2": {"repo": "Comfy-Org/SCAIL-2", "rev": None, "sub": "", "license": None,
               "files": ["diffusion_models/wan2.1_14B_SCAIL_2_int8_convrot.safetensors",
                         "loras/wan2.1_SCAIL_2_DPO_lora_bf16.safetensors",
                         "loras/wan2.1_SCAIL_2_relight_lora_bf16.safetensors"]},
    "bernini": {"repo": "Comfy-Org/Bernini-R", "rev": None, "sub": "", "license": None,
                "files": ["diffusion_models/wan2.2_bernini_r_high_noise_int8_convrot.safetensors",
                          "diffusion_models/wan2.2_bernini_r_low_noise_int8_convrot.safetensors"]},
    "seedvr2": {"repo": "Comfy-Org/SeedVR2", "rev": None, "sub": "", "license": None,
                "files": ["diffusion_models/seedvr2_7b_int8_convrot.safetensors",
                          "vae/seedvr2_ema_vae_fp16.safetensors"]},
    "h3ref": {"repo": "Comfy-Org/MiniMax-H3", "rev": None, "sub": "h3", "license": None,
              "files": ["diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors"]},
    "dmad": {"repo": "Kijai/MiniMax-H3-experimental", "rev": None, "sub": "h3", "license": None,
             "files": ["loras/minimax_h3_DMAD_4step_full_lora_avg_rank_39_bf16.safetensors"]},
    # H3Remover (arXiv 2611.24633): LoRA on H3 Ref2VA for video object removal, MiniMax H3 licence; pinned to the
    # revision and sha256 its own download_weights.py pins. Converted for ComfyUI by 'h3img fetch h3remover'.
    "h3remover": {"repo": "chenkangjie1123/H3Remover", "rev": "02eb73f64261b07505ed0c935462bbadfbd0a6cb", "sub": "h3",
                  "license": None, "gated": True,
                  "files": ["h3remover.safetensors>loras/h3remover_peft.safetensors"],
                  "pins": {"h3remover.safetensors":
                           "6fe5b881ec1a9804af005a3ed512e54a6c3341b0e5a2204323a2ed6482262c84"}},
    "lvface": {"repo": "bytedance-research/LVFace", "rev": None, "sub": "", "license": ("bytedance-research/LVFace",
                                                                                         "LICENSE-LVFace.txt"),
               "license_file": "LICENSE_CODE.txt",
               "files": ["LVFace-L_Glint360K/LVFace-L_Glint360K.onnx>faceid/LVFace-L_Glint360K.onnx"]},
}
SETS.update(VIDEO_SETS)
REPO = SETS["h3image"]["repo"]
LICENSE_REPO = SETS["h3image"]["license"][0]
FILES = {   # h3image: path in the repo: (size in bytes, independently published sha256 or None)
    "diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors":
        (20979314802, "83eb140f1ff95c068f8a6886e6d3f3d0d4ab2e07bb2fe6d2ef992a51146ee622"),
    "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors": (27141342152, None),
    "vae/minimax_h3_image_vae_fp16.safetensors": (1168505312, None),
}
HF = "https://huggingface.co"
UA = {"User-Agent": "h3img-fetch"}
# A Hugging Face read token, ONLY for gated repos (sets with "gated": True): from ~/.config/h3img/hf_token (must be
# private, mode 600). It is sent to huggingface.co only - never along a redirect to another host (the file CDN).
TOKEN_FILE = os.path.expanduser("~/.config/h3img/hf_token")


def hf_token():
    try:
        st = os.stat(TOKEN_FILE)
    except FileNotFoundError:
        return None
    if st.st_mode & 0o077:
        sys.exit(f"{TOKEN_FILE} is readable by others - run: chmod 600 {TOKEN_FILE}")
    t = open(TOKEN_FILE).read().strip()
    return t or None


class _NoAuthOffHost(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).hostname != "huggingface.co":
            new.remove_header("Authorization")
        return new


_opener = urllib.request.build_opener(_NoAuthOffHost)
AUTH = {}
CHUNK = 8 << 20


def get(url, tries=5):
    for i in range(tries):
        try:
            with _opener.open(urllib.request.Request(url, headers={**UA, **AUTH}), timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404) or i == tries - 1:
                raise
            print(f"  retry ({e})", flush=True)
        except Exception as e:
            if i == tries - 1:
                raise
            print(f"  retry ({e})", flush=True)
        time.sleep(3 * (i + 1))


def sha256_of(path, upto=None):
    h, n = hashlib.sha256(), 0
    with open(path, "rb") as f:
        while upto is None or n < upto:
            b = f.read(CHUNK if upto is None else min(CHUNK, upto - n))
            if not b:
                break
            h.update(b)
            n += len(b)
    return h, n


def download(url, part, size):
    """Append to PART until it holds SIZE bytes; returns the sha256 of the whole file. Resumes after errors."""
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if have > size:
        os.remove(part)
        have = 0
    if have:
        print(f"  resuming at {have / 2**30:.2f} GiB (re-reading what is there)", flush=True)
    h, _ = sha256_of(part, have) if have else (hashlib.sha256(), 0)
    fails, t0, mark = 0, time.time(), have
    while have < size:
        req = urllib.request.Request(url, headers={**UA, **AUTH, "Range": f"bytes={have}-"})
        try:
            with _opener.open(req, timeout=120) as r:
                if have and r.status != 206:
                    raise IOError(f"server ignored the range request (HTTP {r.status})")
                with open(part, "ab") as f:
                    while True:
                        b = r.read(CHUNK)
                        if not b:
                            break
                        f.write(b)
                        h.update(b)
                        have += len(b)
                        if have > size:
                            raise IOError("more data than expected")
                        if have - mark >= 1 << 30 or have == size:
                            rate = (have - mark) / max(time.time() - t0, 1e-6) / 2**20
                            print(f"\r  {have / 2**30:6.2f} / {size / 2**30:.2f} GiB  {rate:6.1f} MiB/s ", end="",
                                  flush=True)
                            t0, mark = time.time(), have
            if have < size:
                raise IOError(f"connection closed early at {have / 2**30:.2f} GiB")
            fails = 0
        except Exception as e:
            fails += 1
            if fails > 8:
                raise
            print(f"\n  connection problem ({e}); continuing in {5 * fails} s", flush=True)
            time.sleep(5 * fails)
            if os.path.getsize(part) != have:  # disk and hash disagree (failed write): hash what is really there
                h, have = sha256_of(part)
    print(flush=True)
    return h.hexdigest()


def _git_blob_sha1(path):
    h = hashlib.sha1()
    h.update(f"blob {os.path.getsize(path)}\0".encode())
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def mirror(repo, dest, pin=None):
    """Every file of a Hugging Face repo at one revision (the newest, or PIN), byte-exact: large (LFS) files against
    the sha256 Hugging Face lists, small ones against their git blob sha1; resumable; refuses to start without enough
    disk space."""
    if not re.fullmatch(r"[A-Za-z0-9][\w.-]*/[\w.-]+", repo):
        sys.exit(f"not a repo id: {repo}")
    if pin is not None and not re.fullmatch(r"[0-9a-f]{40}", pin):
        sys.exit(f"not a full commit id: {pin}")
    info = json.loads(get(f"{HF}/api/models/{repo}"))
    if info.get("gated"):
        tok = hf_token()
        if not tok:
            sys.exit(f"{repo} is gated - accept its licence on Hugging Face and save a token with 'h3img hftoken'")
        AUTH["Authorization"] = f"Bearer {tok}"
    rev = pin or info["sha"]
    if pin and pin != info["sha"]:
        print(f"note: {repo} has a newer revision ({info['sha']}); fetching the pinned {pin}", flush=True)
    entries, url = [], f"{HF}/api/models/{repo}/tree/{rev}?recursive=true&expand=false"
    while url:
        with _opener.open(urllib.request.Request(url, headers={**UA, **AUTH}), timeout=120) as r:
            entries += json.loads(r.read())
            nxt = re.search(r'<([^>]+)>;\s*rel="next"', r.headers.get("Link", "") or "")
            url = nxt.group(1) if nxt else None
    files = [e for e in entries if e.get("type") == "file"]
    for e in files:
        if ".." in e["path"].split("/") or e["path"].startswith("/"):
            sys.exit(f"refusing a strange path in the repo: {e['path']!r}")
    total = sum(e["size"] for e in files)
    need = sum(e["size"] for e in files if not os.path.exists(os.path.join(dest, e["path"])))
    os.makedirs(dest, exist_ok=True)
    free = shutil.disk_usage(dest).free
    print(f"{repo} at revision {rev}: {len(files)} files, {total / 2**30:.1f} GiB "
          f"({need / 2**30:.1f} GiB still to fetch, {free / 2**30:.0f} GiB free in {dest})", flush=True)
    if free < need + (10 << 30):
        sys.exit("not enough disk space (keeping 10 GiB spare) - nothing downloaded")
    with open(os.path.join(dest, ".h3img-mirror.json"), "w") as f:
        json.dump({"repo": repo, "revision": rev, "files": len(files), "bytes": total}, f)
    for i, e in enumerate(sorted(files, key=lambda e: e["path"]), 1):
        path, size = e["path"], e["size"]
        lfs = (e.get("lfs") or {}).get("oid")
        dst = os.path.join(dest, path)
        os.makedirs(os.path.dirname(dst) or dest, exist_ok=True)
        ok = dst + ".verified"
        if os.path.exists(dst) and os.path.exists(ok) and open(ok).read().split()[:2] == [rev, str(size)]:
            continue
        print(f"[{i}/{len(files)}] {path} ({size / 2**30:.2f} GiB)", flush=True)
        if os.path.exists(dst):
            os.replace(dst, dst + ".part")              # re-check what is there (resume from it)
        digest = download(f"{HF}/{repo}/resolve/{rev}/{path}", dst + ".part", size)
        if lfs:
            good = digest == lfs
        else:
            good = _git_blob_sha1(dst + ".part") == e.get("oid")
        if not good or os.path.getsize(dst + ".part") != size:
            os.remove(dst + ".part")
            sys.exit(f"{path}: checksum does not match what Hugging Face lists - removed, run again")
        os.replace(dst + ".part", dst)
        open(ok, "w").write(f"{rev} {size}\n")
    print(f"done: all {len(files)} files of {repo}@{rev} present and verified in {dest}")


def main(md, which="h3image"):
    cfg = SETS[which]
    repo = cfg["repo"]
    if cfg.get("gated"):
        tok = hf_token()
        if not tok:
            sys.exit(f"{repo} is gated on Hugging Face: accept its licence on https://huggingface.co/{repo} while "
                     f"logged in, make a READ token at https://huggingface.co/settings/tokens and save it with "
                     f"'h3img hftoken' - then run this again")
        AUTH["Authorization"] = f"Bearer {tok}"
    rev = cfg["rev"] or json.loads(get(f"{HF}/api/models/{repo}"))["sha"]
    files = FILES if which == "h3image" else {p.split(">")[0]: (None, cfg.get("pins", {}).get(p.split(">")[0]))
                                              for p in cfg["files"]}
    rename = {p.split(">")[0]: p.split(">")[1] for p in cfg.get("files", []) if ">" in p}
    print(f"{repo} at revision {rev}" + (" (pinned)" if cfg["rev"] else ""))
    listed = {}
    for folder in sorted({os.path.dirname(p) for p in files}):
        for e in json.loads(get(f"{HF}/api/models/{repo}/tree/{rev}" + (f"/{folder}" if folder else ""))):
            if e.get("type") == "file":
                listed[e["path"]] = e
    plan = []
    for path, (size, pinned) in files.items():
        e = listed.get(path)
        if e is None:
            sys.exit(f"{path} is not in {repo}@{rev} - nothing downloaded")
        oid = (e.get("lfs") or {}).get("oid")
        if oid and not re.fullmatch(r"[0-9a-f]{64}", oid):
            sys.exit(f"{path}: Hugging Face hides this file's checksum ({oid[:8]}...) - the repo is gated and the "
                     f"request was not authorised: accept the licence on https://huggingface.co/{repo} with the "
                     f"account whose token is in {TOKEN_FILE}")
        if not oid or not isinstance(e.get("size"), int) or (size is not None and e.get("size") != size):
            sys.exit(f"{path}: the repo lists {e.get('size')} bytes / sha256 {oid} (expected {size}) - stopping")
        if pinned and oid != pinned:
            sys.exit(f"{path}: Hugging Face lists sha256 {oid}, but {pinned} is pinned - stopping")
        local = rename.get(path) or path
        if cfg["sub"]:
            local = "/".join([local.split("/")[0], cfg["sub"]] + local.split("/")[1:])
        plan.append((path, e["size"], oid, local))

    need = sum(s for p, s, _, lp in plan if not os.path.exists(os.path.join(md, lp)))
    os.makedirs(md, exist_ok=True)
    free = shutil.disk_usage(md).free
    if free < need + (5 << 30):
        sys.exit(f"not enough disk space in {md}: {free / 2**30:.0f} GiB free, need {need / 2**30:.0f} GiB + 5")

    if cfg.get("license"):
        lic = get(f"{HF}/{cfg['license'][0]}/resolve/main/{cfg.get('license_file', 'LICENSE')}")
        with open(os.path.join(md, cfg["license"][1]), "wb") as f:
            f.write(lic)

    for path, size, oid, local in plan:
        dst = os.path.join(md, local)
        ok = dst + ".verified"
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst):
            st = os.stat(dst)
            stamp = f"{oid} {st.st_size} {st.st_mtime_ns}"
            if os.path.exists(ok) and open(ok).read().strip() == stamp:
                print(f"{path}: already here and verified")
                continue
            print(f"{path}: checking the existing file")
            got, n = sha256_of(dst)
            if n == size and got.hexdigest() == oid:
                open(ok, "w").write(stamp + "\n")
                print("  OK")
                continue
            print("  does not match - downloading again")
            os.remove(dst)
        print(f"{path} ({size / 2**30:.2f} GiB)")
        url = f"{HF}/{repo}/resolve/{rev}/{path}"
        digest = download(url, dst + ".part", size)
        if digest != oid or os.path.getsize(dst + ".part") != size:
            os.remove(dst + ".part")
            sys.exit(f"{path}: sha256 {digest} does not match {oid} - removed, run again")
        os.replace(dst + ".part", dst)
        st = os.stat(dst)
        open(ok, "w").write(f"{oid} {st.st_size} {st.st_mtime_ns}\n")
        print("  verified (sha256 matches)")
    with open(os.path.join(md, f"SOURCE-{which}.txt" if which != "h3image" else "SOURCE.txt"), "w") as f:
        f.write(f"{repo}@{rev}\n" + "".join(f"{oid}  {lp}\n" for p, _, oid, lp in plan))
    print(f"{which}: all files present and verified")


if __name__ == "__main__":
    if len(sys.argv) in (4, 5) and sys.argv[1] == "--mirror":
        mirror(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) == 5 else None)
        sys.exit(0)
    if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] not in SETS):
        sys.exit(f"usage: h3img_fetch.py MODELS_DIR [{' | '.join(SETS)}]")
    main(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else "h3image")
