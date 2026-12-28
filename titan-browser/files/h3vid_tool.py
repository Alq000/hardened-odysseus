#!/usr/bin/env python3
"""h3vid_tool.py - titan's video helper. Runs inside the h3img image in a throwaway container: no network, read-only,
no capabilities; /w is the job's work folder (the only thing it can write), /faceid the face model (read-only).

  selftest                                   ffmpeg, PyAV, YuNet and LVFace load and run
  prep SRC FPSCAP OUT.mp4 OUT.wav OUT.json   any phone/camera video -> constant frame rate H.264 (rotation applied),
                                             at most FPSCAP fps, plus its sound as WAV; facts about it in OUT.json
  shots VIDEO INFO.json OUT.json [THR]       hard cuts (ffmpeg's scene score > THR, default 0.30), shots >= 0.5 s
  faces VIDEO INFO.json SHOTS.json OUTDIR    every face (YuNet) on a few frames per second, identity vectors
                                             (LVFace-L), grouped into people (C1, C2, ...); cast.json, faces.json,
                                             cast.png (one picture per person) and shots.png (one frame per shot)
  cut VIDEO INFO.json START COUNT W H OUT.mov [PADTO]
                                             frames START..START+COUNT-1, centre-cropped to W:H and scaled, as a
                                             lossless PNG-in-MOV (what ComfyUI's Load Video reads exactly)
  pngs2mov LIST.json FPSNUM FPSDEN OUT.mov   PNG frames (paths in LIST.json) -> lossless MOV
  assign SPEC.json OUT.json                  which SAM 3.1 tracks belong to which person to replace
  maskvid SPEC.json OUT.mov                  SCAIL-2's driving mask: white, each person in their palette colour
  refs SPEC.json                             reference pictures and masks at the render size (letterboxed)
  assemble SPEC.json OUT.mp4                 the finished video: segments in order + the original sound
  concat LIST.json OUT.mp4                   clips with sound one after another (long videos)
  lastframe VIDEO OUT.png                    the last frame of a clip
  imgsize IMAGE                              prints W H
  maskbox MASK                               painted part of a mask (red channel > 127): prints W H X0 Y0 X1 Y1, or W H
  whois FACESDIR KNOWNDIR OUT.json           which people of this video match a remembered person's face

Everything is decided by arguments and JSON written by titan's own h3vid.py; video files are decoded by FFmpeg/PyAV
inside this sandbox only."""
import json, math, os, subprocess, sys
from fractions import Fraction

import av
import cv2
import numpy as np

PALETTE = [(0, 0, 255), (255, 0, 0), (0, 255, 0), (255, 0, 255), (0, 255, 255), (255, 255, 0)]   # RGB, = SCAIL-2's
ARC = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655],
                [70.7299, 92.2041]], np.float32)                                # ArcFace 112x112 landmark template
YUNET = "/opt/yunet/yunet.onnx"
LVFACE = "/faceid/LVFace-L_Glint360K.onnx"


def die(msg):
    sys.exit(f"h3vid_tool: {msg}")


def inside(p):
    """Only paths under /w (or the read-only model folders) - the JSON specs come from h3vid.py, but check anyway."""
    rp = os.path.realpath(p)
    if not (rp == "/w" or rp.startswith("/w/") or rp.startswith("/faceid/") or rp.startswith("/opt/")):
        die(f"path outside the work folder: {p}")
    return rp


def sh(cmd, what):
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        die(f"{what} failed: {r.stderr.decode(errors='replace')[-1500:]}")
    return r.stdout.decode(errors="replace")


def load(p):
    with open(inside(p)) as f:
        return json.load(f)


def save(p, obj):
    tmp = inside(p) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, inside(p))


# ---- frames -------------------------------------------------------------------------------------------------------
def read_frames(path, start, count):
    """Frames START .. START+COUNT-1 (0-based) of a constant-frame-rate file, as RGB uint8 arrays, by timestamp."""
    c = av.open(inside(path))
    try:
        vs = c.streams.video[0]
        vs.thread_type = "AUTO"
        fps, tb = vs.average_rate, vs.time_base
        st0 = vs.start_time or 0
        if start > 0:
            c.seek(st0 + int(Fraction(start) / fps / tb), stream=vs, backward=True, any_frame=False)
        got = 0
        for fr in c.decode(vs):
            if fr.pts is None:
                die("a frame without a timestamp (the file was not made by 'prep')")
            idx = round(float((fr.pts - st0) * tb * fps))
            if idx < start:
                continue
            if idx >= start + count:
                break
            yield idx, fr.to_ndarray(format="rgb24")
            got += 1
        if got == 0:
            die(f"no frames at {start} in {path}")
    finally:
        c.close()


def fit(img, w, h, interp=None):
    """Centre-crop IMG to the W:H aspect, then scale to W x H (area when shrinking, Lanczos when enlarging)."""
    ih, iw = img.shape[:2]
    if iw * h > ih * w:                       # too wide
        cw = max(1, round(ih * w / h)); x = (iw - cw) // 2; img = img[:, x:x + cw]
    elif iw * h < ih * w:                     # too tall
        ch = max(1, round(iw * h / w)); y = (ih - ch) // 2; img = img[y:y + ch]
    if img.shape[1] == w and img.shape[0] == h:
        return np.ascontiguousarray(img)
    if interp is None:
        interp = cv2.INTER_AREA if img.shape[1] > w else cv2.INTER_LANCZOS4
    return cv2.resize(img, (w, h), interpolation=interp)


def fit_map(iw, ih, w, h):
    """The (scale, dx, dy) that fit() applies: render = (orig - crop offset) * scale."""
    if iw * h > ih * w:
        cw = round(ih * w / h); return w / cw, (iw - cw) // 2, 0
    if iw * h < ih * w:
        ch = round(iw * h / w); return w / iw, 0, (ih - ch) // 2
    return w / iw, 0, 0


def letterbox(img, w, h, fill=0):
    ih, iw = img.shape[:2]
    s = min(w / iw, h / ih)
    nw, nh = max(1, round(iw * s)), max(1, round(ih * s))
    r = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LANCZOS4)
    out = np.full((h, w) + img.shape[2:], fill, img.dtype)
    x, y = (w - nw) // 2, (h - nh) // 2
    out[y:y + nh, x:x + nw] = r
    return out


def write_mov(path, frames, w, h, fps):
    out = av.open(inside(path) + ".part", "w", format="mov")
    st = out.add_stream("png", rate=fps)
    st.width, st.height, st.pix_fmt = w, h, "rgb24"
    n = 0
    for arr in frames:
        for p in st.encode(av.VideoFrame.from_ndarray(np.ascontiguousarray(arr), format="rgb24")):
            out.mux(p)
        n += 1
    for p in st.encode():
        out.mux(p)
    out.close()
    os.replace(inside(path) + ".part", inside(path))
    return n


def rgb_read(p):
    img = cv2.imread(inside(p), cv2.IMREAD_UNCHANGED)
    if img is None:
        die(f"cannot read {p}")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
    elif img.shape[2] == 4:                   # transparent background (a cut-out character): put it on black
        a = img[:, :, 3:4].astype(np.float32) / 255
        img = (img[:, :, :3].astype(np.float32) * a).astype(np.uint8)
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    else:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    if img.dtype != np.uint8:
        img = (img / 257).astype(np.uint8)
    return img


def mask_read(p):
    m = cv2.imread(inside(p), cv2.IMREAD_GRAYSCALE)
    if m is None:
        die(f"cannot read mask {p}")
    return m > 127


# ---- commands -----------------------------------------------------------------------------------------------------
def ffprobe(path):
    return json.loads(sh(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format",
                          inside(path)], "ffprobe"))


def cmd_probe(path):
    """{"w","h","seconds"} of a finished video."""
    info = ffprobe(path)
    v = [s for s in info["streams"] if s.get("codec_type") == "video"][0]
    print(json.dumps({"w": int(v["width"]), "h": int(v["height"]),
                      "seconds": float(info.get("format", {}).get("duration") or v.get("duration") or 0)}))


def cmd_prep(src, cap, out_v, out_a, out_j):
    info = ffprobe(src)
    vs = [s for s in info["streams"] if s.get("codec_type") == "video" and not
          (s.get("disposition") or {}).get("attached_pic")]
    if not vs:
        die("no video stream")
    v = vs[0]
    rate = Fraction(v.get("avg_frame_rate") or "0/1") if v.get("avg_frame_rate", "0/0") != "0/0" else Fraction(0)
    if rate <= 0:
        rate = Fraction(v.get("r_frame_rate") or "30/1")
    for std in (Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30), Fraction(50),
                Fraction(60000, 1001), Fraction(60)):
        if abs(rate - std) / std < Fraction(3, 1000):       # phones write 24.0033 or 29.97 with jitter: snap
            rate = std
            break
    else:
        rate = Fraction(round(rate * 100), 100)
    capf = Fraction(cap).limit_denominator(1001)
    fps = rate if rate <= capf else capf
    if fps < 8:
        fps = Fraction(8)
    sh(["ffmpeg", "-nostdin", "-hide_banner", "-y", "-i", inside(src), "-map", "0:v:0", "-vf",
        f"fps={fps.numerator}/{fps.denominator}", "-c:v", "libx264", "-preset", "medium", "-crf", "12",
        "-pix_fmt", "yuv420p", "-an", "-sn", "-dn", "-map_metadata", "-1", inside(out_v)], "converting the video")
    has_audio = any(s.get("codec_type") == "audio" for s in info["streams"])
    if has_audio:
        sh(["ffmpeg", "-nostdin", "-hide_banner", "-y", "-i", inside(src), "-map", "0:a:0", "-vn", "-ac", "2",
            "-ar", "48000", "-c:a", "pcm_s16le", inside(out_a)], "extracting the sound")
    o = ffprobe(out_v)
    s = o["streams"][0]
    n = json.loads(sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                       "stream=nb_read_packets", "-print_format", "json", inside(out_v)], "counting frames"))
    frames = int(n["streams"][0]["nb_read_packets"])
    res = {"w": int(s["width"]), "h": int(s["height"]), "fps_num": fps.numerator, "fps_den": fps.denominator,
           "fps": float(fps), "frames": frames, "seconds": frames / float(fps), "audio": has_audio,
           "source_fps": float(rate)}
    save(out_j, res)
    print(json.dumps(res))


def cmd_shots(video, info_j, out_j, thr="0.30"):
    info = load(info_j)
    fps, n = info["fps"], info["frames"]
    thr = float(thr)
    if not 0.05 <= thr <= 0.95:
        die("threshold must be 0.05 .. 0.95")
    meta = "/w/.scenes.txt"
    sh(["ffmpeg", "-nostdin", "-hide_banner", "-y", "-i", inside(video), "-an", "-vf",
        f"scale=320:-2,select='gt(scene\\,{thr})',metadata=print:file={meta}", "-f", "null", "-"], "shot detection")
    cuts = []
    with open(meta) as f:
        for line in f:
            if "pts_time:" in line:
                t = float(line.split("pts_time:")[1].split()[0])
                cuts.append(int(round(t * fps)))
    os.remove(meta)
    minlen = max(2, int(round(0.5 * fps)))
    bounds = [0]
    for c in sorted(set(cuts)):
        if minlen <= c <= n - minlen and c - bounds[-1] >= minlen:
            bounds.append(c)
    bounds.append(n)
    shots = [{"id": i + 1, "start": a, "end": b} for i, (a, b) in enumerate(zip(bounds, bounds[1:]))]
    save(out_j, {"threshold": thr, "shots": shots})
    print(f"{len(shots)} shot(s)")


def _lvface():
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.intra_op_num_threads = int(os.environ.get("H3VID_THREADS", "16"))
    sess = ort.InferenceSession(LVFACE, sess_options=so, providers=["CPUExecutionProvider"])
    return sess, sess.get_inputs()[0].name


def _embed(sess, name, aligned_rgb):
    """LVFace's own preprocessing (inference_onnx.py): 112x112 RGB, (x/255 - 0.5)/0.5, NCHW float32."""
    x = (np.transpose(aligned_rgb, (2, 0, 1)).astype(np.float32) / 255.0 - 0.5) / 0.5
    v = np.ravel(sess.run(None, {name: x[np.newaxis]})[0]).astype(np.float32)
    return v / max(float(np.linalg.norm(v)), 1e-6)


def _align(rgb, lm):
    M, _ = cv2.estimateAffinePartial2D(lm.astype(np.float32), ARC, method=cv2.LMEDS)
    if M is None:
        return None
    return cv2.warpAffine(rgb, M, (112, 112), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def cmd_selftest():
    print(sh(["ffmpeg", "-hide_banner", "-version"], "ffmpeg").splitlines()[0])
    print("PyAV", av.__version__, "OpenCV", cv2.__version__)
    d = cv2.FaceDetectorYN.create(YUNET, "", (320, 320), 0.7, 0.3, 5000)
    d.detect(np.zeros((320, 320, 3), np.uint8))
    print("YuNet ok")
    if os.path.exists(LVFACE):
        sess, name = _lvface()
        v = _embed(sess, name, np.full((112, 112, 3), 128, np.uint8))
        print(f"LVFace ok ({v.shape[0]}-dimensional)")
    else:
        print("LVFace model not mounted (h3img fetch lvface)")


def _cluster(embs, frames, t_join=0.45, t_merge=0.50, t_small=0.35, min_size=3, weights=None):
    """Faces -> people. Greedy join to the closest person (cosine >= t_join), never two faces of one frame in the
    same person; then merge people whose average faces are close (>= t_merge) and never share a frame; tiny groups
    join their closest person if similar enough (>= t_small), else they stay 'unknown' (-1)."""
    n = len(embs)
    if n == 0:
        return np.zeros(0, int)
    fr = [set(f) if isinstance(f, (set, list, tuple)) else {f} for f in frames]
    wt = list(weights) if weights is not None else [1] * n
    lab = -np.ones(n, int)
    cents, members, fsets = [], [], []
    for i in range(n):
        best, bs = -1, -2.0
        if cents:
            sims = np.array(cents) @ embs[i]
            for k in np.argsort(-sims):
                if sims[k] < t_join:
                    break
                if not (fr[i] & fsets[k]):
                    best, bs = int(k), float(sims[k]); break
        if best < 0:
            cents.append(embs[i].copy()); members.append([i]); fsets.append(set(fr[i])); lab[i] = len(cents) - 1
        else:
            members[best].append(i); fsets[best] |= fr[i]; lab[i] = best
            c = (embs[members[best]] * np.array([wt[j] for j in members[best]])[:, None]).sum(0)
            cents[best] = c / max(float(np.linalg.norm(c)), 1e-6)
    alive = list(range(len(cents)))
    changed = True
    while changed:
        changed = False
        best = None
        for a in alive:
            for b in alive:
                if b <= a or fsets[a] & fsets[b]:
                    continue
                s = float(cents[a] @ cents[b])
                if s >= t_merge and (best is None or s > best[0]):
                    best = (s, a, b)
        if best:
            _, a, b = best
            members[a] += members[b]; fsets[a] |= fsets[b]; alive.remove(b)
            c = (embs[members[a]] * np.array([wt[j] for j in members[a]])[:, None]).sum(0)
            cents[a] = c / max(float(np.linalg.norm(c)), 1e-6)
            changed = True
    big = [k for k in alive if sum(wt[j] for j in members[k]) >= min_size] or alive
    out = -np.ones(n, int)
    for k in big:
        out[members[k]] = k
    for k in alive:
        if k in big:
            continue
        sims = [(float(cents[k] @ cents[b]), b) for b in big if not (fsets[k] & fsets[b])]
        if sims and max(sims)[0] >= t_small:
            out[members[k]] = max(sims)[1]
    return out


def _tracklets(recs, max_gap):
    """Link faces in nearby sampled frames of the same shot that stay in about the same place and size: one
    person seen continuously, whatever the angle (identity vectors are weak on side profiles). Greedy one-to-one
    matching to the most recent face of each open track. Returns a track id per face."""
    tid = [-1] * len(recs)
    open_tracks = []                                  # [track id, last face index]
    nxt = 0
    by_frame = {}
    for i, r in enumerate(recs):
        by_frame.setdefault(r["frame"], []).append(i)
    for f in sorted(by_frame):
        cands = []
        for ti, (t, last) in enumerate(open_tracks):
            lr = recs[last]
            if lr["shot"] != recs[by_frame[f][0]]["shot"] or f - lr["frame"] > max_gap:
                continue
            lx, ly, lw, lh = lr["box"]
            for i in by_frame[f]:
                x, y, w, h = recs[i]["box"]
                d = math.hypot((x + w / 2) - (lx + lw / 2), (y + h / 2) - (ly + lh / 2))
                ratio = (w * h) / max(lw * lh, 1.0)
                if d <= 0.6 * max(w, h, lw, lh) and 0.5 <= ratio <= 2.0:
                    cands.append((d / max(w, h, lw, lh), ti, i))
        used_t, used_i = set(), set()
        for _, ti, i in sorted(cands):
            if ti in used_t or i in used_i:
                continue
            used_t.add(ti); used_i.add(i)
            tid[i] = open_tracks[ti][0]
            open_tracks[ti][1] = i
        for i in by_frame[f]:
            if i not in used_i:
                tid[i] = nxt
                open_tracks.append([nxt, i])
                nxt += 1
        open_tracks = [t for t in open_tracks if f - recs[t[1]]["frame"] <= max_gap]
    return tid


def _label(img, lines, x, y, scale=0.55):
    for i, t in enumerate(lines):
        yy = y + 20 + i * 22
        cv2.putText(img, t, (x, yy), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.putText(img, t, (x, yy), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 1, cv2.LINE_AA)


def _shot_of(shots, f):
    for s in shots:
        if s["start"] <= f < s["end"]:
            return s["id"]
    return shots[-1]["id"]


def cmd_faces(video, info_j, shots_j, outdir):
    info, shots = load(info_j), load(shots_j)["shots"]
    od = inside(outdir)
    os.makedirs(os.path.join(od, "thumbs"), exist_ok=True)
    fps, W, H = info["fps"], info["w"], info["h"]
    per_s = 3.0 if info["seconds"] <= 300 else (2.0 if info["seconds"] <= 1200 else 1.0)
    step = max(1, int(round(fps / per_s)))
    sample = set(range(0, info["frames"], step))
    for s in shots:                                            # every shot gets at least 3 looks
        L = s["end"] - s["start"]
        sample |= {s["start"] + L // 6, s["start"] + L // 2, s["start"] + (5 * L) // 6}
    scale = min(1.0, 1280 / max(W, H))
    dw, dh = int(round(W * scale)), int(round(H * scale))
    det = cv2.FaceDetectorYN.create(YUNET, "", (dw, dh), 0.7, 0.3, 5000)
    have_id = os.path.exists(LVFACE)
    sess, name = _lvface() if have_id else (None, None)
    recs, embs = [], []
    mids = {s["id"]: (s["start"] + s["end"]) // 2 for s in shots}
    midframes = {}
    for idx, rgb in read_frames(video, 0, info["frames"]):
        if idx in mids.values():
            sid = [k for k, v in mids.items() if v == idx][0]
            midframes[sid] = fit(rgb, 240, max(2, int(round(240 * H / W))))
        if idx not in sample:
            continue
        small = cv2.resize(rgb, (dw, dh), interpolation=cv2.INTER_AREA) if scale < 1 else rgb
        _, faces = det.detect(cv2.cvtColor(small, cv2.COLOR_RGB2BGR))
        if faces is None:
            continue
        for f in faces:
            x, y, w, h = [float(v) / scale for v in f[:4]]
            sc = float(f[14])
            if min(w, h) < 28 or sc < 0.7:
                continue
            lm = (f[4:14].reshape(5, 2) / scale).astype(np.float32)
            rec = {"frame": idx, "shot": _shot_of(shots, idx), "box": [round(x, 1), round(y, 1), round(w, 1),
                                                                       round(h, 1)], "score": round(sc, 3)}
            if have_id:
                al = _align(rgb, lm)
                if al is None:
                    continue
                embs.append(_embed(sess, name, al))
            cx, cy, m = x + w / 2, y + h / 2, max(w, h) * 1.0
            x0, y0 = int(max(0, cx - m)), int(max(0, cy - m * 1.1))
            x1, y1 = int(min(W, cx + m)), int(min(H, cy + m * 0.9))
            crop = rgb[y0:y1, x0:x1]
            if crop.size == 0:
                continue
            rec["thumb"] = f"thumbs/{len(recs):05d}.jpg"
            cv2.imwrite(os.path.join(od, rec["thumb"]), cv2.cvtColor(letterbox(crop, 200, 200), cv2.COLOR_RGB2BGR),
                        [cv2.IMWRITE_JPEG_QUALITY, 88])
            recs.append(rec)
    if have_id and recs:
        E = np.stack(embs)
        tid = _tracklets(recs, 2 * step + 1)           # one track = one person seen continuously in a shot
        tracks = {}
        for i, t in enumerate(tid):
            tracks.setdefault(t, []).append(i)
        tl = list(tracks.values())
        TE = np.stack([E[m].mean(0) / max(float(np.linalg.norm(E[m].mean(0))), 1e-6) for m in tl])
        order = sorted(range(len(tl)), key=lambda k: -len(tl[k]))
        lab_o = _cluster(TE[order], [{recs[i]["frame"] for i in tl[k]} for k in order],
                         weights=[len(tl[k]) for k in order])
        lab = -np.ones(len(recs), int)
        for j, k in enumerate(order):
            for i in tl[k]:
                lab[i] = lab_o[j]
    else:
        lab = -np.ones(len(recs), int)
    groups = {}
    for i, l in enumerate(lab):
        if l >= 0:
            groups.setdefault(int(l), []).append(i)
    ranked = sorted(groups.values(), key=lambda m: -len(m))
    cast = []
    for k, m in enumerate(ranked, 1):
        cid = f"C{k}"
        for i in m:
            recs[i]["cast"] = cid
        best = max(m, key=lambda i: recs[i]["box"][2] * recs[i]["box"][3] * recs[i]["score"])
        sh_ids = sorted({recs[i]["shot"] for i in m})
        frames = sorted({recs[i]["frame"] for i in m})
        cast.append({"id": cid, "looks": len(m), "seconds": round(min(len(frames) / per_s, info["seconds"]), 1), "shots": sh_ids,
                     "first_frame": frames[0], "thumb": recs[best]["thumb"]})
        if have_id:
            c = E[m].mean(0)
            np.save(os.path.join(od, f"{cid}.npy"), (c / max(float(np.linalg.norm(c)), 1e-6)).astype(np.float32))
    for r in recs:
        r.setdefault("cast", None)
    save(os.path.join(outdir, "faces.json"), {"per_second": per_s, "identity": have_id, "faces": recs})
    save(os.path.join(outdir, "cast.json"), {"cast": cast, "shots": shots, "identity": have_id})
    # cast.png: one tile per person
    cols = 4
    n = max(1, len(cast))
    rows = math.ceil(n / cols)
    sheet = np.full((40 + rows * 270, cols * 220, 3), 32, np.uint8)
    _label(sheet, [f"People found: {len(cast)}" + ("" if have_id else " (face model missing: not grouped)")], 10, 0, 0.7)
    for k, c in enumerate(cast):
        x, y = (k % cols) * 220 + 10, 40 + (k // cols) * 270
        t = cv2.cvtColor(cv2.imread(os.path.join(od, c["thumb"])), cv2.COLOR_BGR2RGB)
        sheet[y:y + 200, x:x + 200] = t
        shots_txt = ",".join(str(s) for s in c["shots"][:8]) + ("..." if len(c["shots"]) > 8 else "")
        _label(sheet, [f"{c['id']}  ~{c['seconds']:g} s", f"shots {shots_txt}"], x, y + 200, 0.5)
    cv2.imwrite(os.path.join(od, "cast.png"), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
    # shots.png: the middle frame of every shot
    th = max(2, int(round(240 * H / W)))
    cols = min(6 if H <= W else 8, max(1, len(shots)))
    rows = math.ceil(len(shots) / cols)
    sheet = np.full((rows * (th + 30) + 10, cols * 250 + 10, 3), 32, np.uint8)
    for k, s in enumerate(shots):
        x, y = (k % cols) * 250 + 10, (k // cols) * (th + 30) + 10
        if s["id"] in midframes:
            sheet[y:y + th, x:x + 240] = midframes[s["id"]]
        who = sorted({r["cast"] for r in recs if r["shot"] == s["id"] and r["cast"]}, key=lambda c: int(c[1:]))
        _label(sheet, [f"S{s['id']} {s['start'] / fps:.1f}s " + (" ".join(who) if who else "-")], x, y + th - 12, 0.45)
    cv2.imwrite(os.path.join(od, "shots.png"), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
    print(f"{len(recs)} faces, {len(cast)} people, {len(shots)} shots")


def cmd_cut(video, info_j, start, count, w, h, out, padto=None):
    info = load(info_j)
    start, count, w, h = int(start), int(count), int(w), int(h)
    padto = int(padto) if padto else count
    fps = Fraction(info["fps_num"], info["fps_den"])

    def gen():
        last, n = None, 0
        for _, rgb in read_frames(video, start, count):
            last = fit(rgb, w, h); n += 1
            yield last
        if n != count:
            die(f"expected {count} frames from {start}, got {n}")
        for _ in range(padto - count):
            yield last
    print(write_mov(out, gen(), w, h, fps))


def cmd_pngs2mov(list_j, num, den, out):
    paths = load(list_j)
    first = rgb_read(paths[0])
    h, w = first.shape[:2]
    print(write_mov(out, (rgb_read(p) for p in paths), w, h, Fraction(int(num), int(den))))


def cmd_assign(spec_j, out_j):
    """spec: {"masks": {obj: [png per frame of the shot]}, "faces": [{frame (shot-relative), box (render coords),
    cast}], "targets": [{"cast": "C2"} | {"position": "left|right|center|largest|all"}]}  ->  {"targets": [[obj,..]],
    "notes": [...]}"""
    sp = load(spec_j)
    masks = {int(k): v for k, v in sp["masks"].items()}
    first_seen, area, cx, hits = {}, {}, {}, {}
    cache = {}

    def m(o, f):
        if (o, f) not in cache:
            cache[(o, f)] = mask_read(masks[o][f]) if f < len(masks[o]) else None
        return cache[(o, f)]
    live = []
    for o, frames in masks.items():                           # which objects exist at all, where they first appear
        for f in range(0, len(frames), max(1, len(frames) // 24)):
            mm = m(o, f)
            if mm is not None and mm.any():
                ys, xs = np.nonzero(mm)
                first_seen[o], area[o], cx[o] = f, len(xs), float(xs.mean()) / mm.shape[1]
                live.append(o)
                break
    taken, out, notes = set(), [], []
    for t in sp["targets"]:
        if "cast" in t:
            score = {}
            for fc in sp["faces"]:
                want = t["cast"] if isinstance(t["cast"], list) else [t["cast"]]
                if fc.get("cast") not in want:
                    continue
                x, y, w, h = fc["box"]
                for o in live:
                    mm = m(o, fc["frame"])
                    if mm is None:
                        continue
                    H, W = mm.shape
                    x0, y0 = int(max(0, x)), int(max(0, y))
                    x1, y1 = int(min(W, x + w)), int(min(H, y + h))
                    if x1 <= x0 or y1 <= y0:
                        continue
                    frac = float(mm[y0:y1, x0:x1].mean())
                    if frac >= 0.3:
                        score[o] = score.get(o, 0) + 1
            objs = sorted(o for o, s in score.items() if s >= 1 and o not in taken)
            if not objs:
                notes.append(f"{t['cast']}: no tracked person matched their face here")
        else:
            pos = t.get("position", "all")
            cand = [o for o in live if o not in taken]
            if not cand:
                objs = []
            elif pos == "all":
                objs = cand
            elif pos == "largest":
                objs = [max(cand, key=lambda o: area[o])]
            elif pos == "left":                      # only someone actually on that side - never the other person
                side = [o for o in cand if cx[o] < 0.5]
                objs = [min(side, key=lambda o: cx[o])] if side else []
            elif pos == "right":
                side = [o for o in cand if cx[o] > 0.5]
                objs = [max(side, key=lambda o: cx[o])] if side else []
            else:
                mid = [o for o in cand if 0.25 <= cx[o] <= 0.75]
                objs = [min(mid, key=lambda o: abs(cx[o] - 0.5))] if mid else []
            if not objs:
                notes.append(f"{pos}: nobody tracked on that side in this shot "
                             f"(people found at {', '.join(f'{cx[o]:.0%}' for o in live) or 'nowhere'} of the width)")
        taken |= set(objs)
        out.append(objs)
    save(out_j, {"targets": out, "notes": notes, "objects": sorted(live)})
    print(json.dumps(out))


def cmd_maskvid(spec_j, out):
    """spec: {"masks": {obj: [png per shot frame]}, "targets": [[obj,..], ...], "start": i, "count": n,
    "padto": n2, "w": W, "h": H, "fps_num", "fps_den"} - replacement mode: white background, target k in
    PALETTE[k] (k-th person to replace = k-th reference picture)."""
    sp = load(spec_j)
    masks = {int(k): v for k, v in sp["masks"].items()}
    w, h = sp["w"], sp["h"]

    def gen():
        last = None
        for f in range(sp["start"], sp["start"] + sp["count"]):
            img = np.full((h, w, 3), 255, np.uint8)
            for k, objs in enumerate(sp["targets"]):
                u = np.zeros((h, w), bool)
                for o in objs:
                    if f < len(masks[o]):
                        mm = mask_read(masks[o][f])
                        if mm.shape != (h, w):
                            mm = cv2.resize(mm.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
                        u |= mm
                img[u] = PALETTE[k % len(PALETTE)]
            last = img
            yield img
        for _ in range(sp.get("padto", sp["count"]) - sp["count"]):
            yield last
    print(write_mov(out, gen(), w, h, Fraction(sp["fps_num"], sp["fps_den"])))


def cmd_refs(spec_j):
    """spec: {"w","h","items": [{"image": p, "mask": p_or_null, "out_image": p, "out_mask": p, "k": i}]} - each
    reference centre-cropped to the W:H shape and scaled, as WanSCAILToVideo itself does with the official
    workflow's reference; its mask the same way, coloured PALETTE[k] on black (replacement mode)."""
    sp = load(spec_j)
    w, h = sp["w"], sp["h"]
    for it in sp["items"]:
        src = rgb_read(it["image"])
        img = fit(src, w, h, cv2.INTER_CUBIC)
        raw = mask_read(it["mask"]) if it.get("mask") else None
        if raw is None or raw.mean() < 0.01:          # nothing found in the picture: the whole picture is the character
            if raw is not None:
                print(f"note: nothing matching was cut out of {it['image']}; using the whole picture", file=sys.stderr)
            raw = np.ones(src.shape[:2], bool)
        if raw.shape != src.shape[:2]:
            raw = cv2.resize(raw.astype(np.uint8), (src.shape[1], src.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
        mm = fit(raw.astype(np.uint8) * 255, w, h, cv2.INTER_NEAREST) > 127
        col = np.zeros((h, w, 3), np.uint8)
        col[mm] = PALETTE[it["k"] % len(PALETTE)]
        cv2.imwrite(inside(it["out_image"]), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        cv2.imwrite(inside(it["out_mask"]), cv2.cvtColor(col, cv2.COLOR_RGB2BGR))
    print(len(sp["items"]))


def cmd_debugsheet(spec_j, out):
    """What the model got, for a few frames of a shot: original (as fed), every tracked object, the driving mask,
    the result; plus the reference and its mask. spec: {"video","info","start","w","h","frames":[shot-relative],
    "masks":{obj:[png]}, "targets":[[obj..]], "outs":[png or null per frame], "refs":[[img,mask],..]}"""
    sp = load(spec_j)
    w, h = sp["w"], sp["h"]
    tw = 160
    th = max(2, round(tw * h / w))
    masks = {int(k): v for k, v in sp["masks"].items()}
    rows = []
    want = sorted(set(sp["frames"]))
    orig = {}
    for f in want:
        for _, rgb in read_frames(sp["video"], sp["start"] + f, 1):
            orig[f] = fit(rgb, w, h)
    for f, o in zip(want, sp["outs"]):
        tiles = [(orig[f], f"frame {f}")]
        for k in sorted(masks):
            m = mask_read(masks[k][f]) if f < len(masks[k]) else np.zeros((h, w), bool)
            t = orig[f].copy() // 3
            t[m] = (0, 255, 0)
            tag = [i for i, objs in enumerate(sp["targets"]) if k in objs]
            tiles.append((t, f"obj {k}" + (f" -> person {tag[0] + 1}" if tag else "") + f" {100 * m.mean():.0f}%"))
        dm = np.full((h, w, 3), 255, np.uint8)
        for i, objs in enumerate(sp["targets"]):
            for k in objs:
                dm[mask_read(masks[k][f])] = PALETTE[i % len(PALETTE)]
        tiles.append((dm, "driving mask"))
        tiles.append((rgb_read(o) if o else np.zeros((h, w, 3), np.uint8), "result"))
        rows.append(tiles)
    refrow = []
    for img, m in sp.get("refs", []):
        refrow += [(rgb_read(img), "reference"), (rgb_read(m), "reference mask")]
    if refrow:
        rows.append(refrow)
    cols = max(len(r) for r in rows)
    sheet = np.full((len(rows) * (th + 24) + 8, cols * (tw + 8) + 8, 3), 32, np.uint8)
    for r, tiles in enumerate(rows):
        for c, (img, label) in enumerate(tiles):
            x, y = 8 + c * (tw + 8), 8 + r * (th + 24)
            sheet[y:y + th, x:x + tw] = letterbox(img, tw, th)
            _label(sheet, [label], x, y + th - 14, 0.38)
    cv2.imwrite(inside(out), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
    print(out)


def cmd_whois(faces_dir, known_dir, out_j):
    """Which people (C1, C2, ...) of this video are the person whose face vectors are in KNOWN_DIR (*.npy, saved
    from earlier videos): the best match if its cosine similarity is >= 0.35, plus any other group >= 0.45 (the
    same person found twice, e.g. across a cut)."""
    import glob
    known = [np.load(f) for f in sorted(glob.glob(os.path.join(inside(known_dir), "*.npy")))]
    sims = {}
    for f in sorted(glob.glob(os.path.join(inside(faces_dir), "C*.npy"))):
        cid = os.path.basename(f)[:-4]
        v = np.load(f)
        sims[cid] = max(float(v @ k) for k in known) if known else -1.0
    ranked = sorted(sims.items(), key=lambda x: -x[1])
    ids = []
    if ranked and ranked[0][1] >= 0.35:
        ids = [ranked[0][0]] + [c for c, v in ranked[1:] if v >= 0.45]
    save(out_j, {"ids": ids, "similarity": {c: round(v, 3) for c, v in ranked}})
    print(json.dumps({"ids": ids, "similarity": {c: round(v, 3) for c, v in ranked}}))


def cmd_frame(video, info_j, idx, w, h, out):
    """One frame (IDX) centre-cropped to W:H and scaled, as PNG."""
    for _, rgb in read_frames(video, int(idx), 1):
        cv2.imwrite(inside(out), cv2.cvtColor(fit(rgb, int(w), int(h)), cv2.COLOR_RGB2BGR))
        print(out)
        return
    die(f"no frame {idx}")


def cmd_nearmask(spec_j):
    """Pick the reference frame and outline the people to replace in it. spec: {"masks", "targets", "count", "w",
    "h", "out_prefix"} - the earliest frame (of the first COUNT) where the people to replace are at least 70 % as
    visible as they ever are there; writes OUT_PREFIX<k>.png (white = person k) and prints
    {"frame": f, "cx": [centre x of person k, 0..1]}."""
    sp = load(spec_j)
    masks = {int(k): v for k, v in sp["masks"].items()}
    w, h = sp["w"], sp["h"]

    def union(objs, f):
        u = np.zeros((h, w), bool)
        for o in objs:
            if f < len(masks[o]):
                mm = mask_read(masks[o][f])
                if mm.shape != (h, w):
                    mm = cv2.resize(mm.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
                u |= mm
        return u
    n = min(int(sp["count"]), min(len(v) for v in masks.values()))
    areas = []
    for f in range(0, n, 2):
        areas.append((f, sum(int(union(objs, f).sum()) for objs in sp["targets"])))
    top = max(a for _, a in areas) if areas else 0
    if top == 0:
        die("the people to replace are not visible in this shot's first frames")
    frame = next(f for f, a in areas if a >= 0.7 * top)
    cx = []
    for k, objs in enumerate(sp["targets"]):
        u = union(objs, frame)
        cv2.imwrite(inside(f"{sp['out_prefix']}{k}.png"), u.astype(np.uint8) * 255)
        xs = np.nonzero(u)[1]
        cx.append(round(float(xs.mean()) / w, 3) if len(xs) else 0.5)
    print(json.dumps({"frame": frame, "cx": cx}))


def cmd_keepvid(spec_j):
    """SCAIL-2 'keep the rest' inputs for one part: OUT_BASE = the frames the sampler starts from (the previous
    part's last OVERLAP frames, then the original video), OUT_MASK = per LATENT frame (Wan: frame 0, then groups of
    4) where the model may generate - the replaced people, grown, with room above the head, held a few frames;
    black (kept exactly) everywhere else and over the previous part's frames. spec: {"video", "start" (absolute
    frame of the part), "shot_start", "cs" (part start in the shot), "count", "padto", "w", "h", "masks",
    "targets", "prev" (pngs or null), "overlap", "grow", "head", "hold", "fps_num", "fps_den", "out_base",
    "out_mask"}."""
    sp = load(spec_j)
    masks = {int(k): v for k, v in sp["masks"].items()}
    w, h, cnt, L, cs = sp["w"], sp["h"], int(sp["count"]), int(sp["padto"]), int(sp["cs"])
    short = min(w, h)
    grow = max(1, int(sp.get("grow", 0.06) * short))
    head, hold = float(sp.get("head", 0.15)), int(sp.get("hold", 2))
    kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1))
    prev = sp.get("prev") or []
    ov = int(sp.get("overlap", 5)) if prev else 0

    def person(f):
        u = np.zeros((h, w), np.uint8)
        for objs in sp["targets"]:
            for o in objs:
                if 0 <= f < len(masks[o]):
                    mm = mask_read(masks[o][f]).astype(np.uint8)
                    if mm.shape != (h, w):
                        mm = cv2.resize(mm, (w, h), interpolation=cv2.INTER_NEAREST)
                    if mm.any() and head > 0:
                        ys, xs = np.nonzero(mm)
                        ph = ys.max() - ys.min() + 1
                        top, up = ys.min(), int(head * ph)
                        hx = xs[ys < top + max(2, int(0.15 * ph))]
                        x0, x1 = max(0, hx.min() - int(0.3 * (hx.max() - hx.min()))), hx.max() + int(0.3 * (hx.max() - hx.min()))
                        mm[max(0, top - up):top, x0:x1 + 1] = 1
                    u |= mm
        return u
    vm = []
    for j in range(L):
        f = cs + min(j, cnt - 1)
        if j < ov:
            vm.append(np.zeros((h, w), np.uint8))
            continue
        u = np.zeros((h, w), np.uint8)
        for g2 in range(f - hold, f + hold + 1):
            u |= person(g2)
        vm.append(cv2.dilate(u, kern))
    lat = [vm[0]] + [np.maximum.reduce(vm[4 * t - 3:4 * t + 1]) for t in range(1, (L - 1) // 4 + 1)]
    fps = Fraction(sp["fps_num"], sp["fps_den"])
    write_mov(sp["out_mask"], (np.repeat((m * 255)[..., None], 3, 2) for m in lat), w, h, fps)

    def base():
        last = None
        orig = read_frames(sp["video"], int(sp["start"]) + ov, cnt - ov)
        for j in range(ov):
            yield rgb_read(prev[j]) if rgb_read(prev[j]).shape[:2] == (h, w) else cv2.resize(rgb_read(prev[j]), (w, h))
        for _, rgb in orig:
            last = fit(rgb, w, h)
            yield last
        for _ in range(L - cnt):
            yield last
    write_mov(sp["out_base"], base(), w, h, fps)
    print(len(lat), "latent frames,", round(float(np.mean([m.mean() for m in lat])), 3), "of the area generated")


def _person_masker(sp, w, h):
    """person(f): the union of the replaced people's tracked masks at shot frame F, at w x h."""
    masks = {int(k): v for k, v in sp["masks"].items()}

    def person(f):
        u = np.zeros((h, w), np.uint8)
        for objs in sp["targets"]:
            for o in objs:
                if 0 <= f < len(masks[o]):
                    mm = mask_read(masks[o][f]).astype(np.uint8)
                    if mm.shape != (h, w):
                        mm = cv2.resize(mm, (w, h), interpolation=cv2.INTER_NEAREST)
                    u |= mm
        return u
    return person


def _letterbox(cw, ch, w, h):
    """H3Remover's placement of a w x h frame on its cw x ch canvas (aspect kept, centred): x, y, ww, hh."""
    sc = min(cw / w, ch / h)
    ww, hh = round(w * sc), round(h * sc)
    return (cw - ww) // 2, (ch - hh) // 2, ww, hh


def cmd_removeprep(spec_j):
    """Inputs for H3Remover, per window of 124 frames: OUT_DIR/src<k>.mov (the shot on its canvas, letterboxed like
    its own code) and OUT_DIR/ann<k>.mov (the same with the people to remove in translucent red with a white outline,
    its exact overlay), plus OUT_DIR/rm<j>.png - the removal mask per shot frame at w x h (the people incl. what
    they hold, grown, held a few frames) for putting the result back. spec: {"video", "start", "count", "w", "h",
    "masks", "targets", "grow", "hold", "canvas": [cw, ch], "windows": [[first, count], ...], "out_dir", "fps_num",
    "fps_den"}."""
    sp = load(spec_j)
    w, h, n = sp["w"], sp["h"], int(sp["count"])
    cw, ch = sp["canvas"]
    person = _person_masker(sp, w, h)
    grow = max(1, int(sp.get("grow", 0.02) * min(w, h)))
    hold = int(sp.get("hold", 2))
    kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1,) * 2)
    raw = [person(f) for f in range(n)]
    rm = []
    for f in range(n):
        u = np.zeros((h, w), np.uint8)
        for g2 in range(max(0, f - hold), min(n, f + hold + 1)):
            u |= raw[g2]
        u = cv2.dilate(u, kern)
        cv2.imwrite(inside(os.path.join(sp["out_dir"], f"rm{f:06d}.png")), u * 255)
        rm.append(u)
    frames = [fit(rgb, w, h) for _, rgb in read_frames(sp["video"], int(sp["start"]), n)]
    if len(frames) != n:
        die(f"removeprep: read {len(frames)} of {n} frames")
    x, y, ww, hh = _letterbox(cw, ch, w, h)
    k3 = np.ones((3, 3), np.uint8)
    fps = Fraction(sp["fps_num"], sp["fps_den"])
    for k, (first, cnt) in enumerate(sp["windows"]):
        src, ann = [], []
        for i in range(cnt):
            f = min(first + i, n - 1)                       # a short shot repeats its last frame
            c = np.zeros((ch, cw, 3), np.uint8)
            c[y:y + hh, x:x + ww] = cv2.resize(frames[f], (ww, hh), interpolation=cv2.INTER_AREA)
            m = np.zeros((ch, cw), bool)
            m[y:y + hh, x:x + ww] = cv2.resize(rm[f], (ww, hh), interpolation=cv2.INTER_NEAREST) > 0
            a = c.copy()                                    # H3Remover's annotate(): red at 35 %, white outline
            edge = m & ~cv2.erode(m.astype(np.uint8), k3, iterations=2, borderType=cv2.BORDER_CONSTANT,
                                  borderValue=0).astype(bool)
            a[m] = np.rint(.65 * c[m] + .35 * np.array([255, 48, 48])).astype(np.uint8)
            a[edge] = 255
            src.append(c)
            ann.append(a)
        write_mov(os.path.join(sp["out_dir"], f"src{k}.mov"), iter(src), cw, ch, fps)
        write_mov(os.path.join(sp["out_dir"], f"ann{k}.mov"), iter(ann), cw, ch, fps)
    print(len(sp["windows"]))


def cmd_plate(spec_j):
    """The clean plate: the original shot with H3Remover's background inside the removal mask only. Windows are
    cross-faded where they overlap; H3Remover's frames are taken off its canvas, scaled to w x h and colour-matched
    to the original in a ring around the mask, then feathered in. spec: {"video", "start", "count", "w", "h",
    "canvas", "windows", "removed": [[png per window frame], ...], "rm_dir", "feather", "out": [png per frame]}."""
    sp = load(spec_j)
    w, h, n = sp["w"], sp["h"], int(sp["count"])
    cw, ch = sp["canvas"]
    x, y, ww, hh = _letterbox(cw, ch, w, h)
    feather = max(3, int(sp.get("feather", 0.01) * min(w, h))) | 1
    ring = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(4, int(0.02 * min(w, h))) + 1,) * 2)
    cover = {}
    for k, (first, cnt) in enumerate(sp["windows"]):
        for i in range(cnt):
            if first + i < n:
                cover.setdefault(first + i, []).append((k, i, first, cnt))
    for j, (_, rgb) in enumerate(read_frames(sp["video"], int(sp["start"]), n)):
        orig = fit(rgb, w, h).astype(np.float32)
        acc, wsum = np.zeros_like(orig), 0.0
        for k, i, first, cnt in cover[j]:
            # weight falls off towards a window's ends, so overlaps cross-fade
            wt = max(1e-3, min(i + 1, cnt - i))
            r = rgb_read(sp["removed"][k][i])
            if r.shape[:2] != (ch, cw):
                r = cv2.resize(r, (cw, ch), interpolation=cv2.INTER_CUBIC)
            acc += cv2.resize(r[y:y + hh, x:x + ww], (w, h), interpolation=cv2.INTER_CUBIC).astype(np.float32) * wt
            wsum += wt
        rem = acc / wsum
        m = cv2.imread(os.path.join(sp["rm_dir"], f"rm{j:06d}.png"), cv2.IMREAD_GRAYSCALE)
        m = (m > 127).astype(np.uint8)
        band = (cv2.dilate(m, ring) > 0) & (m == 0)
        if band.sum() > 50:                                 # match brightness/colour to the original around the hole
            rem = rem + (orig[band].mean(0) - rem[band].mean(0))
        a = cv2.GaussianBlur(cv2.dilate(m, np.ones((3, 3), np.uint8)).astype(np.float32), (feather, feather), 0)
        out = rem * a[..., None] + orig * (1 - a[..., None])
        cv2.imwrite(inside(sp["out"][j]), cv2.cvtColor(np.clip(out + .5, 0, 255).astype(np.uint8), cv2.COLOR_RGB2BGR))
    print(n)


MATTE_WEIGHTS = "/matting/matanyone2.safetensors"


def cmd_matte(spec_j):
    """Soft alpha mattes of the new character in the rendered frames with MatAnyone 2 (CVPR 2026; code pinned in
    the image at /opt/matanyone2, weights converted by 'h3img fetch matting' to safetensors - no pickle is ever
    loaded here). spec: {"frames": [rendered png per frame], "mask0": first-frame mask png (SAM's cut-out of the
    character), "start": index of the frame mask0 belongs to, "out": [alpha png per frame], "max_size": short side
    to work at (-1 = as is), "warmup": 10, "erode": 10, "dilate": 10}. Frames before START are matted backwards."""
    sp = load(spec_j)
    sys.path.insert(0, "/opt/matanyone2")
    import torch
    import torch.nn.functional as F
    from omegaconf import OmegaConf
    from safetensors.torch import load_file
    from matanyone2.model.matanyone2 import MatAnyone2
    from matanyone2.inference.inference_core import InferenceCore
    from matanyone2.utils.inference_utils import gen_dilate, gen_erosion
    torch.set_num_threads(int(os.environ.get("H3VID_THREADS", "16")))
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    cfg = OmegaConf.load("/opt/matanyone2/matanyone2/config/eval_matanyone_config.yaml")
    cfg.pop("defaults", None)
    cfg.pop("hydra", None)
    cfg.model = OmegaConf.load("/opt/matanyone2/matanyone2/config/model/base.yaml")
    cfg.model.pretrained_resnet = False                  # never fetch ImageNet weights: the checkpoint has them all
    cfg.weights = MATTE_WEIGHTS
    net = MatAnyone2(cfg, single_object=True).to(dev).eval()
    net.load_weights(load_file(MATTE_WEIGHTS, device=str(dev)))
    frames, outs = sp["frames"], sp["out"]
    n, start = len(frames), int(sp.get("start", 0))
    m0 = (mask_read(sp["mask0"]).astype(np.uint8) * 255)
    r_d, r_e, warm = int(sp.get("dilate", 10)), int(sp.get("erode", 10)), int(sp.get("warmup", 10))
    if r_d > 0:
        m0 = gen_dilate(m0, r_d, r_d)
    if r_e > 0:
        m0 = gen_erosion(m0, r_e, r_e)
    H, W = rgb_read(frames[0]).shape[:2]
    ms = int(sp.get("max_size", -1))
    size = (H, W) if ms <= 0 or min(H, W) <= ms else (int(H / min(H, W) * ms), int(W / min(H, W) * ms))

    def tens(p):
        t = torch.from_numpy(rgb_read(p)).permute(2, 0, 1).float().to(dev) / 255.0
        return F.interpolate(t[None], size=size, mode="area")[0] if size != (H, W) else t

    mask = torch.from_numpy(m0).float().to(dev)
    if size != (H, W):
        mask = F.interpolate(mask[None, None], size=size, mode="nearest")[0, 0]

    def run(order):
        proc = InferenceCore(net, cfg=net.cfg)
        first = tens(frames[order[0]])
        with torch.inference_mode():
            proc.step(first, mask, objects=[1])
            for _ in range(warm):
                prob = proc.step(first, first_frame_pred=True)
            for k, f in enumerate(order):
                img = first if k == 0 else tens(frames[f])
                prob = proc.step(img, first_frame_pred=True) if k == 0 else proc.step(img)
                a = proc.output_prob_to_mask(prob)
                if size != (H, W):
                    a = F.interpolate(a[None, None], size=(H, W), mode="bilinear", align_corners=False)[0, 0]
                cv2.imwrite(inside(outs[f]), np.round(a.clamp(0, 1).cpu().numpy() * 255).astype(np.uint8))
    run(list(range(start, n)))
    if start > 0:
        run(list(range(start, -1, -1)))
    print(n)


def unmix_foreground(img, alpha, short):
    """The character's own colour where its matte is partial (hair, fur, motion blur). A rendered pixel there is
    already a MIX: alpha * character + (1 - alpha) * the render's background; blending that over the clean plate with
    the same alpha again leaves a fringe of the render's background around the character (the halo). Blur-Fusion
    foreground estimation (Forte & Pitie, "Approximate Fast Foreground Colour Estimation", ICIP 2021): two passes
    of local averages of foreground and background colour, then the residual is assigned to the foreground.
    img: HxWx3 float 0..255, alpha: HxW float 0..1. Returns HxWx3 float 0..255."""
    a = alpha[..., None]

    def blur_fusion(F, B, r):
        ba = cv2.blur(alpha, (r, r))[..., None]
        bF = cv2.blur(F * a, (r, r)) / (ba + 1e-5)
        bB = cv2.blur(B * (1 - a), (r, r)) / ((1 - ba) + 1e-5)
        return np.clip(bF + a * (img - a * bF - (1 - a) * bB), 0, 255), bB
    r1 = max(9, round(90 * short / 1080))                    # the paper's radii (90, 6) are for ~1080 px images
    r2 = max(3, round(6 * short / 1080))
    F, bB = blur_fusion(img, img, r1)
    F, _ = blur_fusion(F, bB, r2)
    return F


def colour_drift(gen, base, untouched, short):
    """How the render's colours drift from the original (the model re-draws the whole frame, a few levels brighter
    or tinted): base - gen, measured only where both show the same untouched scene (UNTOUCHED = far from the
    replaced person), smoothed into a slowly varying correction; the global median where no such pixel is near.
    Pixels that differ a lot (something really changed there) are left out. Returns HxWx3 float to ADD to gen."""
    diff = base - gen
    sel = untouched > 0
    if sel.sum() < 500:
        return np.zeros_like(gen)
    med = np.median(diff[sel], axis=0)
    ok = (sel & (np.abs(diff - med).max(axis=2) < 40)).astype(np.float32)
    r = max(15, int(0.25 * short)) | 1
    num = cv2.blur(diff * ok[..., None], (r, r))
    den = cv2.blur(ok, (r, r))[..., None]
    field = num / np.maximum(den, 1e-6)
    t = np.clip(den / 0.05, 0, 1)                            # trust the local estimate only with enough samples
    return field * t + med * (1 - t)


def cmd_composite(spec_j):
    """Put the result back into the original video so nothing but the replaced people changes (as other local swap
    pipelines do: grow the person's mask, add headroom above the head, hold it a couple of frames, regenerate only
    there). spec: {"video", "start", "count", "w", "h", "masks", "targets", "frames": [png per frame, rewritten in
    place], "grow": fraction of the short edge, "head": fraction of the person's height, "hold": frames,
    "feather": fraction of the short edge, "match": take the render's colour drift out of its re-drawn background
    (default true), "unmix": the character's own colour at partial matte, no render-background fringe (default
    true)}. Both switches off = the blend before 2026-12-28."""
    sp = load(spec_j)
    masks = {int(k): v for k, v in sp["masks"].items()}
    w, h, n = sp["w"], sp["h"], int(sp["count"])
    short = min(w, h)
    grow = max(1, int(sp.get("grow", 0.05) * short))
    feather = max(1, int(sp.get("feather", 0.02) * short)) | 1
    head, hold = float(sp.get("head", 0.10)), int(sp.get("hold", 2))
    kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1))

    def person(f):
        u = np.zeros((h, w), np.uint8)
        for objs in sp["targets"]:
            for o in objs:
                if 0 <= f < len(masks[o]):
                    mm = mask_read(masks[o][f]).astype(np.uint8)
                    if mm.shape != (h, w):
                        mm = cv2.resize(mm, (w, h), interpolation=cv2.INTER_NEAREST)
                    if mm.any() and head > 0:            # room above the head (ears, hats, a taller character)
                        ys, xs = np.nonzero(mm)
                        ph = ys.max() - ys.min() + 1
                        top, up = ys.min(), int(head * ph)
                        hx = xs[ys < top + max(2, int(0.15 * ph))]      # the head's columns
                        mm[max(0, top - up):top, hx.min():hx.max() + 1] = 1
                    u |= mm
        return u
    cache = {}

    def held(f):
        u = np.zeros((h, w), np.uint8)
        for g in range(f - hold, f + hold + 1):
            if g not in cache:
                cache[g] = person(g)
            u |= cache[g]
        cache.pop(f - hold - 1, None)
        return u
    # the new character as SAM found it in the result: keep the tracked objects that mostly sit where a replaced
    # person was (generously grown), so another person or animal elsewhere in the frame never counts
    gm = {k: v for k, v in (sp.get("gen_masks") or {}).items() if len(v) >= n}
    big = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(3, int(0.12 * short)) + 1,) * 2)

    def rd(pth):
        mm = mask_read(pth).astype(np.uint8)
        return mm if mm.shape == (h, w) else cv2.resize(mm, (w, h), interpolation=cv2.INTER_NEAREST)
    keep = []
    for k, paths in gm.items():
        inside_px = total = 0
        for f in range(0, n, max(1, n // 12)):
            mm = rd(paths[f])
            if not mm.any():
                continue
            near = cv2.dilate(person(f), big)
            inside_px += int((mm & near).sum())
            total += int(mm.sum())
        if total and inside_px / total >= 0.6:
            keep.append(k)
    print(f"composite: character objects kept {keep} of {sorted(gm)}", file=sys.stderr)
    if sp.get("charmask"):
        # for the matting: the frame (of the first quarter) where the kept objects are largest, as a filled mask
        best, area, bm = 0, -1, None
        cplates = sp.get("plates") or []
        for f in range(0, max(1, n // 4) + 1, 2):
            u = np.zeros((h, w), np.uint8)
            for k in keep:
                u |= rd(gm[k][f])
            if len(cplates) >= n:
                # plus whatever the render has where the person was and the clean plate has nothing (the object the
                # character holds, its clothes beyond SAM's cut-out)
                gf = rgb_read(sp["frames_gen"][f]).astype(np.float32)
                pf = rgb_read(cplates[f]).astype(np.float32)
                d = cv2.GaussianBlur(np.abs(gf - pf).mean(axis=2), (0, 0), 2.0) > float(sp.get("diff", 14.0))
                zone = cv2.dilate(person(f) | u, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
                ch2 = cv2.morphologyEx((d & (zone > 0)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
                u |= ch2
            if int(u.sum()) > area:
                best, area, bm = f, int(u.sum()), u
        if not keep or area <= 0:
            die("no new character found in the result to matte")
        cnts, _ = cv2.findContours(bm, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        bm = cv2.drawContours(np.zeros_like(bm), cnts, -1, 1, cv2.FILLED)
        cv2.imwrite(inside(sp["charmask"]), bm * 255)
        print(best)
        return
    mode = sp.get("mode", "diff")
    alphas = sp.get("alphas") or []
    plates = sp.get("plates") or []
    if plates and len(plates) < n:
        plates = []
    if alphas and len(alphas) < n:
        alphas = []
    diff_t = float(sp.get("diff", 14.0))
    match, unmix = sp.get("match", True) is not False, sp.get("unmix", True) is not False
    zkern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(3, int(0.08 * short)) + 1,) * 2)
    small = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    closek = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(2, int(0.015 * short)) + 1,) * 2)
    # burned-in text (subtitles, captions) stays the original's: docTR finds words on every 3rd original frame;
    # inside those word boxes the white letters and their dark outline are taken from the original even over the
    # new character, so the model's garbled copy of the text never shows
    textbox = {}
    pred = None
    if sp.get("keep_text", True):
        try:
            import torch
            torch.set_num_threads(int(os.environ.get("H3VID_THREADS", "16")))
            from doctr.models import ocr_predictor
            pred = ocr_predictor("fast_base", "parseq", pretrained=True, assume_straight_pages=False)
        except Exception as e:                           # noqa: BLE001 - the blend still works without it
            print(f"note: text detector unavailable ({e}); burned-in text is not protected", file=sys.stderr)
    if pred is not None:
        step, batch = 3, []

        def flush():
            doc = pred([b2 for _, b2 in batch])
            for (f, _), page in zip(batch, doc.pages):
                m = np.zeros((h, w), np.uint8)
                for block in page.blocks:
                    for line in block.lines:
                        for wd in line.words:
                            g = np.asarray(wd.geometry, dtype=float).reshape(-1, 2)
                            if g.shape == (2, 2):
                                (x0, y0), (x1, y1) = g
                                g = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
                            g = g * [w, h]
                            c = g.mean(0)
                            g = c + (g - c) * [1.08, 1.35]          # a little room for the letters' outline
                            cv2.fillPoly(m, [np.round(g).astype(np.int32)], 1)
                textbox[f] = m
            batch.clear()
        for j, (_, rgb) in enumerate(read_frames(sp["video"], int(sp["start"]), n)):
            if j % step == 0 or j == n - 1:
                batch.append((j, fit(rgb, w, h)))
                if len(batch) == 16:
                    flush()
        if batch:
            flush()
    tkeys = sorted(textbox)
    small3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))

    def glyphs(j, orig):
        if not tkeys:
            return None
        import bisect
        i = bisect.bisect_right(tkeys, j)
        box = np.zeros((h, w), np.uint8)
        for f in tkeys[max(0, i - 1):i + 1]:
            box |= textbox[f]
        if not box.any():
            return None
        lum = orig.mean(axis=2)
        white = ((lum > 195) & (box > 0)).astype(np.uint8)
        return cv2.dilate(white, small3) & box                   # the letters plus their dark outline
    done = 0
    for j, (_, rgb) in enumerate(read_frames(sp["video"], int(sp["start"]), n)):
        orig = fit(rgb, w, h).astype(np.float32)
        gen = rgb_read(sp["frames"][j]).astype(np.float32)
        if gen.shape != orig.shape:
            gen = cv2.resize(gen, (w, h), interpolation=cv2.INTER_CUBIC)
        # what the character goes onto: the clean plate (the original with the replaced people removed by
        # H3Remover) when there is one, else the original
        base = rgb_read(plates[j]).astype(np.float32) if plates else orig
        person_j = held(j)
        core = np.zeros((h, w), np.uint8)
        matte = None
        if alphas:                                   # MatAnyone 2's soft matte of the character
            matte = cv2.imread(alphas[j], cv2.IMREAD_GRAYSCALE)
            matte = matte.astype(np.float32) / 255.0 if matte is not None else None
            if matte is not None and matte.shape != (h, w):
                matte = cv2.resize(matte, (w, h), interpolation=cv2.INTER_LINEAR)
        if matte is not None:
            core = (matte > 0.5).astype(np.uint8)
        else:
            for k in keep:
                for g2 in range(max(0, j - hold), min(n, j + hold + 1)):
                    core |= rd(gm[k][g2])
        if not core.any():
            core = person_j.copy()
        zone = cv2.dilate(person_j | core, zkern)
        gen_raw = gen
        if match:
            # the render's colour drift (the model re-draws the background a few levels lighter or tinted), measured
            # away from the person, is taken out of the render: otherwise the re-drawn background around the
            # character shows as a patch, and the drift alone counts as "changed" below. The character's own pixels
            # keep the render's colours (SCAIL-2's relight LoRA lit it on purpose) - see own = ... below
            gen = gen + colour_drift(gen, base, 1 - cv2.dilate(zone, zkern), short)
        if mode == "diff":
            # keep the result only where it really differs from the original near the replaced person: the new
            # character (SAM), plus whatever changed around it (the person's old place, the object it holds);
            # pixels the model redrew almost identically come from the original, so no halo
            d = cv2.GaussianBlur(np.abs(gen - base).mean(axis=2), (0, 0), 2.0)
            changed = ((d > diff_t) & (zone > 0)).astype(np.uint8)
            changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN, small)
            region = core | changed
            region = cv2.morphologyEx(region, cv2.MORPH_CLOSE, closek)
        else:
            region = core | person_j
        # no holes: a gap in the cut-out (a dark hoodie patch, the space between an arm and the body) would
        # otherwise show the original person through the new character
        cnts, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        region = cv2.drawContours(np.zeros_like(region), cnts, -1, 1, cv2.FILLED)
        if matte is not None:
            # the character's own edge comes from the matte (fur, whiskers, motion blur as partial alpha); only the
            # rest of the changed area (the held object, the person's old place) gets a plain soft edge
            rest = region & (1 - cv2.dilate((matte > 0.05).astype(np.uint8), small))
            a = np.maximum(matte, cv2.GaussianBlur(cv2.dilate(rest, kern).astype(np.float32), (feather, feather), 0)
                           * (1 - matte))
        else:
            a = cv2.dilate(region, kern).astype(np.float32)
            a = cv2.GaussianBlur(a, (feather, feather), 0)
        if plates:
            # things in front of the replaced person in the original (skewers, glasses, a hand of someone else) cut
            # holes in that person's mask: there the original stays on top of the new character
            pr = person(j)
            cn, _ = cv2.findContours(pr, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            holes = cv2.drawContours(np.zeros_like(pr), cn, -1, 1, cv2.FILLED) & (1 - pr)
            # only THIN holes are things in front (skewers, straws, cables); a wide hole (the gap between an arm
            # and the body) is background and belongs to the new character's area
            if holes.any():
                thin = np.zeros_like(holes)
                nl, lab = cv2.connectedComponents(holes)
                dist = cv2.distanceTransform(holes, cv2.DIST_L2, 3)
                lim = max(3.0, 0.008 * short)
                for c in range(1, nl):
                    comp = lab == c
                    if comp.sum() >= 6 and dist[comp].max() <= lim:
                        thin[comp] = 1
                holes = thin
            if holes.any():
                a = a * (1 - cv2.GaussianBlur(holes.astype(np.float32), (3, 3), 0))
        # how much of each pixel is the character itself (its colours stay as rendered, uncorrected)
        own = matte if matte is not None else cv2.GaussianBlur(core.astype(np.float32), (feather, feather), 0)
        col = gen_raw * own[..., None] + gen * (1 - own[..., None])
        if matte is not None and unmix:
            # where the matte is partial, the character's own colour instead of the render's mixed pixel (no fringe
            # of the render's background); s fades it in over the faintest 5 % of the matte, where col is kept
            s = np.clip(matte / 0.05, 0, 1)[..., None]
            col = unmix_foreground(gen_raw, matte, short) * s + col * (1 - s)
        a = a[..., None]
        out = col * a + base * (1 - a)
        gl = glyphs(j, orig)
        if gl is not None:                           # burned-in text: always the original's letters, on top
            g3 = cv2.GaussianBlur(gl.astype(np.float32), (3, 3), 0)[..., None]
            out = out * (1 - g3) + orig * g3
        cv2.imwrite(inside((sp.get("dest") or sp["frames"])[j]), cv2.cvtColor(np.clip(out + 0.5, 0, 255).astype(np.uint8),
                                                          cv2.COLOR_RGB2BGR))
        done += 1
    if done != n:
        die(f"composite: {done} of {n} frames")
    print(done)


def cmd_refcomposite(spec_j):
    """The first-frame reference: the edited frame (all new characters in place) as SCAIL-2's primary reference,
    and one mask with each character in its palette colour on black. spec: {"w","h","image","out_image",
    "out_mask", "items": [{"mask": SAM cut-out of the edited frame, "near": the replaced person's mask in that
    frame, "k": colour}]} - each cut-out is limited to the area around the person it replaces (so a SAM hit on
    someone else never counts); if SAM found nothing there, the person's own outline is used."""
    sp = load(spec_j)
    w, h = sp["w"], sp["h"]
    img = rgb_read(sp["image"])
    H, W = img.shape[:2]
    col = np.zeros((H, W, 3), np.uint8)
    for it in sp["items"]:
        near = mask_read(it["near"])
        if near.shape != (H, W):
            near = cv2.resize(near.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST) > 0
        ys, xs = np.nonzero(near)
        if len(xs) == 0:
            continue
        x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
        px, py = int(0.25 * (x1 - x0 + 1)) + 8, int(0.15 * (y1 - y0 + 1)) + 8
        box = np.zeros((H, W), bool)
        box[max(0, y0 - py):min(H, y1 + py + 1), max(0, x0 - px):min(W, x1 + px + 1)] = True
        m = mask_read(it["mask"]) if it.get("mask") else np.zeros((H, W), bool)
        if m.shape != (H, W):
            m = cv2.resize(m.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST) > 0
        m &= box
        if m.sum() < 0.2 * near.sum():
            print(f"note: character {it['k']}: cut-out too small, using the replaced person's outline", file=sys.stderr)
            m = near
        col[m] = PALETTE[it["k"] % len(PALETTE)]
    cv2.imwrite(inside(sp["out_image"]), cv2.cvtColor(fit(img, w, h, cv2.INTER_CUBIC), cv2.COLOR_RGB2BGR))
    cv2.imwrite(inside(sp["out_mask"]), cv2.cvtColor(fit(col, w, h, cv2.INTER_NEAREST), cv2.COLOR_RGB2BGR))
    print(sp["out_image"])


def cmd_assemble(spec_j, out):
    """spec: {"w","h","fps_num","fps_den","audio": wav or null, "crf": 16,
              "segments": [{"video": src, "info": info.json, "start": i, "count": n} | {"pngs": [paths]}]}"""
    sp = load(spec_j)
    w, h = sp["w"], sp["h"]
    fps = f"{sp['fps_num']}/{sp['fps_den']}"
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
           "-r", fps, "-i", "-"]
    if sp.get("audio"):
        cmd += ["-i", inside(sp["audio"]), "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += ["-c:v", "libx264", "-preset", "slow", "-crf", str(int(sp.get("crf", 16))), "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", inside(out) + ".part.mp4"]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    n = 0
    try:
        for seg in sp["segments"]:
            if "pngs" in seg:
                for q in seg["pngs"]:
                    p.stdin.write(fit(rgb_read(q), w, h).tobytes()); n += 1
            else:
                for _, rgb in read_frames(seg["video"], seg["start"], seg["count"]):
                    p.stdin.write(fit(rgb, w, h).tobytes()); n += 1
        p.stdin.close()
    except BrokenPipeError:
        pass
    err = p.stderr.read().decode(errors="replace")
    if p.wait() != 0:
        die(f"encoding failed: {err[-1500:]}")
    os.replace(inside(out) + ".part.mp4", inside(out))
    print(f"{n} frames")


def cmd_concat(list_j, out):
    clips = [inside(c) for c in load(list_j)]
    lst = "/w/.concat.txt"
    with open(lst, "w") as f:
        for c in clips:
            f.write("file '" + c.replace("'", "'\\''") + "'\n")
    sh(["ffmpeg", "-nostdin", "-hide_banner", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c:v", "libx264",
        "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags",
        "+faststart", inside(out) + ".part.mp4"], "joining the clips")
    os.replace(inside(out) + ".part.mp4", inside(out))
    os.remove(lst)
    print(len(clips))


def cmd_lastframe(video, out):
    c = av.open(inside(video))
    last = None
    for fr in c.decode(video=0):
        last = fr
    c.close()
    if last is None:
        die("no frames")
    cv2.imwrite(inside(out), cv2.cvtColor(last.to_ndarray(format="rgb24"), cv2.COLOR_RGB2BGR))


def cmd_imgsize(p):
    img = cv2.imread(inside(p), cv2.IMREAD_UNCHANGED)
    if img is None:
        die(f"cannot read {p}")
    print(img.shape[1], img.shape[0])


def cmd_maskbox(p):
    """the bounding box of the painted part, read like the edit graph reads masks (red channel)."""
    img = cv2.imread(inside(p), cv2.IMREAD_COLOR)
    if img is None:
        die(f"cannot read {p}")
    ys, xs = np.nonzero(img[:, :, 2] > 127)
    print(img.shape[1], img.shape[0], *((xs.min(), ys.min(), xs.max(), ys.max()) if len(xs) else ()))


CMDS = {"selftest": (cmd_selftest, 0, 0), "prep": (cmd_prep, 5, 5), "shots": (cmd_shots, 3, 4),
        "faces": (cmd_faces, 4, 4), "cut": (cmd_cut, 7, 8), "pngs2mov": (cmd_pngs2mov, 4, 4),
        "assign": (cmd_assign, 2, 2), "maskvid": (cmd_maskvid, 2, 2), "refs": (cmd_refs, 1, 1),
        "assemble": (cmd_assemble, 2, 2), "concat": (cmd_concat, 2, 2), "lastframe": (cmd_lastframe, 2, 2),
        "imgsize": (cmd_imgsize, 1, 1), "maskbox": (cmd_maskbox, 1, 1), "debugsheet": (cmd_debugsheet, 2, 2),
        "whois": (cmd_whois, 3, 3), "frame": (cmd_frame, 6, 6), "refcomposite": (cmd_refcomposite, 1, 1),
        "nearmask": (cmd_nearmask, 1, 1), "composite": (cmd_composite, 1, 1), "probe": (cmd_probe, 1, 1),
        "keepvid": (cmd_keepvid, 1, 1),
        "matte": (cmd_matte, 1, 1), "removeprep": (cmd_removeprep, 1, 1), "plate": (cmd_plate, 1, 1)}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in CMDS:
        sys.exit(__doc__)
    fn, lo, hi = CMDS[sys.argv[1]]
    args = sys.argv[2:]
    if not lo <= len(args) <= hi:
        sys.exit(__doc__)
    cv2.setNumThreads(int(os.environ.get("H3VID_THREADS", "16")))
    fn(*args)
