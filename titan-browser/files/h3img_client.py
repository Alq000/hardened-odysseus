#!/usr/bin/env python3
"""h3img_client.py - talk to the h3img ComfyUI server through its socket file (stdlib only).

  gen   SOCK OUTDIR SRVOUT "prompt" [--size WxH | --ar 16:9] [--mp 16] [--seed N] [--steps 6] [--single] [-o FILE]
  bench SOCK OUTDIR SRVOUT          both GPUs vs one, 4 MP and 16 MP, prints seconds per image
  ready SOCK                        exit 0 when the server answers
  busy  SOCK                        exit 0 when a job is running or queued
  job   SOCKS PICS SRVOUTS JOBFILE  render a job queued by ws_make_images (Odysseus) and deliver the pictures;
                                    SOCKS/SRVOUTS may list two servers (comma-separated) to render in parallel
  batch SOCKS SRVOUTS N WxH         render N test pictures as fast as possible; prints the seconds it took
  text  SOCKS SRVOUTS INPUTS IMAGE OUT WORKDIR [PROMPT]   check and fix the text of IMAGE (see h3text.py)
  refine SOCKS SRVOUTS INPUTS IMAGE OUT STRENGTH [PROMPT]
                                    detail-repair pass: repaint IMAGE tile by tile at 2x, blend back into OUT
  fail  SOCK PICS SRVOUT JOBFILE WHY   mark a queued job as failed (STATUS.txt), without rendering

The graph is ComfyUI's official MiniMax-H3-Image text-to-image template (workflow_templates:
image_minimax_h3_image_t2i) without its optional prompt-rewriting step: 6 steps, CFG 1, euler + simple.
Split mode (default; H3IMG_SPLIT=0 or --single turns it off) adds ComfyUI's own Select CLIP Device and Select VAE
Device nodes: the diffusion model keeps the first GPU to itself, the text encoder and the VAE use the second."""
import difflib, glob, http.client, json, math, os, random, re, shutil, socket, struct, subprocess, sys, time

DIT = "minimax_h3_image_pruned_int8_convrot.safetensors"
TE = "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
VAE = "minimax_h3_image_vae_fp16.safetensors"
RATIOS = {"1:1": (1, 1), "4:3": (4, 3), "3:4": (3, 4), "3:2": (3, 2), "2:3": (2, 3), "16:9": (16, 9),
          "9:16": (9, 16), "21:9": (21, 9)}


class Unix(http.client.HTTPConnection):
    def __init__(self, path, timeout=30):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def call(sock, method, url, body=None, timeout=30):
    c = Unix(sock, timeout)
    try:
        c.request(method, url, json.dumps(body) if body is not None else None,
                  {"Content-Type": "application/json"} if body is not None else {})
        r = c.getresponse()
        data = r.read()
        return r.status, (json.loads(data) if data else None)
    finally:
        c.close()


def size_for(ar, mp):
    """Like ComfyUI's Resolution Selector: area = mp * 1024^2, both sides multiples of 32."""
    a, b = RATIOS[ar]
    w = math.sqrt(mp * 1024 * 1024 * a / b)
    return int(round(w / 32)) * 32, int(round(w * b / a / 32)) * 32


def graph(prompt, w, h, seed, steps, split=True):
    clip, vae = ["2", 0], ["3", 0]
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": DIT, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": TE, "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "5": {"class_type": "MiniMaxH3ImageConditioning",
              "inputs": {"clip": clip, "vae": vae, "prompt": prompt, "width": w, "height": h}},
        "6": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["5", 0]}},
        "7": {"class_type": "KSampler",
              "inputs": {"model": ["1", 0], "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["5", 1],
                         "seed": seed, "steps": steps, "cfg": 1.0, "sampler_name": "euler",
                         "scheduler": "simple", "denoise": 1.0}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": vae}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "h3img"}},
    }
    if split:   # "gpu:1" = the second GPU the container sees (h3img puts the diffusion model's card first)
        g["10"] = {"class_type": "SelectCLIPDevice", "inputs": {"clip": ["2", 0], "device": "gpu:1"}}
        g["11"] = {"class_type": "SelectVAEDevice", "inputs": {"vae": ["3", 0], "device": "gpu:1"}}
        g["5"]["inputs"]["clip"] = ["10", 0]
        g["5"]["inputs"]["vae"] = ["11", 0]
        g["8"]["inputs"]["vae"] = ["11", 0]
    return g


def run(sock, srvout, g, limit=3600, info=None):
    """Queue one graph, wait for it, return (image path on the host, seconds of execution, wall seconds). INFO (a
    dict) receives the text outputs of the graph ("texts": e.g. the rewritten prompt) and all saved files."""
    # Every run saves under a new name: ComfyUI caches results, so an identical graph (a "raw" picture that equals
    # candidate 1 of a "best" job) is answered at once by re-saving the cached image - not with the old file name,
    # which was already moved away.
    g = json.loads(json.dumps(g))
    tok = os.urandom(4).hex()
    for node in g.values():
        if node.get("class_type") in ("SaveImage", "SaveVideo") and "filename_prefix" in node.get("inputs", {}):
            node["inputs"]["filename_prefix"] = f"{node['inputs']['filename_prefix']}-{tok}"
    t0 = time.time()
    st, r = call(sock, "POST", "/prompt", {"prompt": g, "client_id": "h3img-cli"})
    if st != 200:
        err = (r or {}).get("error", r)
        detail = (r or {}).get("node_errors") or ""
        raise RuntimeError(f"server refused the job (HTTP {st}): {json.dumps(err)} {json.dumps(detail)[:800]}")
    pid = r["prompt_id"]
    while True:
        if time.time() - t0 > limit:
            call(sock, "POST", "/interrupt", {"prompt_id": pid})
            raise RuntimeError(f"no result after {limit} s (job interrupted)")
        time.sleep(1)
        st, hist = call(sock, "GET", f"/history/{pid}")
        item = (hist or {}).get(pid)
        if not item or not item.get("status") or not item["status"].get("completed") and \
                item["status"].get("status_str") != "error":
            continue
        msgs = dict((m[0], m[1]) for m in item["status"].get("messages", []))
        if item["status"].get("status_str") == "error":
            e = msgs.get("execution_error", {})
            raise RuntimeError(f"{e.get('node_type', '?')} failed: {e.get('exception_type', '')}: "
                               f"{e.get('exception_message', item['status'])}")
        ex = None
        if "execution_start" in msgs and "execution_success" in msgs:
            ex = (msgs["execution_success"]["timestamp"] - msgs["execution_start"]["timestamp"]) / 1000
        imgs = [i for o in item.get("outputs", {}).values() for i in o.get("images", [])]
        if info is not None:
            info["texts"] = [t for o in item.get("outputs", {}).values() for t in (o.get("text") or [])
                             if isinstance(t, str)]
        if not imgs:
            raise RuntimeError("the job finished without an image")
        i = imgs[0]
        path = os.path.join(srvout, i.get("subfolder", ""), i["filename"])
        return path, ex, time.time() - t0


def gen(sock, outdir, srvout, args):
    prompt, w = None, None
    ar, mp, seed, steps, out = "1:1", 16.0, random.randrange(2**32), 6, None
    split = os.environ.get("H3IMG_SPLIT", "1") != "0"
    it = iter(args)
    for a in it:
        if a == "--size":
            w, h = (int(x) for x in next(it).lower().split("x"))
        elif a == "--ar":
            ar = next(it)
            if ar not in RATIOS:
                sys.exit(f"--ar must be one of {', '.join(RATIOS)}")
        elif a == "--mp":
            mp = float(next(it))
        elif a == "--seed":
            seed = int(next(it))
        elif a == "--steps":
            steps = int(next(it))
        elif a == "--single":
            split = False
        elif a in ("-o", "--out"):
            out = next(it)
        elif prompt is None:
            prompt = a
        else:
            sys.exit(f"unexpected argument: {a}")
    if not prompt:
        sys.exit('usage: h3img gen "prompt" [--ar 16:9] [--mp 16] [--size WxH] [--seed N] [--steps 6] [-o FILE]')
    if w is None:
        if not 0.5 <= mp <= 20:
            sys.exit("--mp: the model's useful range is about 4 to 20 (official template: 16)")
        w, h = size_for(ar, mp)
    if w % 32 or h % 32 or w < 256 or h < 256:
        sys.exit("--size: width and height must be multiples of 32, at least 256")
    print(f"{w}x{h} ({w * h / 2**20:.1f} MP), seed {seed}, {steps} steps, "
          f"{'both GPUs' if split else 'one GPU'}", flush=True)
    path, ex, wall = run(sock, srvout, graph(prompt, w, h, seed, steps, split))
    os.makedirs(outdir, exist_ok=True)
    dst = out or os.path.join(outdir, time.strftime("%Y%m%d-%H%M%S") + f"-{seed}.png")
    shutil.move(path, dst)
    print(f"{dst}\n{wall:.1f} s total" + (f" ({ex:.1f} s on the server)" if ex else ""))


BENCH_PROMPT = ("A wide, detailed photograph of a busy harbour town at golden hour: fishing boats with peeling paint, "
                "a red-and-white lighthouse on a stone pier, gulls in flight, people on a waterfront promenade, "
                "a hand-painted sign reading \"HARBOUR CAFE\", warm low sun, crisp detail.")


def bench(sock, outdir, srvout):
    rows = []
    plan = []
    for split in (True, False):
        mode = "both GPUs" if split else "one GPU"
        plan += [(mode, split, 2048, 2048, "first in this mode (loads/moves models)"), (mode, split, 2048, 2048, "warm"),
                 (mode, split, 4096, 4096, "first at 16 MP"), (mode, split, 4096, 4096, "warm")]
    os.makedirs(outdir, exist_ok=True)
    for n, (mode, split, w, h, note) in enumerate(plan):
        prompt = f"{BENCH_PROMPT} (variant {n})"         # a new prompt each time, so nothing is reused from cache
        print(f"[{n + 1}/{len(plan)}] {mode:9s} {w}x{h} - {note} ...", flush=True)
        path, ex, wall = run(sock, srvout, graph(prompt, w, h, 1000 + n, 6, split))
        shutil.move(path, os.path.join(outdir, f"bench-{n + 1}-{'split' if split else 'single'}-{w}x{h}.png"))
        rows.append((mode, f"{w}x{h}", note, wall))
        print(f"      {wall:.1f} s", flush=True)
    print("\n  mode       pixels     run                                        seconds")
    for mode, px, note, wall in rows:
        print(f"  {mode:10s} {px:10s} {note:42s} {wall:6.1f}")
    warm = {(m, px): t for m, px, note, t in rows if note == "warm"}
    for px, label in (("2048x2048", "4 MP"), ("4096x4096", "16 MP")):
        a, b = warm.get(("both GPUs", px)), warm.get(("one GPU", px))
        if a and b:
            pct = int(round((b - a) / b * 100))
            print(f"  {label}, new prompt: both GPUs {a:.1f} s vs one GPU {b:.1f} s -> "
                  f"{abs(pct)}% {'less' if pct >= 0 else 'MORE'} time with both GPUs")
    print(f"\nimages: {outdir}/bench-*.png")


def render_many(socks, srvouts, items, split, label="picture"):
    """Render items [(prompt, w, h, seed)] on one or more servers; each server takes the next item when it is free.
    Returns [(path, seconds, error)] in the items' order."""
    return render_graphs(socks, srvouts, [graph(p, w, h, seed, 6, split) for p, w, h, seed in items], label,
                         [f"({w}x{h})" for p, w, h, seed in items])


def render_graphs(socks, srvouts, graphs, label="picture", notes=None, texts=None):
    import threading
    items = graphs
    results, nxt, lock = [None] * len(items), [0], threading.Lock()

    def worker(k):
        while True:
            with lock:
                i = nxt[0]
                if i >= len(items):
                    return
                nxt[0] += 1
            where = f" on server {k + 1}" if len(socks) > 1 else ""
            note = f" {notes[i]}" if notes else ""
            with lock:
                print(f"  {label} {i + 1}/{len(items)}{note}{where}", flush=True)
                progress(step=label, item=i + 1, of=len(items))
            try:
                info = {}
                path, ex, wall = run(socks[k], srvouts[k], items[i], 7200, info)
                results[i] = (path, wall, None)
                if texts is not None:
                    texts[i] = info.get("texts") or []
            except Exception as e:          # one failed render must not stop the others (or hang the job)
                results[i] = (None, None, f"{type(e).__name__}: {e}")
                print(f"  {label} {i + 1}: failed: {e}", flush=True)

    threads = [threading.Thread(target=worker, args=(k,)) for k in range(len(socks))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


# ---- detail-repair pass ("refine"): each overlapping TILE x TILE piece is enlarged 2x (so small faces, ladders and
# lettering get 4x the pixels), repainted at partial strength with the picture's own prompt, shrunk back and blended
# in with feathered edges. Only ComfyUI's built-in nodes are used.
TILE, OVERLAP, SCALE = 1024, 128, 2
REFINE_SUFFIX = (" Sharp, finely resolved detail: realistic faces and hands, clean straight lines and edges, "
                 "correct small structures.")
# Each tile is only a small piece of the picture. Given the picture's full prompt, every tile tried to add what it
# asks for (the "HARBOUR CAFE" sign on boats and masts, people inside boats); so tiles get a neutral prompt that names
# no objects and no text. H3IMG_REFINE_PROMPT=scene brings back the old behaviour.
NEUTRAL_TILE_PROMPT = ("A close-up section of a high-resolution photograph, exactly as it is, with no new objects, "
                       "people, signs or text added.")


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        raise RuntimeError(f"{path} is not a PNG")
    return struct.unpack(">II", head[16:24])


def tile_positions(size):
    t = min(TILE, size)
    xs = list(range(0, size - t, t - OVERLAP)) + [size - t]
    return t, sorted(set(xs))


def refine_tile_graph(name, x, y, tw, th, prompt, strength, seed, split):
    g = graph(prompt, tw * SCALE, th * SCALE, seed, 6, split)
    g["20"] = {"class_type": "LoadImage", "inputs": {"image": name}}
    g["21"] = {"class_type": "ImageCrop", "inputs": {"image": ["20", 0], "width": tw, "height": th, "x": x, "y": y}}
    g["22"] = {"class_type": "ImageScaleBy", "inputs": {"image": ["21", 0], "upscale_method": "lanczos",
                                                         "scale_by": float(SCALE)}}
    g["23"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["22", 0], "vae": g["5"]["inputs"]["vae"]}}
    g["7"]["inputs"]["latent_image"] = ["23", 0]
    g["7"]["inputs"]["denoise"] = float(strength)
    g["24"] = {"class_type": "ImageScaleBy", "inputs": {"image": ["8", 0], "upscale_method": "lanczos",
                                                         "scale_by": 1.0 / SCALE}}
    g["9"]["inputs"]["images"] = ["24", 0]
    g["9"]["inputs"]["filename_prefix"] = "h3tile"
    return g


def composite_graph(base, tiles, W, H):
    """tiles: [(input file name, x, y, w, h)]; edges inside the picture are feathered over OVERLAP pixels."""
    g = {"0": {"class_type": "LoadImage", "inputs": {"image": base}}}
    prev = ["0", 0]
    for i, (name, x, y, w, h) in enumerate(tiles):
        n = 10 + i * 4
        f = {"left": OVERLAP if x > 0 else 0, "top": OVERLAP if y > 0 else 0,
             "right": OVERLAP if x + w < W else 0, "bottom": OVERLAP if y + h < H else 0}
        g[str(n)] = {"class_type": "LoadImage", "inputs": {"image": name}}
        g[str(n + 1)] = {"class_type": "SolidMask", "inputs": {"value": 1.0, "width": w, "height": h}}
        g[str(n + 2)] = {"class_type": "FeatherMask", "inputs": {"mask": [str(n + 1), 0], **f}}
        g[str(n + 3)] = {"class_type": "ImageCompositeMasked",
                         "inputs": {"destination": prev, "source": [str(n), 0], "x": x, "y": y,
                                    "resize_source": False, "mask": [str(n + 2), 0]}}
        prev = [str(n + 3), 0]
    g["9"] = {"class_type": "SaveImage", "inputs": {"images": prev, "filename_prefix": "h3refined"}}
    return g


def refine_image(socks, srvouts, inputs, image, out, strength, prompt, seed=None, split=True):
    """Detail-repair pass over IMAGE; the result goes to OUT. Returns seconds taken."""
    W, H = png_size(image)
    tw, xs = tile_positions(W)
    th, ys = tile_positions(H)
    if (tw * SCALE) % 32 or (th * SCALE) % 32:
        raise RuntimeError("picture size must be a multiple of 16")
    tag = f"r{os.getpid()}-{random.randrange(10**9)}"
    base = f"{tag}-base.png"
    for d in inputs:                                  # every server needs the picture in its own input folder
        shutil.copyfile(image, os.path.join(d, base))
    seed = random.randrange(2**32) if seed is None else seed
    if os.environ.get("H3IMG_REFINE_PROMPT") == "scene":
        full = (prompt or "").strip() + REFINE_SUFFIX
    else:
        full = NEUTRAL_TILE_PROMPT + REFINE_SUFFIX
    jobs = [(x, y) for y in ys for x in xs]
    graphs = [refine_tile_graph(base, x, y, tw, th, full, strength, (seed + i) % 2**32, split)
              for i, (x, y) in enumerate(jobs)]
    t0 = time.time()
    res = render_graphs(socks, srvouts, graphs, "  repair tile")
    names = []
    try:
        for i, ((x, y), (path, wall, err)) in enumerate(zip(jobs, res)):
            if err:
                raise RuntimeError(f"tile {i + 1} failed: {err}")
            name = f"{tag}-t{i:03d}.png"
            shutil.move(path, os.path.join(inputs[0], name))
            names.append((name, x, y, tw, th))
        path, ex, wall = run(socks[0], srvouts[0], composite_graph(base, names, W, H))
        shutil.move(path, out)
    finally:
        for d in inputs:
            for n in [base] + [n for n, *_ in names]:
                try:
                    os.remove(os.path.join(d, n))
                except FileNotFoundError:
                    pass
        for path, wall, err in res:
            if path and os.path.exists(path):
                os.remove(path)
    return time.time() - t0


# ---- text check: misspelled requested text is redrawn and lightly repainted; gibberish is repainted away.
# Finding and reading text, drawing and blending happen in h3text.py (in the image container, offline, CPU);
# the repaints run on the image servers with a mask, so only the text area can change.
# H3 is very literal: every noun in a prompt gets painted ("cracks, stains, peeling paint" turned a whole facade
# into a cracked green wall). So the repaint prompt names nothing, the mask covers only the letter strokes, and the
# strength is low: by the time the model sees the patch the letters are already gone (erase: filled from the pixels
# around them; fix: the exact text is drawn in), and it only adds grain and paint texture on top.
TEXT_PROMPT = "A high-resolution photograph."
FIX_STRENGTHS = (0.2, 0.12)       # just enough to make drawn letters look painted, not enough to blur them
ERASE_STRENGTHS = (0.3, 0.2)      # just enough to give the filled strokes the surface's grain back
MAX_DE, MAX_DE95 = 8.0, 25.0      # colour change (delta E) a repaint may make inside its mask before it counts as
                                  # invented (a blob, a new object) and is thrown away


def _norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", "", str(s).upper())).strip()


def _sim(a, b):
    a, b = _norm(a), _norm(b)
    return difflib.SequenceMatcher(None, a, b).ratio() * 100.0 if a and b else 0.0


def text_helper(wd, *args):
    tmpl = json.loads(os.environ.get("H3TEXT_CMD") or "[]")
    if not tmpl:
        raise RuntimeError("text check is not set up (H3TEXT_CMD)")
    r = subprocess.run([a.replace("{WD}", wd) for a in tmpl] + list(args), capture_output=True, text=True,
                       timeout=1200)
    if r.returncode:
        raise RuntimeError("text helper: " + ((r.stderr or "") + (r.stdout or ""))[-600:].strip())
    return r.stdout


def text_region_graph(crop, mask, r, prompt, strength, seed, split):
    g = graph(prompt, r["rw"], r["rh"], seed, 6, split)
    vae = g["5"]["inputs"]["vae"]
    g["20"] = {"class_type": "LoadImage", "inputs": {"image": crop}}
    g["21"] = {"class_type": "ImageScale", "inputs": {"image": ["20", 0], "upscale_method": "lanczos",
                                                       "width": r["rw"], "height": r["rh"], "crop": "disabled"}}
    g["22"] = {"class_type": "LoadImageMask", "inputs": {"image": mask, "channel": "red"}}
    g["23"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["21", 0], "vae": vae}}
    g["25"] = {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["23", 0], "mask": ["22", 0]}}
    g["7"]["inputs"]["latent_image"] = ["25", 0]
    g["7"]["inputs"]["denoise"] = float(strength)
    g["24"] = {"class_type": "ImageScale", "inputs": {"image": ["8", 0], "upscale_method": "lanczos",
                                                       "width": r["w"], "height": r["h"], "crop": "disabled"}}
    g["9"]["inputs"]["images"] = ["24", 0]
    g["9"]["inputs"]["filename_prefix"] = "h3text"
    return g


def text_ok(r, v):
    """Did the repaint work? It must not have invented anything (small colour change inside the mask), and
    fix: the requested text reads right; erase: no text left where the letters were."""
    lines = v.get("lines", [])
    if v.get("de", 0) > MAX_DE or v.get("de95", 0) > MAX_DE95:
        return False
    if r["kind"] == "fix":
        # exact (up to case and punctuation): "HARDOUR CAFE" is 92% like "HARBOUR CAFE" and still wrong
        return any(_norm(l["text"]) == _norm(r["target"]) for l in lines)
    x0, y0, x1, y1 = r["text_rect"]
    for l in lines:
        a = l["rect"]
        ix = max(0.0, min(x1, a[2]) - max(x0, a[0]))
        iy = max(0.0, min(y1, a[3]) - max(y0, a[1]))
        area = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
        if (ix * iy / area > 0.3 and l["obj"] >= 0.5 and len(_norm(l["text"]).replace(" ", "")) >= 2
                and l["h"] >= 0.5 * r["text_h"]):
            return False
    return True


def text_fix(socks, srvouts, inputs, pic, out, prompt, seed, split, workroot, signs_out=None):
    """Check the text of PIC and fix it into OUT. Returns a one-line report (for STATUS.txt). Signs, boards and
    screens with made-up text are not changed here: they are listed in SIGNS_OUT (JSON) for lettering by the
    language model later (letter_signs)."""
    tag = f"t{os.getpid()}-{random.randrange(10**9)}"
    wd = os.path.join(workroot, tag)
    os.makedirs(wd)
    copied, log = [], []
    try:
        shutil.copyfile(pic, os.path.join(wd, "pic.png"))
        print("  text check: reading the picture", flush=True)
        text_helper(wd, "analyze", "/w/pic.png", prompt or "", "/w")
        info = json.load(open(os.path.join(wd, "regions.json")))
        regs, rep = info["regions"], info["report"]
        signs = json.load(open(os.path.join(wd, "signs.json")))["signs"]
        sign_note = ""
        if signs:
            if signs_out:
                shutil.copyfile(os.path.join(wd, "signs.json"), signs_out)
            sign_note = f"{len(signs)} sign(s) with made-up text" + (" - to be lettered by GLM" if signs_out else "")
        if not regs:
            shutil.copyfile(pic, out)
            ok = ", ".join(sorted(set(rep.get("ok", []))))
            return f"text: nothing to fix{' (correct: ' + ok + ')' if ok else ''}" + (f"; {sign_note}" if sign_note
                                                                                     else "")
        for r in regs:
            for d in inputs:
                for kind in ("crop", "mask"):
                    name = f"{tag}-{kind}_{r['id']}.png"
                    shutil.copyfile(os.path.join(wd, f"{kind}_{r['id']}.png"), os.path.join(d, name))
                    copied.append(os.path.join(d, name))
        accepted, pending = {}, list(regs)
        # The repairs are made from the picture itself (its own texture and, where possible, its own letters).
        # A light H3 pass on top made them worse in tests (colour smears, ghosts), so it is off unless asked for.
        polish = os.environ.get("H3IMG_TEXT_POLISH") == "1"
        for attempt in range(2 if polish else 0):
            if not pending:
                break
            graphs = []
            for r in pending:
                st = (FIX_STRENGTHS if r["kind"] == "fix" else ERASE_STRENGTHS)[attempt]
                graphs.append(text_region_graph(f"{tag}-crop_{r['id']}.png", f"{tag}-mask_{r['id']}.png", r,
                                                TEXT_PROMPT, st,
                                                (seed + 7919 * (attempt + 1) + r["id"]) % 2**32, split))
            res = render_graphs(socks, srvouts, graphs, f"  text {'fix' if attempt == 0 else 'retry'}")
            names = {}
            for r, (path, wall, err) in zip(pending, res):
                if path:
                    names[r["id"]] = f"patch_{r['id']}_{attempt}.png"
                    shutil.move(path, os.path.join(wd, names[r["id"]]))
            reads = json.loads(text_helper(wd, "verify", "/w", json.dumps(sorted(names.items())))) if names else {}
            still = []
            for r in pending:
                n = names.get(r["id"])
                v = reads.get(n, {})
                if n:
                    box = [round(r["x"] + r["text_rect"][0]), round(r["y"] + r["text_rect"][1]),
                           round(r["x"] + r["text_rect"][2]), round(r["y"] + r["text_rect"][3])]
                    log.append(f"{r['kind']} {r['read']!r} at {box} try {attempt + 1}: "
                               f"dE {v.get('de')}/{v.get('de95')}, "
                               f"reads {[l['text'] for l in v.get('lines', [])]}")
                if n and text_ok(r, v):
                    accepted[r["id"]] = n
                else:
                    still.append(r)
            pending = still
        # without the H3 pass (or if it failed twice): the repair itself, checked by OCR like any patch - the fix
        # must read exactly right, the erased area must read as nothing
        fixed_drawn = filled = 0
        if pending:
            base = {r["id"]: f"crop_{r['id']}.png" for r in pending}
            reads = json.loads(text_helper(wd, "verify", "/w", json.dumps(sorted(base.items()))))
            for r in pending:
                v = reads.get(base[r["id"]], {})
                log.append(f"{r['kind']} {r['read']!r} -> reads {[l['text'] for l in v.get('lines', [])]}")
                if text_ok(r, v):
                    accepted[r["id"]] = base[r["id"]]
                    if r["kind"] == "fix":
                        fixed_drawn += 1
                    else:
                        filled += 1
        text_helper(wd, "compose", "/w/pic.png", "/w", json.dumps(sorted(accepted.items())), "/w/out.png")
        shutil.move(os.path.join(wd, "out.png"), out)
        fixes = [r for r in regs if r["kind"] == "fix"]
        erases = [r for r in regs if r["kind"] == "erase"]
        parts = []
        done = [r for r in fixes if r["id"] in accepted]
        if done:
            parts.append("fixed " + ", ".join(f"'{r['read']}' -> '{r['target']}'" for r in done))
        if len(done) < len(fixes):
            parts.append(f"{len(fixes) - len(done)} misspelling(s) left as they were (the repair did not read right)")
        if erases:
            gone = sum(1 for r in erases if r["id"] in accepted)
            parts.append(f"removed {gone} of {len(erases)} stray text area(s)")
        if sign_note:
            parts.append(sign_note)
        left = rep.get("left_big", []) + rep.get("left_short", []) + rep.get("left_odd", [])
        if left:
            parts.append(f"left {len(left)} text-like mark(s) alone (too big, too short or not lettering)")
        for line in log:
            print("   ", line, flush=True)
        return "text: " + "; ".join(parts)
    finally:
        for p in copied:
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
        shutil.rmtree(wd, ignore_errors=True)


# ---- face pass (see h3text.py faces): small, clear, mostly frontal faces are enlarged so they fill the model's view,
# regenerated lightly inside an oval mask and put back. The prompt names nothing but a face: H3 paints what it is
# told. A repair is kept only if the face detector still finds a clear face in the same place.
FACE_PROMPT = ("A sharp, detailed photograph of a person's face with natural skin texture, clear eyes and a "
               "natural expression, in the same light.")
FACE_STRENGTHS = (0.42, 0.3)


def face_fix(socks, srvouts, inputs, pic, out, seed, split, workroot):
    """Repair the small faces of PIC into OUT. Returns a one-line report."""
    tag = f"f{os.getpid()}-{random.randrange(10**9)}"
    wd = os.path.join(workroot, tag)
    os.makedirs(wd)
    copied = []
    try:
        shutil.copyfile(pic, os.path.join(wd, "pic.png"))
        print("  face pass: finding faces", flush=True)
        text_helper(wd, "faces", "/w/pic.png", "/w")
        info = json.load(open(os.path.join(wd, "regions.json")))
        regs, rep = info["regions"], info["report"]
        if not regs:
            shutil.copyfile(pic, out)
            return f"faces: none to repair ({rep.get('faces', 0)} found)"
        for r in regs:
            for d in inputs:
                for kind in ("crop", "mask"):
                    name = f"{tag}-{kind}_{r['id']}.png"
                    shutil.copyfile(os.path.join(wd, f"{kind}_{r['id']}.png"), os.path.join(d, name))
                    copied.append(os.path.join(d, name))
        st = os.environ.get("H3IMG_FACE_STRENGTH")
        strengths = (float(st),) if st else FACE_STRENGTHS
        accepted, pending = {}, list(regs)
        for attempt, strength in enumerate(strengths):
            if not pending:
                break
            graphs = [text_region_graph(f"{tag}-crop_{r['id']}.png", f"{tag}-mask_{r['id']}.png", r, FACE_PROMPT,
                                        strength, (seed + 104729 * (attempt + 1) + r["id"]) % 2**32, split)
                      for r in pending]
            res = render_graphs(socks, srvouts, graphs, f"  face {'repair' if attempt == 0 else 'retry'}")
            names = {}
            for r, (path, wall, err) in zip(pending, res):
                if path:
                    names[r["id"]] = f"face_{r['id']}_{attempt}.png"
                    shutil.move(path, os.path.join(wd, names[r["id"]]))
            scores = json.loads(text_helper(wd, "faceverify", "/w", json.dumps(sorted(names.items())))) \
                if names else {}
            still = []
            for r in pending:
                v = scores.get(names.get(r["id"], ""), {})
                if v and v["new"] >= max(0.7, v["old"] - 0.05):
                    accepted[r["id"]] = names[r["id"]]
                else:
                    still.append(r)
            pending = still
        text_helper(wd, "compose", "/w/pic.png", "/w", json.dumps(sorted(accepted.items())), "/w/out.png")
        shutil.move(os.path.join(wd, "out.png"), out)
        return (f"faces: repaired {len(accepted)} of {len(regs)} small face(s)"
                + (f" ({len(pending)} kept as they were)" if pending else ""))
    finally:
        for p in copied:
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
        shutil.rmtree(wd, ignore_errors=True)


# ---- lettering: signs, boards and screens where H3 wrote made-up text get real text that fits the scene. GLM (the
# language model, running again after the pictures are made) writes it: it sees the picture with the signs boxed and
# numbered (vision mode) or, without vision, a description of each sign. The text is drawn in place of the old
# letters (h3text.py letter) and read back; a line that does not read right is put back as it was.
# How hard GLM thinks. Two things set it, and both must be in every request:
#  * reasoning_effort (top-level field): GLM's chat template writes "Reasoning Effort: Max" unless the request names
#    a level, and a name it does not know also means Max - so only its own names are allowed here
#    (low/minimal -> Low, medium/high -> High, xhigh/max -> Max).
#  * thinking_token_budget: the server cuts the thinking off after this many tokens, closes it with a fixed sentence
#    and makes GLM answer. The server only applies its 4096 default when the request does NOT send
#    enable_thinking=false - the old requests sent it, so GLM thought without limit (12000-token calls). Never send it.
GLM_EFFORTS = ("low", "minimal", "medium", "high", "xhigh", "max")


def _effort(var, default):
    v = os.environ.get(var, default)
    return v if v in GLM_EFFORTS else default


def _budget(var, default):
    try:
        return max(256, min(8192, int(os.environ.get(var, default))))
    except ValueError:
        return default


GLM_EFFORT_REVIEW, GLM_THINK_REVIEW = _effort("H3IMG_GLM_EFFORT", "low"), _budget("H3IMG_GLM_THINK", 2048)
GLM_EFFORT_ENHANCE, GLM_THINK_ENHANCE = (_effort("H3IMG_GLM_EFFORT_ENHANCE", "high"),
                                         _budget("H3IMG_GLM_THINK_ENHANCE", 3072))
GLM_ANSWER_ROOM = 3000            # tokens for the answer after the thinking (JSON, or a ~300-word prompt)


def glm_body(model, messages, temperature, effort, budget):
    return {"model": model, "messages": messages, "temperature": temperature,
            "reasoning_effort": effort, "thinking_token_budget": budget, "max_tokens": budget + GLM_ANSWER_ROOM}


def glm_request(gsock, messages, temperature=0.4, effort=None, budget=None, timeout=900):
    """One chat request with the thinking limits above. Returns (choice, usage, seconds)."""
    st, models = call(gsock, "GET", "/v1/models", timeout=10)
    if st != 200 or not (models or {}).get("data"):
        raise RuntimeError("GLM is not answering")
    body = glm_body(models["data"][0]["id"], messages, temperature, effort or GLM_EFFORT_REVIEW,
                    budget or GLM_THINK_REVIEW)
    t0 = time.time()
    st, r = call(gsock, "POST", "/v1/chat/completions", body, timeout=timeout)
    if st != 200:
        raise RuntimeError(f"GLM refused (HTTP {st}): {json.dumps(r)[:300]}")
    return r["choices"][0], r.get("usage") or {}, time.time() - t0


def glm_ask(gsock, content, max_tokens=None):
    ch, _, _ = glm_request(gsock, [{"role": "user", "content": content}])
    msg = ch["message"]
    # the answer is looked for in the answer part first, and only if that has no JSON, at the end of the thinking
    content = msg.get("content") or ""
    if "{" not in content and msg.get("reasoning_content"):
        content = msg["reasoning_content"] + "\n" + content
    if ch.get("finish_reason") == "length" and "{" not in content:
        raise RuntimeError(f"GLM ran out of room before answering ({GLM_THINK_REVIEW + GLM_ANSWER_ROOM} tokens)")
    return content


def glm_check(gsock):
    """Before anything is rendered: a short question with exactly the review's request settings. Fails (exit 1)
    unless: HTTP 200, the answer is the correct JSON with nothing else around it (no thinking mixed in), and the
    tokens used stay within the thinking limit plus a short answer. Whether GLM thinks at all at Low effort is up to
    GLM (it often answers straight away) - that is not checked. Every call is also capped by max_tokens = limit +
    answer room, so even a server that ignored the limit could not run a call to 12000 tokens again."""
    q = ("Is 221 a prime number? Answer with JSON only, exactly like {\"prime\": true} or {\"prime\": false}, "
         "and nothing else.")
    ch, usage, secs = glm_request(gsock, [{"role": "user", "content": q}], temperature=0.0)
    content = ((ch["message"].get("content")) or "").strip()
    used = int(usage.get("completion_tokens") or 0)
    problems = []
    if "think>" in content or len(content) > 200:
        problems.append(f"the answer has more than the JSON in it (thinking mixed in?): {content[:160]!r}")
    try:
        if last_json_object(content).get("prime") is not False:            # 221 = 13 x 17
            problems.append(f"wrong or missing answer: {content[:160]!r}")
    except (ValueError, AttributeError) as e:
        problems.append(f"no JSON in the answer ({e}): {content[:160]!r}")
    if not used or used > GLM_THINK_REVIEW + GLM_ANSWER_ROOM:
        problems.append(f"{used} tokens used - more than the {GLM_THINK_REVIEW + GLM_ANSWER_ROOM} allowed per call")
    print(f"GLM check: {used} tokens in {secs:.0f} s (effort {GLM_EFFORT_REVIEW}, thinking limit "
          f"{GLM_THINK_REVIEW}, at most {GLM_THINK_REVIEW + GLM_ANSWER_ROOM} per call); answer {content[:80]!r}",
          flush=True)
    for p in problems:
        print(f"GLM check FAILED: {p}", flush=True)
    return not problems


def last_json_object(text):
    """The last complete top-level JSON object in TEXT (after any <think>...</think> part)."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    dec, k, found = json.JSONDecoder(), 0, None
    while True:
        k = text.find("{", k)
        if k < 0:
            break
        try:
            obj, end = dec.raw_decode(text, k)
            if isinstance(obj, dict):
                found = obj
            k = end
        except ValueError:
            k += 1
    if found is None:
        e = RuntimeError("GLM's answer had no JSON in it")
        e.raw = " ".join(text.split())[-600:]
        raise e
    return found


def where(rect, size):
    W, H = size
    cx, cy = (rect[0] + rect[2]) / 2 / W, (rect[1] + rect[3]) / 2 / H
    return (("top" if cy < 0.33 else "middle" if cy < 0.67 else "bottom") + " "
            + ("left" if cx < 0.33 else "centre" if cx < 0.67 else "right"))


def letter_signs(gsock, pic, signs_file, prompt, out, workroot):
    """Letter the signs listed in SIGNS_FILE on PIC into OUT. Returns a one-line report."""
    info = json.load(open(signs_file))
    signs = info["signs"]
    if not signs:
        shutil.copyfile(pic, out)
        return "signs: none"
    tag = f"l{os.getpid()}-{random.randrange(10**9)}"
    wd = os.path.join(workroot, tag)
    os.makedirs(wd)
    try:
        shutil.copyfile(pic, os.path.join(wd, "pic.png"))
        shutil.copyfile(signs_file, os.path.join(wd, "signs.json"))
        text_helper(wd, "signsheet", "/w/pic.png", "/w/signs.json", "/w/sheet.jpg")
        desc = []
        for sg in signs:
            c = sg.get("colors", {})
            lines = "; ".join(f"line {k + 1}: about {max(1, len(l['read'].replace(' ', '')))} characters"
                              for k, l in enumerate(sg["lines"]))
            desc.append(f"Sign {sg['id'] + 1} ({where(sg['rect'], info['size'])} of the picture, "
                        f"{c.get('letters', '?')} letters on {c.get('panel', '?')}, {len(sg['lines'])} line(s); "
                        f"{lines}). The image model wrote gibberish there: "
                        + " / ".join(repr(l["read"]) for l in sg["lines"]))
        ask = ("A picture was generated from this description:\n\n" + (prompt or "(no description)") + "\n\n"
               "The image model painted signs, boards, screens or labels with made-up gibberish text. Write the "
               "text each one should really show: what such a sign would say in this exact place and scene (a "
               "station board shows departures, a shop sign its trade, a notice a short notice), in the scene's "
               "language, matching the style (capitals if the sign uses capitals). Keep each line close to the "
               "number of characters given - shorter is fine, much longer will not fit. No brand names of real "
               "companies, no names of real people.\n\n" + "\n".join(desc) + "\n\n"
               "Answer with JSON only: {\"1\": [\"line 1\", ...], \"2\": [...]} - one entry per sign number, "
               "one string per line. Use [] for a sign that should stay as it is.")
        import base64
        sheet = base64.b64encode(open(os.path.join(wd, "sheet.jpg"), "rb").read()).decode()
        try:
            ans = glm_ask(gsock, [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{sheet}"}},
                                  {"type": "text", "text": "The signs are boxed in red and numbered in this "
                                                           "picture.\n\n" + ask}])
            how = "with the picture"
        except RuntimeError:                                  # GLM without vision: the description only
            ans = glm_ask(gsock, ask)
            how = "from the description"
        texts = last_json_object(ans)
        texts = {str(int(k) - 1): v for k, v in texts.items() if str(k).isdigit() and isinstance(v, list)}
        res = json.loads(text_helper(wd, "letter", "/w/pic.png", "/w/signs.json", json.dumps(texts), "/w/out.png"))
        shutil.move(os.path.join(wd, "out.png"), out)
        good = [t for v in res.values() for t, _, ok in v if ok]
        bad = [t for v in res.values() for t, _, ok in v if not ok]
        for sid, v in sorted(res.items()):
            for t, back, ok in v:
                print(f"    sign {int(sid) + 1}: {t!r} -> reads {back!r} {'OK' if ok else '(put back)'}", flush=True)
        return (f"signs: lettered {len(good)} line(s) ({how})" + (": " + ", ".join(repr(t) for t in good[:8])
                                                                 if good else "")
                + (f"; {len(bad)} line(s) did not read right and were left as they were" if bad else ""))
    finally:
        shutil.rmtree(wd, ignore_errors=True)


def letters_pending(gsock, qdir, workroot):
    """Letter every picture queued in QDIR (*.json from deliver_job or eval); update the picture, its copies and
    STATUS.txt files. A failure leaves the picture as it was and is reported."""
    for f in sorted(glob.glob(os.path.join(qdir, "*.json"))):
        try:
            job = json.load(open(f))
            tmp = job["pic"] + ".lettered.png"
            try:
                note = letter_signs(gsock, job["pic"], job["signs"], job.get("prompt", ""), tmp, workroot)
                if job.get("keep_before"):
                    shutil.copyfile(job["pic"], job["keep_before"])
                os.replace(tmp, job.get("out") or job["pic"])
                for c in job.get("copies", []):
                    shutil.copyfile(job.get("out") or job["pic"], c)
            except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
                note = f"signs: lettering failed ({e}); left as they were"
                if os.path.exists(tmp):
                    os.remove(tmp)
            print(f"  {os.path.basename(job['pic'])}: {note}", flush=True)
            for st in job.get("status", []):
                if os.path.exists(st):
                    with open(st, "a") as fh:
                        fh.write(f"\n{os.path.basename(job['pic'])}: {note}\n")
            if job.get("report"):
                with open(job["report"], "a") as fh:
                    fh.write(f"{os.path.basename(job['pic'])}: {note}\n")
            for p in (f, job.get("signs")):
                if p and os.path.exists(p):
                    os.remove(p)
        except (OSError, ValueError, KeyError) as e:
            print(f"  {f}: {e}", flush=True)


def job_dirs(job, pics):
    jid = str(job["id"])
    if not jid.replace("-", "").isalnum():
        raise RuntimeError(f"bad job id {jid!r}")
    out = os.path.join(pics, jid)
    os.makedirs(out, exist_ok=True)
    ws = None
    root = os.path.realpath(os.path.expanduser("~/odysseus-work"))
    wd = os.path.realpath(str(job.get("workdir") or ""))
    if wd.startswith(root + os.sep) and os.path.isdir(wd):     # only a chat workspace, nothing else
        ws = os.path.join(wd, "images", jid)
        os.makedirs(ws, exist_ok=True)
    return jid, out, ws


def _h3vid():
    import importlib.util
    spec = importlib.util.spec_from_file_location("h3vid", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                        "h3vid.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PROGRESS = os.environ.get("H3IMG_PROGRESS", os.path.expanduser("~/.local/share/h3img/progress.json"))
_progress = {}


def progress(**fields):
    """Machine-readable progress of the job being rendered, for titan's status export (odysseus_status.py):
    PROGRESS = {"job", "kind" picture|video, "text" (the STATUS.txt line), "step", "item", "of", "updated"}.
    Written atomically; a failure to write never affects the job."""
    try:
        _progress.update(fields, updated=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        tmp = PROGRESS + ".tmp"
        with open(tmp, "w") as f:
            json.dump(_progress, f)
        os.replace(tmp, PROGRESS)
    except Exception:  # noqa: BLE001
        pass


def write_status(dirs, text):
    for d in dirs:
        if d:
            with open(os.path.join(d, "STATUS.txt"), "w") as f:
                f.write(text)
    progress(text=text.strip().splitlines()[0][:300] if text.strip() else "", step=None, item=None, of=None)


def fail_job(pics, jobfile, why):
    job = json.load(open(jobfile))
    jid, out, ws = job_dirs(job, pics)
    write_status((out, ws), f"job {jid}: FAILED - {why}. No pictures were made "
                            f"({time.strftime('%Y-%m-%d %H:%M')}).\n")
    print(f"  job {jid}: failed - {why}", flush=True)


def deliver_job(sock, pics, srvout, jobfile):
    """Render every picture of a queued job. Pictures go to PICS/<job>/ and, if the job came from a chat, into
    that chat's workspace under images/<job>/, each with STATUS.txt. Never raises for a single bad picture."""
    job = json.load(open(jobfile))
    jid, out, ws = job_dirs(job, pics)
    _progress.clear()
    progress(job=jid, kind="video" if (job.get("vjob") or job.get("videos")) else "picture",
             text=f"job {jid}: starting", started=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    split = os.environ.get("H3IMG_SPLIT", "1") != "0"
    socks, srvouts = sock.split(","), srvout.split(",")
    if len(socks) != len(srvouts):
        raise RuntimeError("one output folder per server is needed")
    if job.get("vjob"):                                       # titan's video jobs (h3vid.py): one server, both GPUs
        h3vid = _h3vid()
        inputs = [d for d in os.environ.get("H3IMG_INPUTS", "").split(",") if d]
        try:
            h3vid.run(sys.modules[__name__], socks[0], srvouts[0], inputs[0] if inputs else "", job, out, ws, split)
        except h3vid.Paused:
            sys.exit(3)                                       # h3img puts the job back and starts GLM
        return
    if job.get("pipeline") == 2 or job.get("videos"):         # the quality pipeline (see above)
        inputs = [d for d in os.environ.get("H3IMG_INPUTS", "").split(",") if d]
        workroot = os.path.join(os.environ.get("H3IMG_TEXTWORK", "/tmp"), "jobs")
        os.makedirs(workroot, exist_ok=True)
        if job.get("videos"):
            video_job(socks, srvouts, job, out, ws, split)
            return
        if job.get("stage", "render") == "render":
            write_status((out, ws), f"job {jid}: rendering ({time.strftime('%Y-%m-%d %H:%M')})\n")
            if render_stage(socks, srvouts, inputs, job, out, split):
                write_status((out, ws), f"job {jid}: rendered - GLM is choosing and inspecting the pictures, then "
                                        f"they are repaired; not finished yet ({time.strftime('%Y-%m-%d %H:%M')})\n")
                print(f"  job {jid}: rendered, waiting for GLM's review", flush=True)
                return
        finish_job(socks, srvouts, inputs, job, out, ws, split, workroot)
        return
    lines, ok = [], 0
    items = [(im["prompt"], im["w"], im["h"], im["seed"]) for im in job["images"]]
    t0 = time.time()
    results = render_many(socks, srvouts, items, split, f"job {jid}: picture")
    strength = os.environ.get("H3IMG_REFINE", "")
    inputs = [d for d in os.environ.get("H3IMG_INPUTS", "").split(",") if d]
    for n, (im, (path, wall, err)) in enumerate(zip(job["images"], results), 1):
        name = f"{n:02d}-{im['w']}x{im['h']}-seed{im['seed']}.png"
        try:
            if err:
                raise RuntimeError(err)
            shutil.move(path, os.path.join(out, name))
            if strength and len(inputs) == len(socks):
                raw = name[:-4] + "-before-repair.png"
                os.replace(os.path.join(out, name), os.path.join(out, raw))
                print(f"  job {jid}: detail repair of picture {n} (strength {strength})", flush=True)
                try:
                    took = refine_image(socks, srvouts, inputs, os.path.join(out, raw), os.path.join(out, name),
                                        float(strength), im["prompt"], im["seed"], split)
                    wall = (wall or 0) + took
                except (OSError, RuntimeError, ValueError) as e:      # keep the unrepaired picture
                    print(f"  job {jid}: detail repair failed ({e}); keeping the picture as rendered", flush=True)
                    os.replace(os.path.join(out, raw), os.path.join(out, name))
            face_note = ""
            if os.environ.get("H3IMG_FACES") == "on" and len(inputs) == len(socks):
                before = os.path.join(out, name[:-4] + "-before-faces.png")
                os.replace(os.path.join(out, name), before)
                try:
                    face_note = face_fix(socks, srvouts, inputs, before, os.path.join(out, name), im["seed"], split,
                                         os.environ.get("H3IMG_TEXTWORK", "/tmp"))
                    if not face_note.startswith("faces: repaired") or face_note.startswith("faces: repaired 0 "):
                        os.replace(before, os.path.join(out, name))
                except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
                    print(f"  job {jid}: face pass failed ({e}); keeping the picture as it was", flush=True)
                    face_note = "faces: pass failed, picture unchanged"
                    os.replace(before, os.path.join(out, name))
            text_note = ""
            letterq = os.environ.get("H3IMG_LETTERQ", "")
            signs_out = os.path.join(letterq, f"{jid}-{n:02d}.signs") if letterq else None
            if os.environ.get("H3IMG_TEXT") == "on" and len(inputs) == len(socks):
                before = os.path.join(out, name[:-4] + "-before-text.png")
                os.replace(os.path.join(out, name), before)
                try:
                    text_note = text_fix(socks, srvouts, inputs, before, os.path.join(out, name), im["prompt"],
                                         im["seed"], split, os.environ.get("H3IMG_TEXTWORK", "/tmp"), signs_out)
                    if text_note.startswith("text: nothing to fix"):
                        os.replace(before, os.path.join(out, name))
                except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
                    print(f"  job {jid}: text check failed ({e}); keeping the picture as it was", flush=True)
                    text_note = "text: check failed, picture unchanged"
                    os.replace(before, os.path.join(out, name))
            if ws:
                shutil.copyfile(os.path.join(out, name), os.path.join(ws, name))
            if signs_out and os.path.exists(signs_out):        # lettered once GLM is back (letters_pending)
                with open(os.path.join(letterq, f"{jid}-{n:02d}.json"), "w") as fh:
                    json.dump({"pic": os.path.join(out, name), "signs": signs_out, "prompt": im["prompt"],
                               "copies": [os.path.join(ws, name)] if ws else [],
                               "keep_before": os.path.join(out, name[:-4] + "-before-signs.png"),
                               "status": [os.path.join(d, "STATUS.txt") for d in (out, ws) if d]}, fh)
            lines.append(f"{name}  OK ({wall:.0f} s)" + (f"\n  {face_note}" if face_note else "")
                         + (f"\n  {text_note}" if text_note else "") + f"\n  prompt: {im['prompt']}")
            ok += 1
        except (OSError, RuntimeError) as e:
            lines.append(f"picture {n}  FAILED: {e}\n  prompt: {im['prompt']}")
    status = (f"job {jid}: {ok} of {len(job['images'])} pictures made in {time.time() - t0:.0f} s"
              f"{' (with detail repair at strength ' + strength + ')' if strength and inputs else ''}"
              f"{' on ' + str(len(socks)) + ' image servers' if len(socks) > 1 else ''} "
              f"({time.strftime('%Y-%m-%d %H:%M')})\n\n" + "\n\n".join(lines) + "\n")
    write_status((out, ws), status)
    print(f"  job {jid}: {ok}/{len(job['images'])} done -> {out}" + (f" and the chat's workspace" if ws else ""),
          flush=True)
    return ok


# ==== The quality pipeline ==========================================================================================
# Engines (model sets fetched by 'h3img fetch qwen21' / 'h3img fetch h3'; files live in subfolders):
#   qwen    Qwen-Image-2.1, native 2K, 40 steps, with its official prompt enhancer (Qwen3.5 9B, run in ComfyUI with
#           the system prompt of ComfyUI's own template); its editing mode does every repair (faces, text, details)
#   h3      MiniMax H3 base (the full model behind H3-Image): 50 steps, res_multistep - also makes the videos
#   h3fast  MiniMax-H3-Image, the 6-step distilled model used so far
# Modes: best = several candidates -> GLM (vision) picks one and inspects it tile by tile -> repairs with the edit
# model (text first, then faces, then the details GLM found); fast = one picture, repairs without GLM; raw = as is.
QWEN = {"dit": "qwen21/qwen_image_2.1_int8_convrot.safetensors", "te": "qwen21/qwen3vl_8b_int8_convrot.safetensors",
        "pe": "qwen21/qwen3.5_9b_qwen_image_2.1_pe_t2i.int8_convrot.safetensors",
        "vae": "qwen21/qwen_image_2.1_vae_bf16.safetensors"}
H3 = {"dit": "h3/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
      "te": "h3/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
      "vae": "h3/minimax_h3_video_vae_fp16.safetensors", "avae": "h3/minimax_h3_audio_vae_fp32.safetensors"}
QWEN_SIZES = {"1:1": (2048, 2048), "4:3": (2400, 1792), "3:4": (1792, 2400), "3:2": (2528, 1696),
              "2:3": (1696, 2528), "16:9": (2752, 1536), "9:16": (1536, 2752), "21:9": (2752, 1184)}
VIDEO_SIZES = {"16:9": (1344, 768), "9:16": (768, 1344), "1:1": (1024, 1024), "4:3": (1024, 768), "3:4": (768, 1024)}
STEPS = {"qwen": 40, "h3": 50, "h3fast": 6, "edit": 30, "video": 30}
PE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qwen_pe_t2i_system.txt")


def _split_devices(g, clip_nodes, vae_nodes, users):
    """Split mode: text encoders and VAEs to the second GPU (ComfyUI's Select CLIP/VAE Device nodes). USERS maps
    (node, input) -> the original loader it reads, to be re-pointed at the device node."""
    n = 100
    for loader in clip_nodes:
        g[str(n)] = {"class_type": "SelectCLIPDevice", "inputs": {"clip": [loader, 0], "device": "gpu:1"}}
        for (node, inp), src in users.items():
            if src == loader:
                g[node]["inputs"][inp] = [str(n), 0]
        n += 1
    for loader in vae_nodes:
        g[str(n)] = {"class_type": "SelectVAEDevice", "inputs": {"vae": [loader, 0], "device": "gpu:1"}}
        for (node, inp), src in users.items():
            if src == loader:
                g[node]["inputs"][inp] = [str(n), 0]
        n += 1
    return g


def qwen_t2i_graph(prompt, w, h, seed, steps=None, pe=True, split=True):
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": QWEN["dit"], "weight_dtype": "default"}},
        "2": {"class_type": "QwenImage21Cache", "inputs": {"model": ["1", 0], "device": "auto", "dtype": "default"}},
        "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": QWEN["te"], "type": "qwen_image", "device": "default"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": QWEN["vae"]}},
        "8": {"class_type": "TextEncodeQwenImage21",
              "inputs": {"clip": ["3", 0], "prompt": prompt, "negative_prompt": "", "resolution": 1024}},
        "9": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "10": {"class_type": "KSampler",
               "inputs": {"model": ["2", 0], "positive": ["8", 0], "negative": ["8", 1], "latent_image": ["9", 0],
                          "seed": seed, "steps": steps or STEPS["qwen"], "cfg": 1.0, "sampler_name": "euler",
                          "scheduler": "simple", "denoise": 1.0}},
        "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["4", 0]}},
        "12": {"class_type": "SaveImage", "inputs": {"images": ["11", 0], "filename_prefix": "qwen"}},
    }
    clips, users = ["3"], {("8", "clip"): "3", ("11", "vae"): "4"}
    if pe:   # the official prompt enhancer, exactly as ComfyUI's Qwen-Image-2.1 template runs it
        g["5"] = {"class_type": "CLIPLoader",
                  "inputs": {"clip_name": QWEN["pe"], "type": "stable_diffusion", "device": "default"}}
        g["16"] = {"class_type": "PrimitiveStringMultiline", "inputs": {"value": open(PE_FILE).read()}}
        g["6"] = {"class_type": "TextGenerateV2",
                  "inputs": {"clip": ["5", 0], "prompt": prompt, "max_length": 4096, "sampling_mode": "on",
                             "sampling_mode.temperature": 1.0, "sampling_mode.top_k": 20,
                             "sampling_mode.top_p": 0.95, "sampling_mode.min_p": 0.0,
                             "sampling_mode.repetition_penalty": 1.0, "sampling_mode.presence_penalty": 1.5,
                             "sampling_mode.seed": seed, "thinking": False, "use_default_template": True,
                             "mtp": "auto", "system_prompt": ["16", 0]}}
        g["7"] = {"class_type": "PreviewAny", "inputs": {"source": ["6", 0]}}
        g["8"]["inputs"]["prompt"] = ["6", 0]
        clips.append("5")
        users[("6", "clip")] = "5"
    return _split_devices(g, clips, ["4"], users) if split else g


def qwen_edit_graph(image, instruction, r, seed, steps=None, split=True, extra_images=()):
    """Qwen-Image-2.1 editing: IMAGE (in the server's input folder) + an instruction -> the edited picture, scaled
    back to the region's size (r["w"] x r["h"]); the model works at about r["res"] x r["res"] pixels."""
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": QWEN["dit"], "weight_dtype": "default"}},
        "2": {"class_type": "QwenImage21Cache", "inputs": {"model": ["1", 0], "device": "auto", "dtype": "default"}},
        "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": QWEN["te"], "type": "qwen_image", "device": "default"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": QWEN["vae"]}},
        "20": {"class_type": "LoadImage", "inputs": {"image": image}},
        "8": {"class_type": "TextEncodeQwenImage21",
              "inputs": {"clip": ["3", 0], "prompt": instruction, "negative_prompt": "", "vae": ["4", 0],
                         "resolution": int(r.get("res", 1024)), "images.image_1": ["20", 0]}},
        "10": {"class_type": "KSampler",
               "inputs": {"model": ["2", 0], "positive": ["8", 0], "negative": ["8", 1], "latent_image": ["8", 2],
                          "seed": seed, "steps": steps or STEPS["edit"], "cfg": 1.0, "sampler_name": "euler",
                          "scheduler": "simple", "denoise": 1.0}},
        "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["4", 0]}},
        "24": {"class_type": "ImageScale", "inputs": {"image": ["11", 0], "upscale_method": "lanczos",
                                                      "width": r["w"], "height": r["h"], "crop": "disabled"}},
        "12": {"class_type": "SaveImage", "inputs": {"images": ["24", 0], "filename_prefix": "qedit"}},
    }
    for i, extra in enumerate(extra_images or ()):              # more pictures: "picture 2", "picture 3", ...
        g[f"3{i}"] = {"class_type": "LoadImage", "inputs": {"image": extra}}
        g["8"]["inputs"][f"images.image_{i + 2}"] = [f"3{i}", 0]
    return _split_devices(g, ["3"], ["4"], {("8", "clip"): "3", ("8", "vae"): "4", ("11", "vae"): "4"}) \
        if split else g


CROP_HINT = " Make the change in the middle of the picture; keep the area near its edges as it is."


def masked_edit_graph(image, mask, instruction, r, seed, steps=None, split=True, grow=8, feather=12, box=None):
    """Qwen-Image-2.1 edit restricted to a painted mask: the model edits the whole picture as usual, then only the
    masked part of its result is put over the original (white in MASK = may change; soft edge of about FEATHER px),
    so nothing outside the mask can change. MASK is any image, scaled to the output size; its red channel is read.
    BOX = (x, y, w, h) in output pixels (mask_box()): the model edits only that crop of the picture."""
    g = qwen_edit_graph(image, instruction, r, seed, steps, split)
    feather = max(0, min(31, int(feather)))
    g["30"] = {"class_type": "ImageScale", "inputs": {"image": ["20", 0], "upscale_method": "lanczos",
                                                      "width": r["w"], "height": r["h"], "crop": "disabled"}}
    g["31"] = {"class_type": "LoadImageMask", "inputs": {"image": mask, "channel": "red"}}
    g["32"] = {"class_type": "GrowMask", "inputs": {"mask": ["31", 0], "expand": int(grow), "tapered_corners": True}}
    g["33"] = {"class_type": "MaskToImage", "inputs": {"mask": ["32", 0]}}
    g["34"] = {"class_type": "ImageScale", "inputs": {"image": ["33", 0], "upscale_method": "bilinear",
                                                      "width": r["w"], "height": r["h"], "crop": "disabled"}}
    last = ["34", 0]
    if feather:
        g["35"] = {"class_type": "ImageBlur", "inputs": {"image": last, "blur_radius": feather,
                                                         "sigma": min(10.0, max(0.1, feather / 2))}}
        last = ["35", 0]
    g["36"] = {"class_type": "ImageToMask", "inputs": {"image": last, "channel": "red"}}
    g["37"] = {"class_type": "ImageCompositeMasked",
               "inputs": {"destination": ["30", 0], "source": ["24", 0], "x": 0, "y": 0, "resize_source": False,
                          "mask": ["36", 0]}}
    g["12"]["inputs"]["images"] = ["37", 0]
    g["12"]["inputs"]["filename_prefix"] = "qmaskedit"
    if box:   # edit only a crop around the mask: what the model adds lands inside it (a whole-picture edit put a
        #       balloon half outside the mask, and the paste-back cut it in half); the crop also gets more pixels
        x, y, bw, bh = box
        g["40"] = {"class_type": "ImageCrop", "inputs": {"image": ["30", 0], "width": bw, "height": bh, "x": x, "y": y}}
        g["8"]["inputs"]["images.image_1"] = ["40", 0]
        g["8"]["inputs"]["prompt"] = instruction + CROP_HINT
        g["24"]["inputs"]["width"], g["24"]["inputs"]["height"] = bw, bh
        g["41"] = {"class_type": "CropMask", "inputs": {"mask": ["36", 0], "x": x, "y": y, "width": bw, "height": bh}}
        g["37"]["inputs"].update({"x": x, "y": y, "mask": ["41", 0]})
    return g


def mask_box(bbox, mw, mh, w, h, pad=0.12, min_side=384, max_share=0.6):
    """Crop for a masked edit, in output pixels (w x h): the mask's bounding box BBOX = (x0, y0, x1, y1) in mask
    pixels (mw x mh) plus a little context (PAD of its larger side, at least 32 px; at least MIN_SIDE per side when
    the picture allows), always CENTRED on the mask - near an edge the margin shrinks on both sides - so the edit's
    "in the middle of the picture" hint points at the painted part. Multiples of 8. None = edit the whole picture
    (no mask, or the crop would cover more than MAX_SHARE of it anyway). Measured 12-24 (evidence paint-and-edit):
    a loose or off-centre crop let the model put the new object across the mask edge, where the paste-back cut it."""
    if not bbox:
        return None
    sx, sy = w / mw, h / mh
    x0, y0, x1, y1 = bbox[0] * sx, bbox[1] * sy, (bbox[2] + 1) * sx, (bbox[3] + 1) * sy
    p = max(32, pad * max(x1 - x0, y1 - y0))
    out = []
    for lo, hi, full in ((x0, x1, w), (y0, y1, h)):
        c = (lo + hi) / 2
        half = min(max((hi - lo) / 2 + p, min_side / 2), c, full - c)     # centred: limited by the nearer edge
        half = max(half, (hi - lo) / 2)
        a, b = max(0, int(c - half) // 8 * 8), min(full, -(-int(c + half) // 8) * 8)
        out += [a, b - a]
    x, bw, y, bh = out
    if bw * bh > max_share * w * h:
        return None
    return x, y, bw, bh


def h3_t2i_graph(prompt, w, h, seed, steps=None, split=True):
    """MiniMax H3 base, text to image - ComfyUI's image_minimax_h3_t2i template without the turbo LoRA."""
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": H3["dit"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": H3["te"], "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": H3["vae"]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "5": {"class_type": "BasicGuider", "inputs": {"model": ["1", 0], "conditioning": ["4", 0]}},
        "6": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "8": {"class_type": "BasicScheduler",
              "inputs": {"model": ["1", 0], "scheduler": "simple", "steps": steps or STEPS["h3"], "denoise": 1.0}},
        "9": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "10": {"class_type": "SamplerCustomAdvanced",
               "inputs": {"noise": ["6", 0], "guider": ["5", 0], "sampler": ["7", 0], "sigmas": ["8", 0],
                          "latent_image": ["9", 0]}},
        "11": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["10", 0]}},
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
        "13": {"class_type": "SaveImage", "inputs": {"images": ["12", 0], "filename_prefix": "h3base"}},
    }
    return _split_devices(g, ["2"], ["3"], {("4", "clip"): "2", ("12", "vae"): "3"}) if split else g


def video_length(seconds):
    """Frames at 24 fps on H3's 17k+5 grid, as ComfyUI's template computes it."""
    a = max(5, round(float(seconds) * 24))
    return a + (5 - a % 17) % 17


def h3_t2v_graph(prompt, w, h, seconds, seed, steps=None, split=True):
    """MiniMax H3 base, text to video with stereo audio - ComfyUI's video_minimax_h3_t2v template, base model
    without the turbo LoRA, 768p (the open model's native size)."""
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": H3["dit"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": H3["te"], "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": H3["vae"]}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": H3["avae"]}},
        "5": {"class_type": "MiniMaxH3ImageToVideo",
              "inputs": {"clip": ["2", 0], "vae": ["3", 0], "prompt": prompt, "width": w, "height": h,
                         "length": video_length(seconds)}},
        "6": {"class_type": "BasicGuider", "inputs": {"model": ["1", 0], "conditioning": ["5", 0]}},
        "7": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "8": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "9": {"class_type": "BasicScheduler",
              "inputs": {"model": ["1", 0], "scheduler": "simple", "steps": steps or STEPS["video"], "denoise": 1.0}},
        "10": {"class_type": "SamplerCustomAdvanced",
               "inputs": {"noise": ["7", 0], "guider": ["6", 0], "sampler": ["8", 0], "sigmas": ["9", 0],
                          "latent_image": ["5", 1]}},
        "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["3", 0]}},
        "12": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["10", 0], "vae": ["4", 0]}},
        "13": {"class_type": "CreateVideo",
               "inputs": {"images": ["11", 0], "fps": 24.0, "audio": ["12", 0], "bit_depth": "auto",
                          "color_space": "sRGB", "chroma_subsampling": "auto", "codec": "none"}},
        "14": {"class_type": "SaveVideo",
               "inputs": {"video": ["13", 0], "filename_prefix": "h3video", "format": "mp4", "format.codec": "auto"}},
    }
    return _split_devices(g, ["2"], ["3", "4"], {("5", "clip"): "2", ("5", "vae"): "3", ("11", "vae"): "3",
                                                 ("12", "vae"): "4"}) if split else g


def picture_graph(engine, prompt, w, h, seed, split):
    if engine == "qwen":
        return qwen_t2i_graph(prompt, w, h, seed, split=split)
    if engine == "h3":
        return h3_t2i_graph(prompt, w, h, seed, split=split)
    return graph(prompt, w, h, seed, STEPS["h3fast"], split)


def engine_size(engine, aspect, w=None, h=None):
    if engine in ("qwen", "h3"):
        return QWEN_SIZES.get(aspect or "1:1", QWEN_SIZES["1:1"])
    return (w, h) if w and h else size_for(aspect or "1:1", 16)


# ---- review (GLM, after the pictures are made) ----------------------------------------------------------------------
PICK_ASK = ("These are {n} candidate pictures (numbered in red) generated from this description:\n\n{prompt}\n\n"
            "Choose the single best one for a viewer who will zoom in: the most photorealistic and convincing (no "
            "plastic or waxy skin, eyes that look in the same direction, believable hands, small objects that make "
            "sense such as ladders, bicycles, railings and windows), and true to the description. Answer with JSON "
            "only: {{\"best\": <number>, \"why\": \"one sentence\"}} - and nothing else.")
TILE_ASK = ("This is one part (row {r}, column {c} of a {n}x{n} grid) of a generated photograph. The whole picture "
            "was made from this description:\n\n{prompt}\n\nLook at it closely, as someone zooming in would. List "
            "only things in THIS crop that are clearly wrong or look fake: deformed, melted or smeared objects; "
            "structures that make no sense (a ladder with missing or merged rungs, a railing or fence that "
            "dissolves, a bicycle with wrong wheels, a window grid that warps); wrong hands or fingers; impossible "
            "geometry. Ignore faces and ignore any text or lettering: both are handled separately. Ignore things "
            "that are merely out of focus on purpose. If nothing is clearly wrong, return an empty list.\n"
            "For each problem give a box around it in this crop on a 0-1000 scale [x0, y0, x1, y1] (tight, not the "
            "whole crop), and a fix: one or two sentences telling an image-editing model what the thing should look "
            "like instead, concretely (for example: 'Make this a straight steel ladder with evenly spaced round "
            "rungs, fixed to the wall with brackets'). Answer with JSON only: "
            "{{\"defects\": [{{\"box\": [x0, y0, x1, y1], \"problem\": \"...\", \"fix\": \"...\"}}]}} - and nothing else, "
            "no explanation before or after it.")


def glm_vision(gsock, images, text, max_tokens=12000):
    """Ask GLM about one or more pictures (paths). Raises RuntimeError if GLM has no vision."""
    import base64
    content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,"
                                                          + base64.b64encode(open(p, "rb").read()).decode()}}
               for p in images]
    content.append({"type": "text", "text": text})
    return glm_ask(gsock, content, max_tokens)


def sign_texts(gsock, pic, signs_file, prompt, wd):
    """GLM writes the text for the signs listed in SIGNS_FILE (see letter_signs). Returns ({sign id: [lines]}, how)."""
    info = json.load(open(signs_file))
    signs = info["signs"]
    if not signs:
        return {}, "none"
    shutil.copyfile(pic, os.path.join(wd, "pic.png"))
    shutil.copyfile(signs_file, os.path.join(wd, "signs.json"))
    text_helper(wd, "signsheet", "/w/pic.png", "/w/signs.json", "/w/sheet.jpg")
    desc = []
    for sg in signs:
        c = sg.get("colors", {})
        lines = "; ".join(f"line {k + 1}: about {max(1, len(l['read'].replace(' ', '')))} characters"
                          for k, l in enumerate(sg["lines"]))
        desc.append(f"Sign {sg['id'] + 1} ({where(sg['rect'], info['size'])} of the picture, "
                    f"{c.get('letters', '?')} letters on {c.get('panel', '?')}, {len(sg['lines'])} line(s); "
                    f"{lines}). The image model wrote gibberish there: "
                    + " / ".join(repr(l["read"]) for l in sg["lines"]))
    ask = ("A picture was generated from this description:\n\n" + (prompt or "(no description)") + "\n\n"
           "The image model painted signs, boards, screens or labels with made-up gibberish text. Write the "
           "text each one should really show: what such a sign would say in this exact place and scene (a "
           "station board shows departures, a shop sign its trade, a notice a short notice), in the scene's "
           "language, matching the style (capitals if the sign uses capitals). Keep each line close to the "
           "number of characters given - shorter is fine, much longer will not fit. No brand names of real "
           "companies, no names of real people.\n\n" + "\n".join(desc) + "\n\n"
           "Answer with JSON only: {\"1\": [\"line 1\", ...], \"2\": [...]} - one entry per sign number, "
           "one string per line. Use [] for a sign that should stay as it is.")
    try:
        ans = glm_vision(gsock, [os.path.join(wd, "sheet.jpg")],
                         "The signs are boxed in red and numbered in this picture.\n\n" + ask)
        how = "with the picture"
    except RuntimeError:
        ans = glm_ask(gsock, ask)
        how = "from the description"
    texts = last_json_object(ans)
    return {str(int(k) - 1): v for k, v in texts.items() if str(k).isdigit() and isinstance(v, list)}, how


def enhanced_text(content):
    """The rewritten prompt out of GLM's answer. Its chat template may start the answer inside the thinking, so the
    text holds the thinking, then "</think>", then the prompt: everything up to the last "</think>" goes. If the
    thinking never ended, there is no prompt."""
    t = content
    if "</think>" in t:
        t = t.rsplit("</think>", 1)[1]
    elif "<think>" in t:
        return ""
    t = t.strip()
    if len(t) > 6000:                 # still long: thinking without markers - the prompt is the last paragraph
        paras = [p.strip() for p in re.split(r"\n\s*\n", t) if len(p.strip()) >= 200]
        t = paras[-1] if paras else ""
    t = " ".join(t.split()).strip()
    # the last words of the thinking can come glued to the prompt with no space: 'Write it out.The image is ...'.
    # A sentence end followed straight by a capital letter near the start marks where the prompt begins.
    cuts = [m.end() for m in re.finditer(r'(?:[.!?:]|[.!?]")(?=[A-Z])', t[:400])]
    if cuts and len(t) - cuts[-1] >= 200:
        t = t[cuts[-1]:]
    return t.strip().strip('"')


def enhance_pending(gsock, queue):
    """Before GLM is stopped for rendering: rewrite the prompts of queued Qwen pictures with Qwen-Image-2.1's official
    prompt-enhancer instructions (the system prompt of ComfyUI's template), one rewrite per candidate (the variety
    helps the choice). GLM does in seconds what the 9B enhancer inside ComfyUI needed 20-55 minutes for on titan."""
    system = open(PE_FILE).read()
    st, models = call(gsock, "GET", "/v1/models", timeout=10)
    if st != 200 or not (models or {}).get("data"):
        print("  prompt enhancer: GLM is not answering - pictures keep their prompts", flush=True)
        return
    model = models["data"][0]["id"]
    for f in sorted(glob.glob(os.path.join(queue, "*.json"))):
        try:
            job = json.load(open(f))
            if job.get("pipeline") != 2 or job.get("videos") or job.get("stage", "render") != "render":
                continue
            if job.get("mode", "best") != "best":        # raw quality = the prompt exactly as given
                continue
            if (job.get("engine") or os.environ.get("H3IMG_ENGINE", "qwen")) != "qwen":
                continue
            changed = False
            for im in job["images"]:
                if im.get("enhanced"):
                    continue
                # one rewrite per picture, shared by its candidates (their seeds differ anyway): GLM thinks before it
                # answers, ~5 minutes per rewrite on titan, so one per candidate cost 20 minutes per picture
                outs, why = [], ""
                for k in range(1):
                    body = glm_body(model, [{"role": "system", "content": system},
                                            {"role": "user", "content": im["prompt"]}],
                                    0.6, GLM_EFFORT_ENHANCE, GLM_THINK_ENHANCE)
                    st, r = call(gsock, "POST", "/v1/chat/completions", body, timeout=600)
                    if st != 200:
                        why = f"GLM answered HTTP {st}: {str(r)[:200]}"
                        break
                    ch = r["choices"][0]
                    t = enhanced_text(ch["message"].get("content") or "")
                    if 40 <= len(t) <= 6000:
                        outs.append(t)
                    else:
                        raw = " ".join((ch["message"].get("content") or "").split())
                        why = (f"answer unusable ({len(t)} characters, finish reason {ch.get('finish_reason')}; "
                               f"it began {raw[:160]!r} and ended {raw[-160:]!r})")
                im["enhance_note"] = ("rewritten by GLM" if outs
                                      else f"NOT rewritten - {why or 'no answer'}; the original prompt was used")
                changed = True
                if outs:
                    im["enhanced"] = outs
            if changed:
                tmp = f + ".tmp"
                json.dump(job, open(tmp, "w"))
                os.replace(tmp, f)
                print(f"  prompt enhancer: job {job['id']}: "
                      + "; ".join(im.get("enhance_note", "") for im in job["images"]), flush=True)
        except (OSError, ValueError, KeyError, RuntimeError) as e:
            print(f"  prompt enhancer: {f}: {e}", flush=True)


READ_ASK = ("Read the writing in this picture exactly as it is written, letter by letter, including any spelling "
            "mistakes - do not correct anything. Answer with JSON only: {\"text\": \"...\"} - and nothing else.")


def glm_recheck_text(gsock, tdir, notes):
    """The OCR flags requested text as misspelled; GLM reads each such crop as well. Text GLM reads as correct is
    left alone (ids returned) - repainting correct lettering only ever makes it worse."""
    info = json.load(open(os.path.join(tdir, "regions.json")))
    fixes = [r for r in info["regions"] if r["kind"] == "fix"]
    if not fixes:
        return []
    cdir = os.path.join(tdir, "recheck")
    os.makedirs(cdir, exist_ok=True)
    spec = [{"box": [r["x"] + r["text_rect"][0], r["y"] + r["text_rect"][1], r["x"] + r["text_rect"][2],
                     r["y"] + r["text_rect"][3]], "kind": "fix", "read": r["target"], "res": 1024} for r in fixes]
    shutil.copyfile(os.path.join(tdir, "pic.png"), os.path.join(cdir, "pic.png"))
    text_helper(cdir, "editregions", "/w/pic.png", "/w", json.dumps(spec))
    ok = []
    for r, e in zip(fixes, json.load(open(os.path.join(cdir, "regions.json")))["regions"]):
        try:
            got = str(last_json_object(glm_vision(gsock, [os.path.join(cdir, f"crop_{e['id']}.png")],
                                                  READ_ASK)).get("text", ""))
        except (RuntimeError, ValueError, OSError) as x:
            notes.append(f"text {r['target']!r}: GLM could not read it ({x}) - left as it is")
            ok.append(r["id"])           # unsure: leave it rather than risk repainting correct text
            continue
        if _norm(got) == _norm(r["target"]):
            ok.append(r["id"])
            notes.append(f"text {r['target']!r}: the OCR doubted it, GLM reads it correctly - left as it is")
        else:
            notes.append(f"text {r['target']!r}: GLM reads {got!r} - will be corrected")
    return ok


def review_picture(gsock, cands, prompt, wd):
    """GLM picks the best candidate and inspects it; returns the plan for the polish stage."""
    plan = {"best": 0, "why": "", "defects": [], "sign_texts": {}, "notes": []}
    os.makedirs(wd, exist_ok=True)
    if len(cands) > 1:
        try:
            for k, c in enumerate(cands):
                shutil.copyfile(c, os.path.join(wd, f"c{k}.png"))
            text_helper(wd, "sheet", "/w/sheet.jpg", *[f"/w/c{k}.png" for k in range(len(cands))])
            ans = last_json_object(glm_vision(gsock, [os.path.join(wd, "sheet.jpg")],
                                              PICK_ASK.format(n=len(cands), prompt=prompt)))
            b = int(ans.get("best", 1)) - 1
            if 0 <= b < len(cands):
                plan["best"], plan["why"] = b, str(ans.get("why", ""))[:300]
        except (RuntimeError, ValueError, TypeError, OSError) as e:
            plan["notes"].append(f"choice: {e} - kept candidate 1" + (f" - GLM wrote: {str(getattr(e, 'raw', ''))[:300]!r}"
                                                                     if getattr(e, "raw", "") else ""))
    pic = cands[plan["best"]]
    # text: what is on the picture now (the polish stage uses this same analysis), and GLM's text for its signs
    tdir = os.path.join(wd, "text")
    os.makedirs(tdir, exist_ok=True)
    shutil.copyfile(pic, os.path.join(tdir, "pic.png"))
    try:
        text_helper(tdir, "analyze", "/w/pic.png", prompt or "", "/w")
        if json.load(open(os.path.join(tdir, "signs.json")))["signs"]:
            sdir = os.path.join(wd, "signs")
            os.makedirs(sdir, exist_ok=True)
            plan["sign_texts"], how = sign_texts(gsock, pic, os.path.join(tdir, "signs.json"), prompt, sdir)
            plan["notes"].append(f"sign text written by GLM {how}")
        plan["textdir"] = tdir
        plan["text_ok"] = glm_recheck_text(gsock, tdir, plan["notes"]) + glm_recheck_erase(gsock, tdir, plan["notes"])
    except (RuntimeError, ValueError, KeyError, OSError, subprocess.TimeoutExpired) as e:
        plan["notes"].append(f"text analysis: {e}")
    # details: tile by tile - off unless H3IMG_DETAILS=on. GLM called ordinary things "melted" and the edit model's
    # repaints of them left smeared patches (eval 12-08: station roof, lighthouse stripe); nothing checks them.
    if os.environ.get("H3IMG_DETAILS", "off") != "on":
        return plan
    try:
        n = 2
        shutil.copyfile(pic, os.path.join(wd, "best.png"))
        text_helper(wd, "tiles", "/w/best.png", "/w", str(n))
        tiles = json.load(open(os.path.join(wd, "tiles.json")))
        W, H = tiles["size"]
        for t in tiles["tiles"]:
            try:
                ans = last_json_object(glm_vision(gsock, [os.path.join(wd, f"tile_{t['id']}.jpg")],
                                                  TILE_ASK.format(r=t["row"] + 1, c=t["col"] + 1, n=n,
                                                                  prompt=prompt)))
            except (RuntimeError, ValueError) as e:
                plan["notes"].append(f"tile {t['id']}: {e}" + (f" - GLM wrote: {str(getattr(e, 'raw', ''))[:300]!r}"
                                                               if getattr(e, "raw", "") else ""))
                if "vision" in str(e).lower() or "refused" in str(e).lower():
                    break
                continue
            x0, y0, x1, y1 = t["box"]
            for d in (ans.get("defects") or [])[:4]:
                try:
                    bx = [float(v) for v in d["box"]]
                    fix = " ".join(str(d.get("fix", "")).split())[:400]
                except (KeyError, TypeError, ValueError):
                    continue
                gx0, gy0 = x0 + (x1 - x0) * min(bx[0], bx[2]) / 1000, y0 + (y1 - y0) * min(bx[1], bx[3]) / 1000
                gx1, gy1 = x0 + (x1 - x0) * max(bx[0], bx[2]) / 1000, y0 + (y1 - y0) * max(bx[1], bx[3]) / 1000
                area = (gx1 - gx0) * (gy1 - gy0)
                if not fix or area < 144 or area > 0.15 * W * H:
                    continue
                plan["defects"].append({"box": [gx0, gy0, gx1, gy1], "problem": str(d.get("problem", ""))[:200],
                                        "fix": fix})
        plan["defects"] = plan["defects"][:8]
    except (RuntimeError, ValueError, KeyError, OSError, subprocess.TimeoutExpired) as e:
        plan["notes"].append(f"inspection: {e}")
    return plan


def review_pending(gsock, rdir, queue, workroot):
    """For every job in RDIR (rendered, waiting for GLM): review each picture, then queue the job for its polish
    stage in QUEUE. A failure in one step only skips that step."""
    for f in sorted(glob.glob(os.path.join(rdir, "*.json"))):
        try:
            job = json.load(open(f))
            jid = job["id"]
            print(f"  job {jid}: GLM reviews {len(job['images'])} picture(s)", flush=True)
            for n, im in enumerate(job["images"], 1):
                if not im.get("cands"):
                    continue
                wd = os.path.join(workroot, f"{jid}-{n:02d}")
                plan = review_picture(gsock, im["cands"], im["prompt"], wd)
                im["plan"] = plan
                print(f"    picture {n}: candidate {plan['best'] + 1} of {len(im['cands'])}"
                      + (f" ({plan['why']})" if plan["why"] else "") + f"; {len(plan['defects'])} detail(s) to fix"
                      + f"; {sum(len(v) for v in plan['sign_texts'].values())} sign line(s)", flush=True)
            job["stage"] = "polish"
            tmp = os.path.join(queue, f".{jid}.json")
            json.dump(job, open(tmp, "w"))
            os.replace(tmp, os.path.join(queue, f"{jid}.json"))
            os.remove(f)
        except (OSError, ValueError, KeyError) as e:
            print(f"  review of {f} failed: {e}", flush=True)


# ---- polish (image server again): text, faces, details - all with Qwen-Image-2.1's editing ----------------------
FACE_EDIT = ("Make the face of the person in this picture look like a real, high-resolution photograph: natural skin "
             "texture with fine pores and small imperfections, sharp clear eyes with matching irises and natural "
             "catchlights, both eyes looking in the same direction, natural teeth and lips. Keep the same person, "
             "age, ethnicity, expression, head angle, gaze direction, hair, clothing, lighting, colours and "
             "background exactly the same.")
SIGN_EDIT = ("Change only the text on the sign in the middle of this picture so it reads exactly: {text}. Keep the "
             "same sign, lettering style, letter colour, size, perspective, wear and lighting, and change nothing "
             "else in the picture.")
ERASE_EDIT = ("Remove the writing in the middle of this picture so that only the bare surface underneath is left - "
              "the same material, colour, texture, wear, cracks, dirt and lighting as around it, as if nothing had "
              "ever been written there. Change nothing else in the picture.")
FIX_EDIT = ("Correct the spelling of the text in the middle of this picture so it reads exactly: \"{text}\". Keep "
            "the same lettering style, colour, size, perspective and surface, and change nothing else.")
DETAIL_EDIT = ("{fix} Repair only that flaw, in the middle of this picture. Keep every object at the same size, "
               "position, shape and number as now - do not add, enlarge or replace objects, and do not remove "
               "edges, frames, containers or anything else around it. Keep everything else - composition, "
               "colours, lighting, people and the rest of the scene - exactly the same, photorealistic and sharp.")


def edit_regions(socks, srvouts, inputs, wd, regs, instructions, seed, split, label):
    """Run one Qwen edit per region (crop_<id>.png in WD); returns {id: patch file name in WD}."""
    tag = f"e{os.getpid()}-{random.randrange(10**9)}"
    copied = []
    try:
        for r in regs:
            for d in inputs:
                name = f"{tag}-crop_{r['id']}.png"
                shutil.copyfile(os.path.join(wd, f"crop_{r['id']}.png"), os.path.join(d, name))
                copied.append(os.path.join(d, name))
        graphs = [qwen_edit_graph(f"{tag}-crop_{r['id']}.png", instructions[r["id"]], r,
                                  (seed + 7907 * (r["id"] + 1)) % 2**32, split=split) for r in regs]
        res = render_graphs(socks, srvouts, graphs, label)
        out = {}
        for r, (path, wall, err) in zip(regs, res):
            if path:
                out[r["id"]] = f"edit_{r['id']}.png"
                shutil.move(path, os.path.join(wd, out[r["id"]]))
            elif err:
                print(f"    {label} {r['id']}: {err}", flush=True)
        return out
    finally:
        for p in copied:
            try:
                os.remove(p)
            except FileNotFoundError:
                pass


def reads_as(lines, target):
    t = _norm(target)
    joined = _norm(" ".join(l["text"] for l in lines))
    return joined == t or any(_norm(l["text"]) == t for l in lines) or (len(t) > 6 and _sim(joined, t) >= 92)


def text_left_in_box(reads, f, r):
    """Is anything readable left inside region R's box (picture coordinates) in the edited crop F? Writing in the
    context around the box (other signs) does not count."""
    W, H = (reads.get("_sizes") or {}).get(f) or [r["w"], r["h"]]
    sx, sy = W / r["w"], H / r["h"]
    x0, y0, x1, y1 = r["box"]
    bx = [(x0 - r["x"]) * sx, (y0 - r["y"]) * sy, (x1 - r["x"]) * sx, (y1 - r["y"]) * sy]
    for l in reads.get(f, []):
        if len(_norm(l["text"])) < 2:
            continue
        cx, cy = (l["rect"][0] + l["rect"][2]) / 2, (l["rect"][1] + l["rect"][3]) / 2
        if bx[0] <= cx <= bx[2] and bx[1] <= cy <= bx[3]:
            return True
    return False


REAL_ASK = ("Look at the writing in the middle of this picture, together with any sign, label or line it is part of. "
            "Is it real writing - real words or names in any language (German, French, English, ...), correctly "
            "spelled, even if only part of it is visible here - or made-up letter shapes and gibberish of the kind "
            "image generators produce? Answer with JSON only: {\"real\": true} or {\"real\": false} - and nothing "
            "else.")


def glm_recheck_erase(gsock, tdir, notes):
    """The OCR marks writing it cannot match to an English word as made-up, to be erased - but real writing in
    other languages (a German shop sign) looks the same to it. GLM looks at each such place; anything GLM calls real
    writing, or cannot judge, is left alone (ids returned). Only writing GLM calls made-up is erased."""
    info = json.load(open(os.path.join(tdir, "regions.json")))
    erases = [r for r in info["regions"] if r["kind"] == "erase"]
    if not erases:
        return []
    cdir = os.path.join(tdir, "recheck-erase")
    os.makedirs(cdir, exist_ok=True)
    spec = [{"box": [r["x"] + r["text_rect"][0], r["y"] + r["text_rect"][1], r["x"] + r["text_rect"][2],
                     r["y"] + r["text_rect"][3]], "kind": "erase", "read": "", "res": 1024} for r in erases]
    shutil.copyfile(os.path.join(tdir, "pic.png"), os.path.join(cdir, "pic.png"))
    text_helper(cdir, "editregions", "/w/pic.png", "/w", json.dumps(spec))
    keep = []
    for r, e in zip(erases, json.load(open(os.path.join(cdir, "regions.json")))["regions"]):
        try:
            real = last_json_object(glm_vision(gsock, [os.path.join(cdir, f"crop_{e['id']}.png")],
                                               REAL_ASK)).get("real")
        except (RuntimeError, ValueError, OSError, AttributeError) as x:
            real = None
            notes.append(f"writing {r['read']!r}: GLM could not judge it ({x}) - left as it is")
        if real is False:
            notes.append(f"writing {r['read']!r}: GLM sees made-up letters - will be erased")
        else:
            keep.append(r["id"])
            if real is True:
                notes.append(f"writing {r['read']!r}: GLM reads it as real writing - left as it is")
    return keep


def polish_text(socks, srvouts, inputs, pic, out, plan, prompt, seed, split, wd):
    """Text: misspelled requested text and signs are re-lettered by the edit model, made-up writing on surfaces is
    removed by it - every result read back, and where it does not read right the original is kept (drawn letters
    and CPU fills looked fake)."""
    notes = []
    tdir = plan.get("textdir")
    if not tdir or not os.path.exists(os.path.join(tdir, "regions.json")):
        tdir = os.path.join(wd, "text")
        os.makedirs(tdir, exist_ok=True)
        shutil.copyfile(pic, os.path.join(tdir, "pic.png"))
        text_helper(tdir, "analyze", "/w/pic.png", prompt or "", "/w")
    info = json.load(open(os.path.join(tdir, "regions.json")))
    regs = info["regions"]
    signs = json.load(open(os.path.join(tdir, "signs.json")))["signs"]
    accepted = {}
    # requested text that is misspelled: edit model first, the drawn letters (crop_i of the analysis) if not
    keep = set(plan.get("text_ok") or [])
    fixes = [r for r in regs if r["kind"] == "fix" and r["id"] not in keep]
    if fixes:
        edir = os.path.join(wd, "fixedit")
        os.makedirs(edir, exist_ok=True)
        spec = [{"box": [r["x"] + r["text_rect"][0], r["y"] + r["text_rect"][1], r["x"] + r["text_rect"][2],
                         r["y"] + r["text_rect"][3]], "kind": "fix", "read": r["target"], "res": 1024} for r in fixes]
        shutil.copyfile(pic, os.path.join(edir, "pic.png"))
        text_helper(edir, "editregions", "/w/pic.png", "/w", json.dumps(spec))
        eregs = json.load(open(os.path.join(edir, "regions.json")))["regions"]
        try:
            got = edit_regions(socks, srvouts, inputs, edir, eregs,
                               {r["id"]: FIX_EDIT.format(text=r["read"]) for r in eregs}, seed, split, "  text edit")
        except (OSError, RuntimeError) as e:
            got = {}
            notes.append(f"edit model unavailable ({e})")
        reads = json.loads(text_helper(edir, "read", "/w", *got.values())) if got else {}
        good = {i: f for i, f in got.items() if reads_as(reads.get(f, []), eregs[i]["read"])}
        if good:
            text_helper(edir, "compose", "/w/pic.png", "/w", json.dumps(sorted(good.items())), "/w/out.png")
            pic = os.path.join(edir, "out.png")
            notes.append("fixed " + ", ".join(repr(eregs[i]["read"]) for i in good) + " (edit model)")
        rest = [e for e in eregs if e["id"] not in good]
        if rest:            # drawn letters looked pasted on (flat, wrong texture): the original stays instead
            notes.append(f"{len(rest)} misspelling(s) left as they are (the edit model's version did not read "
                         f"right): " + ", ".join(repr(e["read"]) for e in rest))
    # stray made-up writing on walls and surfaces: the edit model removes it (it rebuilds the surface, the CPU
    # fill smeared it); kept only if nothing readable is left, otherwise the picture keeps the original
    erases = [r for r in regs if r["kind"] == "erase" and r["id"] not in keep]
    if erases:
        xdir = os.path.join(wd, "eraseedit")
        os.makedirs(xdir, exist_ok=True)
        spec = [{"box": [r["x"] + r["text_rect"][0], r["y"] + r["text_rect"][1], r["x"] + r["text_rect"][2],
                         r["y"] + r["text_rect"][3]], "kind": "erase", "read": "", "res": 1024} for r in erases]
        shutil.copyfile(pic, os.path.join(xdir, "pic.png"))
        text_helper(xdir, "editregions", "/w/pic.png", "/w", json.dumps(spec))
        xregs = json.load(open(os.path.join(xdir, "regions.json")))["regions"]
        try:
            got = edit_regions(socks, srvouts, inputs, xdir, xregs, {r["id"]: ERASE_EDIT for r in xregs}, seed,
                               split, "  text removal")
        except (OSError, RuntimeError) as e:
            got = {}
            notes.append(f"edit model unavailable ({e})")
        reads = json.loads(text_helper(xdir, "read", "/w", *got.values())) if got else {}
        good = {i: f for i, f in got.items() if not text_left_in_box(reads, f, xregs[i])}
        if good:
            text_helper(xdir, "compose", "/w/pic.png", "/w", json.dumps(sorted(good.items())), "/w/out.png")
            pic = os.path.join(xdir, "out.png")
        notes.append(f"made-up writing removed in {len(good)} of {len(erases)} place(s) (the rest left as it was)")
    # signs with GLM's text: edit model, read back; drawn letters for the rest
    texts = {k: v for k, v in (plan.get("sign_texts") or {}).items() if v}
    if signs and texts:
        sdir = os.path.join(wd, "signedit")
        os.makedirs(sdir, exist_ok=True)
        todo = [sg for sg in signs if texts.get(str(sg["id"]))]
        spec = [{"box": sg["rect"], "kind": "sign", "read": " / ".join(texts[str(sg["id"])]), "res": 1024}
                for sg in todo]
        shutil.copyfile(pic, os.path.join(sdir, "pic.png"))
        text_helper(sdir, "editregions", "/w/pic.png", "/w", json.dumps(spec))
        eregs = json.load(open(os.path.join(sdir, "regions.json")))["regions"]
        instr = {r["id"]: SIGN_EDIT.format(text=" / ".join(f'"{t}"' for t in texts[str(sg["id"])]))
                 for r, sg in zip(eregs, todo)}
        try:
            got = edit_regions(socks, srvouts, inputs, sdir, eregs, instr, seed, split, "  sign edit")
        except (OSError, RuntimeError) as e:
            got = {}
            notes.append(f"edit model unavailable ({e})")
        reads = json.loads(text_helper(sdir, "read", "/w", *got.values())) if got else {}
        good = {}
        for r, sg in zip(eregs, todo):
            f = got.get(r["id"])
            if f and all(any(reads_as([l], t) or _sim(_norm(l["text"]), _norm(t)) >= 90 for l in reads.get(f, []))
                         for t in texts[str(sg["id"])]):
                good[r["id"]] = f
        if good:
            text_helper(sdir, "compose", "/w/pic.png", "/w", json.dumps(sorted(good.items())), "/w/out.png")
            pic = os.path.join(sdir, "out.png")
        left = len(todo) - len(good)
        notes.append(f"lettered {len(good)} of {len(todo)} sign(s) with the edit model"
                     + (f" ({left} left as they were: the new text did not read right)" if left else "")
                     + ": " + ", ".join(repr(" / ".join(v)) for v in list(texts.values())[:6]))
    elif signs:
        notes.append(f"{len(signs)} sign(s) with made-up text left as they are (no text from GLM)")
    shutil.copyfile(pic, out)
    return notes


def polish_faces(socks, srvouts, inputs, pic, out, seed, split, wd):
    fdir = os.path.join(wd, "faces")
    os.makedirs(fdir, exist_ok=True)
    shutil.copyfile(pic, os.path.join(fdir, "pic.png"))
    text_helper(fdir, "faces", "/w/pic.png", "/w")
    regs = json.load(open(os.path.join(fdir, "regions.json")))["regions"]
    if not regs:
        shutil.copyfile(pic, out)
        return ["faces: none to repair"]
    for r in regs:
        r["res"] = 1024
    got = edit_regions(socks, srvouts, inputs, fdir, regs, {r["id"]: FACE_EDIT for r in regs}, seed, split,
                       "  face edit")
    scores = json.loads(text_helper(fdir, "faceverify", "/w", json.dumps(sorted(got.items())))) if got else {}
    good = {i: f for i, f in got.items() if scores.get(f, {}).get("new", 0) >= max(0.7, scores[f]["old"] - 0.05)}
    text_helper(fdir, "compose", "/w/pic.png", "/w", json.dumps(sorted(good.items())), "/w/out.png")
    shutil.copyfile(os.path.join(fdir, "out.png"), out)
    return [f"faces: repaired {len(good)} of {len(regs)}"]


def polish_details(socks, srvouts, inputs, pic, out, plan, seed, split, wd):
    defects = plan.get("defects") or []
    if not defects:
        shutil.copyfile(pic, out)
        return []
    ddir = os.path.join(wd, "details")
    os.makedirs(ddir, exist_ok=True)
    shutil.copyfile(pic, os.path.join(ddir, "pic.png"))
    spec = [{"box": d["box"], "kind": "detail", "read": d["problem"], "res": 1024} for d in defects]
    text_helper(ddir, "editregions", "/w/pic.png", "/w", json.dumps(spec))
    regs = json.load(open(os.path.join(ddir, "regions.json")))["regions"]
    got = edit_regions(socks, srvouts, inputs, ddir, regs,
                       {r["id"]: DETAIL_EDIT.format(fix=d["fix"]) for r, d in zip(regs, defects)}, seed, split,
                       "  detail edit")
    text_helper(ddir, "compose", "/w/pic.png", "/w", json.dumps(sorted(got.items())), "/w/out.png")
    shutil.copyfile(os.path.join(ddir, "out.png"), out)
    return [f"details: fixed {len(got)} of {len(defects)}: " + "; ".join(d["problem"] for d in defects[:5])]


def polish_picture(socks, srvouts, inputs, pic, out, plan, prompt, seed, split, wd):
    """Text, then faces, then the details GLM found. Each step that fails leaves the picture as it was."""
    os.makedirs(wd, exist_ok=True)
    notes, cur = [], pic
    for name, step in (("text", lambda a, b: polish_text(socks, srvouts, inputs, a, b, plan, prompt, seed, split,
                                                          wd)),
                       ("faces", lambda a, b: polish_faces(socks, srvouts, inputs, a, b, seed, split, wd)),
                       ("details", lambda a, b: polish_details(socks, srvouts, inputs, a, b, plan, seed, split,
                                                               wd))):
        if name == "text" and os.environ.get("H3IMG_TEXT", "on") == "off":
            continue
        if name == "faces" and os.environ.get("H3IMG_FACES", "on") == "off":
            continue
        nxt = os.path.join(wd, f"after-{name}.png")
        try:
            notes += step(cur, nxt)
            cur = nxt
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
            notes.append(f"{name}: failed ({str(e)[:200]}), skipped")
            print(f"    {name} step failed: {e}", flush=True)
    shutil.copyfile(cur, out)
    return notes


# ---- jobs: render -> (review by GLM) -> polish -> deliver -----------------------------------------------------------
def render_stage(socks, srvouts, inputs, job, out, split):
    """Render the candidates of every picture. Returns True if the job continues in another stage (review)."""
    engine = job.get("engine") or os.environ.get("H3IMG_ENGINE", "qwen")
    mode = job.get("mode", "best")
    ncand = int(job.get("candidates") or (int(os.environ.get("H3IMG_CANDIDATES", "1")) if mode == "best" else 1))
    items, notes, where_ = [], [], []
    cdir = os.path.join(out, "candidates")
    os.makedirs(cdir, exist_ok=True)
    for n, im in enumerate(job["images"], 1):
        w, h = engine_size(engine, im.get("aspect"), im.get("w"), im.get("h"))
        im["w"], im["h"], im["engine"] = w, h, engine
        enh = im.get("enhanced") or []
        for k in range(ncand):
            pk = enh[k % len(enh)] if enh else im["prompt"]
            if engine == "qwen":
                g = qwen_t2i_graph(pk, w, h, (im["seed"] + 1000003 * k) % 2**32,
                                   pe=not enh and os.environ.get("H3IMG_COMFY_PE") == "1", split=split)
            else:
                g = picture_graph(engine, pk, w, h, (im["seed"] + 1000003 * k) % 2**32, split)
            items.append(g)
            notes.append(f"({engine} {w}x{h}, candidate {k + 1}/{ncand})")
            where_.append((n, k))
    texts = [None] * len(items)
    res = render_graphs(socks, srvouts, items, f"job {job['id']}: render", notes, texts)
    for (n, k), (path, wall, err), tx in zip(where_, res, texts):
        im = job["images"][n - 1]
        im.setdefault("cands", [])
        im.setdefault("errors", [])
        if path:
            dst = os.path.join(cdir, f"{n:02d}-{k + 1}.png")
            shutil.move(path, dst)
            im["cands"].append(dst)
            im["seconds"] = im.get("seconds", 0) + (wall or 0)
            if tx and k == 0:
                im["prompt_used"] = tx[0]
            if im.get("enhanced"):
                im.setdefault("cand_prompts", {})[str(k)] = im["enhanced"][k % len(im["enhanced"])]
        else:
            im["errors"].append(str(err))
    rq = os.environ.get("H3IMG_REVIEWQ", "")
    if mode == "best" and rq and any(im.get("cands") for im in job["images"]):
        job["stage"] = "review"
        json.dump(job, open(os.path.join(rq, f"{job['id']}.json"), "w"))
        return True
    return False


def finish_job(socks, srvouts, inputs, job, out, ws, split, workroot):
    """Polish (unless mode raw) and deliver every picture; write STATUS.txt."""
    lines, ok = [], 0
    for n, im in enumerate(job["images"], 1):
        name = f"{n:02d}-{im['w']}x{im['h']}-seed{im['seed']}.png"
        if not im.get("cands"):
            lines.append(f"picture {n}  FAILED: {'; '.join(im.get('errors') or ['not rendered'])}\n  prompt: {im['prompt']}")
            continue
        plan = im.get("plan") or {}
        best = im["cands"][plan.get("best", 0)]
        dst = os.path.join(out, name)
        notes = []
        if job.get("mode") == "raw":
            shutil.copyfile(best, dst)
        else:
            wd = os.path.join(workroot, f"{job['id']}-{n:02d}")
            notes = polish_picture(socks, srvouts, inputs, best, dst, plan, im["prompt"], im["seed"], split, wd)
            shutil.copyfile(best, os.path.join(out, name[:-4] + "-before-repairs.png"))
            shutil.rmtree(wd, ignore_errors=True)
        if ws:
            shutil.copyfile(dst, os.path.join(ws, name))
        ok += 1
        lines.append(f"{name}  OK ({im.get('engine')}, {len(im['cands'])} candidate(s)"
                     + (f", GLM chose {plan.get('best', 0) + 1}: {plan['why']}" if plan.get("why") else "") + ")"
                     + "".join(f"\n  {x}" for x in plan.get("notes", []) + notes)
                     + f"\n  prompt: {im['prompt']}"
                     + (f"\n  prompt enhancer: {im.get('enhance_note') or 'NOT run before this picture was rendered'}"
                        if im.get("engine") == "qwen" else "")
                     + (f"\n  rewritten by the prompt enhancer: "
                        f"{(im.get('cand_prompts') or {}).get(str(plan.get('best', 0))) or im.get('prompt_used')}"
                        if im.get("cand_prompts") or im.get("prompt_used") else ""))
    write_status((out, ws), f"job {job['id']}: {ok} of {len(job['images'])} pictures ({job.get('mode', 'best')} "
                            f"quality, {time.strftime('%Y-%m-%d %H:%M')})\n\n" + "\n\n".join(lines) + "\n")
    print(f"  job {job['id']}: {ok}/{len(job['images'])} done -> {out}" + (" and the chat's workspace" if ws else ""),
          flush=True)


def video_job(socks, srvouts, job, out, ws, split):
    lines, ok = [], 0
    graphs = []
    for v in job["videos"]:
        w, h = VIDEO_SIZES.get(v.get("aspect") or "16:9", VIDEO_SIZES["16:9"])
        v["w"], v["h"] = w, h
        graphs.append(h3_t2v_graph(v["prompt"], w, h, v.get("seconds", 5), v["seed"], split=split))
    res = render_graphs(socks, srvouts, graphs, f"job {job['id']}: video",
                        [f"({v['w']}x{v['h']}, {v.get('seconds', 5)} s)" for v in job["videos"]])
    for n, (v, (path, wall, err)) in enumerate(zip(job["videos"], res), 1):
        if path:
            name = f"{n:02d}-{v['w']}x{v['h']}-{v.get('seconds', 5)}s-seed{v['seed']}{os.path.splitext(path)[1]}"
            shutil.move(path, os.path.join(out, name))
            if ws:
                shutil.copyfile(os.path.join(out, name), os.path.join(ws, name))
            ok += 1
            lines.append(f"{name}  OK ({wall:.0f} s)\n  prompt: {v['prompt']}")
        else:
            lines.append(f"video {n}  FAILED: {err}\n  prompt: {v['prompt']}")
    write_status((out, ws), f"job {job['id']}: {ok} of {len(job['videos'])} videos "
                            f"({time.strftime('%Y-%m-%d %H:%M')})\n\n" + "\n\n".join(lines) + "\n")
    print(f"  job {job['id']}: {ok}/{len(job['videos'])} videos -> {out}", flush=True)


# ---- end-to-end test set: faces at 4 MP and 16 MP, the face pass, the text check and sign lettering on many kinds
# of text. Prompts are written
# the way GLM is told to write them (surfaces described by material, wanted text in double quotes).
EVAL_SET = [
    ("portrait", 21, "A close-up portrait photograph of an elderly fisherman with a weathered, deeply lined face, "
     "grey stubble and pale blue eyes looking straight at the camera, a dark knitted wool hat, soft overcast "
     "daylight from the left, shallow depth of field with a blurred harbour behind him, portrait lens, natural skin "
     "texture, calm and thoughtful expression."),
    ("dinner", 22, "A candid photograph of six adult friends laughing around a wooden dinner table in a warm "
     "kitchen at night: a tall bald man in his fifties with a grey beard, a young woman with curly black hair and "
     "round glasses, an older woman with a silver bob, a red-haired man in a green sweater, a woman with a "
     "dark braid and gold earrings, and a young man with a shaved head. Each looks somewhere different, some at "
     "each other, one at the camera. Plates of pasta, wine glasses, warm pendant light."),
    ("market", 23, "A busy outdoor fish market photographed from waist height in the morning: dozens of shoppers "
     "and fishmongers of many ages, faces at different distances, ice trays of silver fish, striped awnings, wet "
     "cobblestones, and one hand-painted wooden sign over the main stall reading \"FRESH FISH\". Natural light, "
     "documentary style, wide angle."),
    ("cafe", 24, "Two women in their thirties talking across a small marble table in a sunny corner cafe, medium "
     "shot: one with short brown hair leaning forward and smiling, one with long blonde hair listening with her "
     "chin on her hand. Coffee cups, a croissant, and on the wall behind them a black chalkboard with white chalk "
     "lettering reading \"SOUP OF THE DAY\". Warm window light."),
    ("neon", 25, "A narrow city street at night in the rain, wet asphalt reflecting light, a small restaurant with "
     "steamed-up windows and a glowing red neon sign above the door reading \"NOODLE BAR\", a few people with "
     "umbrellas walking past, dark brick walls and metal shutters, cinematic photograph."),
    ("factory", 26, "The inside of a derelict brick factory hall: crumbling brick walls with deep cracks, peeling "
     "green and cream paint, rust streaks running down from iron beams, broken window panes with light pouring "
     "through, rubble and puddles on the concrete floor, moss in the corners. Wide-angle photograph, quiet and "
     "dusty, late afternoon light."),
    ("bottle", 27, "A studio product photograph of a tall brown glass bottle of iced coffee on a wet slate surface, "
     "condensation droplets on the glass, a cream paper label wrapped around the bottle with bold black letters "
     "reading \"COLD BREW\", soft rim light, dark grey background, close-up product shot."),
    ("station", 28, "A railway station platform on a grey morning, commuters in coats waiting with coffee cups, a "
     "train arriving in the distance, steel roof girders, and a hanging blue station sign with white letters "
     "reading \"PLATFORM 4\". Documentary photograph, soft diffuse light."),
    ("street", 29, "A narrow old-town shopping street in the afternoon, photographed at eye level: a bakery, a "
     "bookshop and a small pharmacy with their shop signs and window displays, a few pedestrians of different "
     "ages walking and talking, bicycles leaning on a lamp post, cobblestones, warm sunlight. Documentary "
     "photograph."),
]


def eval_queue(queue, stamp):
    """Queue the test set as ordinary jobs (run by 'h3img auto'): every scene once as rendered by each engine (raw,
    for comparison) and once through the whole best-quality pipeline; plus one video."""
    scenes = [x for x in EVAL_SET if x[0] in ("portrait", "dinner", "market", "station", "street")] + [
        ("lighthouse", 30, "A red-and-white lighthouse on a rocky headland at golden hour, photographed from the "
         "beach about eighty metres away: a narrow steel service ladder runs up the side of the tower to the "
         "gallery, a small wooden door at its base, a painted wooden sign beside the path reading \"KEEP OUT\", "
         "two walkers on the path with a dog, gulls overhead, waves breaking on dark rocks. Documentary "
         "photograph, natural light.")]
    ids = []

    def put(jid, job):
        job.update({"id": jid, "pipeline": 2})
        json.dump(job, open(os.path.join(queue, f"{jid}.json"), "w"))
        ids.append(jid)
    for name, seed, prompt in scenes:
        aspect = "1:1"
        for engine in ("qwen", "h3"):           # h3fast (H3-Image) is known from the last test set
            put(f"ev{stamp}-{name}-{engine}-raw", {"mode": "raw", "engine": engine, "candidates": 1,
                                                   "images": [{"prompt": prompt, "aspect": aspect, "seed": seed}]})
        put(f"ev{stamp}-{name}-qwen-best", {"mode": "best", "engine": "qwen",
                                            "images": [{"prompt": prompt, "aspect": aspect, "seed": seed}]})
    put(f"ev{stamp}-video", {"videos": [{
        "prompt": "Documentary footage at golden hour: a red-and-white lighthouse on a rocky headland, the camera "
                  "slowly tracks along the beach toward it. Two walkers with a dog cross the path in the "
                  "foreground, waves break on the dark rocks, gulls circle the tower.\n\nAudio: surf and wind, "
                  "gulls calling, the dog barks once, footsteps on gravel. No music.",
        "seconds": 5, "aspect": "16:9", "seed": 31}]})
    print("\n".join(ids))


def smoke(socks, srvouts, inputs, outdir):
    """Small, fast renders through every graph type, to check the models and nodes before real work."""
    os.makedirs(outdir, exist_ok=True)
    sock, srv = socks[0], srvouts[0]
    split = os.environ.get("H3IMG_SPLIT", "1") != "0"
    ok = True

    def step(label, g, ext=".png"):
        nonlocal ok
        t0 = time.time()
        try:
            info = {}
            path, ex, wall = run(sock, srv, g, 3600, info)
            dst = os.path.join(outdir, label + os.path.splitext(path)[1])
            shutil.move(path, dst)
            print(f"  OK    {label}: {time.time() - t0:.0f} s -> {dst}", flush=True)
            for t in info.get("texts") or []:
                print(f"        prompt enhancer wrote: {t[:300]}{'...' if len(t) > 300 else ''}", flush=True)
            return dst
        except (OSError, RuntimeError) as e:
            ok = False
            print(f"  FAIL  {label}: {e}", flush=True)
            return None
    p = "A lighthouse keeper with a grey beard standing at the door of a red-and-white lighthouse at sunset."
    a = step("qwen-t2i-with-prompt-enhancer", qwen_t2i_graph(p, 768, 768, 1, steps=8, pe=True, split=split))
    if a:
        name = f"smoke-{random.randrange(10**9)}.png"
        for d in inputs:
            shutil.copyfile(a, os.path.join(d, name))
        step("qwen-edit", qwen_edit_graph(name, "Make his coat dark blue. Change nothing else.",
                                          {"w": 768, "h": 768, "res": 768}, 2, steps=8, split=split))
        for d in inputs:
            os.remove(os.path.join(d, name))
    step("h3-t2i", h3_t2i_graph(p, 768, 768, 3, steps=8, split=split))
    step("h3-video", h3_t2v_graph(p + "\n\nAudio: wind and waves.", 512, 288, 1, 4, steps=6, split=split))
    print("smoke test: " + ("all passed" if ok else "FAILED (see above)"), flush=True)
    sys.exit(0 if ok else 1)


def batch(socks, srvouts, n, size):
    w, h = (int(x) for x in size.lower().split("x"))
    socks, srvouts = socks.split(","), srvouts.split(",")
    split = os.environ.get("H3IMG_SPLIT", "1") != "0"
    items = [(f"{BENCH_PROMPT} (batch {random.randrange(10**9)})", w, h, random.randrange(2**32)) for _ in range(n)]
    t0 = time.time()
    res = render_many(socks, srvouts, items, split, "test picture")
    took = time.time() - t0
    bad = [e for p, s, e in res if e]
    for p, s, e in res:
        if p:
            os.remove(p)
    if bad:
        raise RuntimeError(f"{len(bad)} of {n} test pictures failed: {bad[0]}")
    print(f"{took:.1f}")


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    cmd, sock = sys.argv[1], sys.argv[2]
    if cmd == "ready":
        try:
            st, _ = call(sock, "GET", "/system_stats", timeout=5)
            sys.exit(0 if st == 200 else 1)
        except OSError:
            sys.exit(1)
    if cmd == "busy":                                    # exit 0 = busy, 1 = idle, 2 = no answer
        try:
            st, q = call(sock, "GET", "/queue", timeout=5)
        except OSError:
            sys.exit(2)
        if st != 200:
            sys.exit(2)
        sys.exit(0 if (q.get("queue_running") or q.get("queue_pending")) else 1)
    if cmd == "batch" and len(sys.argv) == 6:
        try:
            batch(sock, sys.argv[3], int(sys.argv[4]), sys.argv[5])
        except (OSError, RuntimeError, ValueError) as e:
            sys.exit(f"h3img: {e}")
        return
    if len(sys.argv) < 5:
        sys.exit(__doc__)
    outdir, srvout = sys.argv[3], sys.argv[4]
    try:
        if cmd == "gen":
            gen(sock, outdir, srvout, sys.argv[5:])
        elif cmd == "bench":
            bench(sock, outdir, srvout)
        elif cmd == "refine" and len(sys.argv) in (8, 9):
            socks, srvouts, inputs = sock.split(","), sys.argv[3].split(","), sys.argv[4].split(",")
            if not len(socks) == len(srvouts) == len(inputs):
                sys.exit("h3img: one output and one input folder per server")
            took = refine_image(socks, srvouts, inputs, sys.argv[5], sys.argv[6], float(sys.argv[7]),
                                sys.argv[8] if len(sys.argv) == 9 and sys.argv[8] else
                                (BENCH_PROMPT if os.path.basename(sys.argv[5]).startswith("bench-") else ""),
                                split=os.environ.get("H3IMG_SPLIT", "1") != "0")
            print(f"{sys.argv[6]}\n{took:.0f} s")
        elif cmd == "text" and len(sys.argv) in (8, 9):
            socks, srvouts, inputs = sock.split(","), sys.argv[3].split(","), sys.argv[4].split(",")
            prompt = sys.argv[8] if len(sys.argv) == 9 and sys.argv[8] else (
                BENCH_PROMPT if os.path.basename(sys.argv[5]).startswith("bench-") else "")
            print(text_fix(socks, srvouts, inputs, sys.argv[5], sys.argv[6], prompt, random.randrange(2**32),
                           os.environ.get("H3IMG_SPLIT", "1") != "0", sys.argv[7]))
        elif cmd == "glmcheck" and len(sys.argv) == 5:         # glmcheck GLMSOCK - -
            sys.exit(0 if glm_check(sock) else 1)
        elif cmd == "enhance" and len(sys.argv) == 5:          # enhance GLMSOCK QUEUEDIR -
            enhance_pending(sock, sys.argv[3])
        elif cmd == "review" and len(sys.argv) == 6:           # review GLMSOCK REVIEWDIR QUEUEDIR WORKROOT
            review_pending(sock, sys.argv[3], sys.argv[4], sys.argv[5])
        elif cmd == "smoke" and len(sys.argv) == 6:            # smoke SOCKS SRVOUTS INPUTS OUTDIR
            smoke(sock.split(","), sys.argv[3].split(","), sys.argv[4].split(","), sys.argv[5])
        elif cmd == "letters" and len(sys.argv) == 5:          # letters GLMSOCK QUEUEDIR WORKROOT
            letters_pending(sock, sys.argv[3], sys.argv[4])
        elif cmd == "evalq" and len(sys.argv) == 5:            # evalq - QUEUEDIR STAMP
            eval_queue(sys.argv[3], sys.argv[4])
        elif cmd == "vcheck" and len(sys.argv) == 5:           # vcheck SOCK - -: every video graph vs. the server
            sys.exit(0 if _h3vid().check_all(sock, sys.modules[__name__]) else 1)
        elif cmd == "job" and len(sys.argv) == 6:
            deliver_job(sock, outdir, srvout, sys.argv[5])
        elif cmd == "fail" and len(sys.argv) == 7:
            fail_job(outdir, sys.argv[5], sys.argv[6])
        else:
            sys.exit(__doc__)
    except (OSError, RuntimeError) as e:
        sys.exit(f"h3img: {e}")


if __name__ == "__main__":
    main()
