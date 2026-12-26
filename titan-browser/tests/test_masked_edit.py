"""Masked picture edit: ws_edit_picture(mask=...) -> picedit job with a mask -> h3img_client.masked_edit_graph.
No containers or GPUs. Run:  python3 -m pytest -q /work/titan-browser/tests/test_masked_edit.py"""
import importlib.util, json, os, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(os.path.dirname(HERE), "files")


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(FILES, file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("WS_WORK", str(tmp_path / "work"))
    monkeypatch.setenv("WS_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("WS_SHOW", str(tmp_path / "show"))
    monkeypatch.setenv("WS_PODMAN", os.path.join(HERE, "fake_podman.py"))
    monkeypatch.setattr(sys, "argv", ["ws_mcp.py", str(tmp_path / "ws.sock")])
    m = load("ws_mcp_mask", "ws_mcp.py")
    env = m.env_id("chat-A")
    work = tmp_path / "work" / env
    work.mkdir(parents=True)
    (work / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (work / "mask.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    asked = []
    monkeypatch.setattr(m, "auto_running", lambda: True)
    monkeypatch.setattr(m, "gate_ask", lambda s, summary, tool="": (asked.append(summary), (True, "", 0.0))[1])
    monkeypatch.setattr(m, "H3", str(tmp_path / "h3"))
    monkeypatch.setattr(m, "JOBS", str(tmp_path / "jobs"))
    return m, tmp_path, work, env, asked


def edit(m, **a):
    return m.call("ws_edit_picture", {"_odysseus_session_id": "chat-A", **a})


def queued(tmp):
    [f] = list((tmp / "h3" / "queue").glob("*.json"))
    return json.load(open(f))


def test_mask_goes_into_the_job_and_the_approval(ws):
    m, tmp, work, env, asked = ws
    text, failed = edit(m, picture="/work/photo.png", instruction="make the sky stormy", mask="/work/mask.png")
    assert not failed, text
    job = queued(tmp)
    assert job["vjob"] == "picedit" and job["mask"] == str(work / "mask.png")
    assert job["source"] == str(work / "photo.png")
    assert "inside the mask /work/mask.png" in asked[0]


def test_without_mask_unchanged(ws):
    m, tmp, _, _, asked = ws
    text, failed = edit(m, picture="/work/photo.png", instruction="cartoon pirate")
    assert not failed, text
    assert "mask" not in queued(tmp) and "inside the mask" not in asked[0]


@pytest.mark.parametrize("bad", ["/work/nope.png", "/work/../../etc/passwd", "/etc/hostname", "/work/notes.txt"])
def test_bad_mask_refused_before_asking(ws, bad):
    m, tmp, work, _, asked = ws
    (work / "notes.txt").write_text("x")
    text, failed = edit(m, picture="/work/photo.png", instruction="x", mask=bad)
    assert failed and not asked and not (tmp / "h3" / "queue").exists(), text


def test_schema_offers_mask():
    src = open(os.path.join(FILES, "ws_mcp.py")).read()
    i = src.index('{"name": "ws_edit_picture"')
    assert '"mask"' in src[i:i + 1600] and '"required": ["picture", "instruction"]' in src[i:i + 1600]


# ---- the ComfyUI graph
COMFY_INPUTS = {   # input names of these core nodes in ComfyUI v0.47.3 (e99239bf; nodes.py, comfy_extras/nodes_mask.py,
    # comfy_extras/nodes_post_processing.py), checked by reading the pinned source
    "ImageScale": {"image", "upscale_method", "width", "height", "crop"},
    "LoadImageMask": {"image", "channel"},
    "GrowMask": {"mask", "expand", "tapered_corners"},
    "MaskToImage": {"mask"},
    "ImageBlur": {"image", "blur_radius", "sigma"},
    "ImageToMask": {"image", "channel"},
    "ImageCompositeMasked": {"destination", "source", "x", "y", "resize_source", "mask"},
}


def graph(**kw):
    c = load("h3img_client_mask", "h3img_client.py")
    return c, c.masked_edit_graph("pic.png", "mask.png", "stormy sky", {"w": 1024, "h": 768, "res": 1536}, 7,
                                  split=False, **kw)


def test_graph_composites_edit_over_original_inside_mask():
    c, g = graph()
    plain = c.qwen_edit_graph("pic.png", "stormy sky", {"w": 1024, "h": 768, "res": 1536}, 7, split=False)
    for k, v in plain.items():                                   # the normal edit is still all there
        if k != "12":
            assert g[k] == v
    comp = g["37"]["inputs"]
    assert comp["destination"] == ["30", 0] and comp["source"] == ["24", 0] and comp["mask"] == ["36", 0]
    assert g["30"]["inputs"]["image"] == ["20", 0]               # the original, at the output size
    assert (g["30"]["inputs"]["width"], g["30"]["inputs"]["height"]) == (1024, 768)
    assert (g["34"]["inputs"]["width"], g["34"]["inputs"]["height"]) == (1024, 768)
    assert g["31"]["inputs"] == {"image": "mask.png", "channel": "red"}
    assert g["12"]["inputs"]["images"] == ["37", 0]


def test_every_link_resolves_and_inputs_exist():
    _, g = graph()
    for nid, node in g.items():
        for name, v in node["inputs"].items():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                assert v[0] in g, f"{nid}.{name} -> missing node {v[0]}"
        known = COMFY_INPUTS.get(node["class_type"])
        if known is not None and nid in {"30", "31", "32", "33", "34", "35", "36", "37"}:
            assert set(node["inputs"]) == known, (nid, node["class_type"])


def test_feather_limits_follow_comfyui():
    _, g = graph(feather=100)
    b = g["35"]["inputs"]
    assert b["blur_radius"] == 31 and b["sigma"] == 10.0          # ImageBlur: radius 1..31, sigma 0.1..10
    _, g = graph(feather=0)
    assert "35" not in g and g["36"]["inputs"]["image"] == ["34", 0]


# ---- painted picture + mask arriving through the inbox (Odysseus patch 45 writes <id>.image + <id>.json)
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


def drop(m, tmp, name, data=PNG, session="chat-A", ext=".image"):
    import uuid
    inbox = tmp / "inbox"
    inbox.mkdir(exist_ok=True)
    rid = uuid.uuid4().hex
    (inbox / (rid + ext)).write_bytes(data)
    (inbox / (rid + ".json")).write_text(json.dumps({"session": session, "name": name}))
    return inbox, rid


def test_inbox_png_lands_in_uploads(ws, monkeypatch):
    m, tmp, work, env, _ = ws
    monkeypatch.setattr(m, "INBOX", str(tmp / "inbox"))
    inbox, rid = drop(m, tmp, "titan-edit-a1b2-mask.png")
    m.take_uploads()
    assert (work / "uploads" / "titan-edit-a1b2-mask.png").read_bytes() == PNG
    assert not list(inbox.iterdir())


@pytest.mark.parametrize("name,data", [("evil.png", PNG), ("../titan-edit-x.png", PNG), ("titan-edit-x.png.sh", PNG),
                                       ("titan-edit-x.png", b"GIF89a" + b"\0" * 32)])
def test_inbox_png_refused(ws, monkeypatch, name, data):
    m, tmp, work, env, _ = ws
    monkeypatch.setattr(m, "INBOX", str(tmp / "inbox"))
    inbox, rid = drop(m, tmp, name, data)
    m.take_uploads()
    assert not (work / "uploads").exists() or not list((work / "uploads").iterdir())
    assert not list(inbox.iterdir())                             # refused files are removed, not left behind


def test_inbox_videos_still_work(ws, monkeypatch):
    m, tmp, work, env, _ = ws
    monkeypatch.setattr(m, "INBOX", str(tmp / "inbox"))
    drop(m, tmp, "clip.mp4", b"\0\0\0\x18ftypmp42", ext=".video")
    m.take_uploads()
    assert (work / "uploads" / "clip.mp4").exists()


def test_inbox_never_writes_through_a_symlinked_uploads_folder(ws, monkeypatch):
    """The model controls /work: an 'uploads' symlink pointing out of the workspace must not receive files."""
    m, tmp, work, env, _ = ws
    monkeypatch.setattr(m, "INBOX", str(tmp / "inbox"))
    outside = tmp / "outside"; outside.mkdir()
    os.symlink(outside, work / "uploads")
    drop(m, tmp, "titan-edit-a1b2-mask.png")
    drop(m, tmp, "clip.mp4", b"\0\0\0\x18ftypmp42", ext=".video")
    m.take_uploads()
    assert list(outside.iterdir()) == []
    assert not list((tmp / "inbox").iterdir())


# ---- crop around the mask (real render 12-24: a whole-picture edit put the balloon half outside the mask)
def test_crop_box_is_centred_on_the_mask_and_inside_the_picture():
    c = load("h3img_client_mask", "h3img_client.py")
    for bbox in [(560, 120, 900, 420), (10, 10, 60, 60), (900, 900, 1000, 1000), (0, 400, 300, 600)]:
        x, y, w, h = c.mask_box(bbox, 1024, 1024, 1024, 1024)
        assert 0 <= x and 0 <= y and x + w <= 1024 and y + h <= 1024
        assert x <= bbox[0] and y <= bbox[1] and x + w >= bbox[2] + 1 and y + h >= bbox[3] + 1   # mask fully inside
        assert abs((x + w / 2) - (bbox[0] + bbox[2] + 1) / 2) <= 8                             # centred (8 px grid)
        assert abs((y + h / 2) - (bbox[1] + bbox[3] + 1) / 2) <= 8
    assert c.mask_box((280, 210, 559, 419), 640, 480, 1280, 960)[2:] == (c.mask_box((560, 420, 1119, 839), 1280, 960, 1280, 960)[2:])
    assert c.mask_box((0, 0, 1023, 1023), 1024, 1024, 1024, 1024) is None      # most of the picture: whole edit
    assert c.mask_box(None, 1024, 1024, 1024, 1024) is None


def test_box_graph_edits_the_crop_and_pastes_it_back_at_its_place():
    c, g = graph(box=(512, 72, 432, 392))
    assert g["40"] == {"class_type": "ImageCrop",
                       "inputs": {"image": ["30", 0], "width": 432, "height": 392, "x": 512, "y": 72}}
    assert g["8"]["inputs"]["images.image_1"] == ["40", 0]
    assert g["8"]["inputs"]["prompt"] == "stormy sky" + c.CROP_HINT
    assert (g["24"]["inputs"]["width"], g["24"]["inputs"]["height"]) == (432, 392)
    assert g["41"]["inputs"] == {"mask": ["36", 0], "x": 512, "y": 72, "width": 432, "height": 392}
    comp = g["37"]["inputs"]
    assert comp["destination"] == ["30", 0] and comp["source"] == ["24", 0] and comp["mask"] == ["41", 0]
    assert (comp["x"], comp["y"]) == (512, 72)
    for nid, node in g.items():                                  # every link resolves
        for v in node["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                assert v[0] in g, (nid, v)


def test_maskbox_reads_the_red_paint_like_the_graph(tmp_path, monkeypatch, capsys):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    pytest.importorskip("av")
    t = load("h3vid_tool_mask", "h3vid_tool.py")
    monkeypatch.setattr(t, "inside", lambda p: p)                 # the tool only reads under /w in its container
    img = np.zeros((300, 400, 3), np.uint8)
    img[50:120, 200:351] = (0, 0, 255)                            # BGR red = painted (grey value 76: not > 127)
    img[200:260, 10:40] = (255, 255, 255)                         # white counts too (red channel 255)
    cv2.imwrite(str(tmp_path / "m.png"), img)
    t.cmd_maskbox(str(tmp_path / "m.png"))
    assert capsys.readouterr().out.split() == ["400", "300", "10", "50", "350", "259"]
    cv2.imwrite(str(tmp_path / "e.png"), np.zeros((30, 40, 3), np.uint8))
    t.cmd_maskbox(str(tmp_path / "e.png"))
    assert capsys.readouterr().out.split() == ["40", "30"]          # nothing painted
