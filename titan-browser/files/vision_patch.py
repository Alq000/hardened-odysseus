#!/usr/bin/env python3
"""vision_patch.py IN_model.py OUT_model.py - make the GLM-5.3 multimodal wrapper load its vision tower from the
original BF16 weights (a side file named by GLM53_VISION_WEIGHTS) instead of the EXL3 checkpoint's quantized copy,
which this vLLM build cannot load. The text model's weights are untouched."""
import sys

src, dst = sys.argv[1], sys.argv[2]
t = open(src, encoding="utf-8").read()
MARK = "# titan: vision tower from the original BF16 weights"
anchor = ("    def get_encoder_cudagraph_config(self):\n"
          "        # This vision tower does not produce the absolute position embedding\n")
if MARK not in t:
    if t.count(anchor) != 1:
        sys.exit("vision_patch: the GLM-5.3 model file changed upstream (anchor not found once)")
    add = (
        "    def load_weights(self, weights):  " + MARK + "\n"
        "        import os\n"
        "        side = os.environ.get(\"GLM53_VISION_WEIGHTS\")\n"
        "        if side:\n"
        "            from safetensors import safe_open\n"
        "\n"
        "            def _titan_weights(it=weights):\n"
        "                for name, tensor in it:\n"
        "                    if not name.startswith((\"model.visual.\", \"visual.\")):\n"
        "                        yield name, tensor\n"
        "                with safe_open(side, framework=\"pt\") as f:\n"
        "                    for name in f.keys():\n"
        "                        yield name, f.get_tensor(name)\n"
        "            weights = _titan_weights()\n"
        "        return super().load_weights(weights)\n\n")
    t = t.replace(anchor, add + anchor)
open(dst, "w", encoding="utf-8").write(t)
print("vision_patch: ok")
