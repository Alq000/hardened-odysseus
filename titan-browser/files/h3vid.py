#!/usr/bin/env python3
"""h3vid.py - titan's video jobs, run by 'h3img auto' between chats (standard library only; the ComfyUI server and
the video helper h3vid_tool.py both run in sandboxed containers).

Job kinds (queued by ws_mcp.py from Odysseus, one JSON file each, key "vjob"):
  cast      find the shots (hard cuts) and the people (faces grouped by identity, LVFace-L) of a video; posts a
            picture of everyone found (C1, C2, ...) and one frame per shot, for you to say who becomes what
  replace   replace people (by cast id, or by position) with characters from reference pictures - SCAIL-2
            (Wan 2.1 14B) in replacement mode, SAM 3.1 tracking, 81-frame chunks that continue each other
  swap      edit what is in the video (swap a held object for a bottle, ...), optionally from a reference picture -
            Bernini-R (Wan 2.2 A14B, ByteDance), in chunks of up to 81 frames
  upscale   restore and enlarge a video to 2K / 4K / any size - SeedVR2 7B, one step per frame window
  story     a long video from text in clips with sound, characters kept from reference pictures (and voices from
            reference audio) - MiniMax H3 Ref2VA; GLM writes the clip prompts first if only an outline is given
  picedit   edit a picture (e.g. your photo into a character for 'replace') - Qwen-Image-2.1's edit mode

Every stage checks titan's "knock" file between chunks: a chat message sent while GLM is stopped for rendering is
answered "busy" and leaves the knock; the job stops after the current chunk (h3img_client exits 3), GLM starts,
and the job continues from that chunk once GLM has been idle again. Finished chunks are kept on disk, so a crash
or restart loses at most one chunk.

CLI (used by the h3img script):
  h3vid.py knock GLMSOCK KNOCKFILE          stand in for GLM while it is stopped: chat requests get HTTP 503
  h3vid.py due LATERDIR QUEUEDIR            move jobs scheduled for tonight into the queue once their time came
  h3vid.py plan GLMSOCK QUEUEDIR            GLM writes clip prompts for queued 'story' jobs that need them
  h3vid.py remember NAME JOB C2[,C5]        remember a person (their face groups in a people-finding job), so
                                            replace jobs can name them ("me") in any later video
  h3vid.py check SOCK                       every video graph checked against the running server (nodes, inputs,
                                            model files) without rendering anything
"""
import hashlib, importlib.util, json, math, os, random, re, shutil, socket, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.expanduser("~/.local/share/h3img")
VWORK = os.path.join(APP, "vwork")
KNOCK = os.path.join(APP, "knock")
PEOPLE = os.path.join(APP, "people")      # remembered people: PEOPLE/<name>/*.npy (LVFace vectors, 'h3img remember')
NAME_RE = re.compile(r"[a-z0-9_-]{1,32}")
WORKROOT = os.path.realpath(os.path.expanduser("~/odysseus-work"))

M = {   # model files as the official ComfyUI blueprints name them (fetched by 'h3img fetch video')
    "wan_vae": "Wan2_1_VAE_bf16.safetensors",
    "umt5": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
    "clipv": "clip_vision_h.safetensors",
    "scail": "wan2.1_14B_SCAIL_2_int8_convrot.safetensors",
    "scail_dpo": "wan2.1_SCAIL_2_DPO_lora_bf16.safetensors",
    "scail_relight": "wan2.1_SCAIL_2_relight_lora_bf16.safetensors",
    "lx_i2v": "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
    "lx_t2v": "lightx2v_T2V_14B_cfg_step_distill_v2_lora_rank64_bf16.safetensors",
    "sam": "sam3.1_multiplex_fp16.safetensors",
    "bern_hi": "wan2.2_bernini_r_high_noise_int8_convrot.safetensors",
    "bern_lo": "wan2.2_bernini_r_low_noise_int8_convrot.safetensors",
    "svr": "seedvr2_7b_int8_convrot.safetensors",
    "svr_vae": "seedvr2_ema_vae_fp16.safetensors",
    "h3ref": "h3/minimax_h3_ref2va_pruned_int8_convrot.safetensors",
    "h3te": "h3/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
    "h3vae": "h3/minimax_h3_video_vae_fp16.safetensors",
    "h3avae": "h3/minimax_h3_audio_vae_fp32.safetensors",
    "h3remover": "h3/h3remover_comfy.safetensors",
}
# Bernini-R's task lines, verbatim from its official blueprint (Video Edit (Bernini-R).json); the prompt is
# appended directly after the line, as the blueprint's StringConcatenate (empty delimiter) does
BERNINI_TASK = {"edit": "You are a helpful assistant specialized in video editing.",
                "edit_ref": "You are a helpful assistant specialized in video editing with reference.",
                "insert": "You are a helpful assistant specialized in ads insertion.",
                "style": ("You are a helpful assistant for editing. You might need to adjust the video's style, "
                          "lighting, colors, textures, and the subject's pose or action.")}
BERNINI_NEG = ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，JPEG压缩残留，丑陋的，残缺的，多余的手指，"
               "画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走")
QUALITY = {"480p": 832 * 480, "720p": 1280 * 720}
TARGET_SHORT = {"2k": 1440, "4k": 2160}
CHUNK, OVERLAP = 81, 5             # SCAIL-2: trained on 81-frame chunks continued with 5 frames (76-frame step)
SVR_SEG = 121                      # SeedVR2: frames per upscaling segment


class Paused(Exception):
    pass


# ---- H3 character swap: openjutsu's pipeline (github.com/D3voz/openjutsu, MIT) --------------------------------------
# Its 'advanced' workflow (h3swap/advanced.api.json, unmodified) with the per-job changes its app makes (lib/advanced.ts,
# lib/simple.ts, lib/model.ts, lib/comfy.ts), on titan's model files. SAM 3.1 tracks everyone, Qwen3-VL labels which
# track is the person named in 'role', that person becomes a grey mannequin H3 copies the motion from, and only the
# grown mask around them is regenerated (everything else is the source). Clips of 6 s overlap by 39 frames.
H3SWAP = os.path.join(HERE, "h3swap", "advanced.api.json")
H3SWAP_MODELS = {   # openjutsu's defaults, with titan's higher-precision text encoder and video VAE
    "model": "h3/minimax_h3_ref2va_pruned_int8_convrot.safetensors",
    "lora": "h3/minimax_h3_DMAD_4step_full_lora_avg_rank_39_bf16.safetensors",
    "te": "h3/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
    "vae": "h3/minimax_h3_video_vae_fp16.safetensors",
    "avae": "h3/minimax_h3_audio_vae_fp32.safetensors",
    "describer": "qwen21/qwen3vl_8b_int8_convrot.safetensors",
    "sam": "sam3.1_multiplex_fp16.safetensors",
}
H3SWAP_RES = {"480p": "480p", "576p": "576p", "720p": "736p", "736p": "736p", "768p": "768p", "1080p": "1080p"}
H3SWAP_SECTION = 60.0          # seconds per run (all frames of a run are held in RAM); cut at shot changes
H3SWAP_MARGINS = {"tight": 20, "normal": 40, "loose": 60}


def _is_link(v):
    return isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and isinstance(v[1], int)


def _by_title(g, title):
    ids = [k for k, n in g.items() if (n.get("_meta") or {}).get("title") == title]
    if len(ids) != 1:
        raise RuntimeError(f"h3swap workflow: expected one '{title}' node, found {len(ids)}")
    return ids[0]


def h3swap_graph(video, pictures, roles, *, resolution="736p", seed=0, steps=6, clip_seconds=6.0, motion=512,
                 margin="normal", hat_fix=False, no_lip_sync=False, start=0.0, length=0.0, load_short=0,
                 sub="h3swap", split=True, client=None, kind=""):
    """openjutsu advanced swap for 1-4 PICTURES (server input names), ROLES = who each replaces (one per picture)."""
    g = json.load(open(H3SWAP))
    n_pic = len(pictures)
    if not 1 <= n_pic <= 4:
        raise RuntimeError("1 to 4 character pictures")
    # lib/comfy.ts silenceWhenSoundless: every reader of the video's soundtrack gets silence if it has none
    for vid in [k for k, n in g.items() if n["class_type"] == "VHS_LoadVideo"]:
        st = f"{vid}_soundtrack"
        read = False
        for n in g.values():
            for name, v in n["inputs"].items():
                if _is_link(v) and v[0] == vid and v[1] == 2:
                    n["inputs"][name] = [st, 0]
                    read = True
        if read:
            g[st] = {"class_type": "H3SoundtrackOrSilence", "inputs": {"audio": [vid, 2], "video_info": [vid, 3]},
                     "_meta": {"title": "Soundtrack (silence if none)"}}
    # lib/advanced.ts pruneAdvanced
    removed, bypass = set(), {}
    for k in range(n_pic + 1, 5):
        load = _by_title(g, f"Picture {k}")
        shrink = [i for i, n in g.items() if n["class_type"] == "ImageScaleToMaxDimension"
                  and _is_link(n["inputs"].get("image")) and n["inputs"]["image"][0] == load]
        removed.update([load, _by_title(g, f"Describe picture {k}")] + shrink[:1])
    if not hat_fix:
        for i, n in g.items():
            if re.search(r"\bhats?\b", (n.get("_meta") or {}).get("title", ""), re.I):
                removed.add(i)
                if n["class_type"] == "MaskComposite" and n["inputs"].get("operation") == "add":
                    bypass[i] = n["inputs"]["destination"]
    for i in removed:
        del g[i]
    for i, n in g.items():
        for name, v in list(n["inputs"].items()):
            if not _is_link(v) or v[0] not in removed:
                continue
            if v[0] in bypass:
                n["inputs"][name] = bypass[v[0]]
            elif re.match(r"picture_\d", name) or name.startswith("ref_images."):
                del n["inputs"][name]
            else:
                raise RuntimeError(f"h3swap workflow: {i}.{name} still links to removed node {v[0]}")
    if not no_lip_sync:                                     # lib/simple.ts dropNoLipSync
        through = {}
        for i, n in g.items():
            t = (n.get("_meta") or {}).get("title", "")
            if re.fullmatch(r"Mute the (clip|reference) audio H3 hears", t):
                through[i] = n["inputs"]["audio"]
            elif re.fullmatch(r"(No lip-sync in the prompt|SAM: faces|SAM 3\.1 track faces|Faces \(shown on the "
                              r"mannequins?\))", t):
                through[i] = None
        for i in through:
            del g[i]
        for i, n in g.items():
            for name, v in list(n["inputs"].items()):
                if not _is_link(v) or v[0] not in through:
                    continue
                if through[v[0]]:
                    n["inputs"][name] = through[v[0]]
                elif name in ("no_lip_sync", "faces", "face_size"):
                    del n["inputs"][name]
                else:
                    raise RuntimeError(f"h3swap workflow: {i}.{name} still links to removed node {v[0]}")
    motion_nodes = [n for n in g.values() if n["class_type"] == "ImageScaleToMaxDimension"
                    and re.search("motion reference", (n.get("_meta") or {}).get("title", ""), re.I)]
    if not motion_nodes:
        raise RuntimeError("h3swap workflow: no motion reference resize")
    for n in motion_nodes:
        n["inputs"]["largest_size"] = motion
    for n in g.values():
        if n["class_type"] == "GrowMaskWithBlur" and " grow mask " in (n.get("_meta") or {}).get("title", ""):
            n["inputs"]["expand"] = H3SWAP_MARGINS[margin]
    plan = g[_by_title(g, "Swap Plan (roles, seed, size)")]["inputs"]
    vid = _by_title(g, "Source video (people get replaced)")
    plan["resolution"] = resolution
    plan["seed"] = int(seed)
    plan["clip_seconds"] = float(clip_seconds)
    plan["steps"] = int(steps)
    roles = [re.sub(r"\s+", " ", str(r or "")).strip() for r in roles[:n_pic]]
    ordinal = lambda i: "the main person" if n_pic == 1 else \
        f"the person with the {['', 'second ', 'third ', 'fourth '][i]}most screen time"
    plan["roles"] = "\n".join(r or ordinal(i) for i, r in enumerate(roles)) if any(roles) else ""
    # lib/simple.ts setSection (every export loads at force_rate 24); titan also loads at the render size
    g[vid]["inputs"].update({"video": video, "skip_first_frames": int(round(start * 24)),
                             "frame_load_cap": int(round(length * 24)), "custom_width": 0, "custom_height": 0})
    if load_short:
        g[vid]["inputs"]["custom_" + load_short[0]] = int(load_short[1])
    for k, name in enumerate(pictures, 1):
        g[_by_title(g, f"Picture {k}")]["inputs"]["image"] = name
    # lib/model.ts applyModel, titan's files
    g[_by_title(g, "Describer: Qwen3-VL 8B")]["inputs"]["clip_name"] = H3SWAP_MODELS["describer"]
    g[_by_title(g, "H3 Text Encoder")]["inputs"]["clip_name"] = H3SWAP_MODELS["te"]
    g[_by_title(g, "Video VAE")]["inputs"]["vae_name"] = H3SWAP_MODELS["vae"]
    g[_by_title(g, "Audio VAE")]["inputs"]["vae_name"] = H3SWAP_MODELS["avae"]
    g[_by_title(g, "H3 Diffusion Model")]["inputs"]["unet_name"] = H3SWAP_MODELS["model"]
    g[_by_title(g, "DMAD LoRA")]["inputs"].update(lora_name=H3SWAP_MODELS["lora"], strength_model=1.0)
    g[_by_title(g, "SAM 3.1")]["inputs"]["ckpt_name"] = H3SWAP_MODELS["sam"]
    # titan: a character that is not a human (kind = "cat", "robot", ...). openjutsu's prompts call every character
    # "the person from <Picture N>", which makes H3 draw a human; for one non-human character the describer is asked
    # what the character is, and the clip prompts (the Swap Plan's plan_json, before the Production Plan reads it)
    # get the person-words swapped for the character's kind with core StringReplace nodes.
    kind = re.sub(r"[^a-z0-9 -]", "", str(kind or "").lower()).strip()[:40]
    if kind and kind not in ("person", "human", "man", "woman", "people"):
        if n_pic != 1:
            raise RuntimeError("a non-human character works with one picture per job")
        art = "an" if kind[0] in "aeiou" else "a"
        g[_by_title(g, "Describe picture 1")]["inputs"]["prompt"] = (
            f"Describe the {kind} in this picture for a casting sheet, in one sentence of about 40 words: that it is "
            f"{art} {kind}, its colours, fur or skin and markings, face, build, and everything it wears, including "
            "footwear. No preamble, no background.")
        swaps = [("is the person from <Picture 1>.", f"is the {kind} from <Picture 1>, {art} {kind} and not a human."),
                 ("Their face, hair, body and clothing all come from <Picture 1>.",
                  f"Its {kind} head, face, fur, body shape and clothing all come from <Picture 1>; it keeps the look "
                  f"of {art} {kind} in every frame while it performs the movements."),
                 ("always the person in <Picture 1>", f"always the {kind} in <Picture 1>"),
                 ("The replacement people appear only where the people they replace are visible",
                  f"The {kind} from <Picture 1> appears only where the person it replaces is visible"),
                 ("with natural skin tones", "with natural colours"),
                 ("the referenced facial identity, hair, skin tone and complete outfit remain consistent",
                  f"the {kind} from <Picture 1> - its head, face, fur, body and complete outfit - remains consistent"),
                 ("faces, hair, skin and clothing come from the pictures", f"the {kind}'s whole look comes from <Picture 1>"),
                 ("Identities and complete outfits come from the pictures", f"The {kind}'s look and outfit come from <Picture 1>"),
                 ("no face, hair, skin, costume, fabric pattern or accessory of", "no human face, hair, skin, costume or accessory of")]
        plan_id = _by_title(g, "Swap Plan (roles, seed, size)")
        prev = [plan_id, 0]
        for k, (a, b) in enumerate(swaps):
            g[f"kind{k}"] = {"class_type": "StringReplace", "inputs": {"string": prev, "find": a, "replace": b}}
            prev = [f"kind{k}", 0]
        readers = [(i, name) for i, n in g.items() for name, v in n["inputs"].items()
                   if _is_link(v) and v == [plan_id, 0] and not i.startswith("kind")]
        if len(readers) != 1 or g[readers[0][0]]["class_type"] != "MiniMaxH3ChainPlanModern":
            raise RuntimeError(f"h3swap workflow: plan_json readers {readers}")
        g[readers[0][0]]["inputs"][readers[0][1]] = prev
    # titan: results into one sub folder of the output (the final video, what Qwen saw, the mask per clip)
    fin = g[_by_title(g, "Final Video")]["inputs"]
    fin.update(copy_to_output=True, output_subfolder=sub, filename="swap", delete_checkpoints_after_assembly=True)
    for title, prefix in (("Who is each track (what Qwen saw)", "labels"), ("Mask preview (white = regenerated)", "mask")):
        try:
            i = _by_title(g, title)
        except RuntimeError:
            continue
        g[i] = {"class_type": "SaveImage", "inputs": {"images": g[i]["inputs"]["images"],
                                                      "filename_prefix": f"{sub}/{prefix}"}}
    if split:                                   # text encoders + VAEs on the second card, as titan's other graphs
        clips = [i for i, n in g.items() if n["class_type"] == "CLIPLoader"]
        vaes = [i for i, n in g.items() if n["class_type"] == "VAELoader"]
        users = {(i, name): v[0] for i, n in g.items() for name, v in n["inputs"].items()
                 if _is_link(v) and v[0] in clips + vaes}
        g = client._split_devices(g, clips, vaes, users)
    for n in g.values():
        n.pop("_meta", None)
    return g


def _load_client():
    spec = importlib.util.spec_from_file_location("h3img_client_for_h3vid", os.path.join(HERE, "h3img_client.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_knock():
    if os.path.exists(KNOCK):
        raise Paused()


def render_size(w, h, quality):
    """Width/height (multiples of 32) with the aspect of W x H and about the pixel count of QUALITY."""
    area = QUALITY[quality]
    rw = math.sqrt(area * w / h)
    rh = rw * h / w
    return max(32, int(round(rw / 32)) * 32), max(32, int(round(rh / 32)) * 32)


def final_size(rw, rh, src_w, src_h, upscale):
    """The delivered size for an upscale choice (None = render size)."""
    if not upscale:
        return rw, rh
    if upscale == "source":
        s = min(src_w / rw, src_h / rh)                         # the largest W:H box inside the source
        fw, fh = rw * s, rh * s
    else:
        s = TARGET_SHORT[upscale] / min(rw, rh)
        fw, fh = rw * s, rh * s
    return int(round(fw / 2)) * 2, int(round(fh / 2)) * 2


def frames_needed(n):
    """Smallest 4k+1 frame count >= n (Wan's latent grid)."""
    return n if (n - 1) % 4 == 0 else n + (4 - (n - 1) % 4)


def link_or_copy(src, dst, replace=False):
    if os.path.exists(dst):
        if not replace:
            return
        os.remove(dst)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst + ".part")
        os.replace(dst + ".part", dst)


class Job:
    def __init__(self, client, sock, srvout, inp, job, out, ws, split):
        self.c, self.sock, self.srvout, self.inp = client, sock, srvout, inp
        self.job, self.out, self.ws, self.split = job, out, ws, split
        self.jid = job["id"]
        self.wd = os.path.join(VWORK, self.jid)
        os.makedirs(self.wd, exist_ok=True)
        self.seed = int(job.get("seed") if isinstance(job.get("seed"), int) else
                        int(hashlib.sha256(self.jid.encode()).hexdigest()[:8], 16)) % 2**32
        self.t0 = time.time()
        self._inputs = []

    # ---- plumbing ----
    def status(self, text):
        self.c.write_status((self.out, self.ws), f"job {self.jid}: {text} ({time.strftime('%Y-%m-%d %H:%M')})\n")
        print(f"  job {self.jid}: {text}", flush=True)

    def tool(self, *args, timeout=None):
        cmd = json.loads(os.environ["H3VID_CMD"])
        argv = [a.replace("{WD}", self.wd) for a in cmd] + [str(a) for a in args]
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout)
        if r.returncode != 0:
            raise RuntimeError(f"video helper '{args[0]}' failed: {(r.stderr or r.stdout).decode(errors='replace')[-800:]}")
        return r.stdout.decode(errors="replace").strip()

    def w(self, *parts):
        """A path inside the work folder, as the helper sees it (/w/...)."""
        return "/w/" + "/".join(parts)

    def h(self, *parts):
        """The same path on titan."""
        return os.path.join(self.wd, *parts)

    def put(self, host_path, tag):
        """Copy a file into the server's input folder under a unique name; returns that name."""
        ext = os.path.splitext(host_path)[1].lower() or ".bin"
        name = f"v{self.jid}-{tag}-{os.urandom(3).hex()}{ext}"
        shutil.copyfile(host_path, os.path.join(self.inp, name))
        self._inputs.append(name)
        return name

    def graph(self, g, limit=6 * 3600):
        """Queue G, wait, return {node id: [files on titan]} (moved out of the server's output folder)."""
        g = json.loads(json.dumps(g))
        tok = os.urandom(4).hex()
        for node in g.values():
            if node.get("class_type") in ("SaveImage", "SaveVideo"):
                node["inputs"]["filename_prefix"] = f"h3v{tok}/{node['inputs']['filename_prefix']}"
        st, r = self.c.call(self.sock, "POST", "/prompt", {"prompt": g, "client_id": "h3vid"})
        if st != 200:
            raise RuntimeError(f"server refused the graph (HTTP {st}): {json.dumps((r or {}).get('error', r))[:400]} "
                               f"{json.dumps((r or {}).get('node_errors') or '')[:1200]}")
        pid, t0 = r["prompt_id"], time.time()
        try:
            while True:
                if time.time() - t0 > limit:
                    self.c.call(self.sock, "POST", "/interrupt", {"prompt_id": pid})
                    raise RuntimeError(f"no result after {limit} s")
                time.sleep(2)
                st, hist = self.c.call(self.sock, "GET", f"/history/{pid}", timeout=60)
                item = (hist or {}).get(pid)
                if not item or not item.get("status"):
                    continue
                s = item["status"]
                if s.get("status_str") == "error":
                    msgs = dict((m[0], m[1]) for m in s.get("messages", []))
                    e = msgs.get("execution_error", {})
                    raise RuntimeError(f"{e.get('node_type', '?')} failed: {e.get('exception_type', '')}: "
                                       f"{str(e.get('exception_message', ''))[:600]}")
                if not s.get("completed"):
                    continue
                res = {}
                dest = self.h("_out", tok)
                os.makedirs(dest, exist_ok=True)
                for nid, o in (item.get("outputs") or {}).items():
                    files = []
                    for im in o.get("images", []) or []:
                        if im.get("type", "output") != "output":   # e.g. Load Video's preview of its input file
                            continue
                        p = os.path.join(self.srvout, im.get("subfolder", ""), im["filename"])
                        q = os.path.join(dest, f"{nid}-{len(files):06d}{os.path.splitext(p)[1]}")
                        shutil.move(p, q)
                        files.append(q)
                    res[nid] = files
                try:
                    os.rmdir(os.path.join(self.srvout, f"h3v{tok}"))
                except OSError:
                    pass
                return res
        finally:
            for n in self._inputs:
                try:
                    os.remove(os.path.join(self.inp, n))
                except OSError:
                    pass
            self._inputs = []

    def graph_long(self, g, sub, limit=48 * 3600):
        """Queue a self-looping graph (the H3 swap), wait; a chat message (knock) interrupts it - the clips already
        made are kept by the loop's checkpoints and the next run resumes after them. Returns the files in SUB."""
        st, r = self.c.call(self.sock, "POST", "/prompt", {"prompt": g, "client_id": "h3vid"})
        if st != 200:
            raise RuntimeError(f"server refused the graph (HTTP {st}): {json.dumps((r or {}).get('error', r))[:400]} "
                               f"{json.dumps((r or {}).get('node_errors') or '')[:1500]}")
        pid, t0 = r["prompt_id"], time.time()
        try:
            while True:
                if time.time() - t0 > limit:
                    self.c.call(self.sock, "POST", "/interrupt", {"prompt_id": pid})
                    raise RuntimeError(f"no result after {limit} s")
                if os.path.exists(KNOCK):
                    self.c.call(self.sock, "POST", "/interrupt", {"prompt_id": pid})
                    for _ in range(150):                 # let the server stop before GLM starts
                        time.sleep(2)
                        st, q = self.c.call(self.sock, "GET", "/queue", timeout=60)
                        if not (q or {}).get("queue_running"):
                            break
                    raise Paused()
                time.sleep(5)
                st, hist = self.c.call(self.sock, "GET", f"/history/{pid}", timeout=60)
                item = (hist or {}).get(pid)
                if not item or not item.get("status"):
                    continue
                s = item["status"]
                if s.get("status_str") == "error":
                    msgs = dict((m[0], m[1]) for m in s.get("messages", []))
                    e = msgs.get("execution_error", {})
                    raise RuntimeError(f"{e.get('node_type', '?')} failed: {e.get('exception_type', '')}: "
                                       f"{str(e.get('exception_message', ''))[:800]}")
                if s.get("completed"):
                    break
            d = os.path.join(self.srvout, sub)
            return sorted(os.path.join(d, f) for f in os.listdir(d)) if os.path.isdir(d) else []
        finally:
            for n in self._inputs:
                try:
                    os.remove(os.path.join(self.inp, n))
                except OSError:
                    pass
            self._inputs = []

    def put_link(self, host_path, tag):
        """Like put, but hard-links big files (videos) into the server's input folder when it can."""
        ext = os.path.splitext(host_path)[1].lower() or ".bin"
        name = f"v{self.jid}-{tag}{ext}"
        link_or_copy(host_path, os.path.join(self.inp, name), replace=True)
        self._inputs.append(name)
        return name

    # ---- replace with H3 (openjutsu's pipeline) ----
    def run_h3swap(self):
        src = self.source()
        info = self.prep()
        people = self.job["people"]
        if not 1 <= len(people) <= 4:
            raise RuntimeError("the H3 swap takes 1 to 4 characters")
        roles = [str(p.get("role") or "").strip() for p in people]
        res = H3SWAP_RES.get(str(self.job.get("quality") or "736p"), "736p")
        short = int(res[:-1])
        # load the frames at the render size (short edge), never larger than the source
        load = (("width" if info["w"] <= info["h"] else "height"), short) if min(info["w"], info["h"]) > short else 0
        # sections of at most H3SWAP_SECTION s, ending at a shot change when one is near
        shots = json.load(open(self.h("shots.json")))["shots"]
        cuts = sorted({s["start"] / info["fps"] for s in shots} | {info["seconds"]})
        sections, t = [], 0.0
        while info["seconds"] - t > 0.5:
            end = min(t + H3SWAP_SECTION, info["seconds"])
            if end < info["seconds"]:
                near = [c for c in cuts if t + 20 <= c <= end]
                end = near[-1] if near else end
            sections.append((t, end - t))
            t = end
        pics = []
        for k, p in enumerate(people):
            ref = self.source_path(p["reference"])
            ext = os.path.splitext(ref)[1].lower()
            link_or_copy(ref, self.h(f"char{k}{ext}"))
            pics.append(self.h(f"char{k}{ext}"))
        outs = []
        for si, (start, length) in enumerate(sections, 1):
            done = self.h(f"sec{si}.mp4")
            if os.path.exists(done):
                outs.append(done)
                continue
            self.status(f"part {si} of {len(sections)} ({start:.0f}-{start + length:.0f} s): H3 swap at {res} "
                        f"(tracking, labelling, then 6-second clips)")
            sub = f"h3swap-{self.jid}-{si}"
            names = [self.put_link(pth, f"char{k}") for k, pth in enumerate(pics)]
            g = h3swap_graph(self.put_link(src, "src"), names, roles, resolution=res, seed=self.seed,
                             steps=int(self.job.get("steps") or 6), clip_seconds=6.0, motion=512,
                             margin=self.job.get("margin") if self.job.get("margin") in H3SWAP_MARGINS else "normal",
                             hat_fix=bool(self.job.get("hat_fix")), no_lip_sync=bool(self.job.get("no_lip_sync")),
                             start=start, length=length if len(sections) > 1 else 0, load_short=load,
                             sub=sub, split=self.split, client=self.c, kind=self.job.get("kind") or "")
            files = self.graph_long(g, sub)
            vids = [f for f in files if f.endswith(".mp4")]
            if len(vids) != 1:
                raise RuntimeError(f"part {si}: expected one finished video, got {len(vids)} ({files[:6]})")
            os.replace(vids[0], done)
            for f in files:                                # what Qwen saw and the mask, for checking
                if f.endswith(".png"):
                    base = os.path.basename(f)
                    for d in (self.out, self.ws):
                        if d:
                            shutil.copyfile(f, os.path.join(d, f"check-{si}-{base}"))
            shutil.rmtree(os.path.join(self.srvout, sub), ignore_errors=True)
            outs.append(done)
        if len(outs) > 1:
            json.dump([self.w(os.path.basename(o)) for o in outs], open(self.h("concat.json"), "w"))
            self.tool("concat", self.w("concat.json"), self.w("swapped.mp4"), timeout=6 * 3600)
            final = self.h("swapped.mp4")
        else:
            final = outs[0]
        probe = json.loads(self.tool("probe", self.w(os.path.basename(final)), timeout=300))
        name = f"01-{probe['w']}x{probe['h']}-{int(round(probe['seconds']))}s-seed{self.seed}.mp4"
        lines = [f"{len(people)} character(s) swapped in with MiniMax H3 (openjutsu pipeline) at {res}; "
                 f"{probe['w']}x{probe['h']}, {probe['seconds']:.1f} s at 24 fps with the original sound."]
        lines += [f"replaced: {r or 'the main person'}" for r in roles]
        lines.append("check-*-labels*.png shows which tracked person Qwen took for whom; check-*-mask*.png what was "
                     "regenerated (white).")
        self.deliver([(final, name)], lines, "video")

    def devices(self, g, clip_nodes, vae_nodes, users):
        return self.c._split_devices(g, clip_nodes, vae_nodes, users) if self.split else g

    def source(self, key="source"):
        """The job's input file, only from the chat's own workspace."""
        p = os.path.realpath(str(self.job.get(key) or ""))
        wdir = os.path.realpath(str(self.job.get("workdir") or ""))
        if not (wdir.startswith(WORKROOT + os.sep) and p.startswith(wdir + os.sep) and os.path.isfile(p)):
            raise RuntimeError(f"{self.job.get(key)!r} is not a file in this chat's workspace")
        return p

    def deliver(self, files, lines, kind):
        """FILES: [(host path, name matching ws_mcp's OUT_RE)]; writes the finished STATUS.txt."""
        for src, name in files:
            for d in (self.out, self.ws):
                if d:
                    link_or_copy(src, os.path.join(d, name), replace=True)
        mins = (time.time() - self.t0) / 60
        what = "videos" if kind == "video" else "pictures"
        body = "\n".join(lines)
        self.c.write_status((self.out, self.ws), f"job {self.jid}: {len(files)} of {len(files)} {what} made in "
                                                 f"{mins:.0f} min ({time.strftime('%Y-%m-%d %H:%M')})\n\n{body}\n")
        print(f"  job {self.jid}: done in {mins:.0f} min -> {self.out}", flush=True)

    def done(self, *parts):
        return os.path.exists(self.h(*parts))

    def mark(self, *parts):
        with open(self.h(*parts), "w") as f:
            f.write(str(time.time()))

    # ---- shared stages ----
    def prep(self):
        """The source as constant-frame-rate H.264 + WAV (once); cast/shot analysis reused from a 'cast' job."""
        if self.done("prep.ok"):
            return json.load(open(self.h("info.json")))
        ana = str(self.job.get("analysis") or "")
        if re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", ana) and os.path.exists(os.path.join(VWORK, ana, "prep.ok")):
            for f in ("video.mp4", "audio.wav", "info.json", "shots.json"):
                if os.path.exists(os.path.join(VWORK, ana, f)):
                    link_or_copy(os.path.join(VWORK, ana, f), self.h(f))
            if os.path.isdir(os.path.join(VWORK, ana, "faces")):
                os.makedirs(self.h("faces"), exist_ok=True)
                for f in os.listdir(os.path.join(VWORK, ana, "faces")):
                    if f in ("faces.json", "cast.json") or re.fullmatch(r"C[0-9]+\.npy", f):
                        link_or_copy(os.path.join(VWORK, ana, "faces", f), self.h("faces", f))
            self.mark("prep.ok")
            return json.load(open(self.h("info.json")))
        src = self.source()
        ext = os.path.splitext(src)[1].lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,5}", ext):
            ext = ".bin"
        link_or_copy(src, self.h("source" + ext))
        self.status("preparing the video")
        cap = str(self.job.get("fps_cap") or 30)
        self.tool("prep", self.w("source" + ext), cap, self.w("video.mp4"), self.w("audio.wav"), self.w("info.json"),
                  timeout=4 * 3600)
        thr = float(self.job.get("shot_threshold") or 0.30)
        self.tool("shots", self.w("video.mp4"), self.w("info.json"), self.w("shots.json"), f"{thr:.2f}",
                  timeout=4 * 3600)
        self.mark("prep.ok")
        return json.load(open(self.h("info.json")))

    def faces(self):
        if not os.path.exists(self.h("faces", "faces.json")):
            os.makedirs(self.h("faces"), exist_ok=True)
            self.status("finding and recognising the people (this takes a while for long videos)")
            self.tool("faces", self.w("video.mp4"), self.w("info.json"), self.w("shots.json"), self.w("faces"),
                      timeout=12 * 3600)
        return json.load(open(self.h("faces", "faces.json")))

    def upscale_frames(self, frame_pngs, mult, tag, fps):
        """SeedVR2 on a list of PNG frames, in segments of SVR_SEG; returns the upscaled PNGs (same count)."""
        out = []
        for k in range(0, len(frame_pngs), SVR_SEG):
            seg = frame_pngs[k:k + SVR_SEG]
            done = self.h("up", f"{tag}-{k:06d}.json")
            if os.path.exists(done):
                out += json.load(open(done))
                continue
            os.makedirs(self.h("up"), exist_ok=True)
            lst = self.h("up", f"{tag}-{k:06d}-list.json")
            json.dump(["/w/" + os.path.relpath(p, self.wd) for p in seg], open(lst, "w"))
            self.tool("pngs2mov", self.w("up", f"{tag}-{k:06d}-list.json"), fps[0], fps[1],
                      self.w("up", f"{tag}-{k:06d}.mov"), timeout=3600)
            name = self.put(self.h("up", f"{tag}-{k:06d}.mov"), "up")
            res = self.graph(seedvr2_graph(name, mult, self.seed, self.split, self.c))
            got = res.get("14") or []
            if len(got) != len(seg):
                raise RuntimeError(f"SeedVR2 returned {len(got)} frames for {len(seg)}")
            os.makedirs(self.h("up", tag), exist_ok=True)
            keep = []
            for j, p in enumerate(got):
                q = self.h("up", tag, f"f{k + j:06d}.png")
                os.replace(p, q)
                keep.append(q)
            json.dump(keep, open(done, "w"))
            os.remove(self.h("up", f"{tag}-{k:06d}.mov"))
            out += keep
            check_knock()
        return out

    def assemble(self, info, segments, fw, fh, name_tag):
        """Write the finished MP4 (original sound) and deliver it."""
        spec = {"w": fw, "h": fh, "fps_num": info["fps_num"], "fps_den": info["fps_den"],
                "audio": self.w("audio.wav") if info.get("audio") else None, "crf": 16, "segments": segments}
        json.dump(spec, open(self.h("assemble.json"), "w"))
        self.status("writing the finished video")
        self.tool("assemble", self.w("assemble.json"), self.w("final.mp4"), timeout=12 * 3600)
        secs = int(round(info["frames"] / info["fps"]))
        return self.h("final.mp4"), f"01-{fw}x{fh}-{secs}s-seed{self.seed}.mp4"

    def clean_plate(self, sd, si, nshots, sid, s, n, rw, rh, comp, fps):
        """The shot without the replaced people (and what they hold), by H3Remover on titan's H3, in 124-frame
        windows that overlap by 24 and are cross-faded; the original everywhere outside the removal mask. [] when
        H3Remover is not set up ('h3img fetch h3remover') or the job says plate: false."""
        if self.job.get("plate", True) is False or not os.environ.get("H3VID_REMOVER"):
            return []
        outs = [self.h(sd, "plate", f"p{j:06d}.png") for j in range(n)]
        if self.done(sd, "plate.ok"):
            return self.pngs_rel(outs)
        W, ov = H3REMOVER_FRAMES, 24
        starts = list(range(0, max(1, n - W + 1), W - ov)) if n > W else [0]
        if n > W and starts[-1] != n - W:
            starts.append(n - W)
        wins = [[st, W] for st in starts]
        cw, ch = (544, 960) if rh >= rw else (960, 544)
        os.makedirs(self.h(sd, "rem"), exist_ok=True)
        json.dump(dict(comp, canvas=[cw, ch], windows=wins, grow=0.02, hold=2, out_dir=self.w(sd, "rem"),
                       fps_num=fps[0], fps_den=fps[1]), open(self.h(sd, "removeprep.json"), "w"))
        self.tool("removeprep", self.w(sd, "removeprep.json"), timeout=3600)
        removed = []
        steps = int(self.job.get("remove_steps") or 50)
        for k, (st, cnt) in enumerate(wins):
            got_dir = self.h(sd, "rem", f"w{k}")
            have = sorted(os.listdir(got_dir)) if os.path.isdir(got_dir) else []
            if len(have) != cnt:
                self.status(f"shot {si} of {nshots} (S{sid}): removing the person from the background "
                            f"(H3Remover, part {k + 1} of {len(wins)}, {steps} steps)")
                g = h3remove_graph(self.put(self.h(sd, "rem", f"src{k}.mov"), "rsrc"),
                                   self.put(self.h(sd, "rem", f"ann{k}.mov"), "rann"), cw, ch, self.seed + 31 + k,
                                   steps, self.split, self.c)
                got = self.graph(g).get("13") or []
                if len(got) < cnt:
                    raise RuntimeError(f"H3Remover returned {len(got)} of {cnt} frames")
                os.makedirs(got_dir, exist_ok=True)
                for i in range(cnt):
                    os.replace(got[i], os.path.join(got_dir, f"r{i:06d}.png"))
            removed.append(self.pngs_rel([os.path.join(got_dir, f"r{i:06d}.png") for i in range(cnt)]))
        os.makedirs(self.h(sd, "plate"), exist_ok=True)
        json.dump({"video": comp["video"], "start": comp["start"], "count": n, "w": rw, "h": rh, "canvas": [cw, ch],
                   "windows": wins, "removed": removed, "rm_dir": self.w(sd, "rem"), "feather": 0.01,
                   "out": self.pngs_rel(outs)}, open(self.h(sd, "plate.json"), "w"))
        self.tool("plate", self.w(sd, "plate.json"), timeout=3600)
        self.mark(sd, "plate.ok")
        for d in (self.out, self.ws):                     # the clean plate's first frame, for checking
            if d:
                shutil.copyfile(outs[0], os.path.join(d, f"cleanplate-S{sid}.png"))
        return self.pngs_rel(outs)

    def matte_shot(self, sd, si, nshots, sid, n, frames, comp):
        """MatAnyone 2 soft mattes of the new character in the rendered shot (GPU, sandboxed, no network), or [] when
        matting is not set up ('h3img fetch matting') or the job says matte: false."""
        if self.job.get("matte", True) is False or not os.environ.get("H3VID_GPU_CMD"):
            return []
        outs = [self.h(sd, "alpha", f"a{j:06d}.png") for j in range(n)]
        if not self.done(sd, "alpha.ok"):
            self.status(f"shot {si} of {nshots} (S{sid}): soft edges of the new character (MatAnyone 2)")
            json.dump(dict(comp, charmask=self.w(sd, "charmask.png")), open(self.h(sd, "charmask.json"), "w"))
            start = int(self.tool("composite", self.w(sd, "charmask.json"), timeout=1800).splitlines()[-1])
            os.makedirs(self.h(sd, "alpha"), exist_ok=True)
            json.dump({"frames": self.pngs_rel(frames), "mask0": self.w(sd, "charmask.png"), "start": start,
                       "out": self.pngs_rel(outs), "max_size": -1}, open(self.h(sd, "matte.json"), "w"))
            try:                                         # let ComfyUI give its GPU memory back first
                self.c.call(self.sock, "POST", "/free", {"unload_models": True, "free_memory": True})
            except OSError:
                pass
            cmd = json.loads(os.environ["H3VID_GPU_CMD"])
            argv = [a.replace("{WD}", self.wd) for a in cmd] + ["matte", self.w(sd, "matte.json")]
            r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=6 * 3600)
            if r.returncode != 0:
                self.notes = getattr(self, "notes", []) + [
                    f"S{sid}: matting failed, plain edges used: {(r.stderr or r.stdout).decode(errors='replace')[-300:]}"]
                return []
            self.mark(sd, "alpha.ok")
        return self.pngs_rel(outs)

    def final_dir(self, sd):
        """The shot's finished frames: blended back into the original (outc) if that was done, else as rendered."""
        return "outc" if self.done(sd, "comp.ok") else "out"

    def pngs_rel(self, paths):
        return ["/w/" + os.path.relpath(p, self.wd) for p in paths]

    # ---- cast ----
    def run_cast(self):
        info = self.prep()
        fc = self.faces()
        cast = json.load(open(self.h("faces", "cast.json")))
        shots = json.load(open(self.h("shots.json")))["shots"]
        fps = info["fps"]
        files, lines = [], []
        for k, (f, what) in enumerate((("cast.png", "people"), ("shots.png", "shots")), 1):
            w, h = self.tool("imgsize", self.w("faces", f)).split()
            files.append((self.h("faces", f), f"{k:02d}-{w}x{h}-seed0.png"))
        lines.append(f"Video: {info['w']}x{info['h']}, {info['seconds']:.1f} s at {info['fps']:.3g} fps, "
                     f"{len(shots)} shot(s){', with sound' if info.get('audio') else ', no sound'}.")
        if not fc.get("identity"):
            lines.append("The face model (LVFace) is missing, so faces were not grouped: h3img fetch lvface")
        lines.append("People (by face; pick them by these ids):")
        for c in cast["cast"]:
            lines.append(f"  {c['id']}: about {c['seconds']:g} s on screen, in shots "
                         + ", ".join(f"S{s}" for s in c["shots"]))
        if not cast["cast"] and fc.get("identity"):
            lines.append("  nobody's face was found - pick people by position instead (left / right / center / "
                         "largest / all)")
        lines.append("Shots:")
        byshot = {}
        for r in fc["faces"]:
            if r.get("cast"):
                byshot.setdefault(r["shot"], set()).add(r["cast"])
        for s in shots:
            who = ", ".join(sorted(byshot.get(s["id"], ()), key=lambda c: int(c[1:]))) or "no faces"
            lines.append(f"  S{s['id']}: {s['start'] / fps:.1f}-{s['end'] / fps:.1f} s ({who})")
        if self.ws:
            shutil.copyfile(self.h("faces", "cast.json"), os.path.join(self.ws, "cast.json"))
        self.deliver(files, lines, "picture")

    # ---- replace (SCAIL-2) ----
    def run_replace(self):
        info = self.prep()
        quality = self.job.get("quality") or "480p"
        rw, rh = render_size(info["w"], info["h"], quality)
        fw, fh = final_size(rw, rh, info["w"], info["h"], self.job.get("upscale"))
        turbo = self.job.get("turbo", True) is not False
        people = self.job["people"]
        by_cast = any(p.get("who") or p.get("person") for p in people)
        fc = self.faces() if by_cast else {"faces": []}
        for k, p in enumerate(people):                 # "me" etc.: find them by face among this video's people
            name = str(p.get("person") or "").lower()
            if not name:
                continue
            src = os.path.join(PEOPLE, name)
            if not NAME_RE.fullmatch(name) or not os.path.isdir(src):
                raise RuntimeError(f"nobody called {name!r} is remembered yet (h3img remember / ws_video_remember)")
            dst = self.h("people", name)
            os.makedirs(dst, exist_ok=True)
            for f in os.listdir(src):
                if f.endswith(".npy"):
                    shutil.copyfile(os.path.join(src, f), os.path.join(dst, f))
            self.tool("whois", self.w("faces"), self.w("people", name), self.w("people", f"{name}.json"), timeout=300)
            r = json.load(open(self.h("people", f"{name}.json")))
            sims = ", ".join(f"{c} {v:.2f}" for c, v in r["similarity"].items())
            if not r["ids"]:
                self.notes = getattr(self, "notes", []) + [f"{name}: not recognised in this video (face match: {sims})"]
                p["who"] = "C0"                        # matches nobody: nothing replaced for this entry
            else:
                p["who"] = ",".join(r["ids"])
                self.notes = getattr(self, "notes", []) + [f"{name} = {p['who']} (face match: {sims})"]
            print(f"  job {self.jid}: {name} -> {p['who']} ({sims})", flush=True)
        shots = json.load(open(self.h("shots.json")))["shots"]
        want = self.job.get("shots")
        if isinstance(want, list) and want:
            todo = [s for s in shots if s["id"] in want]
        elif by_cast:
            ids = {c for p in people if p.get("who") for c in str(p["who"]).split(",")}
            todo = [s for s in shots if any(r["shot"] == s["id"] and r.get("cast") in ids for r in fc["faces"])]
            if any(not p.get("who") for p in people):
                todo = shots
        else:
            todo = shots
        # reference pictures: copy, cut out with SAM 3.1 (what the character is: ref_subject)
        for k, p in enumerate(people):
            if self.done(f"refmask{k}.ok"):
                continue
            src = self.source_path(p["reference"])
            ext = os.path.splitext(src)[1].lower()
            link_or_copy(src, self.h(f"ref{k}{ext}"))
            self.status(f"cutting out reference picture {k + 1}")
            name = self.put(self.h(f"ref{k}{ext}"), f"ref{k}")
            res = self.graph(refmask_graph(name, p.get("ref_subject") or "character"))
            os.replace(res["5"][0], self.h(f"refmask{k}.png"))
            with open(self.h(f"ref{k}.name"), "w") as f:
                f.write(f"ref{k}{ext}")
            self.mark(f"refmask{k}.ok")
        scale, dx, dy = _fit_map(info["w"], info["h"], rw, rh)
        fps = (info["fps_num"], info["fps_den"])
        rendered = {}
        for si, s in enumerate(todo, 1):
            sid, n = s["id"], s["end"] - s["start"]
            sd = f"S{sid}"
            os.makedirs(self.h(sd), exist_ok=True)
            if self.done(sd, "done.json"):
                rendered[sid] = json.load(open(self.h(sd, "done.json")))
                continue
            if n < OVERLAP:
                continue
            self.status(f"shot {si} of {len(todo)} (S{sid}): tracking people")
            if not self.done(sd, "assign.json"):
                if not self.done(sd, "shot.ok"):
                    self.tool("cut", self.w("video.mp4"), self.w("info.json"), s["start"], n, rw, rh,
                              self.w(sd, "shot.mov"), timeout=3600)
                    self.mark(sd, "shot.ok")
                res = self.graph(track_graph(self.put(self.h(sd, "shot.mov"), "shot"),
                                             self.job.get("track") or "person"))
                masks = {}
                for o in range(8):
                    got = res.get(f"{o + 1}2", [])
                    if len(got) != n:
                        raise RuntimeError(f"tracking returned {len(got)} frames for a {n}-frame shot")
                    os.makedirs(self.h(sd, f"trk{o}"), exist_ok=True)
                    dst = []
                    for j, p in enumerate(got):
                        q = self.h(sd, f"trk{o}", f"m{j:06d}.png")
                        os.replace(p, q)
                        dst.append("/w/" + os.path.relpath(q, self.wd))
                    masks[o] = dst
                faces = [{"frame": r["frame"] - s["start"], "cast": r.get("cast"),
                          "box": [(r["box"][0] - dx) * scale, (r["box"][1] - dy) * scale, r["box"][2] * scale,
                                  r["box"][3] * scale]}
                         for r in fc["faces"] if r["shot"] == sid and r.get("cast")]
                targets = [{"cast": str(p["who"]).split(",")} if p.get("who") else {"position": p.get("position") or "all"}
                           for p in people]
                json.dump({"masks": masks, "faces": faces, "targets": targets}, open(self.h(sd, "assign-in.json"), "w"))
                self.tool("assign", self.w(sd, "assign-in.json"), self.w(sd, "assign.json"), timeout=3600)
            asg = json.load(open(self.h(sd, "assign.json")))
            spec_in = json.load(open(self.h(sd, "assign-in.json")))
            present = [k for k, objs in enumerate(asg["targets"]) if objs]
            self.notes = getattr(self, "notes", []) + [f"S{sid}: {x}" for x in asg["notes"]]
            if not present:
                print(f"  job {self.jid}: S{sid}: nobody to replace here ({'; '.join(asg['notes'])})", flush=True)
                json.dump({"copy": True}, open(self.h(sd, "done.json"), "w"))
                continue
            # this shot's references: the present people only, coloured in order
            ff = self.job.get("ref_mode", "first_frame") == "first_frame"
            if ff and not self.done(sd, "ref.ok") and not self.done(sd, "ref.fallback"):
                self.status(f"shot {si} of {len(todo)} (S{sid}): putting the new character(s) into a frame")
                try:
                    self.first_frame_ref(sd, s, n, people, present, [asg["targets"][k] for k in present],
                                         spec_in["masks"], rw, rh, info)
                    self.mark(sd, "ref.ok")
                except RuntimeError as e:
                    self.notes = getattr(self, "notes", []) + [
                        f"S{sid}: no first-frame reference ({str(e)[:200]}) - used the pictures"]
                    self.mark(sd, "ref.fallback")
            if ff and self.done(sd, "ref.ok"):
                nref = 1
            else:
                items = []
                for kk, k in enumerate(present):
                    items.append({"image": self.w(open(self.h(f"ref{k}.name")).read().strip()),
                                  "mask": self.w(f"refmask{k}.png"), "k": kk,
                                  "out_image": self.w(sd, f"r{kk}.png"), "out_mask": self.w(sd, f"rm{kk}.png")})
                json.dump({"w": rw, "h": rh, "items": items}, open(self.h(sd, "refs.json"), "w"))
                self.tool("refs", self.w(sd, "refs.json"), timeout=600)
                nref = len(present)
            prompt = self.shot_prompt(people, present)
            os.makedirs(self.h(sd, "out"), exist_ok=True)
            chunks = scail_chunks(n)
            for ci, (cs, cnt, keep_from, keep) in enumerate(chunks):
                if self.done(sd, f"c{ci}.ok"):
                    continue
                self.status(f"shot {si} of {len(todo)} (S{sid}): replacing, part {ci + 1} of {len(chunks)}")
                L = frames_needed(cnt)
                self.tool("cut", self.w("video.mp4"), self.w("info.json"), s["start"] + cs, cnt, rw, rh,
                          self.w(sd, "pose.mov"), L, timeout=3600)
                mspec = {"masks": spec_in["masks"], "targets": [asg["targets"][k] for k in present], "start": cs,
                         "count": cnt, "padto": L, "w": rw, "h": rh, "fps_num": fps[0], "fps_den": fps[1]}
                json.dump(mspec, open(self.h(sd, "mask.json"), "w"))
                self.tool("maskvid", self.w(sd, "mask.json"), self.w(sd, "mask.mov"), timeout=3600)
                prev = None
                if ci > 0:
                    lastp = [self.h(sd, "out", f"f{cs + j:06d}.png") for j in range(OVERLAP)]
                    json.dump(self.pngs_rel(lastp), open(self.h(sd, "prev.json"), "w"))
                    self.tool("pngs2mov", self.w(sd, "prev.json"), fps[0], fps[1], self.w(sd, "prev.mov"), timeout=600)
                    prev = self.put(self.h(sd, "prev.mov"), "prev")
                keep_in = None
                if self.job.get("inpaint"):
                    kspec = {"video": self.w("video.mp4"), "start": s["start"] + cs, "cs": cs, "count": cnt, "padto": L,
                             "w": rw, "h": rh, "masks": spec_in["masks"],
                             "targets": [asg["targets"][k] for k in present],
                             "prev": (self.pngs_rel([self.h(sd, "out", f"f{cs + j:06d}.png") for j in range(OVERLAP)])
                                      if prev else None),
                             "overlap": OVERLAP, "grow": 0.06, "head": 0.15, "hold": 2, "fps_num": fps[0],
                             "fps_den": fps[1], "out_base": self.w(sd, "base.mov"), "out_mask": self.w(sd, "keep.mov")}
                    json.dump(kspec, open(self.h(sd, "keep.json"), "w"))
                    self.tool("keepvid", self.w(sd, "keep.json"), timeout=3600)
                    keep_in = (self.put(self.h(sd, "base.mov"), "base"), self.put(self.h(sd, "keep.mov"), "keep"))
                g = scail_graph(self.put(self.h(sd, "pose.mov"), "pose"), self.put(self.h(sd, "mask.mov"), "mask"),
                                [self.put(self.h(sd, f"r{kk}.png"), "r") for kk in range(nref)],
                                [self.put(self.h(sd, f"rm{kk}.png"), "rm") for kk in range(nref)],
                                prev, prompt, rw, rh, L, self.seed + sid * 1000 + ci, turbo, self.split, self.c,
                                relight=self.job.get("relight", True) is not False, keep=keep_in)
                got = self.graph(g).get("25") or []
                want_n = L - (OVERLAP if prev else 0)
                if len(got) != want_n:
                    raise RuntimeError(f"S{sid} part {ci + 1}: {len(got)} frames back, expected {want_n}")
                for j in range(keep):
                    os.replace(got[keep_from + j - (OVERLAP if prev else 0)],
                               self.h(sd, "out", f"f{cs + keep_from + j:06d}.png"))
                self.mark(sd, f"c{ci}.ok")
                check_knock()
            frames = [self.h(sd, "out", f"f{j:06d}.png") for j in range(n)]
            missing = [p for p in frames if not os.path.exists(p)]
            if missing:
                raise RuntimeError(f"S{sid}: {len(missing)} frames missing after rendering")
            if self.job.get("composite", True) is not False and not self.job.get("inpaint") \
                    and not self.done(sd, "comp.ok"):
                # only the replaced people change: everything else comes from the original video. The kept area is
                # the replaced person's outline PLUS the new character as SAM 3.1 finds it in the result (a cat's
                # snout, ears or a bigger body reach outside the person's outline and must not be cut off).
                self.status(f"shot {si} of {len(todo)} (S{sid}): finding the new character in the result")
                json.dump(self.pngs_rel(frames), open(self.h(sd, "gen.json"), "w"))
                self.tool("pngs2mov", self.w(sd, "gen.json"), fps[0], fps[1], self.w(sd, "gen.mov"), timeout=1800)
                gen = {}
                for kk, k in enumerate(present):
                    have = {}
                    for o in range(8):
                        dd = self.h(sd, f"gtrk{kk}-{o}")
                        if os.path.isdir(dd) and len(os.listdir(dd)) == n:
                            have[f"{kk}-{o}"] = ["/w/" + os.path.relpath(os.path.join(dd, f"m{j:06d}.png"), self.wd)
                                                 for j in range(n)]
                    if have:
                        gen.update(have)
                        continue
                    what = str(people[k].get("ref_subject") or "character")
                    res = self.graph(track_graph(self.put(self.h(sd, "gen.mov"), "gen"), what))
                    for o in range(8):
                        got = res.get(f"{o + 1}2", [])
                        if len(got) != n:
                            continue
                        dst = []
                        os.makedirs(self.h(sd, f"gtrk{kk}-{o}"), exist_ok=True)
                        for j, pth in enumerate(got):
                            q = self.h(sd, f"gtrk{kk}-{o}", f"m{j:06d}.png")
                            os.replace(pth, q)
                            dst.append("/w/" + os.path.relpath(q, self.wd))
                        gen[f"{kk}-{o}"] = dst
                comp = {"video": self.w("video.mp4"), "start": s["start"], "count": n, "w": rw, "h": rh,
                        "masks": spec_in["masks"], "targets": [asg["targets"][k] for k in present], "gen_masks": gen}
                plates = self.clean_plate(sd, si, len(todo), sid, s, n, rw, rh, comp, fps)
                comp.update(plates=plates, frames_gen=self.pngs_rel(frames))
                alphas = self.matte_shot(sd, si, len(todo), sid, n, frames, comp)
                json.dump({"video": self.w("video.mp4"), "start": s["start"], "count": n, "w": rw, "h": rh,
                           "masks": spec_in["masks"], "targets": [asg["targets"][k] for k in present],
                           "alphas": alphas, "plates": plates, "gen_masks": gen, "frames": self.pngs_rel(frames), "grow": 0.008, "head": 0.10,
                           "mode": self.job.get("blend", "diff"),
                           "dest": self.pngs_rel([self.h(sd, "outc", f"f{j:06d}.png") for j in range(n)]),
                           "hold": 2, "feather": 0.012}, open(self.h(sd, "comp.json"), "w"))
                os.makedirs(self.h(sd, "outc"), exist_ok=True)
                self.tool("composite", self.w(sd, "comp.json"), timeout=3600)
                self.mark(sd, "comp.ok")
            try:                                       # what the model was given, for checking (not posted)
                fr = sorted({0, n // 2, n - 1})
                json.dump({"video": self.w("video.mp4"), "start": s["start"], "w": rw, "h": rh, "frames": fr,
                           "masks": spec_in["masks"], "targets": [asg["targets"][k] for k in present],
                           "outs": self.pngs_rel([self.h(sd, self.final_dir(sd), f"f{j:06d}.png") for j in fr]),
                           "refs": [[self.w(sd, f"r{kk}.png"), self.w(sd, f"rm{kk}.png")] for kk in range(nref)]},
                          open(self.h(sd, "debug.json"), "w"))
                self.tool("debugsheet", self.w(sd, "debug.json"), self.w(f"debug-S{sid}.png"), timeout=600)
                for d in (self.out, self.ws):
                    if d:
                        shutil.copyfile(self.h(f"debug-S{sid}.png"), os.path.join(d, f"debug-S{sid}.png"))
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
                print(f"  job {self.jid}: no debug sheet ({e})", flush=True)
            json.dump({"copy": False, "n": n}, open(self.h(sd, "done.json"), "w"))
            rendered[sid] = {"copy": False, "n": n}
            # the rendered frames and all masks stay (until the work folder is pruned) so the blend can be redone
            # without rendering again: h3img vrun reblend JOB
            for f in ("shot.mov", "pose.mov", "mask.mov", "prev.mov"):
                try:
                    os.remove(self.h(sd, f))
                except OSError:
                    pass
        self.finish_edit(info, shots, rendered, rw, rh, fw, fh, "replaced")

    def finish_edit(self, info, shots, rendered, rw, rh, fw, fh, verb):
        """Upscale what needs it, then write the whole video: edited shots from their frames, the rest from the
        source (enlarged by SeedVR2 too if the delivered size is above the source's)."""
        fps = (info["fps_num"], info["fps_den"])
        mult = fw / rw
        src_mult = max(fw / info["w"], fh / info["h"])      # enough for the W:H part of the source
        segs, changed = [], 0
        for s in shots:
            sid, n = s["id"], s["end"] - s["start"]
            r = rendered.get(s["id"])
            if r and not r.get("copy"):
                frames = [self.h(f"S{sid}", self.final_dir(f"S{sid}"), f"f{j:06d}.png") for j in range(n)]
                if mult > 1.01:
                    self.status(f"upscaling S{sid} to {fw}x{fh}")
                    frames = self.upscale_frames(frames, mult, f"S{sid}", fps)
                segs.append({"pngs": self.pngs_rel(frames)})
                changed += 1
            elif src_mult > 1.05 and self.job.get("upscale"):
                self.status(f"upscaling S{sid} (unchanged) to {fw}x{fh}")
                frames = self.mov_frames_via_upscale(f"S{sid}", n, src_mult, fps)
                segs.append({"pngs": self.pngs_rel(frames)})
            else:
                segs.append({"video": self.w("video.mp4"), "start": s["start"], "count": n})
        path, name = self.assemble(info, segs, fw, fh, verb)
        lines = [f"{changed} of {len(shots)} shot(s) {verb}; {fw}x{fh}, {info['seconds']:.1f} s"
                 + (" with the original sound" if info.get("audio") else "") + "."]
        if changed == 0:
            lines.append("Nothing matched what was asked in any shot - the video is unchanged.")
        lines += getattr(self, "notes", [])
        self.deliver([(path, name)], lines, "video")

    def mov_frames_via_upscale(self, sd, n, mult, fps):
        """Source frames of shot SD (src.mov) upscaled by SeedVR2, segment by segment."""
        out = []
        for k in range(0, n, SVR_SEG):
            cnt = min(SVR_SEG, n - k)
            done = self.h("up", f"{sd}-src-{k:06d}.json")
            if os.path.exists(done):
                out += json.load(open(done))
                continue
            os.makedirs(self.h("up", f"{sd}-src"), exist_ok=True)
            # cut the segment straight from the prepared video at source size
            s = [x for x in json.load(open(self.h("shots.json")))["shots"] if f"S{x['id']}" == sd][0]
            info = json.load(open(self.h("info.json")))
            self.tool("cut", self.w("video.mp4"), self.w("info.json"), s["start"] + k, cnt, _even(info["w"]),
                      _even(info["h"]), self.w("up", f"{sd}-seg.mov"), timeout=3600)
            res = self.graph(seedvr2_graph(self.put(self.h("up", f"{sd}-seg.mov"), "seg"), mult, self.seed,
                                           self.split, self.c))
            got = res.get("14") or []
            if len(got) != cnt:
                raise RuntimeError(f"SeedVR2 returned {len(got)} frames for {cnt}")
            keep = []
            for j, p in enumerate(got):
                q = self.h("up", f"{sd}-src", f"f{k + j:06d}.png")
                os.replace(p, q)
                keep.append(q)
            json.dump(keep, open(done, "w"))
            out += keep
            check_knock()
        return out

    def first_frame_ref(self, sd, s, n, people, present, targets, masks, rw, rh, info):
        """The reference SCAIL-2 does best with (official/community guidance: pose and framing close to the first
        frame): an early frame of this very shot in which the new characters already stand in the replaced
        people's places, poses and framing - a Qwen-Image-2.1 edit with the character pictures as extra pictures -
        cut out per character with SAM 3.1, only around the person each one replaces."""
        json.dump({"masks": {str(o): masks[str(o)] for objs in targets for o in objs}, "targets": targets,
                   "count": min(n, CHUNK), "w": rw, "h": rh, "out_prefix": self.w(sd, "near")},
                  open(self.h(sd, "near.json"), "w"))
        pick = json.loads(self.tool("nearmask", self.w(sd, "near.json"), timeout=600).splitlines()[-1])
        fw, fh = rw * 2, rh * 2
        self.tool("frame", self.w("video.mp4"), self.w("info.json"), s["start"] + pick["frame"], fw, fh,
                  self.w(sd, "f0.png"), timeout=600)
        descs, pics = [], []
        for kk, k in enumerate(present):
            cx = pick["cx"][kk]
            where = "on the left" if cx < 0.4 else ("on the right" if cx > 0.6 else "in the middle")
            pics.append(self.put(self.h(open(self.h(f"ref{k}.name")).read().strip()), f"char{kk}"))
            what = str(people[k].get("describe") or "the character").strip().rstrip(".")
            descs.append(f"replace the person {where} with the character in picture {kk + 2} ({what})")
        instruction = ("Picture 1 is a frame from a video. In picture 1, " + "; ".join(descs) + ". Each new "
                       "character takes exactly the same pose, position, size, body orientation, head direction and "
                       "framing as the person it replaces, holds the same objects in the same way, and is lit like "
                       "the scene. Keep everything else in picture 1 exactly as it is: the other people, the "
                       "background, the objects and the camera angle.")
        with open(self.h(sd, "edit-instruction.txt"), "w") as f:
            f.write(instruction)
        g = self.c.qwen_edit_graph(self.put(self.h(sd, "f0.png"), "f0"), instruction,
                                   {"w": fw, "h": fh, "res": 1328}, self.seed + 7, split=self.split,
                                   extra_images=pics)
        got = self.graph(g).get("12") or []
        if not got:
            raise RuntimeError("the first-frame edit returned no picture")
        os.replace(got[0], self.h(sd, "f0-edited.png"))
        items = []
        for kk, k in enumerate(present):
            res = self.graph(refmask_graph(self.put(self.h(sd, "f0-edited.png"), "edited"),
                                           people[k].get("ref_subject") or "character"))
            os.replace(res["5"][0], self.h(sd, f"cut{kk}.png"))
            items.append({"mask": self.w(sd, f"cut{kk}.png"), "near": self.w(sd, f"near{kk}.png"), "k": kk})
        json.dump({"w": rw, "h": rh, "image": self.w(sd, "f0-edited.png"), "out_image": self.w(sd, "r0.png"),
                   "out_mask": self.w(sd, "rm0.png"), "items": items}, open(self.h(sd, "refc.json"), "w"))
        self.tool("refcomposite", self.w(sd, "refc.json"), timeout=300)
        for d in (self.out, self.ws):
            if d:
                shutil.copyfile(self.h(sd, "f0-edited.png"), os.path.join(d, f"reference-S{s['id']}.png"))

    def source_path(self, p):
        rp = os.path.realpath(str(p or ""))
        wdir = os.path.realpath(str(self.job.get("workdir") or ""))
        if not (wdir.startswith(WORKROOT + os.sep) and rp.startswith(wdir + os.sep) and os.path.isfile(rp)):
            raise RuntimeError(f"{p!r} is not a file in this chat's workspace")
        return rp

    def shot_prompt(self, people, present):
        """SCAIL-2 wants the finished video described (official guidance: 'describe the video after replacement has
        already happened', with the character's clothes and the objects it handles; short prompts fail more often
        in replacement mode). Use the job's prompt when it is such a description; otherwise build one."""
        base = str(self.job.get("prompt") or "").strip()
        if len(base.split()) >= 25:
            return base
        who = " and ".join(str(people[k].get("describe") or "the character").strip().rstrip(".") for k in present)
        return (f"{who[0].upper() + who[1:]}, realistic and naturally lit, moving and gesturing exactly like a "
                f"person, in the scene of the video. " + base).strip()

    # ---- A/B check: the official SCAIL-2 workflow on the first 81 frames ----
    def run_scailtest(self):
        info = self.prep()
        rw, rh = render_size(info["w"], info["h"], self.job.get("quality") or "480p")
        n = min(CHUNK, info["frames"])
        L = frames_needed(n) if frames_needed(n) <= n else ((n - 1) // 4) * 4 + 1
        self.tool("cut", self.w("video.mp4"), self.w("info.json"), 0, L, rw, rh, self.w("drive.mov"), timeout=3600)
        src = self.source_path(self.job["reference"])
        ext = os.path.splitext(src)[1].lower()
        link_or_copy(src, self.h("ref" + ext))
        self.status("official SCAIL-2 workflow, first part only")
        g = scail_official_graph(self.put(self.h("drive.mov"), "drive"), self.put(self.h("ref" + ext), "ref"),
                                 self.job.get("ref_text") or "character", self.job.get("drive_text") or "person",
                                 int(self.job.get("obj_index") or 0), str(self.job.get("prompt") or ""), rw, rh, L,
                                 self.seed, self.job.get("turbo", True) is not False, self.split, self.c,
                                 fps=info["fps"])
        got = self.graph(g).get("27") or []
        if not got:
            raise RuntimeError("no video came back")
        self.deliver([(got[0], f"01-{rw}x{rh}-{int(round(L / info['fps']))}s-seed{self.seed}.mp4")],
                     [f"Official SCAIL-2 workflow (in-graph SAM 3.1 tracking, object {self.job.get('obj_index')} "
                      f"left to right, reference as is), {L} frames, prompt: {self.job.get('prompt')!r}"], "video")

    # ---- swap (Bernini-R) ----
    def run_swap(self):
        info = self.prep()
        quality = self.job.get("quality") or "480p"
        rw, rh = render_size(info["w"], info["h"], quality)
        fw, fh = final_size(rw, rh, info["w"], info["h"], self.job.get("upscale"))
        turbo = self.job.get("turbo", True) is not False
        shots = json.load(open(self.h("shots.json")))["shots"]
        want = self.job.get("shots")
        todo = [s for s in shots if s["id"] in want] if isinstance(want, list) and want else shots
        ref = None
        if self.job.get("reference"):
            src = self.source_path(self.job["reference"])
            ref = self.h("swapref" + os.path.splitext(src)[1].lower())
            link_or_copy(src, ref)
        task = "edit_ref" if ref else ("style" if self.job.get("mode") == "style" else "edit")
        prompt = BERNINI_TASK[task] + str(self.job["instruction"]).strip()
        fps = (info["fps_num"], info["fps_den"])
        rendered = {}
        for si, s in enumerate(todo, 1):
            sid, n = s["id"], s["end"] - s["start"]
            sd = f"S{sid}"
            os.makedirs(self.h(sd, "out"), exist_ok=True)
            if self.done(sd, "done.json"):
                rendered[sid] = json.load(open(self.h(sd, "done.json")))
                continue
            parts = [(k, min(CHUNK, n - k)) for k in range(0, n, CHUNK)]
            for ci, (cs, cnt) in enumerate(parts):
                if self.done(sd, f"c{ci}.ok"):
                    continue
                self.status(f"shot {si} of {len(todo)} (S{sid}): editing, part {ci + 1} of {len(parts)}")
                L = frames_needed(cnt)
                self.tool("cut", self.w("video.mp4"), self.w("info.json"), s["start"] + cs, cnt, rw, rh,
                          self.w(sd, "src.mov"), L, timeout=3600)
                g = bernini_graph(self.put(self.h(sd, "src.mov"), "src"), self.put(ref, "ref") if ref else None,
                                  prompt, rw, rh, L, self.seed + sid * 1000 + ci, turbo, self.split, self.c)
                got = self.graph(g).get("19") or []
                if len(got) != L:
                    raise RuntimeError(f"S{sid} part {ci + 1}: {len(got)} frames back, expected {L}")
                for j in range(cnt):
                    os.replace(got[j], self.h(sd, "out", f"f{cs + j:06d}.png"))
                self.mark(sd, f"c{ci}.ok")
                check_knock()
            json.dump({"copy": False, "n": n}, open(self.h(sd, "done.json"), "w"))
            rendered[sid] = {"copy": False, "n": n}
            try:
                os.remove(self.h(sd, "src.mov"))
            except OSError:
                pass
        self.finish_edit(info, shots, rendered, rw, rh, fw, fh, "edited")

    # ---- upscale / restore (SeedVR2) ----
    def run_upscale(self):
        info = self.prep()
        sw, sh_ = _even(info["w"]), _even(info["h"])
        target = self.job.get("target") or "2k"
        if target in TARGET_SHORT:
            mult = TARGET_SHORT[target] / min(sw, sh_)
        else:
            mult = float(target)
        mult = max(1.0, min(mult, 8.0))
        fw, fh = int(round(sw * mult / 2)) * 2, int(round(sh_ * mult / 2)) * 2
        shots = [{"id": 1, "start": 0, "end": info["frames"]}]
        segs = []
        n = info["frames"]
        frames = []
        for k in range(0, n, SVR_SEG):
            cnt = min(SVR_SEG, n - k)
            done = self.h("up", f"all-{k:06d}.json")
            if os.path.exists(done):
                frames += json.load(open(done))
                continue
            self.status(f"restoring and enlarging to {fw}x{fh}: {100 * k // n}% done")
            os.makedirs(self.h("up", "all"), exist_ok=True)
            self.tool("cut", self.w("video.mp4"), self.w("info.json"), k, cnt, sw, sh_, self.w("up", "seg.mov"),
                      timeout=3600)
            got = self.graph(seedvr2_graph(self.put(self.h("up", "seg.mov"), "seg"), mult, self.seed, self.split,
                                           self.c)).get("14") or []
            if len(got) != cnt:
                raise RuntimeError(f"SeedVR2 returned {len(got)} frames for {cnt}")
            keep = []
            for j, p in enumerate(got):
                q = self.h("up", "all", f"f{k + j:06d}.png")
                os.replace(p, q)
                keep.append(q)
            json.dump(keep, open(done, "w"))
            frames += keep
            check_knock()
        path, name = self.assemble(info, [{"pngs": self.pngs_rel(frames)}], fw, fh, "upscaled")
        self.deliver([(path, name)], [f"Restored and enlarged from {info['w']}x{info['h']} to {fw}x{fh} with "
                                      f"SeedVR2 7B; {info['seconds']:.1f} s"
                                      + (" with the original sound." if info.get("audio") else ".")], "video")

    # ---- story (MiniMax H3 Ref2VA) ----
    def run_story(self):
        clips = self.job.get("clips") or []
        if not clips:
            raise RuntimeError("no clip prompts (GLM's planning step did not run or failed - see 'h3img auto')")
        chars = self.job.get("characters") or []
        pics, voices = [], []
        for k, ch in enumerate(chars):
            if ch.get("picture"):
                src = self.source_path(ch["picture"])
                dst = self.h(f"char{k}{os.path.splitext(src)[1].lower()}")
                link_or_copy(src, dst)
                pics.append((ch["name"], dst))
            if ch.get("voice"):
                src = self.source_path(ch["voice"])
                dst = self.h(f"voice{k}{os.path.splitext(src)[1].lower()}")
                link_or_copy(src, dst)
                voices.append((ch["name"], dst))
        w, h = story_size(self.job.get("aspect") or "16:9", self.job.get("quality") or "768p")
        os.makedirs(self.h("clips"), exist_ok=True)
        done_clips = []
        for ci, cl in enumerate(clips):
            out = self.h("clips", f"c{ci:04d}.mp4")
            if not os.path.exists(out):
                self.status(f"clip {ci + 1} of {len(clips)}")
                names = cl.get("characters") or [n for n, _ in pics]
                use_p = [(n, p) for n, p in pics if n in names][:9]
                use_v = [(n, p) for n, p in voices if n in names][:3]
                guide = None
                if cl.get("continue") and ci > 0:
                    self.tool("lastframe", self.w("clips", f"c{ci - 1:04d}.mp4"), self.w("clips", "last.png"),
                              timeout=600)
                    guide = self.put(self.h("clips", "last.png"), "last")
                g = h3ref_graph(cl["prompt"], [self.put(p, "char") for _, p in use_p],
                                [self.put(p, "voice") for _, p in use_v], guide, w, h,
                                float(cl.get("seconds") or 10), self.seed + ci, self.split, self.c,
                                steps=int(self.job.get("steps") or 20))
                got = self.graph(g).get("15") or []
                if not got:
                    raise RuntimeError(f"clip {ci + 1}: no video came back")
                os.replace(got[0], out)
                check_knock()
            done_clips.append(out)
        json.dump(["/w/" + os.path.relpath(p, self.wd) for p in done_clips], open(self.h("clips.json"), "w"))
        self.status("joining the clips")
        self.tool("concat", self.w("clips.json"), self.w("story.mp4"), timeout=6 * 3600)
        secs = sum(float(c.get("seconds") or 10) for c in clips)
        up = self.job.get("upscale")
        if up:
            # enlarge the joined video like an 'upscale' job, keeping its sound
            self.job["source"] = None
            if not self.done("prep.ok"):
                self.tool("prep", self.w("story.mp4"), "30", self.w("video.mp4"), self.w("audio.wav"),
                          self.w("info.json"), timeout=3600)
                json.dump({"shots": [{"id": 1, "start": 0, "end": json.load(open(self.h("info.json")))["frames"]}]},
                          open(self.h("shots.json"), "w"))
                self.mark("prep.ok")
            self.job["target"] = up if up in TARGET_SHORT else "2k"
            return self.run_upscale()
        self.deliver([(self.h("story.mp4"), f"01-{w}x{h}-{int(round(secs))}s-seed{self.seed}.mp4")],
                     [f"{len(clips)} clips joined, about {secs / 60:.1f} min, {w}x{h} with sound (MiniMax H3 Ref2VA)."],
                     "video")

    # ---- picture edit (Qwen-Image-2.1) ----
    def run_picedit(self):
        src = self.source_path(self.job["source"])
        ext = os.path.splitext(src)[1].lower()
        link_or_copy(src, self.h("pic" + ext))
        iw, ih = [int(v) for v in self.tool("imgsize", self.w("pic" + ext)).split()]
        s = min(1.0, 2048 / max(iw, ih))
        ow, oh = max(32, int(round(iw * s / 32)) * 32), max(32, int(round(ih * s / 32)) * 32)
        self.status("editing the picture")
        name = self.put(self.h("pic" + ext), "pic")
        r = {"w": ow, "h": oh, "res": 1536}
        if self.job.get("mask"):                       # only the painted part may change
            msrc = self.source_path(self.job["mask"])
            mext = os.path.splitext(msrc)[1].lower()
            link_or_copy(msrc, self.h("mask" + mext))
            mw, mh = [int(v) for v in self.tool("imgsize", self.w("mask" + mext)).split()]
            if abs(mw * ih - mh * iw) > 0.02 * iw * ih:
                raise RuntimeError(f"the mask ({mw}x{mh}) does not have the picture's shape ({iw}x{ih})")
            mb = [int(v) for v in self.tool("maskbox", self.w("mask" + mext)).split()]
            if len(mb) == 2:
                raise RuntimeError("the mask is empty: nothing is painted")
            box = self.c.mask_box(mb[2:], mb[0], mb[1], ow, oh)   # edit a crop around the painted part
            g = self.c.masked_edit_graph(name, self.put(self.h("mask" + mext), "mask"), str(self.job["instruction"]),
                                         r, self.seed, split=self.split, box=box)
            how = "Edited inside the painted mask with Qwen-Image-2.1"
        else:
            g = self.c.qwen_edit_graph(name, str(self.job["instruction"]), r, self.seed, split=self.split)
            how = "Edited with Qwen-Image-2.1"
        got = self.graph(g).get("12") or []
        if not got:
            raise RuntimeError("the edit returned no picture")
        self.deliver([(got[0], f"01-{ow}x{oh}-seed{self.seed}.png")],
                     [f"{how}: {self.job['instruction']}"], "picture")


def _fit_map(iw, ih, w, h):
    if iw * h > ih * w:
        cw = round(ih * w / h)
        return w / cw, (iw - cw) // 2, 0
    if iw * h < ih * w:
        ch = round(iw * h / w)
        return w / iw, 0, (ih - ch) // 2
    return w / iw, 0, 0


def _even(v):
    return int(v) // 2 * 2


def scail_chunks(n):
    """(input start, input count, first output frame to keep, how many to keep) per chunk of an N-frame shot.
    Chunk 0: frames 0..80 (all kept). Chunk k: starts 5 frames before the first frame not yet made (those 5 come
    from the previous chunk and anchor it), the output's first 5 frames are dropped by the graph."""
    out, made = [], 0
    while made < n:
        if made == 0:
            cnt = min(CHUNK, n)
            out.append((0, cnt, 0, cnt))
            made = cnt
        else:
            cs = made - OVERLAP
            cnt = min(CHUNK, n - cs)
            out.append((cs, cnt, OVERLAP, cnt - OVERLAP))
            made = cs + cnt
    return out


def story_size(aspect, quality):
    full = {"16:9": (1344, 768), "9:16": (768, 1344), "1:1": (1024, 1024), "4:3": (1152, 864), "3:4": (864, 1152)}
    draft = {"16:9": (832, 480), "9:16": (480, 832), "1:1": (640, 640), "4:3": (736, 544), "3:4": (544, 736)}
    return (draft if quality in ("480p", "draft") else full).get(aspect, full["16:9"])


# ---- graphs (API format) ---------------------------------------------------------------------------------------
def track_graph(video_name, what):
    """SAM 3.1: track up to 8 people (WHAT) through a whole shot; one mask per object and frame."""
    g = {"1": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
         "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
         "3": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": M["sam"]}},
         "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 1], "text": what}},
         "5": {"class_type": "SAM3_VideoTrack", "inputs": {"images": ["2", 0], "model": ["3", 0], "conditioning": ["4", 0],
                                                           "detection_threshold": 0.4, "max_objects": 8,
                                                           "detect_interval": 1}}}
    for o in range(8):
        k = o + 1                                   # node ids 10-12, 20-22, ... 80-82 for objects 0-7
        g[f"{k}0"] = {"class_type": "SAM3_TrackToMask", "inputs": {"track_data": ["5", 0], "object_indices": str(o)}}
        g[f"{k}1"] = {"class_type": "MaskToImage", "inputs": {"mask": [f"{k}0", 0]}}
        g[f"{k}2"] = {"class_type": "SaveImage", "inputs": {"images": [f"{k}1", 0], "filename_prefix": f"trk{o}"}}
    return g


def refmask_graph(image_name, what):
    """SAM 3.1 cut-out of the character in a reference picture (union of everything matching WHAT)."""
    return {"1": {"class_type": "LoadImage", "inputs": {"image": image_name}},
            "2": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": M["sam"]}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 1], "text": what}},
            "4": {"class_type": "SAM3_Detect", "inputs": {"model": ["2", 0], "image": ["1", 0], "conditioning": ["3", 0],
                                                          "threshold": 0.4, "refine_iterations": 2,
                                                          "individual_masks": False}},
            "6": {"class_type": "MaskToImage", "inputs": {"mask": ["4", 0]}},
            "5": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "refmask"}}}


def scail_graph(pose, mask, refs, refmasks, prev, prompt, w, h, length, seed, turbo, split, client, relight=False,
                keep=None):
    """SCAIL-2 replacement, one chunk - the official 'Character Replacement (SCAIL-2 Int8 Base/Extend)' blueprints:
    DPO LoRA 1.0, lightx2v 0.8 (turbo: 6 steps cfg 1, else 40 steps cfg 5), shift 5, euler/simple; the sigmas
    come from the LoRA model as in the blueprint; extensions drop the 5 anchor frames and match colours to the last
    previous frame (reinhard_lab, per frame)."""
    g = {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": M["scail"], "weight_dtype": "default"}},
         "2": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": M["scail_dpo"],
                                                               "strength_model": 1.0}},
         "5": {"class_type": "CLIPLoader", "inputs": {"clip_name": M["umt5"], "type": "wan", "device": "default"}},
         "6": {"class_type": "VAELoader", "inputs": {"vae_name": M["wan_vae"]}},
         "7": {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": M["clipv"]}},
         "8": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["5", 0], "text": prompt}},
         "9": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["5", 0], "text": ""}},
         "10": {"class_type": "LoadVideo", "inputs": {"file": pose}},
         "11": {"class_type": "GetVideoComponents", "inputs": {"video": ["10", 0]}},
         "12": {"class_type": "LoadVideo", "inputs": {"file": mask}},
         "13": {"class_type": "GetVideoComponents", "inputs": {"video": ["12", 0]}}}
    model = ["2", 0]
    if relight:                                       # SCAIL-2's relighting LoRA, released for replacement mode
        g["44"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": model, "lora_name": M["scail_relight"],
                                                                   "strength_model": 1.0}}
        model = ["44", 0]
    if turbo:
        g["3"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": model, "lora_name": M["lx_i2v"],
                                                                  "strength_model": 0.8}}
        model = ["3", 0]
    g["4"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": model, "shift": 5.0}}
    for i, (r, m) in enumerate(zip(refs, refmasks)):
        g[f"40{i}"] = {"class_type": "LoadImage", "inputs": {"image": r}}
        g[f"41{i}"] = {"class_type": "LoadImage", "inputs": {"image": m}}
    if len(refs) == 1:
        ref, refm = ["400", 0], ["410", 0]
    else:
        g["42"] = {"class_type": "BatchImagesNode", "inputs": {f"images.image{i}": [f"40{i}", 0] for i in range(len(refs))}}
        g["43"] = {"class_type": "BatchImagesNode", "inputs": {f"images.image{i}": [f"41{i}", 0] for i in range(len(refs))}}
        ref, refm = ["42", 0], ["43", 0]
    g["14"] = {"class_type": "CLIPVisionEncode", "inputs": {"clip_vision": ["7", 0], "image": ref, "crop": "none"}}
    sc = {"positive": ["8", 0], "negative": ["9", 0], "vae": ["6", 0], "width": w, "height": h, "length": length,
          "batch_size": 1, "pose_strength": 1.0, "pose_start": 0.0, "pose_end": 1.0, "video_frame_offset": 0,
          "previous_frame_count": OVERLAP, "replacement_mode": True, "reference_image": ref,
          "clip_vision_output": ["14", 0], "pose_video": ["11", 0], "pose_video_mask": ["13", 0],
          "reference_image_mask": refm}
    if prev:
        g["15"] = {"class_type": "LoadVideo", "inputs": {"file": prev}}
        g["16"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["15", 0]}}
        sc["previous_frames"] = ["16", 0]
    g["17"] = {"class_type": "WanSCAILToVideo", "inputs": sc}
    g["18"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}}
    g["19"] = {"class_type": "BasicScheduler", "inputs": {"model": model, "scheduler": "simple",
                                                          "steps": 6 if turbo else 40, "denoise": 1.0}}
    g["20"] = {"class_type": "SamplerCustom", "inputs": {"model": ["4", 0], "add_noise": True, "noise_seed": seed,
                                                         "cfg": 1.0 if turbo else 5.0, "positive": ["17", 0],
                                                         "negative": ["17", 1], "sampler": ["18", 0],
                                                         "sigmas": ["19", 0], "latent_image": ["17", 2]}}
    if keep:   # keep the rest: start from the encoded original (+ previous part) and let the sampler change only the
        # masked area (ComfyUI's latent noise mask - the same mechanism WanSCAILToVideo uses for its anchor frames)
        g["50"] = {"class_type": "LoadVideo", "inputs": {"file": keep[0]}}
        g["51"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["50", 0]}}
        g["52"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["51", 0], "vae": ["6", 0]}}
        g["55"] = {"class_type": "LoadVideo", "inputs": {"file": keep[1]}}
        g["56"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["55", 0]}}
        g["57"] = {"class_type": "ImageToMask", "inputs": {"image": ["56", 0], "channel": "red"}}
        g["53"] = {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["52", 0], "mask": ["57", 0]}}
        g["20"]["inputs"]["latent_image"] = ["53", 0]
    g["21"] = {"class_type": "VAEDecode", "inputs": {"samples": ["20", 1], "vae": ["6", 0]}}
    final = ["21", 0]
    if prev and keep:
        g["22"] = {"class_type": "ImageFromBatch", "inputs": {"image": ["21", 0], "batch_index": OVERLAP, "length": 4096}}
        final = ["22", 0]
    elif prev:
        g["22"] = {"class_type": "ImageFromBatch", "inputs": {"image": ["21", 0], "batch_index": OVERLAP, "length": 4096}}
        g["23"] = {"class_type": "ImageFromBatch", "inputs": {"image": ["16", 0], "batch_index": -1, "length": 1}}
        g["24"] = {"class_type": "ColorTransfer", "inputs": {"image_target": ["22", 0], "image_ref": ["23", 0],
                                                             "method": "reinhard_lab", "source_stats": "per_frame",
                                                             "strength": 1.0}}
        final = ["24", 0]
    g["25"] = {"class_type": "SaveImage", "inputs": {"images": final, "filename_prefix": "scail"}}
    users = {("8", "clip"): "5", ("9", "clip"): "5", ("17", "vae"): "6", ("21", "vae"): "6"}
    if keep:
        users[("52", "vae")] = "6"
    return client._split_devices(g, ["5"], ["6"], users) if split else g


def scail_official_graph(video, ref, ref_text, drive_text, obj_index, prompt, w, h, length, seed, turbo, split, client,
                         fps=24.0):
    """The official 'Character Replacement (SCAIL-2 Int8 Base)' blueprint as an API graph, unchanged: SAM 3.1 tracks
    the driving video (DRIVE_TEXT) and the reference picture (REF_TEXT) inside the graph, SCAIL2ColoredMask
    (left_to_right, replacement mode) picks OBJ_INDEX, the raw reference goes in as is. For checking h3vid's own
    preparation against it. Saves an MP4 without sound."""
    g = scail_graph(video, "MASK-UNUSED", [ref], ["MASK-UNUSED"], None, prompt, w, h, length, seed, turbo, False, client)
    for k in ("12", "13", "410"):
        g.pop(k, None)
    g["50"] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": M["sam"]}}
    g["51"] = {"class_type": "CLIPTextEncode", "inputs": {"clip": ["50", 1], "text": drive_text}}
    g["52"] = {"class_type": "CLIPTextEncode", "inputs": {"clip": ["50", 1], "text": ref_text}}
    g["53"] = {"class_type": "SAM3_VideoTrack", "inputs": {"images": ["11", 0], "model": ["50", 0], "conditioning": ["51", 0],
                                                           "detection_threshold": 0.5, "max_objects": 4,
                                                           "detect_interval": 1}}
    g["54"] = {"class_type": "SAM3_VideoTrack", "inputs": {"images": ["400", 0], "model": ["50", 0],
                                                           "conditioning": ["52", 0], "detection_threshold": 0.5,
                                                           "max_objects": 4, "detect_interval": 1}}
    g["55"] = {"class_type": "SCAIL2ColoredMask", "inputs": {"driving_track_data": ["53", 0], "ref_track_data": ["54", 0],
                                                             "object_indices": str(obj_index), "sort_by": "left_to_right",
                                                             "replacement_mode": True}}
    sc = g["17"]["inputs"]
    sc["pose_video_mask"], sc["reference_image_mask"] = ["55", 0], ["55", 1]
    g.pop("25")
    g["26"] = {"class_type": "CreateVideo", "inputs": {"images": ["21", 0], "fps": float(fps)}}
    g["27"] = {"class_type": "SaveVideo", "inputs": {"video": ["26", 0], "filename_prefix": "official", "format": "mp4",
                                                     "format.codec": "auto"}}
    users = {("8", "clip"): "5", ("9", "clip"): "5", ("17", "vae"): "6", ("21", "vae"): "6"}
    return client._split_devices(g, ["5"], ["6"], users) if split else g


def bernini_graph(src, ref, prompt, w, h, length, seed, turbo, split, client):
    """Bernini-R video edit, one chunk - the official 'Video Edit (Bernini-R)' blueprint: high-noise then low-noise
    model, res_multistep/simple; turbo: lightx2v T2V LoRA at 3.0 (high) / 1.5 (low), 6 steps split at 3, cfg 1;
    else 40 steps split at 20, cfg 5. Sigmas from the low-noise model, as in the blueprint."""
    g = {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": M["bern_hi"], "weight_dtype": "default"}},
         "2": {"class_type": "UNETLoader", "inputs": {"unet_name": M["bern_lo"], "weight_dtype": "default"}},
         "5": {"class_type": "CLIPLoader", "inputs": {"clip_name": M["umt5"], "type": "wan", "device": "default"}},
         "6": {"class_type": "VAELoader", "inputs": {"vae_name": M["wan_vae"]}},
         "7": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["5", 0], "text": prompt}},
         "8": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["5", 0], "text": BERNINI_NEG}},
         "9": {"class_type": "LoadVideo", "inputs": {"file": src}},
         "10": {"class_type": "GetVideoComponents", "inputs": {"video": ["9", 0]}}}
    hi, lo = ["1", 0], ["2", 0]
    if turbo:
        g["3"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": M["lx_t2v"],
                                                                  "strength_model": 3.0}}
        g["4"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["2", 0], "lora_name": M["lx_t2v"],
                                                                  "strength_model": 1.5}}
        hi, lo = ["3", 0], ["4", 0]
    bc = {"positive": ["7", 0], "negative": ["8", 0], "vae": ["6", 0], "width": w, "height": h, "length": length,
          "batch_size": 1, "source_video": ["10", 0], "ref_max_size": 848}
    if ref:
        g["11"] = {"class_type": "LoadImage", "inputs": {"image": ref}}
        bc["reference_images.reference_image_0"] = ["11", 0]
    g["12"] = {"class_type": "BerniniConditioning", "inputs": bc}
    g["13"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}}
    g["14"] = {"class_type": "BasicScheduler", "inputs": {"model": ["2", 0], "scheduler": "simple",
                                                          "steps": 6 if turbo else 40, "denoise": 1.0}}
    g["15"] = {"class_type": "SplitSigmas", "inputs": {"sigmas": ["14", 0], "step": 3 if turbo else 20}}
    cfg = 1.0 if turbo else 5.0
    g["16"] = {"class_type": "SamplerCustom", "inputs": {"model": hi, "add_noise": True, "noise_seed": seed, "cfg": cfg,
                                                         "positive": ["12", 0], "negative": ["12", 1],
                                                         "sampler": ["13", 0], "sigmas": ["15", 0],
                                                         "latent_image": ["12", 2]}}
    g["17"] = {"class_type": "SamplerCustom", "inputs": {"model": lo, "add_noise": False, "noise_seed": 0, "cfg": cfg,
                                                         "positive": ["12", 0], "negative": ["12", 1],
                                                         "sampler": ["13", 0], "sigmas": ["15", 1],
                                                         "latent_image": ["16", 0]}}
    g["18"] = {"class_type": "VAEDecode", "inputs": {"samples": ["17", 0], "vae": ["6", 0]}}
    g["19"] = {"class_type": "SaveImage", "inputs": {"images": ["18", 0], "filename_prefix": "bernini"}}
    users = {("7", "clip"): "5", ("8", "clip"): "5", ("12", "vae"): "6", ("18", "vae"): "6"}
    return client._split_devices(g, ["5"], ["6"], users) if split else g


def seedvr2_graph(video, mult, seed, split, client):
    """SeedVR2 7B restoration/upscale of one segment - the official 'Upscale Video (SeedVR2 3B Int8)' blueprint
    with the 7B model: lanczos pre-scale by MULT, tiled VAE (512/128, 64/8), 1 step euler/simple cfg 1, latent split
    into temporal chunks that fit the free VRAM (2 latent frames overlap), colour matched in Lab."""
    g = {"1": {"class_type": "LoadVideo", "inputs": {"file": video}},
         "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
         "3": {"class_type": "ResizeImageMaskNode", "inputs": {"input": ["2", 0], "resize_type": "scale by multiplier",
                                                               "resize_type.multiplier": round(float(mult), 4),
                                                               "scale_method": "lanczos"}},
         "4": {"class_type": "SeedVR2Preprocess", "inputs": {"resized_images": ["3", 0]}},
         "5": {"class_type": "VAELoader", "inputs": {"vae_name": M["svr_vae"]}},
         "6": {"class_type": "UNETLoader", "inputs": {"unet_name": M["svr"], "weight_dtype": "default"}},
         "7": {"class_type": "VAEEncodeTiled", "inputs": {"pixels": ["4", 0], "vae": ["5", 0], "tile_size": 512,
                                                          "overlap": 128, "temporal_size": 64, "temporal_overlap": 8}},
         "8": {"class_type": "SeedVR2TemporalChunk", "inputs": {"latent": ["7", 0], "temporal_overlap": 2,
                                                                "chunking_mode": "auto"}},
         "9": {"class_type": "SeedVR2Conditioning", "inputs": {"model": ["6", 0], "vae_conditioning": ["8", 0]}},
         "10": {"class_type": "KSampler", "inputs": {"model": ["6", 0], "seed": seed, "steps": 1, "cfg": 1.0,
                                                     "sampler_name": "euler", "scheduler": "simple",
                                                     "positive": ["9", 0], "negative": ["9", 1],
                                                     "latent_image": ["8", 0], "denoise": 1.0}},
         "11": {"class_type": "SeedVR2TemporalMerge", "inputs": {"latents": ["10", 0], "temporal_overlap": ["8", 1]}},
         "12": {"class_type": "VAEDecodeTiled", "inputs": {"samples": ["11", 0], "vae": ["5", 0], "tile_size": 512,
                                                           "overlap": 128, "temporal_size": 64, "temporal_overlap": 8}},
         "13": {"class_type": "SeedVR2PostProcessing", "inputs": {"images": ["12", 0], "original_resized_images": ["3", 0],
                                                                  "color_correction_method": "lab"}},
         "14": {"class_type": "SaveImage", "inputs": {"images": ["13", 0], "filename_prefix": "svr"}}}
    return client._split_devices(g, [], ["5"], {("7", "vae"): "5", ("12", "vae"): "5"}) if split else g


def h3ref_graph(prompt, pics, voices, guide, w, h, seconds, seed, split, client, steps=20):
    """MiniMax H3 Ref2VA clip with sound - ComfyUI's R2V template settings: 20 steps, res_multistep/simple,
    BasicGuider (cfg 1), the model's own shifts (video 12, audio 3), ref_image_size 'match'. A continuing clip gets
    the previous clip's last frame anchored at frame 0 (MiniMax H3 Add Guide)."""
    g = {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": M["h3ref"], "weight_dtype": "default"}},
         "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": M["h3te"], "type": "minimax", "device": "default"}},
         "3": {"class_type": "VAELoader", "inputs": {"vae_name": M["h3vae"]}},
         "4": {"class_type": "VAELoader", "inputs": {"vae_name": M["h3avae"]}}}
    ref = {"clip": ["2", 0], "vae": ["3", 0], "audio_vae": ["4", 0], "prompt": prompt, "width": w, "height": h,
           "length": client.video_length(seconds), "ref_image_size": "match"}
    for i, p in enumerate(pics):
        g[f"3{i}0"] = {"class_type": "LoadImage", "inputs": {"image": p}}
        ref[f"ref_images.ref_image_{i}"] = [f"3{i}0", 0]
    for i, a in enumerate(voices):
        g[f"4{i}0"] = {"class_type": "LoadAudio", "inputs": {"audio": a}}
        ref[f"ref_audios.ref_audio_{i}"] = [f"4{i}0", 0]
    g["5"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": ref}
    cond = ["5", 0]
    if guide:
        g["60"] = {"class_type": "LoadImage", "inputs": {"image": guide}}
        g["6"] = {"class_type": "MiniMaxH3AddGuide", "inputs": {"positive": ["5", 0], "vae": ["3", 0],
                                                                "latent": ["5", 1], "image": ["60", 0], "frame_idx": 0}}
        cond = ["6", 0]
    g.update({
        "7": {"class_type": "BasicGuider", "inputs": {"model": ["1", 0], "conditioning": cond}},
        "8": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "9": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "10": {"class_type": "BasicScheduler", "inputs": {"model": ["1", 0], "scheduler": "simple", "steps": steps,
                                                          "denoise": 1.0}},
        "11": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["8", 0], "guider": ["7", 0],
                                                                 "sampler": ["9", 0], "sigmas": ["10", 0],
                                                                 "latent_image": ["5", 1]}},
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
        "13": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["11", 0], "vae": ["4", 0]}},
        "14": {"class_type": "CreateVideo", "inputs": {"images": ["12", 0], "fps": 24.0, "audio": ["13", 0],
                                                       "bit_depth": "auto", "color_space": "sRGB",
                                                       "chroma_subsampling": "auto", "codec": "none"}},
        "15": {"class_type": "SaveVideo", "inputs": {"video": ["14", 0], "filename_prefix": "story", "format": "mp4",
                                                     "format.codec": "auto"}}})
    users = {("5", "clip"): "2", ("5", "vae"): "3", ("5", "audio_vae"): "4", ("12", "vae"): "3", ("13", "vae"): "4"}
    if guide:
        users[("6", "vae")] = "3"
    return client._split_devices(g, ["2"], ["3", "4"], users) if split else g


# H3Remover's fixed editing instruction (infer.py at chenkangjie1123/H3Remover@5895f5c), verbatim
H3REMOVER_PROMPT = (
    'Edit <Video 1>, the original RGB video. <Video 2> shows the same video with '
    'the selected target objects highlighted by translucent red masks with white outlines. '
    'Remove every highlighted target object throughout the video, including its associated '
    'cast shadows, reflections, headlights, emitted light and light spill. Reconstruct the '
    'revealed background coherently across frames. Preserve all unrelated objects, scene '
    'details, colors, textures, lighting, camera motion and timing. Do not remove unrelated '
    'shadows, reflections or light sources. Do not reproduce the masks or white outlines. '
    'Output only the edited original video, without blur, flicker or added objects.'
)
H3REMOVER_FRAMES = 124            # the window it was trained and evaluated on (5.17 s at 24 fps)


def h3remove_graph(src_mov, ann_mov, w, h, seed, steps, split, client):
    """H3Remover on titan's int8 H3 Ref2VA in ComfyUI: <Video 1> = the clip, <Video 2> = the same clip with the targets
    in translucent red with white outlines, its fixed prompt, its LoRA at 1.0 (rank/alpha 16, converted exactly to
    ComfyUI's fused qkv), the checkpoint's own sampling (guidance-distilled: one pass per step, rectified-flow Euler,
    video shift 12 - as diffusers' MiniMaxH3Scheduler), 50 steps like its reference script, 124 frames."""
    g = {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": M["h3ref"], "weight_dtype": "default"}},
         "16": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": M["h3remover"],
                                                                "strength_model": 1.0}},
         "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": M["h3te"], "type": "minimax", "device": "default"}},
         "3": {"class_type": "VAELoader", "inputs": {"vae_name": M["h3vae"]}},
         "4": {"class_type": "VAELoader", "inputs": {"vae_name": M["h3avae"]}},
         "20": {"class_type": "LoadVideo", "inputs": {"file": src_mov}},
         "21": {"class_type": "GetVideoComponents", "inputs": {"video": ["20", 0]}},
         "22": {"class_type": "LoadVideo", "inputs": {"file": ann_mov}},
         "23": {"class_type": "GetVideoComponents", "inputs": {"video": ["22", 0]}},
         "5": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {
             "clip": ["2", 0], "vae": ["3", 0], "audio_vae": ["4", 0], "prompt": H3REMOVER_PROMPT, "width": w,
             "height": h, "length": H3REMOVER_FRAMES, "ref_image_size": "match",
             "ref_videos.ref_video_0": ["21", 0], "ref_videos.ref_video_1": ["23", 0]}},
         "7": {"class_type": "BasicGuider", "inputs": {"model": ["16", 0], "conditioning": ["5", 0]}},
         "8": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
         "9": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
         "10": {"class_type": "BasicScheduler", "inputs": {"model": ["16", 0], "scheduler": "simple", "steps": steps,
                                                           "denoise": 1.0}},
         "11": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["8", 0], "guider": ["7", 0],
                                                                  "sampler": ["9", 0], "sigmas": ["10", 0],
                                                                  "latent_image": ["5", 1]}},
         "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
         "13": {"class_type": "SaveImage", "inputs": {"images": ["12", 0], "filename_prefix": "remove"}}}
    users = {("5", "clip"): "2", ("5", "vae"): "3", ("5", "audio_vae"): "4", ("12", "vae"): "3"}
    return client._split_devices(g, ["2"], ["3", "4"], users) if split else g


# ---- checking graphs against the running server ----------------------------------------------------------------
def check_graph(info, g, label):
    """Every node exists, every required input is given, every given input is known, every literal choice (model
    files, samplers, ...) is allowed. Returns a list of problems."""
    probs = []
    for nid, node in g.items():
        ct = node["class_type"]
        if ct not in info:
            probs.append(f"{label}: node {nid}: {ct} does not exist on this server")
            continue
        spec = info[ct].get("input") or {}
        req, opt = spec.get("required") or {}, spec.get("optional") or {}
        known = dict(req, **opt)
        given = node["inputs"]
        for name in req:
            if name not in given and not any(k.startswith(name + ".") for k in given):
                probs.append(f"{label}: {ct} ({nid}): required input '{name}' missing")
        for name, val in given.items():
            base = name.split(".", 1)[0]
            if name not in known and base not in known:
                probs.append(f"{label}: {ct} ({nid}): unknown input '{name}'")
                continue
            if isinstance(val, list):                   # a link
                if len(val) != 2 or str(val[0]) not in g:
                    probs.append(f"{label}: {ct} ({nid}): input '{name}' links to missing node {val[0]}")
                continue
            s = known.get(name)
            if s is None:
                continue
            opts = None
            if isinstance(s[0], list):
                opts = s[0]
            elif s[0] == "COMBO" and len(s) > 1 and isinstance(s[1], dict):
                opts = s[1].get("options")
            if opts is not None and val not in opts and not str(name).endswith(("file", "image", "audio", "video")):
                probs.append(f"{label}: {ct} ({nid}): '{name}' = {val!r} is not available "
                             f"({len(opts)} choices; e.g. {opts[:3]})")
    return probs


def check_all(sock, client):
    st, info = client.call(sock, "GET", "/object_info", timeout=120)
    if st != 200:
        sys.exit(f"h3vid: /object_info: HTTP {st}")
    graphs = {
        "character swap (H3, openjutsu pipeline)": h3swap_graph("x.mp4", ["a.png"], ["the man holding the tray"],
                                                                split=True, client=client),
        "character swap (H3, a cat)": h3swap_graph("x.mp4", ["a.png"], ["the person on the right"], kind="cat",
                                                   split=True, client=client),
        "character swap (H3, 2 people, hats, no lip-sync)": h3swap_graph(
            "x.mp4", ["a.png", "b.png"], ["the chef", ""], hat_fix=True, no_lip_sync=True, start=60, length=55,
            load_short=("width", 736), split=True, client=client),
        "track (SAM 3.1)": track_graph("x.mov", "person"),
        "clean plate (H3Remover on H3 Ref2VA)": h3remove_graph("s.mov", "a.mov", 544, 960, 1, 50, True, client),
        "reference cut-out": refmask_graph("x.png", "cat"),
        "replace part 1 (SCAIL-2, turbo)": scail_graph("p.mov", "m.mov", ["r.png"], ["rm.png"], None, "x", 480, 832,
                                                       81, 1, True, True, client, relight=True),
        "replace part 2+ (SCAIL-2, keep the rest)": scail_graph("p.mov", "m.mov", ["r.png"], ["rm.png"], "prev.mov", "x",
                                                                480, 832, 81, 1, True, True, client, relight=True,
                                                                keep=("b.mov", "k.mov")),
        "replace part 2+ (SCAIL-2, 2 people, full)": scail_graph("p.mov", "m.mov", ["r.png", "r2.png"],
                                                                 ["rm.png", "rm2.png"], "prev.mov", "x", 832, 480, 81,
                                                                 1, False, True, client),
        "swap (Bernini-R, turbo, reference)": bernini_graph("s.mov", "r.png", "x", 480, 832, 81, 1, True, True, client),
        "swap (Bernini-R, full)": bernini_graph("s.mov", None, "x", 480, 832, 81, 1, False, True, client),
        "upscale (SeedVR2 7B)": seedvr2_graph("s.mov", 2.0, 1, True, client),
        "story clip (H3 Ref2VA, continuing, voice)": h3ref_graph("x", ["a.png", "b.png"], ["v.wav"], "g.png", 1344, 768,
                                                                10, 1, True, client),
        "picture edit (Qwen-Image-2.1)": client.qwen_edit_graph("x.png", "x", {"w": 1024, "h": 1024, "res": 1536}, 1,
                                                                split=True),
        "first-frame reference (Qwen-Image-2.1, 2 pictures)": client.qwen_edit_graph(
            "x.png", "x", {"w": 1664, "h": 960, "res": 1328}, 1, split=True, extra_images=["c.png"]),
    }
    bad = 0
    for label, g in graphs.items():
        p = check_graph(info, g, label)
        bad += len(p)
        print(f"  {'OK  ' if not p else 'FAIL'} {label}" + "".join(f"\n       {x}" for x in p), flush=True)
    return bad == 0


# ---- knock: answer for GLM while it is stopped ---------------------------------------------------------------------
def knock_server(path, flag):
    """Listens on GLM's socket while GLM is stopped. A chat request (POST to /v1/...) leaves FLAG (the video job
    pauses after its current part, then GLM starts) and gets HTTP 503 with a message the chat shows; everything
    else (model list, metrics) gets 503 without a knock."""
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o077)
    srv.bind(path)
    os.umask(old)
    srv.listen(16)
    msg = ("Titan is rendering a video right now, so GLM is stopped. It finishes the part it is on (usually a few "
           "minutes), then GLM starts again - send your message again in about 3-5 minutes. The video continues "
           "by itself afterwards.")
    body = json.dumps({"error": {"message": msg, "type": "server_busy", "code": 503}}).encode()

    def serve(conn):
        try:
            conn.settimeout(10)
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 65536:
                part = conn.recv(4096)
                if not part:
                    break
                data += part
            line = data.split(b"\r\n", 1)[0].decode(errors="replace")
            if line.startswith("POST /v1/"):
                if not os.path.exists(flag):
                    with open(flag, "w") as f:
                        f.write(str(time.time()))
                    print(f"h3vid: a chat message arrived ({line.split()[1]}) - pausing after this part", flush=True)
            conn.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\nRetry-After: 240\r\n"
                         b"Connection: close\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        except OSError:
            pass
        finally:
            conn.close()
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=serve, args=(conn,), daemon=True).start()


# ---- tonight's jobs ----------------------------------------------------------------------------------------------
def move_due(later, queue):
    now = time.time()
    for fn in sorted(os.listdir(later)) if os.path.isdir(later) else []:
        if not fn.endswith(".json"):
            continue
        p = os.path.join(later, fn)
        try:
            j = json.load(open(p))
        except (OSError, ValueError):
            continue
        if float(j.get("not_before") or 0) <= now:
            os.replace(p, os.path.join(queue, fn))
            print(f"h3vid: job {fn[:-5]} is due now", flush=True)


# ---- GLM writes the clips of a long video ------------------------------------------------------------------------
PLAN_BEATS = """You are planning a long video made of clips of {sec} seconds each, rendered one by one by a video model
that keeps characters consistent from reference pictures. Write the beats for clips {a} to {b} of {n}.

Title: {title}
Style: {style}
Characters (each has a reference picture{voices}): {chars}
Outline of the whole video:
{outline}
{before}
Answer with JSON only: {{"beats": [{{"n": clip number, "beat": "what happens in this clip, 1-3 sentences, with any
spoken lines in double quotes and who says them", "characters": ["names in this clip"], "continue": true if this clip
continues the previous clip's shot without a cut, else false}}]}}"""

PLAN_PROMPT = """Write the video model prompts for these clips. The model is MiniMax H3 in full-reference mode; follow
its official prompt structure exactly, six sections in this order, each starting with its name on its own line:
subject_definitions, summary, retention_analysis, detailed_description, overall_soundscape, non_diegetic_music.
- subject_definitions: one line per reference. Reference pictures are numbered per clip in this order: {piclist}.
  Write e.g. "<Subject 1> is the person in <Picture 1>, ..." describing that character's look.{voicenote}
- summary: starts with a task tag in square brackets, e.g. [reference generation] or
  [reference generation + audio reference]; then one sentence.
- retention_analysis: one line per label, e.g. "<Subject 1> (appears in [Shot 1]): fully_preserved - face,
  hairstyle and clothing are retained."  Audio references use: reference.
- detailed_description: one or two style sentences, then [Shot 1] ..., and for later cuts
  "[Shot 2] At 00:04.000, ...". 350-500 words. Spoken lines: speaker ids (S1), (S2); a referenced speaker is
  "<Subject 1> (S1)"; the line itself inside <d>[English] ...</d>. Say what should appear; never write negatives.
- overall_soundscape: ambience and physical sounds. non_diegetic_music: background music, or N/A.
Style of the whole video: {style}
Clips (each {sec} seconds):
{clips}
Answer with JSON only: {{"prompts": [{{"n": clip number, "prompt": "the six sections as one string with \\n line
breaks"}}]}}"""


def glm_json(client, gsock, text, answer=9000):
    """One GLM call with a big answer room (prompts are long); returns the last JSON object."""
    st, models = client.call(gsock, "GET", "/v1/models", timeout=10)
    if st != 200 or not (models or {}).get("data"):
        raise RuntimeError("GLM is not answering")
    body = client.glm_body(models["data"][0]["id"], [{"role": "user", "content": text}], 0.7, "high", 3072)
    body["max_tokens"] = 3072 + answer
    st, r = client.call(gsock, "POST", "/v1/chat/completions", body, timeout=1800)
    if st != 200:
        raise RuntimeError(f"GLM refused (HTTP {st}): {json.dumps(r)[:300]}")
    msg = r["choices"][0]["message"]
    return client.last_json_object(msg.get("content") or "")


def plan_jobs(client, gsock, queue):
    for fn in sorted(os.listdir(queue)):
        p = os.path.join(queue, fn)
        if not fn.endswith(".json"):
            continue
        try:
            job = json.load(open(p))
        except (OSError, ValueError):
            continue
        if job.get("vjob") != "story" or job.get("clips"):
            continue
        try:
            plan_story(client, gsock, job, p)
        except (OSError, RuntimeError, ValueError, KeyError) as e:
            print(f"h3vid: planning job {job.get('id')} failed: {e} - it will be tried again", flush=True)


def plan_story(client, gsock, job, path):
    sec = int(job.get("clip_seconds") or 10)
    chars = job.get("characters") or []
    names = [c["name"] for c in chars]
    n = int(job.get("n_clips") or max(1, math.ceil(float(job.get("minutes") or 1) * 60 / sec)))
    beats = job.get("beats") or []
    while len(beats) < n:
        a, b = len(beats) + 1, min(n, len(beats) + 30)
        before = ("The clips so far end like this:\n" + "\n".join(f"{x['n']}. {x['beat']}" for x in beats[-6:])) \
            if beats else ""
        print(f"h3vid: GLM writes the beats of clips {a}-{b} of {n} (job {job['id']})", flush=True)
        r = glm_json(client, gsock, PLAN_BEATS.format(
            sec=sec, a=a, b=b, n=n, title=job.get("title") or "", style=job.get("style") or "",
            chars="; ".join(f"{c['name']}: {c.get('description') or ''}" for c in chars),
            voices=" and some a voice sample" if any(c.get("voice") for c in chars) else "",
            outline=job.get("outline") or "", before=before), answer=6000)
        got = [x for x in r.get("beats") or [] if isinstance(x, dict) and str(x.get("beat") or "").strip()]
        if not got:
            raise RuntimeError("GLM returned no beats")
        for x in got[:b - a + 1]:
            beats.append({"n": len(beats) + 1, "beat": str(x["beat"]).strip()[:1500],
                          "characters": [c for c in (x.get("characters") or []) if c in names] or names,
                          "continue": bool(x.get("continue")) and len(beats) > 0})
        job["beats"] = beats
        _save_job(path, job)
    clips = job.get("clips_partial") or []
    while len(clips) < n:
        batch = beats[len(clips):len(clips) + 4]
        print(f"h3vid: GLM writes the prompts of clips {batch[0]['n']}-{batch[-1]['n']} of {n} (job {job['id']})",
              flush=True)
        txt = []
        for x in batch:
            pl = [c for c in names if c in x["characters"] and any(cc["name"] == c and cc.get("picture") for cc in chars)]
            vl = [c for c in names if c in x["characters"] and any(cc["name"] == c and cc.get("voice") for cc in chars)]
            txt.append(f"Clip {x['n']}: {x['beat']}\n  references: " + (", ".join(
                f"<Picture {i + 1}> = {c}" for i, c in enumerate(pl)) or "none") + ("; voices: " + ", ".join(
                f"<Audio {i + 1}> = {c}" for i, c in enumerate(vl)) if vl else "") +
                (" (continues the previous clip's shot: its last frame is the first frame)" if x["continue"] else ""))
        vchars = [c["name"] for c in chars if c.get("voice")]
        r = glm_json(client, gsock, PLAN_PROMPT.format(
            piclist="the characters listed with each clip", sec=sec, style=job.get("style") or "",
            voicenote=(" Voice samples are numbered per clip too (listed with each clip as <Audio N>); define "
                       "each as its own line and say e.g. \"speaking in the voice referenced from <Audio 1>\".")
            if vchars else "", clips="\n".join(txt)))
        got = {int(x.get("n") or 0): str(x.get("prompt") or "") for x in r.get("prompts") or [] if isinstance(x, dict)}
        for x in batch:
            pr = got.get(x["n"], "").strip()
            if len(pr) < 200 or "detailed_description" not in pr:
                raise RuntimeError(f"GLM's prompt for clip {x['n']} is missing or incomplete")
            clips.append({"prompt": pr, "seconds": sec, "characters": x["characters"], "continue": x["continue"]})
        job["clips_partial"] = clips
        _save_job(path, job)
    job["clips"] = clips
    job.pop("clips_partial", None)
    _save_job(path, job)
    print(f"h3vid: job {job['id']}: {len(clips)} clips planned", flush=True)


def _save_job(path, job):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(job, f)
    os.replace(tmp, path)


def tidy(wd):
    """After delivery keep only what a later job can reuse (the prepared video, sound, shots and faces)."""
    for name in os.listdir(wd):
        p = os.path.join(wd, name)
        if re.fullmatch(r"S[0-9]+|up|clips|_out", name) and os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        elif name in ("final.mp4", "story.mp4") or name.endswith(".mov"):
            try:
                os.remove(p)
            except OSError:
                pass


def prune_work(days=14):
    now = time.time()
    for name in os.listdir(VWORK) if os.path.isdir(VWORK) else []:
        p = os.path.join(VWORK, name)
        try:
            if re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", name) and now - os.stat(p).st_mtime > days * 86400:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


# ---- entry from h3img_client.deliver_job ---------------------------------------------------------------------------
def run(client, sock, srvout, inp, job, out, ws, split):
    """Returns normally when the job finished or failed (STATUS.txt says which); raises Paused to stop for a chat."""
    J = Job(client, sock, srvout, inp, job, out, ws, split)
    fn = {"cast": J.run_cast, "replace": (J.run_h3swap if job.get("engine", "h3") == "h3" else J.run_replace), "scailtest": J.run_scailtest, "swap": J.run_swap, "upscale": J.run_upscale,
          "story": J.run_story, "picedit": J.run_picedit}.get(job.get("vjob"))
    prune_work()
    try:
        if fn is None:
            raise RuntimeError(f"unknown video job kind {job.get('vjob')!r}")
        fn()
        if not (job.get("vjob") == "replace" and job.get("engine") == "scail"):
            tidy(J.wd)
    except Paused:
        J.status("paused while you chat - it continues by itself once GLM has been idle again")
        raise
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
        J.c.write_status((out, ws), f"job {J.jid}: FAILED - {e} ({time.strftime('%Y-%m-%d %H:%M')})\n")
        print(f"  job {J.jid}: FAILED - {e}", flush=True)


def main():
    a = sys.argv[1:]
    if len(a) == 3 and a[0] == "knock":
        knock_server(a[1], a[2])
    elif len(a) == 3 and a[0] == "due":
        move_due(a[1], a[2])
    elif len(a) == 3 and a[0] == "plan":
        plan_jobs(_load_client(), a[1], a[2])
    elif len(a) == 4 and a[0] == "remember":         # remember NAME JOB C2[,C5]
        name, job, ids = a[1].lower(), a[2], a[3].split(",")
        if not NAME_RE.fullmatch(name) or not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", job) or \
                not all(re.fullmatch(r"C[0-9]{1,3}", c) for c in ids):
            sys.exit("usage: h3vid.py remember NAME JOB C2[,C5]   (name: a-z 0-9 _ -)")
        os.makedirs(os.path.join(PEOPLE, name), exist_ok=True)
        for c in ids:
            f = os.path.join(VWORK, job, "faces", c + ".npy")
            if not os.path.isfile(f):
                sys.exit(f"h3vid: {c} of job {job} not found (was it a people-finding job, and still under 14 days old?)")
            shutil.copyfile(f, os.path.join(PEOPLE, name, f"{job}-{c}.npy"))
        print(f"h3vid: remembered {name} from {job} {','.join(ids)} "
              f"({len(os.listdir(os.path.join(PEOPLE, name)))} face sample(s) in all)")
    elif len(a) == 2 and a[0] == "check":
        sys.exit(0 if check_all(a[1], _load_client()) else 1)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
