"""Real masked-edit render (feature C) in the h3img workbench: t2i picture -> painted mask -> masked_edit_graph ->
pixel diff. Pass = nothing changes outside the (grown + feathered) mask, something changes inside it."""
import json, os, socket, sys, shutil, time
sys.path.insert(0, "/work/titan-browser/files")
import h3img_client as hc
import numpy as np
from PIL import Image, ImageDraw

def tcp_connect(self):                      # the workbench ComfyUI listens on TCP, not on titan's socket bridge
    self.sock = socket.create_connection(("127.0.0.1", 8188), self.timeout)
hc.Unix.connect = tcp_connect
SOCK, OUT, INP = "x", "/work/.gpu-home/comfy/out", "/work/.gpu-home/comfy/in"
EV = sys.argv[1]; os.makedirs(EV, exist_ok=True)
log = open(os.path.join(EV, "masktest.txt"), "w")
def say(*a):
    s = " ".join(str(x) for x in a); print(s); log.write(s + "\n"); log.flush()

W = H = 1024
if os.environ.get("SRC"):
    src = os.environ["SRC"]; say("reusing", src)
else:
  src, ex, wall = hc.run(SOCK, OUT, hc.qwen_t2i_graph("a quiet lake at sunrise, wooden pier, pine forest, clear sky, photo",
                                                      W, H, seed=7, steps=None, pe=False))
  say(f"t2i: {src} exec {ex:.1f}s wall {wall:.1f}s")
shutil.copy(src, os.path.join(INP, "orig.png")); shutil.copy(src, os.path.join(EV, "01-original.png"))
m = Image.new("RGB", (W, H), "black"); ImageDraw.Draw(m).rectangle([560, 120, 900, 420], fill="red")  # painter = red strokes
m.save(os.path.join(INP, "mask.png")); m.save(os.path.join(EV, "02-mask.png"))
r = {"w": W, "h": H, "res": 1024}
box = None
if os.environ.get("CROP") == "1":                      # like h3vid: bounding box of the red paint -> mask_box
    ma = np.asarray(m)[:, :, 0] > 127; ys, xs = np.nonzero(ma)
    box = hc.mask_box((xs.min(), ys.min(), xs.max(), ys.max()), W, H, W, H)
    say("crop box", box)
g = hc.masked_edit_graph("orig.png", "mask.png", os.environ.get("INSTR", "add a large red hot-air balloon in the sky"), r, seed=int(os.environ.get("SEED", "11")), box=box)
out, ex, wall = hc.run(SOCK, OUT, g)
say(f"masked edit: {out} exec {ex:.1f}s wall {wall:.1f}s")
shutil.copy(out, os.path.join(EV, "03-edited.png"))
# reference for "outside": the original as the graph sees it (ImageScale lanczos to the same size)
a = np.asarray(Image.open(src).convert("RGB")).astype(int); b = np.asarray(Image.open(out).convert("RGB")).astype(int)
d = np.abs(a - b).max(axis=2)
mask = np.zeros((H, W), bool); mask[120:421, 560:901] = True
margin = 8 + 2 * 12 + 4                     # grow 8 px + feather blur reach (radius 12, both sides) + rounding
near = np.zeros_like(mask); near[max(0,120-margin):421+margin, max(0,560-margin):901+margin] = True
outside = ~near
say(f"outside mask (> {margin}px away): pixels changed {int((d[outside] > 0).sum())} of {int(outside.sum())}, max diff {int(d[outside].max())}")
say(f"inside mask: mean diff {d[mask].mean():.1f}, pixels changed >16: {100*(d[mask] > 16).mean():.1f}%")
say(f"feather band: max diff {int(d[near & ~mask].max())}")
vis = (np.clip(d * 4, 0, 255)).astype(np.uint8); Image.fromarray(vis).save(os.path.join(EV, "04-diff-x4.png"))
ok = (d[outside] == 0).all() and (d[mask] > 16).mean() > 0.05
say("RESULT:", "PASS" if ok else "FAIL")
