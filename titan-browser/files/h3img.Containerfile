# h3img: ComfyUI (pinned commit, cloned by 'h3img build') for MiniMax-H3-Image on one RTX 3090.
# Build context = the ComfyUI checkout. Network is used only while building; the server runs with none.
FROM docker.io/library/python:3.12-slim

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# ComfyUI's README: "Nvidia: Make sure you are on pytorch cu130 or higher." (titan's driver already runs CUDA 13
# for glm53). From PyTorch's own index.
RUN pip install --index-url https://download.pytorch.org/whl/cu130 torch torchvision

# ComfyUI's own requirement list (comfy-kitchen 0.2.42 = the INT8 kernels, Apache-2.0; torch is already satisfied)
COPY requirements.txt /opt/ComfyUI/requirements.txt
RUN pip install -r /opt/ComfyUI/requirements.txt

# Triton (used by PyTorch and the INT8 kernels) compiles a small C helper the first time it touches the GPU,
# so it needs a C compiler and libc headers inside the image. (Placed after the pip layers to keep them cached.)
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev \
 && rm -rf /var/lib/apt/lists/* \
 && python -c "import os, sysconfig; assert os.path.exists(os.path.join(sysconfig.get_paths()['include'], 'Python.h'))" \
 && gcc --version | head -1

# Text check (h3text.py): docTR OCR (Apache-2.0, pinned), a font to draw text with, and an English word list (real
# words nobody asked for are kept, only gibberish is removed). OpenCV needs libGL. The OCR models are downloaded
# here, at build time, with EXACTLY the arguments h3text.py uses (crooked text also needs the two orientation models),
# checked by docTR against their SHA-256 prefixes, then loaded again with the network blocked to prove nothing is
# missing: the containers run without network.
ENV DOCTR_CACHE_DIR=/opt/doctr TORCH_HOME=/opt/torch-cache
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core wamerican libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/* \
 && pip install "python-doctr==1.2.0" \
 && python -c "from doctr.models import ocr_predictor; ocr_predictor('fast_base', 'parseq', pretrained=True, assume_straight_pages=False)" \
 && HTTP_PROXY=http://127.0.0.1:9 HTTPS_PROXY=http://127.0.0.1:9 http_proxy=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9 \
    python -c "from doctr.models import ocr_predictor; ocr_predictor('fast_base', 'parseq', pretrained=True, assume_straight_pages=False); print('docTR models all present offline')" \
 && test -s /usr/share/dict/words && test -s /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf

# Face pass (h3text.py faces): YuNet face detector (MIT licence, OpenCV model zoo), pinned to a commit and checked
# against the SHA-256 that git LFS records for it; then loaded once to prove OpenCV can run it.
RUN mkdir -p /opt/yunet && python -c "import hashlib, urllib.request; \
url = 'https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_detection_yunet/face_detection_yunet_2023mar.onnx'; \
data = urllib.request.urlopen(url, timeout=120).read(); h = hashlib.sha256(data).hexdigest(); \
assert h == '8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4', h; \
open('/opt/yunet/yunet.onnx', 'wb').write(data)" \
 && python -c "import cv2, numpy as np; \
d = cv2.FaceDetectorYN.create('/opt/yunet/yunet.onnx', '', (320, 320), 0.6, 0.3, 5000); \
d.detect(np.zeros((320, 320, 3), np.uint8)); print('YuNet ok, OpenCV', cv2.__version__)"

# Video (h3vid_tool.py): the FFmpeg command-line tools (Debian's package) for converting, cutting and joining videos,
# and ONNX Runtime (MIT, pinned) on the CPU for the LVFace face-identity model. Loaded once to prove they work.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/* \
 && pip install "onnxruntime==1.26.0" \
 && ffmpeg -hide_banner -version | head -1 \
 && python -c "import onnxruntime, av; print('onnxruntime', onnxruntime.__version__, 'PyAV', av.__version__)"

COPY . /opt/ComfyUI
# The H3 swap custom nodes (openjutsu's pipeline), exported by 'h3img build' from reviewed, pinned commits (see
# NODE_PACKS in h3img and custom_nodes/PINNED.txt). They need nothing beyond ComfyUI's own requirements (av, kornia,
# scipy, opencv from above) and the system ffmpeg; the server loads only these and has no network.
COPY --from=nodes . /opt/ComfyUI/custom_nodes.titan/
# MatAnyone 2 (video matting): its python package at a pinned commit (exported by 'h3img build'), plus the two
# libraries its inference code imports that ComfyUI does not already bring; checked to import with no network
COPY --from=ma2 . /opt/matanyone2/
RUN pip install "omegaconf==2.3.0" "imageio==2.37.0" \
 && HTTP_PROXY=http://127.0.0.1:9 HTTPS_PROXY=http://127.0.0.1:9 python -I -c "import sys; sys.path.insert(0, '/opt/matanyone2'); from matanyone2.model.matanyone2 import MatAnyone2; from matanyone2.inference.inference_core import InferenceCore; print('MatAnyone 2 code ok')"
RUN rm -rf /opt/ComfyUI/.git /opt/ComfyUI/custom_nodes \
 && mv /opt/ComfyUI/custom_nodes.titan /opt/ComfyUI/custom_nodes \
 && python -c "import kornia, scipy, av, cv2; print('custom-node deps ok')" \
 && python -c "import triton, torch, comfy_kitchen; assert torch.version.cuda and torch.version.cuda.startswith('13'), torch.version.cuda; print('torch', torch.__version__, 'cuda', torch.version.cuda)" \
 && pip freeze > /opt/ComfyUI/h3img-freeze.txt

WORKDIR /opt/ComfyUI
ENTRYPOINT ["python", "main.py"]
