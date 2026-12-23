#!/usr/bin/env python3
"""h3text.py - finds and fixes text in h3img pictures. Runs inside the h3img image (docTR OCR, Apache-2.0), on the
CPU, with no network. The repainting itself is done by the image servers; this file plans it and puts the result
together.

  analyze PIC PROMPT DIR       read all text in PIC; plan regions:
                                 fix   - text the prompt asked for (in double quotes) but misspelled: the exact text
                                         is drawn into the same place, size, angle and colour; a light repaint by
                                         the image model then makes it look painted rather than pasted
                                 erase - text nobody asked for (gibberish on walls, boats, signs): only the
                                         letter strokes are masked (cracks, stains and bricks between and around
                                         them stay), filled from the pixels around them, then lightly repainted
                                         with a prompt that names nothing (the model paints whatever it is told)
                               writes DIR/regions.json and, per region i, crop_i.png, mask_i.png, blend_i.png
  read DIR FILE...             read the text in each FILE (to check repaired patches); prints JSON
  verify DIR PAIRS             PAIRS = JSON [[region, file], ...]: the text left in each file, and how far it
                               moved away from what went in (colour difference inside the mask)
  compose PIC DIR ACCEPT OUT   paste the accepted patches (JSON list of [region, patch file]) into PIC -> OUT
  selftest                     loads the OCR models and reads a drawn test line (run it once after building)
"""
import difflib
import json
import os
import re
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

TILE, OVL = 1536, 256              # OCR works on overlapping tiles: small text vanishes if a 16 MP picture is shrunk
MIN_H = 10                         # ignore text lines lower than this (px)
MIN_OBJ = 0.5                      # detector confidence needed before anything is erased
FIX_MIN, OK_MIN = 55.0, 97.0       # similarity to a requested text: >= OK_MIN fine, >= FIX_MIN misspelled
CROP_MIN = 384                     # repaint crops are at least this big (context for the model)
RENDER_MAX = 2048
# Erasing is only for small, text-like marks. Anything bigger is more likely a misread facade, window grid or
# mural, and repainting it does far more harm than leaving a few odd letters.
ERASE_MAX_H = 0.03                 # line height at most this fraction of the picture height
ERASE_MAX_AREA = 0.004             # one erase region at most this fraction of the picture
ERASE_MIN_LETTERS = 3              # "H", "III", "11" are usually windows, railings or planks
INK_MIN, INK_MAX = 0.04, 0.55      # share of a word box covered by letter strokes; outside this it isn't lettering
WORDS_FILE = "/usr/share/dict/words"   # real words nobody asked for are kept; only gibberish is erased
FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]

_pred = None
_words = None


def real_words(text):
    """True if every word (3+ letters) of TEXT is in the dictionary - e.g. "PIZZA", "PARKING" - so it is kept."""
    global _words
    if _words is None:
        try:
            with open(WORDS_FILE, encoding="utf-8", errors="ignore") as f:
                _words = {w.strip().upper() for w in f if w.strip().isalpha()}
        except OSError:
            _words = set()
    ws = [w for w in norm(text).split() if len(w) >= 3]
    return bool(ws) and bool(_words) and all(w in _words for w in ws)


def predictor():
    global _pred
    if _pred is None:
        import torch
        torch.set_num_threads(int(os.environ.get("H3TEXT_THREADS", "16")))
        from doctr.models import ocr_predictor
        _pred = ocr_predictor("fast_base", "parseq", pretrained=True, assume_straight_pages=False)
    return _pred


def ocr_lines(arrs):
    """OCR a list of HxWx3 uint8 arrays -> per array: lines [{text, quad(4x2 px), h, obj, conf}]."""
    if not arrs:
        return []
    doc = predictor()(arrs)
    out = []
    for arr, page in zip(arrs, doc.pages):
        H, W = arr.shape[:2]
        lines = []
        for block in page.blocks:
            for line in block.lines:
                words, pts, hs, objs, confs = [], [], [], [], []
                for w in line.words:
                    g = np.asarray(w.geometry, dtype=float).reshape(-1, 2)
                    if g.shape == (2, 2):
                        (x0, y0), (x1, y1) = g
                        g = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
                    g = g * [W, H]
                    words.append(str(w.value))
                    pts.append(g)
                    hs.append(np.linalg.norm(g[3] - g[0]) if len(g) == 4 else float(np.ptp(g[:, 1])))
                    objs.append(float(getattr(w, "objectness_score", 1.0) or 0.0))
                    confs.append(float(w.confidence))
                if not words:
                    continue
                allp = np.concatenate(pts).astype(np.float32)
                lines.append({"text": " ".join(words), "quad": order_quad(cv2.boxPoints(cv2.minAreaRect(allp))),
                              "h": float(np.median(hs)), "obj": float(np.mean(objs)), "conf": float(np.mean(confs)),
                              "words": [p.tolist() for p in pts]})
        out.append(lines)
    return out


def order_quad(q):
    """4 points -> top-left, top-right, bottom-right, bottom-left (reading direction left to right)."""
    q = np.asarray(q, dtype=np.float64).reshape(4, 2)
    c = q.mean(0)
    ang = np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0])
    q = q[np.argsort(ang)]                                   # clockwise from the left (image y points down)
    start = np.argmin(q[:, 0] + q[:, 1])                     # top-left = smallest x + y
    q = np.roll(q, -start, axis=0)
    if np.linalg.norm(q[1] - q[0]) < np.linalg.norm(q[3] - q[0]) * 0.5:   # a tall, thin box: rotated 90 degrees
        q = np.roll(q, -1, axis=0)
    return q


def rect_of(q):
    q = np.asarray(q)
    return [float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max())]


def overlap(a, b):
    """Intersection area / area of the smaller rectangle."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    sa = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
    sb = max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))
    return ix * iy / min(sa, sb)


def read_picture(img):
    """All text lines of a picture: full-resolution tiles plus one shrunk pass for very large lettering."""
    H, W = img.shape[:2]
    arrs, offs = [], []
    xs = sorted(set(list(range(0, max(1, W - TILE), TILE - OVL)) + [max(0, W - TILE)]))
    ys = sorted(set(list(range(0, max(1, H - TILE), TILE - OVL)) + [max(0, H - TILE)]))
    for y in ys:
        for x in xs:
            arrs.append(np.ascontiguousarray(img[y:y + TILE, x:x + TILE]))
            offs.append((x, y, 1.0))
    s = min(1.0, TILE / max(W, H))
    if s < 1.0:
        arrs.append(cv2.resize(img, (int(W * s), int(H * s)), interpolation=cv2.INTER_AREA))
        offs.append((0, 0, s))
    found = []
    for (x, y, sc), lines in zip(offs, ocr_lines(arrs)):
        for ln in lines:
            ln["quad"] = (np.asarray(ln["quad"]) / sc + [x, y])
            ln["words"] = [(np.asarray(w) / sc + [x, y]).tolist() for w in ln["words"]]
            ln["h"] /= sc
            found.append(ln)
    # the same line read from overlapping tiles: keep the longest reading, and the other readings as alternatives
    # (one tile may misread a letter that another reads right)
    found.sort(key=lambda l: (-len(norm(l["text"])), -l["conf"]))
    kept = []
    for ln in found:
        r = rect_of(ln["quad"])
        dup = next((k for k in kept if overlap(r, rect_of(k["quad"])) > 0.6), None)
        if dup is not None:
            dup.setdefault("alts", []).append(ln["text"])
            continue
        kept.append(ln)
    return kept


def reread(img, quad, h):
    """Read one text line again, cut out and enlarged so its letters are about 64 px tall."""
    H, W = img.shape[:2]
    x0, y0, x1, y1 = rect_of(quad)
    pad = 0.6 * h + 8
    x0, y0 = int(max(0, x0 - pad)), int(max(0, y0 - pad))
    x1, y1 = int(min(W, x1 + pad)), int(min(H, y1 + pad))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return []
    s = float(np.clip(64.0 / max(1.0, h), 1.0, 4.0))
    cut = cv2.resize(img[y0:y1, x0:x1], (int((x1 - x0) * s), int((y1 - y0) * s)), interpolation=cv2.INTER_CUBIC)
    return [l["text"] for l in ocr_lines([np.ascontiguousarray(cut)])[0]]


def norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", "", str(s).upper())).strip()


def sim(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio() * 100.0


def targets_of(prompt):
    t = re.findall(r'"([^"\n]{1,80})"|“([^”\n]{1,80})”', prompt or "")
    return [x or y for x, y in t if norm(x or y)]


def plan(lines, targets, W, H):
    fixes, erase, report = [], [], {"ok": [], "fix": [], "erase": 0}
    for ln in lines:
        text = norm(ln["text"])
        if len(text.replace(" ", "")) < 2 or ln["h"] < MIN_H:
            continue
        best, bt = 0.0, None
        for t in targets:                       # the whole text, or a run of its words (a sign split over lines)
            ws = str(t).split()
            for i in range(len(ws)):
                for j in range(i + 1, len(ws) + 1):
                    cand = " ".join(ws[i:j])
                    if j - i < len(ws) and len(norm(cand).replace(" ", "")) < 3:
                        continue
                    s = sim(text, cand)
                    if s > best or (s == best and bt and len(cand) > len(bt)):
                        best, bt = s, cand
        part = any(text and (text in norm(t) or norm(t) in text) for t in targets)
        ratio = len(text.replace(" ", "")) / max(1, len(norm(bt).replace(" ", ""))) if bt else 0
        if bt and best < OK_MIN and any(sim(a, bt) >= OK_MIN for a in ln.get("alts", [])):
            best = OK_MIN                       # another tile read it right: the first reading was a misread
        if bt and best >= OK_MIN:
            report["ok"].append(bt)
        elif bt and best >= FIX_MIN and 0.6 <= ratio <= 1.6 and len(text.replace(" ", "")) >= 3:
            fixes.append({"kind": "fix", "target": bt, "read": ln["text"], "quad": np.asarray(ln["quad"]).tolist(),
                          "h": ln["h"], "words": ln["words"]})
            report["fix"].append([bt, ln["text"]])
        elif part or (bt and best >= FIX_MIN):
            continue                                  # a fragment of requested text: leave it
        elif real_words(text):
            report.setdefault("kept", []).append(ln["text"])
        elif ln["obj"] >= MIN_OBJ:
            r = rect_of(ln["quad"])
            letters = sum(ch.isalnum() for ch in text)
            if ln["h"] > ERASE_MAX_H * H or (r[2] - r[0]) * (r[3] - r[1]) > ERASE_MAX_AREA * W * H:
                report.setdefault("left_big", []).append(ln["text"])
                report.setdefault("_big", []).append(ln)          # may be a sign: checked in cmd_analyze
            elif letters < ERASE_MIN_LETTERS:
                report.setdefault("left_short", []).append(ln["text"])
            else:
                erase.append(ln)
    # erase lines close to each other become one region
    groups = []
    for ln in erase:
        r = rect_of(ln["quad"])
        pad = 0.6 * ln["h"] + 12
        r = [r[0] - pad, r[1] - pad, r[2] + pad, r[3] + pad]
        for g in groups:
            if overlap(r, g["rect"]) > 0:
                g["rect"] = [min(g["rect"][0], r[0]), min(g["rect"][1], r[1]),
                             max(g["rect"][2], r[2]), max(g["rect"][3], r[3])]
                g["lines"].append(ln)
                break
        else:
            groups.append({"rect": r, "lines": [ln]})
    regions = list(fixes)
    for g in groups:
        gr = g["rect"]
        if (gr[2] - gr[0]) * (gr[3] - gr[1]) > 4 * ERASE_MAX_AREA * W * H:     # many lines together: a mural
            report.setdefault("left_big", []).extend(l["text"] for l in g["lines"])
            continue
        regions.append({"kind": "erase", "read": " / ".join(l["text"] for l in g["lines"]),
                        "words": [w for l in g["lines"] for w in l["words"]], "lines": g["lines"],
                        "h": float(np.median([l["h"] for l in g["lines"]]))})
        report["erase"] += 1
    # never touch the same pixels twice: an erase region that overlaps a fix is dropped
    out = []
    for r in regions:
        rr = rect_of(np.concatenate([np.asarray(w) for w in r["words"]]))
        if r["kind"] == "erase" and any(overlap(rr, rect_of(np.concatenate([np.asarray(w) for w in f["words"]]))) > 0
                                        for f in fixes):
            report["erase"] -= 1
            continue
        out.append(r)
    return out, report


def crop_box(rect, W, H):
    x0, y0, x1, y1 = rect
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w, h = max(x1 - x0, CROP_MIN), max(y1 - y0, CROP_MIN)
    x0, y0 = int(max(0, min(W - w, cx - w / 2))), int(max(0, min(H - h, cy - h / 2)))
    w, h = int(min(w, W)), int(min(h, H))
    return x0, y0, w, h


def render_size(w, h):
    s = min(2.0, RENDER_MAX / max(w, h))
    rw, rh = max(256, int(round(w * s / 32)) * 32), max(256, int(round(h * s / 32)) * 32)
    return rw, rh


def fit_font(text, wq, hq):
    for path in FONTS:
        if os.path.exists(path):
            size = max(6, int(hq * 0.95))
            while size > 6:
                f = ImageFont.truetype(path, size)
                b = f.getbbox(text)
                if (b[2] - b[0]) <= wq * 0.96 and (b[3] - b[1]) <= hq * 0.88:
                    return f
                size = int(size * 0.92)
            return ImageFont.truetype(path, 6)
    return ImageFont.load_default()


def letter_row(crop, q, text):
    """The letters of one text line inside a possibly loose OCR box Q, found by SHAPE, not colour: per polarity
    (light or dark letters), stroke-like pixels (a top-hat with a kernel as tall as the box keeps only features
    smaller than that, so the rest of a sign, a mural, sky or wall drop out) split into blobs; the letters are the
    largest group of blobs of similar height lying on one row. A loose box can also take in letter-sized marks
    next to the text (a mural, a door frame), so of that row the run of neighbouring blobs is kept whose width
    best matches TEXT drawn at that height. Returns (letters bool, letter height) or (None, 0)."""
    qq = np.asarray(q, dtype=np.float64)
    hq = float(np.linalg.norm(qq[3] - qq[0]))
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)
    box = np.zeros(gray.shape, np.uint8)
    cv2.fillConvexPoly(box, qq.round().astype(np.int32), 255)
    sel = box > 0
    k = max(5, int(round(hq)) | 1)
    se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    best = (0, None, 0.0)
    for resp in (cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, se), cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, se)):
        v = np.clip(resp[sel], 0, 255).astype(np.uint8).reshape(-1, 1)
        if v.size < 20:
            continue
        thr, _ = cv2.threshold(v, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        m = ((resp > max(thr, 12.0)) & sel).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
        comps = [(i, st[i]) for i in range(1, n) if st[i][3] >= max(5, 0.2 * hq) and st[i][4] >= 8
                 and st[i][2] <= 3 * st[i][3]]
        for _, ref in comps:                          # each blob in turn proposes the row height and position
            hh, cy = ref[3], ref[1] + ref[3] / 2
            row = [i for i, st_ in comps if 0.7 * hh <= st_[3] <= 1.4 * hh
                   and abs(st_[1] + st_[3] / 2 - cy) <= 0.3 * hh]
            if len(row) > best[0]:
                best = (len(row), [(i, st[i]) for i in row], float(np.median([st[i][3] for i in row])), lab)
    if best[0] < 2:
        return None, 0.0
    _, row, lh, lab = best
    row.sort(key=lambda t: t[1][0])
    if text is None:                                  # the whole row (a sign getting new text)
        letter_row.blobs = [(i, tuple(int(v) for v in st_[:4])) for i, st_ in row]
        letter_row.labels = lab
        return np.isin(lab, [i for i, _ in row]), lh
    want = text_width(text, lh)
    nch = len(text.replace(" ", ""))
    pick, score = row, None
    for a in range(len(row)):
        for b in range(a + 1, len(row) + 1):
            win = row[a:b]
            if len(win) < max(2, nch // 3):
                continue
            if any(win[k + 1][1][0] - (win[k][1][0] + win[k][1][2]) > 1.5 * lh for k in range(len(win) - 1)):
                continue                              # a gap wider than a word space: not one line of text
            span = win[-1][1][0] + win[-1][1][2] - win[0][1][0]
            sc = abs(np.log(max(1, span) / max(1, want)))
            if score is None or sc < score - 1e-9 or (abs(sc - score) < 1e-9 and len(win) > len(pick)):
                pick, score = win, sc
    letter_row.blobs = [(i, tuple(int(v) for v in st_[:4])) for i, st_ in pick]
    letter_row.labels = lab
    return np.isin(lab, [i for i, _ in pick]), lh


def ink_mask(crop, polys, h):
    """The letter strokes inside the word boxes (not the boxes). Per box an Otsu split of brightness finds the
    background (the larger part); ink is every pixel whose colour is clearly off that background, which also
    catches the soft edges of the strokes. Returns (ink mask 0/255, share of the boxes that is ink, dirty) where
    dirty marks every off-background pixel near the text, inside the boxes or not (paint splashes, arrows): the
    fill must not take its colours from those."""
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    lab = cv2.cvtColor(crop.astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)
    ink = np.zeros(gray.shape, np.uint8)
    dirty = np.zeros(gray.shape, bool)
    core_px = inside = 0
    near = int(max(4, h))
    for p in polys:
        q = np.asarray(p, dtype=np.float64)
        c = q.mean(0)
        box = np.zeros(gray.shape, np.uint8)
        cv2.fillConvexPoly(box, (c + (q - c) * [1.06, 1.15]).round().astype(np.int32), 255)
        sel = box > 0
        px = gray[sel]
        if px.size < 20:
            continue
        inside += px.size
        thr, _ = cv2.threshold(px.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        dark, light = (gray <= thr) & sel, (gray > thr) & sel
        fg, bg = (dark, light) if dark.sum() < light.sum() else (light, dark)
        if not fg.any() or not bg.any():
            continue
        core_px += int(fg.sum())
        bgc, fgc = np.median(lab[bg], axis=0), np.median(lab[fg], axis=0)
        gap = float(np.linalg.norm(fgc - bgc))
        dist = np.linalg.norm(lab - bgc, axis=2)
        edge = cv2.dilate(box, np.ones((7, 7), np.uint8)) > 0          # stroke edges can lie just past the box
        off = dist > max(10.0, 0.35 * gap)
        around = cv2.dilate(box, np.ones((2 * near + 1, 2 * near + 1), np.uint8)) > 0
        # things that only pass through the box - a pole, a pipe, a person in front of the wall - reach well
        # outside it: those are not writing and stay. Judged on solid strokes (the soft edges would join letters
        # to each other and to whatever is beside the wall); a stroke's edges go with it.
        solid = dist > max(14.0, 0.6 * gap)
        wide = cv2.dilate(box, np.ones((6 * int(h) + 1,) * 2, np.uint8)) > 0
        far = ~(cv2.dilate(box, np.ones((2 * int(h) + 1,) * 2, np.uint8)) > 0)   # a letter height past the box
        n, lab_, st, _ = cv2.connectedComponentsWithStats((solid & wide).astype(np.uint8), 8)
        keep = np.zeros(n, bool)
        for i in range(1, n):
            comp = lab_ == i
            if (comp & edge).any() and (comp & far).sum() <= 0.15 * st[i][4]:
                keep[i] = True
        strokes = keep[lab_] & edge
        passing = (~keep[lab_]) & (lab_ > 0)
        halo = cv2.dilate(strokes.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        rim = dist > max(5.0, 0.12 * gap)              # halos and ringing right at the strokes, darker or lighter
        ink |= (((strokes | (rim & halo & edge)) & ~passing) * 255).astype(np.uint8)
        dirty |= off & around
    share = core_px / max(1, inside)
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))   # lone noisy pixels are not ink
    k = max(2, int(round(h / 10)))
    ink = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))
    return ink, share, dirty | (ink > 0)


def fill_from_surroundings(crop, hole, dirty):
    """Fill HOLE with the colours of the clean pixels around it (normalized convolution, finest scale that has
    enough clean neighbours wins). Pixels in DIRTY are never used as a source, so a nearby paint splash cannot
    bleed in. Smooth by design: the light repaint afterwards adds the grain back."""
    img = crop.astype(np.float32)
    w = (~dirty).astype(np.float32)
    out = img.copy()
    todo = hole > 0
    for sigma in (2, 4, 8, 16, 32, 64, 128):
        num = cv2.GaussianBlur(img * w[..., None], (0, 0), sigma)
        den = cv2.GaussianBlur(w, (0, 0), sigma)
        ok = todo & (den > 0.15)
        out[ok] = num[ok] / den[ok][:, None]
        todo &= ~ok
        if not todo.any():
            break
    if todo.any():
        out[todo] = np.median(img[w > 0], axis=0) if (w > 0).any() else img[todo]
    return out.clip(0, 255).astype(np.uint8)


def text_width(text, ht):
    """Width of TEXT in the drawing font when its letters are HT px tall."""
    for path in FONTS:
        if os.path.exists(path):
            b = ImageFont.truetype(path, 100).getbbox(text)
            return (b[2] - b[0]) * ht / max(1, b[3] - b[1])
    return 0.6 * ht * len(text)


def add_grain(out, crop, hole, clean):
    """Give a filled HOLE the real fine texture of the picture: in small cells, the high-frequency detail (grain,
    plaster, brick, paint texture) of the nearest clean spot whose colour matches the fill is copied onto the
    smooth fill. Nothing is invented - it is the picture's own texture from a few pixels away."""
    f = crop.astype(np.float32)
    low = cv2.GaussianBlur(f, (0, 0), 2.5)
    hp = f - low
    fill_low = cv2.GaussianBlur(out.astype(np.float32), (0, 0), 2.5)
    res = out.astype(np.float32)
    H, W = hole.shape
    hb = hole > 0
    C = 12                                            # cell size (px)
    ys0, xs0 = np.nonzero(hb)
    if not len(ys0):
        return out
    for cy in range(ys0.min() // C * C, ys0.max() + 1, C):
        for cx in range(xs0.min() // C * C, xs0.max() + 1, C):
            cell = hb[cy:cy + C, cx:cx + C]
            if not cell.any():
                continue
            yy, xx = np.nonzero(cell)
            yy, xx = yy + cy, xx + cx
            want = fill_low[yy, xx].mean(0)
            done = False
            for rad in range(1, 9):                   # nearest first, on growing square rings of cells
                for dy in range(-rad, rad + 1):
                    for dx in range(-rad, rad + 1):
                        if max(abs(dy), abs(dx)) != rad:
                            continue
                        ty, tx = yy + dy * C, xx + dx * C
                        if ty.min() < 0 or tx.min() < 0 or ty.max() >= H or tx.max() >= W:
                            continue
                        if not clean[ty, tx].all() or hb[ty, tx].any():
                            continue
                        if np.abs(low[ty, tx].mean(0) - want).max() > 18:
                            continue                  # different material: its texture would not fit
                        res[yy, xx] += hp[ty, tx]
                        done = True
                        break
                    if done:
                        break
                if done:
                    break
    return res.clip(0, 255).astype(np.uint8)


def fit_font_exact(text, wt, ht):
    """Font size whose capital letters are HT px tall (clamped so the text is not wider than WT)."""
    for path in FONTS:
        if os.path.exists(path):
            probe = ImageFont.truetype(path, 100)
            b = probe.getbbox(text)
            size = 100 * ht / max(1, b[3] - b[1])
            size = min(size, 100 * wt / max(1, b[2] - b[0]))
            return ImageFont.truetype(path, max(6, int(size)))
    return ImageFont.load_default()


def draw_text(crop, quad, text, read=None, whole=False):
    """Replace the old letters with TEXT: same place, size, slant and colour. The OCR box is loose (often far
    bigger than the letters), so the old letters themselves are measured - their extent inside the box - and the
    new text is fitted to exactly that. Returns (new crop, mask of everything changed)."""
    q = np.asarray(quad, dtype=np.float32)
    wq = float(np.linalg.norm(q[1] - q[0]))
    hq = float(np.linalg.norm(q[3] - q[0]))
    if wq < 4 or hq < 4:
        return crop, np.zeros(crop.shape[:2], np.uint8)
    letters, lh = letter_row(crop, q, None if whole else text)
    if whole:
        # a whole line gets new text: if the separate letters cannot be told apart over most of the line (blurred
        # or dot-matrix lettering), take every stroke-like pixel in the box (the minority of a brightness split)
        cover = 0.0
        if letters is not None:
            xs_ = np.nonzero(letters)[1]
            cover = (np.percentile(xs_, 99) - np.percentile(xs_, 1)) / max(1.0, wq) if len(xs_) else 0.0
        if letters is None or cover < 0.6:
            g_ = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
            bx = np.zeros(g_.shape, np.uint8)
            cv2.fillConvexPoly(bx, q.round().astype(np.int32), 1)
            v_ = g_[bx > 0]
            if v_.size < 20:
                return crop, np.zeros(crop.shape[:2], np.uint8)
            t_, _ = cv2.threshold(v_.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            dk, lt = (g_ <= t_) & (bx > 0), (g_ > t_) & (bx > 0)
            letters = dk if dk.sum() < lt.sum() else lt
            ys_ = np.nonzero(letters)[0]
            if len(ys_) < 20:
                return crop, np.zeros(crop.shape[:2], np.uint8)
            lh = float(np.percentile(ys_, 98) - np.percentile(ys_, 2)) or hq * 0.7
    if letters is None:
        return crop, np.zeros(crop.shape[:2], np.uint8)
    rect = np.float32([[0, 0], [wq, 0], [wq, hq], [0, hq]])
    to_box = cv2.getPerspectiveTransform(q, rect)
    box = np.zeros(crop.shape[:2], np.uint8)
    cv2.fillConvexPoly(box, q.round().astype(np.int32), 255)
    # The sign's own colour, next to the letters. Everything near the letters that is not that
    # colour (blended edges, a drop shadow, an outline) is cleared, and the fill only takes its colours from
    # pixels of the sign's colour - never from the wall or frame around a sign that a loose box reaches into.
    disk = lambda r_: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r_ + 1, 2 * r_ + 1))
    L8 = letters.astype(np.uint8) * 255
    thin = cv2.dilate(L8, disk(max(1, int(round(lh / 12))))) > 0
    near = cv2.dilate(L8, disk(max(2, int(round(lh / 4))))) > 0
    lab = cv2.cvtColor(crop.astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)
    # measured in a ring right around the letters (a loose box also holds wall, sky or frame)
    # - the most common colour (k-means) there, so a shadow or a strip of wall in the ring does not shift it
    bgsel = (cv2.dilate(L8, disk(max(3, int(round(lh / 3))))) > 0) & ~thin
    if bgsel.sum() < 20:
        bgsel = ~near
    ring = lab[bgsel].reshape(-1, 3).astype(np.float32)
    if len(ring) >= 30:
        _, lbl, cen = cv2.kmeans(ring, 3, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.2),
                                 3, cv2.KMEANS_PP_CENTERS)
        big = np.bincount(lbl.ravel(), minlength=3).argmax()
        sign = np.median(ring[lbl.ravel() == big], axis=0)
    else:
        sign = np.median(ring, axis=0)
    gap = float(np.linalg.norm(np.median(lab[letters], axis=0) - sign))
    dist = np.linalg.norm(lab - sign, axis=2)
    cut = max(10.0, 0.3 * gap)
    shadow = near & (dist > cut) & (cv2.dilate(box, np.ones((7, 7), np.uint8)) > 0)   # not the panel's own edge
    old = cv2.dilate(((thin | shadow) * 255).astype(np.uint8), np.ones((3, 3), np.uint8))
    if whole:                     # a whole line: nothing outside its box is touched (a panel's edge, a frame)
        old[cv2.dilate(box, np.ones((5, 5), np.uint8)) == 0] = 0
    region = cv2.dilate(box, disk(max(3, int(lh)))) > 0
    dirty = (cv2.dilate(old, np.ones((5, 5), np.uint8)) > 0) | (dist > cut) | ~region
    ys, xs = np.nonzero(letters)
    if len(xs) < 20:
        return crop, np.zeros(crop.shape[:2], np.uint8)
    pts = cv2.perspectiveTransform(np.float32(np.stack([xs, ys], 1))[None], to_box)[0]
    x0, x1 = np.percentile(pts[:, 0], [1, 99])
    y0, y1 = np.percentile(pts[:, 1], [2, 98])
    wt, ht = float(x1 - x0), float(y1 - y0)
    if wt < 4 or ht < 4:
        return crop, np.zeros(crop.shape[:2], np.uint8)
    # colour: the solid middle of the old strokes, not their blended edges
    bgc = np.median(crop[(box > 0) & ~letters].astype(np.float32), axis=0)
    core_ = cv2.erode(letters.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    ink_px = crop[core_ if core_.sum() >= 20 else letters].astype(np.float32)
    color = np.median(ink_px, axis=0)
    clean = fill_from_surroundings(crop, old, dirty)
    clean = add_grain(clean, crop, old, ~dirty)
    # the old text's look, measured: stroke thickness (distance transform), edge softness, paint texture
    dt = cv2.distanceTransform(letters.astype(np.uint8), cv2.DIST_L2, 3)
    stroke = 2.0 * float(np.percentile(dt[dt > 0], 90)) if (dt > 0).any() else ht / 6
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gm = cv2.magnitude(cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1))
    contrast = max(1.0, abs(float(np.median(gray[letters])) - float(np.median(gray[(box > 0) & ~near]))))
    ring = (cv2.dilate(L8, np.ones((3, 3), np.uint8)) > 0) & ~(cv2.erode(L8, np.ones((3, 3), np.uint8)) > 0)
    peak = float(np.percentile(gm[ring], 90)) / 8.0 if ring.any() else contrast
    soft = float(np.clip(contrast / max(1e-3, peak) / 2.5 - 0.4, 0.3, 2.5))  # Gaussian sigma of the old edges

    def glyphs(txt, w_, h_):
        """TXT rendered into a w_ x h_ box (plus padding) with the old strokes' thickness."""
        font = fit_font_exact(txt, w_, h_)
        pad = int(h_)
        canvas = Image.new("L", (int(round(w_)) + 2 * pad, int(round(h_)) + 2 * pad), 0)
        dr = ImageDraw.Draw(canvas)
        bb = dr.textbbox((0, 0), txt, font=font)
        dr.text((pad + (w_ - (bb[2] - bb[0])) / 2 - bb[0], pad + (h_ - (bb[3] - bb[1])) / 2 - bb[1]), txt,
                font=font, fill=255)
        a = np.asarray(canvas)
        adt = cv2.distanceTransform((a > 127).astype(np.uint8), cv2.DIST_L2, 3)
        have = 2.0 * float(np.percentile(adt[adt > 0], 90)) if (adt > 0).any() else stroke
        k = int(round((stroke - have) / 2))
        if k:                                         # thicken or thin to the old stroke weight
            se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * abs(k) + 1,) * 2)
            a = cv2.dilate(a, se) if k > 0 else cv2.erode(a, se)
        return a, pad

    # Only the wrong letters change, if the letters can be told apart (one blob per letter, as many as the text
    # has). A replacement letter is copied from the same sign when it is on it already (an A for an A), so it is
    # the sign's own paint; otherwise it is drawn in the old letters' size, weight, colour and texture.
    blobs = sorted(getattr(letter_row, "blobs", []), key=lambda t: t[1][0])
    want_c = [c for c in text if not c.isspace()]
    read_c = [c for c in (read or "").upper() if c.isalnum()]
    if read is not None and len(blobs) == len(want_c) == len(read_c):
        labs = letter_row.labels
        wrong = [k for k in range(len(want_c)) if read_c[k] != want_c[k].upper()]
        if wrong and len(wrong) <= len(want_c) // 2:
            out = clean.astype(np.float32).copy()
            redo = np.zeros(crop.shape[:2], bool)
            # the row's own top and bottom: a replacement letter gets the row's height, not a stray blob's
            row_t = int(np.median([b[1][1] for b in blobs]))
            row_b = int(np.median([b[1][1] + b[1][3] for b in blobs]))
            pad_r = max(2, int(round(lh / 4)))
            for k in range(len(blobs)):               # untouched letters go back exactly as they were
                if k not in wrong:
                    keep_k = cv2.dilate((labs == blobs[k][0]).astype(np.uint8),
                                        disk(max(2, int(round(lh / 4))))) > 0
                    out[keep_k & (old > 0)] = crop[keep_k & (old > 0)]
            for k in wrong:
                bx, _, bw, _ = blobs[k][1]
                by, bh = row_t, row_b - row_t
                # the wrong letter's whole column of the row is cleared - also bits of it that were too thin to
                # count as a letter (a stray stroke next to it)
                col = np.zeros(crop.shape[:2], bool)
                nb = [blobs[j][1] for j in (k - 1, k + 1) if 0 <= j < len(blobs)]
                lft = max([b_[0] + b_[2] for b_ in nb if b_[0] < bx] + [bx - 2 * pad_r])
                rgt = min([b_[0] for b_ in nb if b_[0] > bx] + [bx + bw + 2 * pad_r])
                col[max(0, by - pad_r // 2):by + bh + pad_r // 2, max(0, lft):rgt] = True
                off_sign = col & ((old > 0) | (dist > cut))
                if off_sign.any():
                    filled_ = fill_from_surroundings(crop, (off_sign * 255).astype(np.uint8), dirty | off_sign)
                    filled_ = add_grain(filled_, crop, (off_sign * 255).astype(np.uint8), ~(dirty | off_sign))
                    out[off_sign] = filled_[off_sign]
                    redo |= off_sign
                donor = next((j for j in range(len(blobs)) if j not in wrong and read_c[j] == want_c[k].upper()),
                             None)
                if donor is not None:
                    dx_, dy_, dw, dh = blobs[donor][1]
                    pad_ = max(2, int(round(lh / 4)))
                    y0d, x0d = max(0, dy_ - pad_), max(0, dx_ - pad_)
                    patch = crop[y0d:dy_ + dh + pad_, x0d:dx_ + dw + pad_].astype(np.float32)
                    am = (cv2.dilate((labs == blobs[donor][0]).astype(np.uint8), disk(max(1, int(lh / 12))))
                          [y0d:dy_ + dh + pad_, x0d:dx_ + dw + pad_]).astype(np.float32)
                    am = cv2.GaussianBlur(am, (0, 0), max(0.5, soft))
                    sc = bh / max(1, dh)
                    nw, nh = max(1, int(round(patch.shape[1] * sc))), max(1, int(round(patch.shape[0] * sc)))
                    patch = cv2.resize(patch, (nw, nh), interpolation=cv2.INTER_CUBIC)
                    am = cv2.resize(am, (nw, nh), interpolation=cv2.INTER_LINEAR)[..., None]
                    cx_, cy_ = bx + bw / 2, by + bh / 2
                    px0, py0 = int(round(cx_ - nw / 2)), int(round(cy_ - nh / 2))
                else:
                    g, gp = glyphs(want_c[k], bw, bh)
                    patch = None
                    am = cv2.GaussianBlur(g, (0, 0), soft).astype(np.float32)[..., None] / 255.0
                    nh, nw = am.shape[:2]
                    px0, py0 = bx - gp, by - gp
                ya, xa = max(0, py0), max(0, px0)
                yb, xb = min(out.shape[0], py0 + nh), min(out.shape[1], px0 + nw)
                if yb <= ya or xb <= xa:
                    continue
                a_ = am[ya - py0:yb - py0, xa - px0:xb - px0]
                src_ = (patch[ya - py0:yb - py0, xa - px0:xb - px0] if patch is not None
                        else np.broadcast_to(color.reshape(1, 1, 3), (yb - ya, xb - xa, 3)))
                out[ya:yb, xa:xb] = out[ya:yb, xa:xb] * (1 - a_) + src_ * a_
                redo[ya:yb, xa:xb] |= a_[..., 0] > 0.05
                redo |= (cv2.dilate((labs == blobs[k][0]).astype(np.uint8), disk(max(2, int(lh / 4)))) > 0)
            return out.clip(0, 255).astype(np.uint8), (redo * 255).astype(np.uint8)
    a, pad = glyphs(text, wt, ht)
    src = np.float32([[pad, pad], [pad + wt, pad], [pad + wt, pad + ht], [pad, pad + ht]])
    dst = cv2.perspectiveTransform(np.float32([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])[None],
                                   np.linalg.inv(to_box))[0]
    M = cv2.getPerspectiveTransform(src, dst)
    alpha = cv2.warpPerspective(a, M, (crop.shape[1], crop.shape[0]), flags=cv2.INTER_LINEAR)
    alpha = cv2.GaussianBlur(alpha, (0, 0), soft).astype(np.float32)[..., None] / 255.0
    # the paint carries the picture's own texture: the fine detail of the old letters, moved onto the new ones
    f = crop.astype(np.float32)
    hp = f - cv2.GaussianBlur(f, (0, 0), 2.0)
    inkhp = hp[letters]
    tex = np.zeros_like(f)
    if len(inkhp):
        rng = np.random.default_rng(0)
        ys_, xs_ = np.nonzero(alpha[..., 0] > 0.02)
        tex[ys_, xs_] = inkhp[rng.integers(0, len(inkhp), len(ys_))]
        tex = cv2.GaussianBlur(tex, (0, 0), 0.6)
    paint = color.reshape(1, 1, 3) + tex
    out = (clean * (1 - alpha) + paint * alpha).clip(0, 255).astype(np.uint8)
    changed = ((old > 0) | (alpha[..., 0] > 0.05)).astype(np.uint8) * 255
    return out, changed


def region_mask(shape, polys, grow, blur):
    m = np.zeros(shape, np.uint8)
    for p in polys:
        cv2.fillConvexPoly(m, np.asarray(p, dtype=np.float64).round().astype(np.int32), 255)
    if grow > 0:
        k = max(1, int(grow))
        m = cv2.dilate(m, np.ones((2 * k + 1, 2 * k + 1), np.uint8))
    if blur > 0:
        m = cv2.GaussianBlur(m, (0, 0), blur)
    return m


def save_png(arr, path):
    Image.fromarray(arr).save(path, compress_level=1)


def on_panel(img, quad, h, others=()):
    """Is this text line on a panel (a sign, board, screen, label, poster) rather than an open surface (a wall,
    hull, the ground)? The surface just around the line is followed outwards (blurred, so cracks and grain do not
    break it up); on a panel it stops at the panel's edges within a few letter heights, on an open surface it runs
    on past them. OTHERS: rects of all text lines - they do not count as edges (graffiti lines above and below
    would otherwise fence in a piece of wall)."""
    H, W = img.shape[:2]
    x0, y0, x1, y1 = rect_of(np.asarray(quad))
    mx, my = max(3 * h, 0.5 * (x1 - x0)), 3 * h
    cx0, cy0 = int(max(0, x0 - mx)), int(max(0, y0 - my))
    cx1, cy1 = int(min(W, x1 + mx)), int(min(H, y1 + my))
    crop = img[cy0:cy1, cx0:cx1]
    if crop.shape[0] < 8 or crop.shape[1] < 8:
        return False
    raw = cv2.cvtColor(crop.astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)
    crop = cv2.GaussianBlur(crop, (0, 0), max(1.0, h / 6))
    lab = cv2.cvtColor(crop.astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)
    box = np.zeros(crop.shape[:2], np.uint8)
    box[int(y0 - cy0):int(y1 - cy0), int(x0 - cx0):int(x1 - cx0)] = 1
    near = cv2.dilate(box, np.ones((2 * int(0.4 * h) + 3,) * 2, np.uint8)) > 0
    ring = near & ~(cv2.dilate(box, np.ones((5, 5), np.uint8)) > 0)
    if ring.sum() < 20:
        return False
    # the surface's colour: the larger brightness class of the (unblurred) ring - letters that stick out of a
    # tight box are the smaller one
    L = raw[..., 0][ring].astype(np.float32)
    thr, _ = cv2.threshold(np.clip(L * 2.55, 0, 255).astype(np.uint8).reshape(-1, 1), 0, 255,
                           cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    hi = L * 2.55 > thr
    major = hi if hi.sum() >= (~hi).sum() else ~hi
    bg = np.median(raw[ring][major], axis=0)
    same = (np.linalg.norm(lab - bg, axis=2) < 10).astype(np.uint8)
    for r_ in others:
        a0, b0 = int(max(0, r_[0] - cx0)), int(max(0, r_[1] - cy0))
        a1, b1 = int(min(crop.shape[1], r_[2] - cx0)), int(min(crop.shape[0], r_[3] - cy0))
        if a1 > a0 and b1 > b0:
            same[b0:b1, a0:a1] = 1
    n, labs = cv2.connectedComponents(same, 8)
    hit = labs[ring & (same > 0)]
    if not hit.size:
        return False
    comp = labs == np.bincount(hit, minlength=n)[1:].argmax() + 1
    sides = int(comp[0, :].any() and cy0 > 0) + int(comp[-1, :].any() and cy1 < H) + \
        int(comp[:, 0].any() and cx0 > 0) + int(comp[:, -1].any() and cx1 < W)
    return sides <= 1                       # a panel may be cut off by one edge of its frame, a wall runs on


def sign_colors(img, lines):
    """Rough colour names of the letters and of the panel, for the language model's description of a sign."""
    names = {"black": (20, 20, 20), "white": (235, 235, 235), "grey": (128, 128, 128), "red": (190, 30, 30),
             "orange": (235, 130, 30), "yellow": (235, 210, 40), "green": (40, 140, 60), "blue": (30, 60, 170), "navy": (25, 35, 80),
             "brown": (120, 80, 40), "cream": (235, 225, 190), "pink": (230, 140, 170), "purple": (110, 50, 140)}

    def name(c):
        return min(names, key=lambda k: np.linalg.norm(np.asarray(names[k]) - c))
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    fg, bg = [], []
    for l in lines:
        x0, y0, x1, y1 = [int(v) for v in rect_of(np.asarray(l["quad"]))]
        g = gray[max(0, y0):y1, max(0, x0):x1]
        c = img[max(0, y0):y1, max(0, x0):x1].reshape(-1, 3)
        if g.size < 20:
            continue
        thr, _ = cv2.threshold(g.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        d_, l_ = g.ravel() <= thr, g.ravel() > thr
        a, b = (d_, l_) if d_.sum() < l_.sum() else (l_, d_)
        fg.append(np.median(c[a], axis=0))
        bg.append(np.median(c[b], axis=0))
    if not fg:
        return {}
    return {"letters": name(np.median(fg, axis=0)), "panel": name(np.median(bg, axis=0))}


def cmd_analyze(pic, prompt, d):
    img = np.asarray(Image.open(pic).convert("RGB"))
    H, W = img.shape[:2]
    lines = read_picture(img)
    regions, report = plan(lines, targets_of(prompt), W, H)
    # Made-up text on a sign, board, screen, label or poster is not erased (an empty sign looks wrong): those lines
    # are kept for lettering - the language model writes text that fits the scene, drawn later in the old letters'
    # place, size and colour. Only stray text on open surfaces (walls, hulls, ground) is erased.
    signs, keep = [], []
    allr = [rect_of(np.asarray(l["quad"])) for l in lines]
    for r in regions:
        if r["kind"] == "erase" and any(on_panel(img, l["quad"], l["h"], allr) for l in r["lines"]):
            signs.append(r["lines"])
            report["erase"] -= 1
        else:
            keep.append(r)
    regions = keep
    for ln in report.pop("_big", []):
        if on_panel(img, ln["quad"], ln["h"], allr):
            signs.append([ln])
            report["left_big"] = [t for t in report.get("left_big", []) if t != ln["text"]]
    if not report.get("left_big"):
        report.pop("left_big", None)
    sign_out = []
    for g in signs:
        rect = rect_of(np.concatenate([np.asarray(l["quad"]) for l in g]))
        sign_out.append({"id": len(sign_out), "rect": [int(v) for v in rect],
                         "lines": [{"read": l["text"], "quad": np.asarray(l["quad"]).round(1).tolist(),
                                    "h": float(l["h"])} for l in sorted(g, key=lambda l: rect_of(l["quad"])[1])],
                         "colors": sign_colors(img, g)})
    with open(os.path.join(d, "signs.json"), "w") as f:
        json.dump({"size": [W, H], "signs": sign_out}, f)
    if sign_out:
        report["signs"] = [" / ".join(l["read"] for l in sg["lines"]) for sg in sign_out]
    # never redraw text that is already right: a misspelling must survive a second, enlarged reading
    keep = []
    for r in regions:
        if r["kind"] == "fix":
            again = reread(img, r["quad"], r["h"])
            if any(sim(t, r["target"]) >= OK_MIN for t in again):
                report["ok"].append(r["target"])
                report["fix"] = [f for f in report["fix"] if f != [r["target"], r["read"]]]
                report.setdefault("misread", []).append(r["read"])
                continue
            r["reread"] = again
        keep.append(r)
    regions = keep
    out = []
    for r in regions:
        polys = [np.asarray(w) for w in r["words"]]
        if r["kind"] == "fix":
            polys = [np.asarray(r["quad"])]
        x0, y0, w, h = crop_box(rect_of(np.concatenate(polys)), W, H)
        rw, rh = render_size(w, h)
        crop = img[y0:y0 + h, x0:x0 + w].copy()
        local = [p - [x0, y0] for p in polys]
        if r["kind"] == "fix":
            crop, core = draw_text(crop, local[0], r["target"], r["read"])
            if not core.any():
                report.setdefault("left_odd", []).append(r["read"])
                continue
        else:
            core, share, dirty = ink_mask(crop, local, r["h"])
            if not INK_MIN <= share <= INK_MAX:
                report["erase"] -= 1
                report.setdefault("left_odd", []).append(r["read"])
                continue
            # fill the strokes from the clean pixels around them; the model only adds back grain on top of this
            filled = fill_from_surroundings(crop, core, dirty)
            crop = add_grain(filled, crop, core, ~dirty)
        # feathered edges must lie OUTSIDE the strokes: a blur centred on the stroke edge lets ~20% of the old ink
        # back in (a faint ghost of every letter)
        ring = lambda px: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1))
        m = cv2.GaussianBlur(cv2.dilate(core, ring(6)), (0, 0), 2.0)
        mr = cv2.resize(m, (rw, rh), interpolation=cv2.INTER_LINEAR)
        i = len(out)
        save_png(crop, os.path.join(d, f"crop_{i}.png"))
        save_png(np.dstack([mr, mr, mr]), os.path.join(d, f"mask_{i}.png"))
        save_png(cv2.GaussianBlur(cv2.dilate(core, ring(8)), (0, 0), 2.5),
                 os.path.join(d, f"blend_{i}.png"))
        out.append({"id": i, "kind": r["kind"], "target": r.get("target"), "read": r["read"], "x": x0, "y": y0,
                    "w": w, "h": h, "rw": rw, "rh": rh, "text_h": r["h"],
                    "text_rect": rect_of(np.concatenate(local))})
    with open(os.path.join(d, "regions.json"), "w") as f:
        json.dump({"size": [W, H], "regions": out, "report": report, "lines": len(lines)}, f)
    print(json.dumps({"regions": len(out), "report": report}))


def cmd_read(d, files):
    imgs = [np.asarray(Image.open(os.path.join(d, f)).convert("RGB")) for f in files]
    res = {"_sizes": {f: [int(a.shape[1]), int(a.shape[0])] for f, a in zip(files, imgs)}}
    for f, lines in zip(files, ocr_lines(imgs)):
        res[f] = [{"text": l["text"], "obj": l["obj"], "h": l["h"], "rect": rect_of(l["quad"])} for l in lines]
    print(json.dumps(res))


def cmd_verify(d, pairs):
    """For each [region, file]: the text OCR finds in the file, and the colour change (CIE76 delta E, mean and 95th
    percentile) between the file and crop_<region> where mask_<region> is set - how much the repaint invented."""
    pairs = json.loads(pairs)
    imgs, meta = [], []
    for rid, f in pairs:
        p = np.asarray(Image.open(os.path.join(d, f)).convert("RGB"))
        c = np.asarray(Image.open(os.path.join(d, f"crop_{rid}.png")).convert("RGB"))
        if p.shape != c.shape:
            p = cv2.resize(p, (c.shape[1], c.shape[0]), interpolation=cv2.INTER_AREA)
        m = np.asarray(Image.open(os.path.join(d, f"mask_{rid}.png")).convert("L"))
        m = cv2.resize(m, (c.shape[1], c.shape[0]), interpolation=cv2.INTER_LINEAR) > 127
        lab = lambda a: cv2.cvtColor(a.astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)
        de = np.linalg.norm(lab(p) - lab(c), axis=2)[m] if m.any() else np.zeros(1)
        imgs.append(p)
        meta.append((str(rid), f, float(de.mean()), float(np.percentile(de, 95))))
    res = {}
    for (rid, f, mean, p95), lines in zip(meta, ocr_lines(imgs)):
        res[f] = {"region": rid, "de": round(mean, 2), "de95": round(p95, 2),
                  "lines": [{"text": l["text"], "obj": l["obj"], "h": l["h"], "rect": rect_of(l["quad"])}
                            for l in lines]}
    print(json.dumps(res))


def cmd_compose(pic, d, accept, out):
    img = np.asarray(Image.open(pic).convert("RGB")).astype(np.float32)
    regions = {r["id"]: r for r in json.load(open(os.path.join(d, "regions.json")))["regions"]}
    for rid, patch in json.loads(accept):
        r = regions[int(rid)]
        p = np.asarray(Image.open(os.path.join(d, patch)).convert("RGB")).astype(np.float32)
        if p.shape[:2] != (r["h"], r["w"]):
            p = cv2.resize(p, (r["w"], r["h"]), interpolation=cv2.INTER_LANCZOS4)
        a = np.asarray(Image.open(os.path.join(d, f"blend_{rid}.png")).convert("L")).astype(np.float32)[..., None] / 255
        y, x = r["y"], r["x"]
        img[y:y + r["h"], x:x + r["w"]] = img[y:y + r["h"], x:x + r["w"]] * (1 - a) + p * a
    Image.fromarray(img.clip(0, 255).astype(np.uint8)).save(out, compress_level=4)


def cmd_letter(pic, signs_file, texts, out):
    """Draw the language model's text on the signs: TEXTS = JSON {sign id: [line, ...]}. Each line replaces the old
    letters of its line in place, size, slant and colour; then the picture is read again and a line that does not
    read as what was written is put back as it was. Prints JSON {sign id: [[line, read back, ok], ...]}."""
    img = np.asarray(Image.open(pic).convert("RGB"))
    H, W = img.shape[:2]
    signs = {str(sg["id"]): sg for sg in json.load(open(signs_file))["signs"]}
    texts = json.loads(texts)
    res, work = {}, img.copy()
    done = []
    for sid, lines in texts.items():
        sg = signs.get(str(sid))
        if not sg or not isinstance(lines, list):
            continue
        for ln, t in zip(sg["lines"], lines):
            t = " ".join(str(t).split())[:60]
            if not t:
                continue
            q = np.asarray(ln["quad"], dtype=np.float32)
            c_ = q.mean(0)
            q = (c_ + (q - c_) * [1.04, 1.12]).astype(np.float32)   # boxes can clip letter tops and bottoms
            x0, y0, x1, y1 = rect_of(q)
            pad = int(2 * ln["h"] + 8)
            cx0, cy0 = int(max(0, x0 - pad)), int(max(0, y0 - pad))
            cx1, cy1 = int(min(W, x1 + pad)), int(min(H, y1 + pad))
            crop = work[cy0:cy1, cx0:cx1].copy()
            new, changed = draw_text(crop, q - [cx0, cy0], t, None, whole=True)
            if not changed.any():
                res.setdefault(str(sid), []).append([t, "", False])
                continue
            a = cv2.GaussianBlur(cv2.dilate(changed, np.ones((3, 3), np.uint8)), (0, 0), 1.0)
            a = (a.astype(np.float32) / 255.0)[..., None]
            before = work[cy0:cy1, cx0:cx1].copy()
            work[cy0:cy1, cx0:cx1] = (before * (1 - a) + new * a).clip(0, 255).astype(np.uint8)
            done.append((str(sid), t, (cx0, cy0, cx1, cy1), before, q, ln["h"]))
    # read every drawn line again, enlarged; put back the ones that do not read right
    for sid, t, (cx0, cy0, cx1, cy1), before, q, h in reversed(done):   # newest first: put-backs nest right
        again = reread(work, q, h)
        ok = any(sim(a_, t) >= 85 for a_ in again) or sim(" ".join(again), t) >= 85
        if not ok:
            work[cy0:cy1, cx0:cx1] = before
        res.setdefault(sid, []).append([t, " / ".join(again), bool(ok)])
    Image.fromarray(work).save(out, compress_level=4)
    print(json.dumps({k: v[::-1] for k, v in res.items()}))


# ---- face pass: small faces (a crowd, people in the distance) come out smeared, because each gets only a few
# latent cells. Each one is cut out, enlarged so the face fills the model's view, lightly regenerated, and put
# back - but only if the face detector then finds a clearer face in the same place.
YUNET = "/opt/yunet/yunet.onnx"
FACE_MIN, FACE_MAX = 20, 256       # face widths (px) that are repaired; bigger faces already come out well
FACE_RENDER = 1024


def detect_faces(img, thr=0.6):
    """YuNet on overlapping 1024 px tiles at full resolution (it finds faces of about 10-300 px), plus the picture
    shrunk to 1/4 for big faces. Returns [(x, y, w, h, score, landmarks 5x2)] after removing duplicates."""
    det = cv2.FaceDetectorYN.create(YUNET, "", (320, 320), thr, 0.3, 5000)
    bgr = np.ascontiguousarray(img[..., ::-1])
    H, W = img.shape[:2]
    found = []

    def run(a, s, ox, oy):
        det.setInputSize((a.shape[1], a.shape[0]))
        _, r = det.detect(a)
        for row in (r if r is not None else []):
            found.append((row[0] / s + ox, row[1] / s + oy, row[2] / s, row[3] / s, float(row[14]),
                          row[4:14].reshape(5, 2) / s + [ox, oy]))
    T, O = 1024, 160
    for y in range(0, max(1, H - O), T - O):
        for x in range(0, max(1, W - O), T - O):
            run(np.ascontiguousarray(bgr[y:y + T, x:x + T]), 1.0, x, y)
    sm = cv2.resize(bgr, (max(1, W // 4), max(1, H // 4)), interpolation=cv2.INTER_AREA)
    run(sm, 0.25, 0, 0)
    found.sort(key=lambda f: -f[4])
    keep = []
    for f in found:
        r = (f[0], f[1], f[0] + f[2], f[1] + f[3])
        if any(overlap(r, (k[0], k[1], k[0] + k[2], k[1] + k[3])) > 0.3 for k in keep):
            continue
        keep.append(f)
    return keep


def face_score_at(img, box):
    """The detector's best score for a face overlapping BOX in IMG (a crop), enlarged so the face is ~160 px."""
    x, y, w, h = box
    s = float(np.clip(160.0 / max(8.0, w), 1.0, 8.0))
    a = cv2.resize(np.ascontiguousarray(img[..., ::-1]), None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
    det = cv2.FaceDetectorYN.create(YUNET, "", (a.shape[1], a.shape[0]), 0.3, 0.3, 50)
    _, r = det.detect(a)
    best = 0.0
    for row in (r if r is not None else []):
        rb = (row[0] / s, row[1] / s, (row[0] + row[2]) / s, (row[1] + row[3]) / s)
        if overlap(rb, (x, y, x + w, y + h)) > 0.4:
            best = max(best, float(row[14]))
    return best


def cmd_faces(pic, d):
    """Find the faces to repair; write crop_i / mask_i / blend_i and regions.json (same layout as the text check,
    so the client renders and composes them the same way)."""
    img = np.asarray(Image.open(pic).convert("RGB"))
    H, W = img.shape[:2]
    faces = detect_faces(img)
    out, skipped = [], []
    for (fx, fy, fw, fh, sc, lm) in faces:
        if not FACE_MIN <= fw <= FACE_MAX:
            skipped.append(int(fw))
            continue
        # Only clear, mostly frontal faces: a "face" the detector half-believes (a hand, the back of a head) or a
        # profile would be painted into a frontal face. Eyes apart, nose between them, high enough score.
        le, re_, no = lm[0], lm[1], lm[2]
        ed = float(np.linalg.norm(re_ - le)) / fw
        nx = (no[0] - min(le[0], re_[0])) / max(1.0, abs(re_[0] - le[0]))
        if sc < 0.75 or ed < 0.18 or not -0.2 <= nx <= 1.2:
            skipped.append(f"{int(fw)}?")
            continue
        side = int(max(fw, fh) * 2.2)
        cx, cy = fx + fw / 2, fy + fh * 0.45
        x0, y0 = int(max(0, min(W - side, cx - side / 2))), int(max(0, min(H - side, cy - side / 2)))
        side = min(side, W - x0, H - y0)
        if side < 16:
            continue
        crop = img[y0:y0 + side, x0:x0 + side].copy()
        lx, ly = fx - x0, fy - y0
        m = np.zeros((side, side), np.uint8)
        cv2.ellipse(m, (int(lx + fw / 2), int(ly + fh / 2)), (int(fw * 0.62), int(fh * 0.72)), 0, 0, 360, 255, -1)
        soft = cv2.GaussianBlur(m, (0, 0), max(1.0, fw * 0.06))
        rs = FACE_RENDER if side * 2 < FACE_RENDER else min(2048, int(round(side * 2 / 32)) * 32)
        mr = cv2.resize(soft, (rs, rs), interpolation=cv2.INTER_LINEAR)
        blend = cv2.GaussianBlur(cv2.erode(m, np.ones((3, 3), np.uint8)), (0, 0), max(1.0, fw * 0.08))
        i = len(out)
        save_png(crop, os.path.join(d, f"crop_{i}.png"))
        save_png(np.dstack([mr, mr, mr]), os.path.join(d, f"mask_{i}.png"))
        save_png(blend, os.path.join(d, f"blend_{i}.png"))
        out.append({"id": i, "kind": "face", "read": f"face {int(fw)} px", "x": x0, "y": y0, "w": side, "h": side,
                    "rw": rs, "rh": rs, "face": [float(lx), float(ly), float(fw), float(fh)], "score": round(sc, 3)})
    with open(os.path.join(d, "regions.json"), "w") as f:
        json.dump({"size": [W, H], "regions": out, "report": {"faces": len(faces), "repairing": len(out),
                                                              "left": skipped}}, f)
    print(json.dumps({"faces": len(faces), "repairing": len(out), "left_sizes": skipped}))


def cmd_faceverify(d, pairs):
    """For each [region, file]: the detector's score for the face in the repaired patch and in the original crop."""
    regions = {str(r["id"]): r for r in json.load(open(os.path.join(d, "regions.json")))["regions"]}
    res = {}
    for rid, f in json.loads(pairs):
        r = regions[str(rid)]
        p = np.asarray(Image.open(os.path.join(d, f)).convert("RGB"))
        if p.shape[:2] != (r["h"], r["w"]):
            p = cv2.resize(p, (r["w"], r["h"]), interpolation=cv2.INTER_AREA)
        c = np.asarray(Image.open(os.path.join(d, f"crop_{rid}.png")).convert("RGB"))
        res[f] = {"region": str(rid), "new": round(face_score_at(p, r["face"]), 3),
                  "old": round(face_score_at(c, r["face"]), 3)}
    print(json.dumps(res))


def cmd_signsheet(pic, signs_file, out):
    """A preview for the language model: the picture at most 1536 px, each sign boxed in red and numbered."""
    img = Image.open(pic).convert("RGB")
    s_ = min(1.0, 1536 / max(img.size))
    img = img.resize((max(1, int(img.width * s_)), max(1, int(img.height * s_))), Image.LANCZOS)
    dr = ImageDraw.Draw(img)
    font = fit_font("88", 60, 28)
    for sg in json.load(open(signs_file))["signs"]:
        x0, y0, x1, y1 = [v * s_ for v in sg["rect"]]
        dr.rectangle((x0 - 4, y0 - 4, x1 + 4, y1 + 4), outline=(255, 0, 0), width=3)
        lab = str(sg["id"] + 1)
        tx, ty = x0 - 4, max(0, y0 - 34)
        b = dr.textbbox((tx, ty), lab, font=font)
        dr.rectangle((b[0] - 3, b[1] - 3, b[2] + 3, b[3] + 3), fill=(255, 0, 0))
        dr.text((tx, ty), lab, font=font, fill=(255, 255, 255))
    img.save(out, quality=88)


# ---- helpers for the review (GLM) and polish (edit model) stages
def cmd_sheet(out, files):
    """Contact sheet of candidate pictures, numbered 1..n, for the language model to choose from (max 1600 px)."""
    ims = [Image.open(f).convert("RGB") for f in files]
    n = len(ims)
    cols = 2 if n > 1 else 1
    rows = (n + cols - 1) // cols
    cw = 1600 // cols
    ch = int(cw * ims[0].height / ims[0].width)
    sheet = Image.new("RGB", (cw * cols, ch * rows), (255, 255, 255))
    dr = ImageDraw.Draw(sheet)
    font = fit_font("88", 70, 34)
    for i, im in enumerate(ims):
        x, y = (i % cols) * cw, (i // cols) * ch
        sheet.paste(im.resize((cw - 6, ch - 6), Image.LANCZOS), (x + 3, y + 3))
        dr.rectangle((x + 3, y + 3, x + 50, y + 46), fill=(255, 0, 0))
        dr.text((x + 12, y + 6), str(i + 1), font=font, fill=(255, 255, 255))
    sheet.save(out, quality=90)


def cmd_tiles(pic, d, n):
    """Cut PIC into an n x n grid of overlapping tiles (each about 1/n of the picture plus 12% overlap), saved as
    tile_i.jpg at up to 1280 px, and tiles.json with each tile's box - for close inspection by the language model."""
    img = Image.open(pic).convert("RGB")
    W, H = img.size
    n = int(n)
    tw, th = W / n, H / n
    ox, oy = tw * 0.12, th * 0.12
    tiles = []
    for r in range(n):
        for c in range(n):
            x0, y0 = int(max(0, c * tw - ox)), int(max(0, r * th - oy))
            x1, y1 = int(min(W, (c + 1) * tw + ox)), int(min(H, (r + 1) * th + oy))
            t = img.crop((x0, y0, x1, y1))
            s = min(1.0, 1280 / max(t.size))
            if s < 1:
                t = t.resize((int(t.width * s), int(t.height * s)), Image.LANCZOS)
            i = len(tiles)
            t.save(os.path.join(d, f"tile_{i}.jpg"), quality=92)
            tiles.append({"id": i, "box": [x0, y0, x1, y1], "row": r, "col": c})
    with open(os.path.join(d, "tiles.json"), "w") as f:
        json.dump({"size": [W, H], "tiles": tiles}, f)
    print(json.dumps({"tiles": len(tiles)}))


def cmd_editregions(pic, d, spec):
    """Write crop_i / blend_i and regions.json for edits of arbitrary boxes. SPEC = JSON list of
    {"box": [x0, y0, x1, y1], "shape": "rect" | "ellipse", "kind": ..., "read": ..., "res": edit resolution}.
    Each crop is the box with context around it (2x its size, at least 256 px, square-ish), clipped to the picture;
    the blend mask is the box (slightly grown) with soft edges, so only the box changes."""
    img = np.asarray(Image.open(pic).convert("RGB"))
    H, W = img.shape[:2]
    out = []
    for item in json.loads(spec):
        x0, y0, x1, y1 = [float(v) for v in item["box"]]
        bw, bh = max(4.0, x1 - x0), max(4.0, y1 - y0)
        side = max(256.0, 2.0 * max(bw, bh))
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        cw, ch = min(W, int(max(side, bw * 1.5))), min(H, int(max(side, bh * 1.5)))
        X0 = int(max(0, min(W - cw, cx - cw / 2)))
        Y0 = int(max(0, min(H - ch, cy - ch / 2)))
        crop = img[Y0:Y0 + ch, X0:X0 + cw].copy()
        m = np.zeros((ch, cw), np.uint8)
        g = 0.08 * max(bw, bh) + 4
        bx0, by0, bx1, by1 = x0 - X0 - g, y0 - Y0 - g, x1 - X0 + g, y1 - Y0 + g
        if item.get("shape") == "ellipse":
            cv2.ellipse(m, (int((bx0 + bx1) / 2), int((by0 + by1) / 2)), (int((bx1 - bx0) / 2), int((by1 - by0) / 2)),
                        0, 0, 360, 255, -1)
        else:
            m[int(max(0, by0)):int(min(ch, by1)), int(max(0, bx0)):int(min(cw, bx1))] = 255
        blend = cv2.GaussianBlur(m, (0, 0), max(1.5, 0.05 * max(bw, bh)))
        i = len(out)
        save_png(crop, os.path.join(d, f"crop_{i}.png"))
        save_png(blend, os.path.join(d, f"blend_{i}.png"))
        out.append({"id": i, "kind": item.get("kind", "edit"), "read": item.get("read", ""), "x": X0, "y": Y0,
                    "w": cw, "h": ch, "res": int(item.get("res", 1024)), "box": [x0, y0, x1, y1]})
    with open(os.path.join(d, "regions.json"), "w") as f:
        json.dump({"size": [W, H], "regions": out}, f)
    print(json.dumps({"regions": len(out)}))


def cmd_selftest():
    canvas = Image.new("RGB", (900, 200), (235, 230, 220))
    ImageDraw.Draw(canvas).text((40, 50), "HARBOUR CAFE", font=fit_font("HARBOUR CAFE", 820, 110), fill=(30, 40, 90))
    lines = ocr_lines([np.asarray(canvas)])[0]
    got = " / ".join(l["text"] for l in lines)
    print(f"read: {got!r}")
    # docTR may return one sign as several lines ("HARBOUR" / "CAFE"); the planner matches each line against runs of
    # the requested words, so the test is what the planner makes of it: everything correct, nothing to fix or erase.
    regions, report = plan(lines, ["HARBOUR CAFE"], canvas.width, canvas.height)
    whole = sim(" ".join(l["text"] for l in lines), "HARBOUR CAFE") >= OK_MIN
    ok = whole and not regions and report["ok"]
    print(f"plan: correct {report['ok']}, fix {report['fix']}, erase {report['erase']}")
    print("OCR selftest:", "OK" if ok else "FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["analyze"] and len(a) == 4:
        cmd_analyze(a[1], a[2], a[3])
    elif a[:1] == ["read"] and len(a) >= 3:
        cmd_read(a[1], a[2:])
    elif a[:1] == ["verify"] and len(a) == 3:
        cmd_verify(a[1], a[2])
    elif a[:1] == ["sheet"] and len(a) >= 3:
        cmd_sheet(a[1], a[2:])
    elif a[:1] == ["tiles"] and len(a) == 4:
        cmd_tiles(a[1], a[2], a[3])
    elif a[:1] == ["editregions"] and len(a) == 4:
        cmd_editregions(a[1], a[2], a[3])
    elif a[:1] == ["signsheet"] and len(a) == 4:
        cmd_signsheet(a[1], a[2], a[3])
    elif a[:1] == ["faces"] and len(a) == 3:
        cmd_faces(a[1], a[2])
    elif a[:1] == ["faceverify"] and len(a) == 3:
        cmd_faceverify(a[1], a[2])
    elif a[:1] == ["letter"] and len(a) == 5:
        cmd_letter(a[1], a[2], a[3], a[4])
    elif a[:1] == ["compose"] and len(a) == 5:
        cmd_compose(a[1], a[2], a[3], a[4])
    elif a[:1] == ["selftest"]:
        cmd_selftest()
    else:
        sys.exit(__doc__)
