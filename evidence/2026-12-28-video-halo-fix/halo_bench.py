#!/usr/bin/env python3
"""Ground-truth halo bench for h3vid_tool.cmd_composite (the step that puts a replaced character back into the
original video). Runs on CPU, no models.

A synthetic shot where the right answer is known exactly:
  original  = background + the ORIGINAL person (a wider, red figure)
  plate     = the background alone (a perfect clean plate)
  render    = the NEW character (fur-like soft edge + thin partial-alpha strands) over the model's RE-DRAWN
              background (the render model never reproduces the background exactly: brightness/colour drift + blur)
  matte     = the character's alpha (perfect, or degraded like a real matting model's)
  truth     = character * alpha + plate * (1 - alpha)
cmd_composite gets the same inputs the pipeline gives it (SAM masks of the original person, SAM masks of the new
character, mattes, plates) and its output is compared with the truth:
  edge   mean |error| where 0.02 < alpha < 0.98 (fur, strands)            - colour fringe = halo
  ring   mean |error| in a 3..24 px ring OUTSIDE the character            - render background showing = halo
  inner  mean |error| where alpha >= 0.98                                 - must not get worse
  all    mean |error| over the frame
  halo%  share of ring+edge pixels off by more than 8 levels (visible)
Usage: halo_bench.py TOOL.py OUTDIR [--frames 6]
"""
import argparse, importlib.util, json, os, sys

import cv2
import numpy as np

W, H = 640, 360


def load_tool(path):
    spec = importlib.util.spec_from_file_location("h3vid_tool_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.inside = os.path.realpath                 # the bench's temp folder instead of the container's /w
    return mod


def background(rng):
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    bg = np.stack([90 + 60 * x / W, 120 + 40 * np.sin(y / 37.0), 150 - 50 * y / H], -1)
    tex = cv2.GaussianBlur(rng.normal(0, 18, (H, W, 3)).astype(np.float32), (0, 0), 3)
    for _ in range(14):                                     # some hard-edged scene objects
        x0, y0 = int(rng.integers(0, W - 60)), int(rng.integers(0, H - 60))
        cv2.rectangle(bg, (x0, y0), (x0 + int(rng.integers(20, 90)), y0 + int(rng.integers(20, 90))),
                      [float(v) for v in rng.integers(30, 230, 3)], -1)
    return np.clip(bg + tex, 0, 255)


def figure_mask(cx, cy, sx, sy):
    m = np.zeros((H, W), np.uint8)
    cv2.ellipse(m, (cx, cy + int(0.35 * sy)), (sx, int(0.75 * sy)), 0, 0, 360, 1, -1)       # body
    cv2.circle(m, (cx, cy - int(0.55 * sy)), int(0.42 * sx), 1, -1)                          # head
    return m


def fur_alpha(hard, rng, phase):
    """Soft, noisy edge (2-5 px of partial alpha) plus thin strands sticking out (alpha 0.25-0.7)."""
    din = cv2.distanceTransform(hard, cv2.DIST_L2, 5)
    dout = cv2.distanceTransform(1 - hard, cv2.DIST_L2, 5)
    sd = dout - din                                          # signed distance, > 0 outside
    nz = cv2.GaussianBlur(rng.normal(0, 1, (H, W)).astype(np.float32), (0, 0), 1.2)
    a = np.clip(0.5 - (sd + 2.5 * nz / (nz.std() + 1e-6)) / 4.0, 0, 1)
    strands = np.zeros((H, W), np.float32)
    ys, xs = np.nonzero((sd >= -1.5) & (sd <= 1.5))       # the outline (distances are >= 1 px)
    pick = rng.choice(len(ys), size=min(260, len(ys)), replace=False)
    c = np.array([xs.mean(), ys.mean()])
    for i in pick:
        p = np.array([xs[i], ys[i]], float)
        d = (p - c) / (np.linalg.norm(p - c) + 1e-6)
        ang = np.arctan2(d[1], d[0]) + rng.normal(0, 0.35) + 0.1 * np.sin(phase)
        L = rng.uniform(6, 22)
        q = p + L * np.array([np.cos(ang), np.sin(ang)])
        cv2.line(strands, tuple(int(v) for v in p), tuple(int(v) for v in q), float(rng.uniform(0.25, 0.7)), 1,
                 cv2.LINE_AA)
    return np.maximum(a, strands)


def scene(outdir, frames, drift, rng_seed=1):
    rng = np.random.default_rng(rng_seed)
    bg = background(rng)
    fur = cv2.GaussianBlur(rng.normal(0, 25, (H, W, 3)).astype(np.float32), (0, 0), 0.8) + [70, 48, 30]
    os.makedirs(outdir, exist_ok=True)
    origs, d = [], {"orig": [], "plate": [], "gen": [], "pmask": [], "cmask": [], "alpha": [], "truth": []}
    for j in range(frames):
        cx = 300 + 4 * j
        person = figure_mask(cx, 200, 70, 95)                # the original, wider person
        char = figure_mask(cx + 6, 205, 52, 80)              # the new, slimmer character
        a = fur_alpha(char, np.random.default_rng(100 * rng_seed + j), j)
        orig = bg.copy()
        orig[person > 0] = [200, 40, 40]
        # the render: the model re-draws the background (drift: brightness + colour shift, a little blur)
        bgen = cv2.GaussianBlur(bg, (0, 0), 0.8) + np.array([drift, 0.6 * drift, -0.4 * drift], np.float32)
        fg = np.clip(np.roll(fur, 4 * j, axis=1), 0, 255)
        gen = fg * a[..., None] + bgen * (1 - a[..., None])
        truth = fg * a[..., None] + bg * (1 - a[..., None])
        for k, img in (("orig", orig), ("plate", bg), ("gen", gen), ("truth", truth)):
            p = os.path.join(outdir, f"{k}{j:03d}.png")
            cv2.imwrite(p, cv2.cvtColor(np.clip(img + .5, 0, 255).astype(np.uint8), cv2.COLOR_RGB2BGR))
            d[k].append(p)
        for k, m in (("pmask", person * 255), ("cmask", (a > 0.5).astype(np.uint8) * 255),
                     ("alpha", np.round(a * 255).astype(np.uint8))):
            p = os.path.join(outdir, f"{k}{j:03d}.png")
            cv2.imwrite(p, m)
            d[k].append(p)
        origs.append(np.clip(orig + .5, 0, 255).astype(np.uint8))
    vid = os.path.join(outdir, "video.mp4")             # lossless, like the pipeline's own 'prep' output
    import av
    c = av.open(vid, "w")
    st = c.add_stream("libx264rgb", rate=24)
    st.width, st.height, st.pix_fmt, st.options = W, H, "rgb24", {"crf": "0", "preset": "ultrafast"}
    for f in origs:
        for pk in st.encode(av.VideoFrame.from_ndarray(f, format="rgb24")):
            c.mux(pk)
    for pk in st.encode():
        c.mux(pk)
    c.close()
    d["video"] = vid
    return d


def degrade(alpha_paths, outdir):
    """A matte like a real matting model's: slightly too soft and 1 px too wide, strands half lost."""
    out = []
    for j, p in enumerate(alpha_paths):
        a = cv2.imread(p, cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255
        a = cv2.GaussianBlur(cv2.dilate(a, np.ones((3, 3), np.uint8)), (0, 0), 1.0)
        thin = (a < 0.45) & (a > 0.0)
        a[thin] *= 0.6
        q = os.path.join(outdir, f"alphad{j:03d}.png")
        cv2.imwrite(q, np.round(np.clip(a, 0, 1) * 255).astype(np.uint8))
        out.append(q)
    return out


def score(d, outs):
    rows = []
    for j, p in enumerate(outs):
        got = cv2.cvtColor(cv2.imread(p), cv2.COLOR_BGR2RGB).astype(np.float32)
        tru = cv2.cvtColor(cv2.imread(d["truth"][j]), cv2.COLOR_BGR2RGB).astype(np.float32)
        a = cv2.imread(d["alpha"][j], cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255
        err = np.abs(got - tru).mean(axis=2)
        edge = (a > 0.02) & (a < 0.98)
        anyc = (a > 0.02).astype(np.uint8)
        dout = cv2.distanceTransform(1 - anyc, cv2.DIST_L2, 5)
        ring = (dout >= 3) & (dout <= 24)
        inner = a >= 0.98
        rows.append({"edge": float(err[edge].mean()), "ring": float(err[ring].mean()),
                     "inner": float(err[inner].mean()), "all": float(err.mean()),
                     "halo%": float(100 * (err[edge | ring] > 8).mean())})
    return {k: round(float(np.mean([r[k] for r in rows])), 3) for k in rows[0]}


def run_case(tool, d, case_dir, alphas, plates, extra=None):
    n = len(d["gen"])
    frames = []
    for j, p in enumerate(d["gen"]):                         # composite rewrites into dest; keep gen intact
        frames.append(p)
    dest = [os.path.join(case_dir, f"out{j:03d}.png") for j in range(n)]
    os.makedirs(case_dir, exist_ok=True)
    spec = {"video": d["video"], "start": 0, "count": n, "w": W, "h": H, "masks": {"0": d["pmask"]},
            "targets": [[0]], "alphas": alphas, "plates": plates, "gen_masks": {"0-0": d["cmask"]},
            "frames": frames, "grow": 0.008, "head": 0.10, "mode": "diff", "dest": dest, "hold": 2,
            "feather": 0.012, "keep_text": False}
    spec.update(extra or {})
    sj = os.path.join(case_dir, "comp.json")
    json.dump(spec, open(sj, "w"))
    import contextlib, io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        tool.cmd_composite(sj)
    return score(d, dest), dest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tool")
    ap.add_argument("outdir")
    ap.add_argument("--frames", type=int, default=6)
    ap.add_argument("--seed", type=int, default=1, help="scene seed (background, objects, fur)")
    ap.add_argument("--extra", default="{}", help="JSON merged into the composite spec (e.g. switches)")
    a = ap.parse_args()
    tool = load_tool(a.tool)
    res = {}
    for drift in (6, 20):
        d = scene(os.path.join(a.outdir, f"scene-drift{drift}"), a.frames, drift, a.seed)
        dm = degrade(d["alpha"], os.path.join(a.outdir, f"scene-drift{drift}"))
        for name, alphas, plates in (("matte", d["alpha"], d["plate"]), ("matte-real", dm, d["plate"]),
                                     ("no-matte", [], d["plate"])):
            key = f"drift{drift}/{name}"
            res[key], _ = run_case(tool, d, os.path.join(a.outdir, key.replace("/", "-")), alphas, plates,
                                   json.loads(a.extra))
            print(f"{key:22s} " + "  ".join(f"{k} {v:7.3f}" for k, v in res[key].items()), flush=True)
    json.dump(res, open(os.path.join(a.outdir, "scores.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
