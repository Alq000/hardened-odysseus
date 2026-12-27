#!/usr/bin/env python3
"""ws_mcp.py - the workspace runner: an MCP server (Streamable HTTP) that gives each Odysseus chat its own
Podman container to run and test code in.

  * One environment per chat. Odysseus (patched) adds the chat's id to every ws_* call as `_odysseus_session_id`;
    the model can't set or fake it (Odysseus strips any `_odysseus_*` argument the model writes). Calls without
    it use the shared "scratch" environment.
  * An environment = a container from the shared base image (localhost/ws-base) plus its own layer, and a folder
    ~/odysseus-work/<env> mounted at /work, owned by you.
  * Runs: no network, all capabilities dropped, no-new-privileges, memory/process/CPU limits, a timeout per run.
  * ws_install runs ONE command as root in a throwaway build container (/work read-only), then saves the result as
    that environment's new image layer. Its only way out is a public-internet-only proxy (br_proxy's rules, ports
    80/443, resolved and checked here): the container itself has no network, so install scripts can't reach titan,
    the LAN or localhost.
  * ws_make_images (pictures from titan's image model) asks via titan's gate, then queues a job for 'h3img auto',
    which renders it while GLM is stopped and puts the pictures into ~/Pictures/h3img/<job>/ and /work/images/<job>/.
  * Finished pictures and videos of chat jobs appear in that chat by themselves: a watcher here copies them into
    ~/.local/share/odysseus-ws/show/<job>/ (mounted read-only into Odysseus at /titan-show) with done.json, and
    Odysseus (odysseus-patches.py, patch 26) posts them into the chat that asked for them.
  * Video (h3vid.py, rendered by 'h3img auto'): ws_video_people (shots + people, CPU only), ws_video_edit (replace
    people / swap objects / upscale), ws_video_story (long videos), ws_edit_picture. Videos attached in the chat are
    copied by Odysseus (patch 27) into ~/.local/share/odysseus-ws/inbox; the watcher moves them to /work/uploads/.
  * Idle containers stop after 15 minutes (no RAM/CPU); environments unused for 180 days are deleted unless
    ~/odysseus-work/<env>/.keep exists.

Standard library only; podman is called with argument lists (never a shell), so nothing the model writes is
interpreted by this program. Runs as you on titan, listening only on a socket file.

Usage: ws_mcp.py <socket path>        (environment: WS_WORK, WS_STATE, WS_BASE, WS_MEM, WS_CPUS)
"""
import hashlib
import json
import math
import os
import random
import re
import shutil
import socketserver
import stat
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler

SOCK = sys.argv[1]
GATE = sys.argv[2] if len(sys.argv) > 2 else ""   # titan's approval gate (gate.py): ws_install asks there first
HOME = os.path.expanduser("~")
WORK = os.environ.get("WS_WORK", os.path.join(HOME, "odysseus-work"))
STATE = os.environ.get("WS_STATE", os.path.join(HOME, ".local/share/odysseus-ws/state"))
NAME_PREFIX = os.environ.get("WS_NAME_PREFIX", "ws-")   # the dev Odysseus uses its own container names
BASE = os.environ.get("WS_BASE", "localhost/ws-base:1")
MEM = os.environ.get("WS_MEM", "8g")
CPUS = os.environ.get("WS_CPUS", "8")
PODMAN = os.environ.get("WS_PODMAN", "podman")
IDLE_STOP_S = 15 * 60
KEEP_DAYS = 180
MAX_OUT = 30000
PROTOCOL = "2025-06-18"
HARDEN = ["--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "1024",
          "--memory", MEM, "--memory-swap", MEM, "--cpus", CPUS]
NOTE = ("Each chat has its own environment: files persist in /work between calls and between days. Keep a short "
        "file /work/NOTES.md up to date (what was done, decisions, what's left) - write it with ws_write_file; it "
        "is a file in this workspace, not the manage_notes tool - and read it first when continuing. The user's "
        "own Odysseus notes (manage_notes) are only for things the user asks you to save there. GUI programs: "
        "Tk (tkinter) and a virtual display are installed, so run them headless with 'xvfb-run -a python3 app.py' "
        "(add a self-test mode that exits) to check they start. Odysseus's own file tools (inspect_media, "
        "read_file and the like) cannot see /work: to look closer at a picture, crop or enlarge it with Python "
        "(Pillow) and open the crop with ws_view_image. When you tell the user about files you made, give their "
        "full path (/work/...).")
INSTALL_MAX_S = 240     # Odysseus gives up on a tool call after ~300 s; install + saving it must finish before that
PROXY_PORT_IN = 3128    # ws_install: the public-only proxy as seen inside the build container (127.0.0.1)
PROXY_MNT = "/titan-proxy"
# Inside the build container (no network): 127.0.0.1:PROXY_PORT_IN -> the proxy's socket file, mounted from here.
PROXY_FWD = r"""import socket, sys, threading
sock_path, port = sys.argv[1], int(sys.argv[2])
def pump(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d:
                break
            b.sendall(d)
    except OSError:
        pass
    try:
        b.shutdown(socket.SHUT_WR)
    except OSError:
        pass
srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", port))
srv.listen(64)
while True:
    c, _ = srv.accept()
    u = socket.socket(socket.AF_UNIX)
    try:
        u.connect(sock_path)
    except OSError:
        c.close()
        continue
    threading.Thread(target=pump, args=(c, u), daemon=True).start()
    threading.Thread(target=pump, args=(u, c), daemon=True).start()
"""
# The install command runs with the proxy in the usual variables (apt, pip, npm, git, curl, cargo, go read them);
# they are set in this shell only, so they are not saved into the environment's image.
PROXY_WRAP = ('python3 {mnt}/fwd.py {mnt}/proxy.sock {port} & '
              'for i in $(seq 100); do (exec 3<>/dev/tcp/127.0.0.1/{port}) 2>/dev/null && break; sleep 0.05; done; '
              'export http_proxy=http://127.0.0.1:{port} https_proxy=http://127.0.0.1:{port} '
              'HTTP_PROXY=http://127.0.0.1:{port} HTTPS_PROXY=http://127.0.0.1:{port} no_proxy= NO_PROXY=; '
              'bash -c "$1"')
H3 = os.environ.get("WS_H3") or os.path.join(HOME, ".local/share/h3img")             # titan's image model (h3img); 'h3img auto' renders the queue
RATIOS = {"1:1": (1, 1), "4:3": (4, 3), "3:4": (3, 4), "3:2": (3, 2), "2:3": (2, 3), "16:9": (16, 9),
          "9:16": (9, 16), "21:9": (21, 9)}
MAX_PICTURES = 8
PICS = os.environ.get("WS_PICS") or os.path.join(HOME, "Pictures/h3img")                 # where h3img puts finished jobs (written only by h3img)
JOBS = os.environ.get("WS_JOBS") or os.path.join(HOME, ".local/share/odysseus-ws/jobs")  # job id -> the chat (env) that queued it
SHOW = os.environ.get("WS_SHOW") or os.path.join(HOME, ".local/share/odysseus-ws/show")  # mounted read-only into Odysseus at /titan-show
JOB_RE = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}")
OUT_RE = re.compile(r"[0-9]{2}-[0-9]+x[0-9]+-(?:[0-9]+s-)?seed[0-9]+\.(?:png|mp4)")   # finished files only
DONE_RE = re.compile(r"job \S+: [0-9]+ of [0-9]+ (?:pictures|videos)\b")              # STATUS.txt when finished
SHOW_MAX = 4 * 2**30           # (a long 4K video can be a few GiB)
INBOX = os.environ.get("WS_INBOX") or os.path.join(HOME, ".local/share/odysseus-ws/inbox")  # mounted into Odysseus at /titan-inbox (patch 27)
UPLOAD_MAX = 4 * 2**30
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts", ".3gp")
SHOW_KEEP_S = 7 * 86400        # Odysseus copies a finished job at once; this only covers it being off meanwhile

TOOLS = [
    {"name": "ws_run_bash", "description": "Run a bash command in this chat's environment (Debian, Python 3.14, "
     "no network), working directory /work. Returns exit code and output. " + NOTE,
     "inputSchema": {"type": "object", "properties": {
         "command": {"type": "string"},
         "timeout_s": {"type": "integer", "description": "seconds, 1-1800 (default 120)"}}, "required": ["command"]}},
    {"name": "ws_run_python", "description": "Run Python in this chat's environment, like a notebook cell (no network; "
     "numpy, pandas, scipy, sympy, matplotlib installed). Variables and imports are kept between calls in this chat "
     "(fresh=true starts clean). The value of the last line is shown (DataFrames as a table); matplotlib figures are "
     "saved to /work/outputs/ and shown to the user. Working directory /work.",
     "inputSchema": {"type": "object", "properties": {
         "code": {"type": "string"},
         "fresh": {"type": "boolean", "description": "forget all variables first (default false)"},
         "timeout_s": {"type": "integer", "description": "seconds, 1-1800 (default 120)"}}, "required": ["code"]}},
    {"name": "ws_write_file", "description": "Write a text file under /work (creates folders).",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "relative to /work"}, "content": {"type": "string"}},
         "required": ["path", "content"]}},
    {"name": "ws_edit_file", "description": "Change part of a text file under /work: replaces old_text (exact, "
     "including spaces and indentation; must occur once unless replace_all) with new_text. Cheaper and safer than "
     "rewriting the whole file with ws_write_file.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "relative to /work"}, "old_text": {"type": "string"},
         "new_text": {"type": "string"}, "replace_all": {"type": "boolean", "description": "default false"}},
         "required": ["path", "old_text", "new_text"]}},
    {"name": "ws_read_file", "description": "Read a text file under /work.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"}, "max_chars": {"type": "integer"}}, "required": ["path"]}},
    {"name": "ws_view_image", "description": "Look at an image file under /work (PNG/JPG/GIF/WebP), e.g. a screenshot "
     "of your program taken under xvfb-run. Large images are scaled down to fit 1024 px.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string", "description": "relative to /work"}},
                     "required": ["path"]}},
    {"name": "ws_list_files", "description": "List files under /work (recursive, up to 500).",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}}},
    {"name": "ws_show_file", "description": "Show a file from /work to the user in Odysseus's side panel: PDFs open "
     "in the PDF viewer (pages, zoom, annotate), text/Markdown/CSV/JSON as a document. Use it when the user wants "
     "to see, read or check a file you made or got (e.g. a report.pdf). Up to 20 MB.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string", "description": "relative to /work"},
                                                       "title": {"type": "string", "description": "optional title"}},
                     "required": ["path"]}},
    {"name": "ws_install", "description": "Install software into this chat's environment: ONE shell command run "
     "as root WITH internet access (e.g. 'apt-get update && apt-get install -y ffmpeg' or 'pip install requests'; "
     "public internet only, ports 80/443, through a proxy that apt, pip, npm, git and curl use by themselves); "
     "/work is read-only during it. The result becomes part of this environment. Normal runs stay offline. "
     "Put only install steps in it and check the result with ws_run_bash afterwards: if any part of the command "
     "fails, nothing from it is kept. "
     "Asks the user first (or runs at once if they switched Auto on for it). Each call must finish within 240 s: split big installs into several calls, and install only what is missing "
     "(Tk and xvfb are already there). Record what you installed in the file /work/NOTES.md (ws_write_file) so the "
     "steps can be repeated elsewhere.",
     "inputSchema": {"type": "object", "properties": {
         "command": {"type": "string"},
         "timeout_s": {"type": "integer", "description": "seconds, 1-240 (default 240)"}}, "required": ["command"]}},
    {"name": "ws_make_images", "description":
     "Make photographic or painted pictures with titan's local image models (Qwen-Image-2.1 at 2K by default). "
     "Use it ONLY when the user wants a real picture: a photo-like scene, artwork, or an illustration that needs "
     "lighting, texture and depth. If the picture can be drawn exactly instead - diagrams, charts, graphs, icons, "
     "logos, UI mockups, maps, flat or geometric graphics, anything where text, numbers or exact shapes must be "
     "right - do NOT use this tool: write SVG, HTML/CSS or Python (matplotlib, Pillow) in this workspace, render it, "
     "and check the result with ws_view_image. That is faster, exact, and keeps you online. The image model gets "
     "large text mostly right but misspells small or extra text, so never rely on it for text.\n"
     "How it works: you (GLM) go OFFLINE. Once your reply has ended and you are idle, titan stops you, renders the "
     "pictures and then starts you again (for best quality the language model first rewrites each prompt in "
     "detail, and after rendering checks the writing in the picture; faces and text are then repaired - several "
     "minutes per picture). So "
     "put every picture the user wants into ONE call (up to 8), call it only after the user has asked for pictures, "
     "and end your reply right after it: say the pictures are being made, give the job id and where they will "
     "appear, and that this chat is unavailable for a few minutes. The finished pictures appear in this chat by "
     "themselves; they are also in /work/images/<job id>/ with STATUS.txt - look at them with ws_view_image "
     "before describing them.\n"
     "Prompts: one long, detailed English description per picture (60-200 words): subject, setting, composition "
     "and viewpoint, lighting, colours, style (e.g. 'documentary photograph, shallow depth of field' or "
     "'watercolour painting'), mood. The model is very literal: anything in the prompt can end up painted, "
     "including as text - so no camera or lens numbers ('85 mm', 'f/1.8'), no measurements, no file or style "
     "names that could turn into lettering. Put text that must appear in double quotes, exactly as it should "
     "read, and keep it short (a few words per sign). If the scene has signs, boards, screens or labels that "
     "matter, give each one its text in quotes ('a departure board showing \"10:42 LONDON\"'). "
     "The model invents gibberish lettering wherever a scene invites writing. Keep the scene exactly as the user "
     "wants it - a derelict building stays derelict - and describe surfaces by their material and condition "
     "rather than by things that carry writing: 'crumbling concrete with deep cracks, water stains, peeling "
     "green paint and rust streaks', 'weathered wooden hull with flaking paint'. Don't mention signs, posters, "
     "graffiti, tags, banners, shop names, labels or number plates unless the user wants them; never describe "
     "worn surfaces as fresh or clean to avoid text. Never write 'no text' or 'no graffiti': negative prompts "
     "are ignored and naming the thing invites it. Titan also checks the quoted text and corrects misspellings, "
     "removes stray gibberish from walls and other open surfaces (only the letters, so cracks and wear stay), and "
     "once you are running again has the language model write fitting text for signs, boards and screens the "
     "image model filled with gibberish (STATUS.txt lists what was written). Small faces in crowds can be "
     "repaired too (if switched on). "
     "Asks the user "
     "first (or runs at once if they switched Auto on for it).",
     "inputSchema": {"type": "object", "properties": {
         "pictures": {"type": "array", "minItems": 1, "maxItems": MAX_PICTURES, "items": {
             "type": "object", "properties": {
                 "prompt": {"type": "string", "description": "detailed English description, 60-200 words"},
                 "aspect": {"type": "string", "enum": list(RATIOS), "description": "default 1:1"},
                 "seed": {"type": "integer", "description": "only to repeat an earlier picture exactly"}},
             "required": ["prompt"]}},
         "quality": {"type": "string", "enum": ["best", "fast"],
                     "description": "best (default): prompt rewritten in detail, writing checked, faces and "
                                    "text repaired; fast: the picture as rendered, automatic repairs only"}},
         "required": ["pictures"]}},
    {"name": "ws_make_video", "description":
     "Make short videos WITH SOUND with titan's local video model (MiniMax H3, 768p, 24 fps, 2 to 15 seconds). Use "
     "it only when the user wants a video. Like ws_make_images you (GLM) go OFFLINE while it renders, so put "
     "everything into ONE call, call it only after the user asked, and end your reply right after it.\n"
     "Prompt: one detailed English description: the look (e.g. 'documentary footage', 'cinematic, shallow depth "
     "of field'), the scene and subjects, what happens over time - for several shots or beats use a timeline "
     "like '[0s-2s] ... [2s-5s] ...' - the camera movement, and a final paragraph 'Audio:' describing the sound: "
     "ambience, effects, music, and any spoken lines in double quotes with who says them. The model is literal: "
     "no camera or lens numbers, no on-screen text unless wanted (then in double quotes).",
     "inputSchema": {"type": "object", "properties": {
         "videos": {"type": "array", "minItems": 1, "maxItems": 2, "items": {
             "type": "object", "properties": {
                 "prompt": {"type": "string", "description": "detailed English description with an Audio: part"},
                 "seconds": {"type": "number", "description": "2 to 15 (default 5)"},
                 "aspect": {"type": "string", "enum": ["16:9", "9:16", "1:1", "4:3", "3:4"],
                            "description": "default 16:9"},
                 "seed": {"type": "integer", "description": "only to repeat an earlier video exactly"}},
             "required": ["prompt"]}}},
         "required": ["videos"]}},
    {"name": "ws_video_people", "description":
     "Find the shots (cuts) and the people in a video in this workspace, so the user can say who should be replaced "
     "by what. Use it before ws_video_edit task 'replace' whenever the video may show more than one person or has "
     "cuts (TV-episode-like videos); a short phone video of one or two people can skip it and pick people by "
     "position. Runs on titan's CPU while you stay online (a minute for a short clip, longer for long videos). The "
     "result appears in this chat by itself: a picture with one face per person (C1, C2, ...), a picture with one "
     "frame per shot (S1, S2, ...) and a list of who is in which shot; also in /work/images/<job id>/ (STATUS.txt, "
     "cast.json). Then ask the user who is who and what each should become, and pass this job id as 'analysis' to "
     "ws_video_edit.",
     "inputSchema": {"type": "object", "properties": {
         "video": {"type": "string", "description": "path under /work, e.g. /work/uploads/clip.mp4"}},
         "required": ["video"]}},
    {"name": "ws_video_remember", "description":
     "Remember a person found by ws_video_people under a name (e.g. 'me' for the user), so later videos can "
     "name them in ws_video_edit ('person': 'me') and titan finds them by face wherever they are in the scene. Use "
     "it when the user tells you which C-number is them (or someone they will often replace). Several C-numbers "
     "of the same person can be given as C2,C5. Calling it again adds more face samples (better recognition).",
     "inputSchema": {"type": "object", "properties": {
         "analysis": {"type": "string", "description": "the ws_video_people job id"},
         "who": {"type": "string", "description": "C2 or C2,C5"},
         "name": {"type": "string", "description": "lowercase name, e.g. me"}},
         "required": ["analysis", "who", "name"]}},
    {"name": "ws_video_edit", "description":
     "Edit a video in this workspace with titan's video models. Use ONLY when the user asked for exactly this. "
     "Tasks:\n"
     "- replace: replace 1-4 people with characters from pictures (MiniMax H3, openjutsu's pipeline: SAM 3.1 "
     "tracks everyone, Qwen3-VL finds the person you name in every shot, H3 redraws only that person - with the "
     "character's face, body and clothes, copying their movement - and everything else stays the original). One "
     "entry in 'people' per person to replace: 'reference' = a clear picture of the character under /work (make "
     "one first with ws_make_images, or turn the user's photo into it with ws_edit_picture), 'replaces' = who it "
     "replaces, pointing at them by place and action only, e.g. 'the person on the right holding the tray' (words "
     "about their looks, age or clothes end up on the new character, so leave them out). If the character is not "
     "a human, set 'kind' to what it is (cat, dog, robot...); then only one person per job.\n"
     "- swap: change something in the video, e.g. what a person holds ('Replace the tray in his hands with a clear "
     "glass bottle of water; keep his hands, motion and the lighting'); optional 'reference' picture of the new "
     "object (Bernini-R). 'shots' limits it to some shots.\n"
     "- upscale: restore and enlarge the video (SeedVR2 7B) to 'target' 2k or 4k.\n"
     "'quality': replace 720p (default; renders at 736p) / 480p (quick draft) / 1080p (about 2.5x slower, more "
     "memory); swap 480p (default) / 720p. 'upscale' (swap only) 2k / 4k / source enlarges the result. 'when': now "
     "(default; renders once you are idle) or tonight (starts after midnight). Long: replace takes very roughly "
     "10-20 minutes per 6 seconds of video at 720p (it works in 6-second clips). Like ws_make_images you "
     "go OFFLINE while it renders (if the user writes meanwhile, titan pauses after the current part and starts "
     "you again). Call it once, then end your reply: give the job id; the video appears in this chat by itself "
     "when it is finished. Asks the user first.",
     "inputSchema": {"type": "object", "properties": {
         "task": {"type": "string", "enum": ["replace", "swap", "upscale"]},
         "video": {"type": "string", "description": "path under /work"},
         "analysis": {"type": "string", "description": "job id of ws_video_people for this video (to use C1, C2...)"},
         "kind": {"type": "string", "description": "replace: what the character is if not a human, e.g. cat"},
         "people": {"type": "array", "maxItems": 4, "items": {"type": "object", "properties": {
             "replaces": {"type": "string", "description": "replace: who this character replaces, in words"},
             "reference": {"type": "string", "description": "picture of the character, under /work"}},
             "required": ["reference", "replaces"]}},
         "instruction": {"type": "string", "description": "swap: what to change, in English"},
         "reference": {"type": "string", "description": "swap: optional picture of the new object, under /work"},
         "shots": {"type": "array", "items": {"type": "integer"}, "description": "only these shots (S numbers)"},
         "quality": {"type": "string", "enum": ["480p", "720p", "1080p"]},
         "upscale": {"type": "string", "enum": ["2k", "4k", "source"]},
         "target": {"type": "string", "enum": ["2k", "4k"], "description": "upscale task: the size"},
         "when": {"type": "string", "enum": ["now", "tonight"]}},
         "required": ["task", "video"]}},
    {"name": "ws_video_story", "description":
     "Make a long video with sound (1 to 30 minutes) from a story, in clips of 5-15 seconds with the same "
     "characters throughout (MiniMax H3 Ref2VA: characters kept from reference pictures, voices from optional "
     "voice samples). Use ONLY when the user asked for such a video. Give every character a reference picture "
     "under /work (make them first with ws_make_images if needed - a clear full-body picture each) and a short "
     "description. Either give 'outline' (+ 'minutes'), and titan has you write each clip's detailed prompt "
     "before rendering (several minutes of your time, automatically), or give 'clips' yourself. Rendering takes "
     "long: roughly 10-20 minutes of rendering per 10 seconds of video at full quality (768p), about a third at "
     "draft (480p) - so 5 minutes of video is a night. 'when' now or tonight. You go OFFLINE while it renders (a "
     "message from the user pauses it after the current clip). Call once, then end your reply with the job id; the "
     "video appears in this chat by itself. Asks the user first.",
     "inputSchema": {"type": "object", "properties": {
         "title": {"type": "string"}, "style": {"type": "string", "description": "look of the whole video"},
         "outline": {"type": "string", "description": "the story, scene by scene"},
         "minutes": {"type": "number"}, "clip_seconds": {"type": "integer", "description": "5-15, default 10"},
         "aspect": {"type": "string", "enum": ["16:9", "9:16", "1:1", "4:3", "3:4"]},
         "quality": {"type": "string", "enum": ["768p", "480p"]},
         "characters": {"type": "array", "maxItems": 9, "items": {"type": "object", "properties": {
             "name": {"type": "string"}, "description": {"type": "string"},
             "picture": {"type": "string"}, "voice": {"type": "string", "description": "optional voice sample "
                                                                                       "(audio file under /work)"}},
             "required": ["name", "picture"]}},
         "clips": {"type": "array", "items": {"type": "object", "properties": {
             "prompt": {"type": "string"}, "seconds": {"type": "number"},
             "characters": {"type": "array", "items": {"type": "string"}}, "continue": {"type": "boolean"}},
             "required": ["prompt"]}},
         "upscale": {"type": "string", "enum": ["2k", "4k"]},
         "when": {"type": "string", "enum": ["now", "tonight"]}},
         "required": ["characters"]}},
    {"name": "ws_edit_picture", "description":
     "Edit a picture in this workspace with titan's image model (Qwen-Image-2.1 edit mode), e.g. turn the user's "
     "photo into the character they want to become ('Turn this man into a cartoonish pirate with a huge beard; "
     "keep his face recognisable; full body, plain background'). Use only when asked. Goes offline for a few "
     "minutes like ws_make_images; the picture appears in this chat by itself. Asks the user first.",
     "inputSchema": {"type": "object", "properties": {
         "picture": {"type": "string", "description": "path under /work"},
         "instruction": {"type": "string"},
         "mask": {"type": "string", "description": "optional: path under /work of a mask picture of the same "
                  "shape; white = the part that may change, black = kept exactly (e.g. a mask the user painted)"}},
         "required": ["picture", "instruction"]}},
    {"name": "ws_reset", "description": "Reset this chat's environment to the clean base (installed software is "
     "removed; files in /work stay unless wipe_files is true).",
     "inputSchema": {"type": "object", "properties": {"wipe_files": {"type": "boolean"}}}},
]


def cap(text):
    return text if len(text) <= MAX_OUT else text[:MAX_OUT] + f"\n... [cut: {len(text) - MAX_OUT} more characters]"


def pod(*args, timeout=600, stdin=None):
    """Run podman; returns (exit code, output). Never through a shell."""
    try:
        p = subprocess.run([PODMAN, *args], input=stdin, capture_output=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, f"podman {args[0]} timed out after {timeout} s"


def env_id(session):
    if not session:
        return "scratch"
    return "c-" + hashlib.sha256(str(session).encode()).hexdigest()[:12]


_locks, _locks_guard = {}, threading.Lock()


def lock_for(env):
    with _locks_guard:
        return _locks.setdefault(env, threading.Lock())


def state_path(env):
    return os.path.join(STATE, env + ".json")


def set_state(env, **extra):
    os.makedirs(STATE, exist_ok=True)
    st = load_state(env)
    st.update(extra)
    st.setdefault("created", time.time())
    tmp = state_path(env) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, state_path(env))


def touch(env, **extra):
    set_state(env, last_used=time.time(), **extra)


def load_state(env):
    try:
        with open(state_path(env)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def image_of(env):
    img = f"localhost/ws-env-{env}:latest"
    return img if pod("image", "exists", img, timeout=30)[0] == 0 else BASE


def ensure(env):
    """The environment's container exists and runs; returns its name."""
    name = f"{NAME_PREFIX}{env}"
    os.makedirs(os.path.join(WORK, env), exist_ok=True)
    if pod("container", "exists", name, timeout=30)[0] != 0:
        rc, out = pod("create", "--name", name, "--label", "odysseus.ws=1", "--network", "none", *HARDEN,
                      "--userns", "keep-id", "-v", f"{os.path.join(WORK, env)}:/work", "-w", "/work",
                      image_of(env), "sleep", "infinity", timeout=120)
        if rc != 0:
            raise RuntimeError(f"could not create the environment: {out.strip()[-500:]}")
    rc, out = pod("container", "inspect", "--format", "{{.State.Running}}", name, timeout=30)
    if out.strip() != "true":
        rc, out = pod("start", name, timeout=120)
        if rc != 0:
            raise RuntimeError(f"could not start the environment: {out.strip()[-500:]}")
    touch(env, running=True)
    return name


def inside(rel):
    """`rel` as a path under /work, refusing anything that leaves it. "/work/x" and "x" both mean /work/x (the
    model usually writes the absolute form; it used to become /work/work/x)."""
    parts = []
    rel = (rel or ".").replace("\\", "/")
    if rel == "/work" or rel.startswith("/work/"):
        rel = rel[len("/work"):]
    for seg in rel.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            raise ValueError(f"path leaves /work: {rel}")
        parts.append(seg)
    return "/work/" + "/".join(parts) if parts else "/work"


def changed_since(env, t0, limit=40):
    """Files under /work modified since t0 (seen from titan: the folder is ours)."""
    root, found = os.path.join(WORK, env), []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        for f in files:
            p = os.path.join(d, f)
            try:
                if os.lstat(p).st_mtime >= t0 and not f.startswith("."):
                    found.append("/work/" + os.path.relpath(p, root).replace(os.sep, "/"))
            except OSError:
                pass
    found.sort()
    return found[:limit], len(found)


def run_in(env, argv, timeout, stdin=None, track=False):
    """Returns "[exit code N]" + (track: a second line "[changed files: ...]", written by this server - the
    command's own output only ever comes after it, so it cannot fake that line) + the output."""
    t = max(1, min(int(timeout or 120), 1800))
    name = ensure(env)
    t0 = time.time() - 1.0
    rc, out = pod("exec", "-i", name, "timeout", "-s", "KILL", str(t), *argv, timeout=t + 30, stdin=stdin)
    note = f"killed after {t} s (timeout)" if rc in (124, 137, 247, -9) else f"exit code {rc}"
    touch(env)
    head = f"[{note}]\n"
    if track:
        files, total = changed_since(env, t0)
        more = f" (+{total - len(files)} more)" if total > len(files) else ""
        head += "[changed files: " + (", ".join(f.replace(", ", ",") for f in files) or "none") + more + "]\n"
    return head + cap(out), rc != 0


# Runs inside the chat's container (its own view of /work); args come as JSON on stdin, never on the command line.
EDIT_PY = r"""
import json, os, shutil, sys
a = json.load(sys.stdin)
p, old, new, every = a["p"], a["old"], a["new"], a["all"]
def out(msg, rc):
    print(msg)
    sys.exit(rc)
if not old:
    out("old_text is empty - use ws_write_file to write a whole file", 2)
try:
    with open(p, encoding="utf-8", newline="") as f:
        s = f.read()
except FileNotFoundError:
    out(p + " does not exist - use ws_write_file to create it", 2)
except IsADirectoryError:
    out(p + " is a folder", 2)
except UnicodeDecodeError:
    out(p + " is not a UTF-8 text file", 2)
n = s.count(old)
if n == 0:
    hint = " (it is there with different line endings: the file uses CRLF)" if old.replace("\n", "\r\n") in s else ""
    out("old_text was not found in " + p + hint + ". Read the file again (ws_read_file) and copy the text exactly,"
        " including spaces and indentation.", 1)
if n > 1 and not every:
    out("old_text occurs %d times in %s - include more surrounding lines so it is unique, or set replace_all" % (n, p), 1)
s = s.replace(old, new) if every else s.replace(old, new, 1)
tmp = p + ".ws-edit.tmp"
with open(tmp, "w", encoding="utf-8", newline="") as f:
    f.write(s)
shutil.copymode(p, tmp)
os.replace(tmp, p)
print("replaced %d occurrence%s in %s" % (n if every else 1, "" if (n if every else 1) == 1 else "s", p))
"""


def edit_file(env, a):
    p = inside(a["path"])
    payload = json.dumps({"p": p, "old": str(a.get("old_text") or ""), "new": str(a.get("new_text") or ""),
                          "all": bool(a.get("replace_all"))}).encode()
    text, failed = run_in(env, ["python3", "-I", "-c", EDIT_PY], 60, stdin=payload)
    return text.split("\n", 1)[1].strip() if text.startswith("[exit code") else text, failed


def gate_ask(session, summary, tool="ws_install"):
    """Ask the user via titan's gate (Approve once / Always in this chat / Deny, or the chat's Auto switch).
    Returns (allowed, reason, seconds spent waiting)."""
    if not GATE:
        return False, "no approval gate configured", 0.0
    import http.client
    import socket as _s

    class C(http.client.HTTPConnection):
        def connect(self):
            self.sock = _s.socket(_s.AF_UNIX)
            self.sock.settimeout(290)
            self.sock.connect(GATE)
    t0 = time.monotonic()
    try:
        c = C("gate", timeout=290)
        c.request("POST", "/ask", json.dumps({"tool": tool, "session": session or "scratch",
                                             "summary": summary}), {"Content-Type": "application/json"})
        r = json.loads(c.getresponse().read())
        return bool(r.get("allow")), str(r.get("why", "")), time.monotonic() - t0
    except Exception as e:
        return False, f"approval gate unavailable ({e})", time.monotonic() - t0


VIEW_PY = r"""
import base64, io, sys
from PIL import Image
im = Image.open(sys.argv[1])
im.load()
w, h = im.size
im = im.convert("RGB")
im.thumbnail((1024, 1024))
buf = io.BytesIO()
im.save(buf, "PNG")
sys.stdout.write(f"{w}x{h} {im.size[0]}x{im.size[1]}\n" + base64.b64encode(buf.getvalue()).decode())
"""


PYK_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ws_pykernel.py")
# Runs in the container: put ws_pykernel.py at /tmp/.titan-py/ (rewritten if it differs) and run its client with the
# cell's code. stdin is {"src", "code"} JSON written by this server.
PYK_BOOT = ("import io,json,os,sys\n"
            "d=json.load(sys.stdin)\n"
            "k=os.environ.get('TITAN_PY_DIR','/tmp/.titan-py')\n"
            "os.makedirs(k,0o700,exist_ok=True)\n"
            "p=os.path.join(k,'ws_pykernel.py')\n"
            "old=open(p).read() if os.path.isfile(p) else None\n"
            "if old!=d['src']:\n"
            " open(p,'w').write(d['src'])\n"
            "sys.argv=[p]+sys.argv[1:]\n"
            "sys.stdin=io.StringIO(d['code'])\n"
            "exec(compile(d['src'],p,'exec'),{'__name__':'__main__','__file__':p})\n")
MAX_FIG_BYTES = 5 * 1024 * 1024


def read_host_png(env, rel):
    """A figure the kernel reported, read from this chat's folder on titan: must be a regular file inside it
    (no symlinks anywhere, checked on the opened file), PNG, at most MAX_FIG_BYTES. Returns base64 or None."""
    import base64
    try:
        hp = host_file(env, rel, (".png",), "figure")
        fd = os.open(hp, os.O_RDONLY | os.O_NOFOLLOW)
    except (ValueError, OSError):
        return None
    try:
        st = os.fstat(fd)
        root = os.path.realpath(os.path.join(WORK, env))
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_FIG_BYTES \
                or os.path.realpath(f"/proc/self/fd/{fd}") != hp or not hp.startswith(root + os.sep):
            return None
        with os.fdopen(fd, "rb") as f:
            fd = None
            data = f.read(MAX_FIG_BYTES + 1)
        if len(data) > MAX_FIG_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        return base64.b64encode(data).decode()
    finally:
        if fd is not None:
            os.close(fd)


def fmt_table(item):
    cols, rows = item.get("columns") or [], item.get("rows") or []
    cells = [[str(c) for c in cols]] + [[str(c) for c in r] for r in rows]
    width = [min(40, max(len(r[i]) if i < len(r) else 0 for r in cells)) for i in range(len(cols))]
    line = lambda r: " | ".join((r[i] if i < len(r) else "")[:40].ljust(width[i]) for i in range(len(cols))).rstrip()
    out = [line(cells[0]), "-+-".join("-" * w for w in width)] + [line(r) for r in cells[1:]]
    more = ""
    if item.get("total_rows", len(rows)) > len(rows) or item.get("total_columns", len(cols) - 1) > len(cols) - 1:
        more = f"\n({item.get('total_rows')} rows x {item.get('total_columns')} columns, first {len(rows)} shown)"
    return "\n".join(out) + more


def run_python(env, code, timeout, fresh=False):
    """ws_run_python: one cell in the chat's kernel. Returns (text, failed, [png base64, ...])."""
    t = max(1, min(int(timeout or 120), 1800))
    try:
        with open(PYK_FILE, encoding="utf-8") as f:
            src = f.read()
    except OSError as e:
        return f"error: ws_pykernel.py missing next to ws_mcp.py ({e})", True, []
    name = ensure(env)
    t0 = time.time() - 1.0
    rc, out = pod("exec", "-i", name, "python3", "-I", "-c", PYK_BOOT, "client", str(t), "1" if fresh else "0",
                  timeout=t + 60, stdin=json.dumps({"src": src, "code": code}).encode())
    touch(env)
    res = None
    for ln in reversed((out or "").strip().splitlines()):
        try:
            cand = json.loads(ln)
        except ValueError:
            continue
        if isinstance(cand, dict):
            res = cand
        break
    files, total = changed_since(env, t0)
    more = f" (+{total - len(files)} more)" if total > len(files) else ""
    changed = "[changed files: " + (", ".join(f.replace(", ", ",") for f in files) or "none") + more + "]\n"
    if res is None:
        return f"[python failed to run: exit code {rc}]\n" + changed + cap(out), True, []
    ok = bool(res.get("ok"))
    head = ("[ok" if ok else "[timeout" if res.get("timeout") else "[error") + \
           f", {res.get('seconds', '?')} s" + (", new Python session" if res.get("new_kernel") else "") + "]\n"
    parts = [head + changed]
    for key in ("stdout", "stderr"):
        v = str(res.get(key) or "")
        if v.strip():
            parts.append(("" if key == "stdout" else "[stderr]\n") + v.rstrip() + "\n")
    for item in res.get("display") or []:
        if not isinstance(item, dict):
            continue
        if item.get("kind") == "table":
            parts.append("[table]\n" + fmt_table(item) + "\n")
        else:
            parts.append("[result] " + str(item.get("text") or "")[:MAX_OUT] + "\n")
    if res.get("error"):
        parts.append(str(res["error"]).rstrip() + "\n")
    images, shown = [], []
    for p in (res.get("figures") or [])[:8]:
        b64 = read_host_png(env, str(p))
        if b64:
            images.append(b64)
            shown.append(str(p))
    if shown:
        parts.append("[figures: " + ", ".join(shown) + "]\n")
    return cap("".join(parts)), not ok, images


def view_image(env, rel):
    """Returns (text, failed, image_b64 or None)."""
    p = inside(rel)
    name = ensure(env)
    rc, out = pod("exec", "-i", name, "timeout", "-s", "KILL", "60", "python3", "-c", VIEW_PY, p, timeout=90)
    touch(env)
    if rc != 0 or "\n" not in out:
        return f"[could not read {p} as an image: exit code {rc}]\n" + cap(out), True, None
    sizes, b64 = out.split("\n", 1)
    orig, shown = (sizes.split() + ["?", "?"])[:2]
    return f"Image {p} ({orig} px, shown at {shown})", False, b64.strip()


def install_hint(command, out):
    """Why a failed ws_install often failed, so the model doesn't retry blindly (each retry asks the user again)."""
    hints = []
    if "Unable to locate package" in (out or "") and "apt-get update" not in command and "apt update" not in command:
        hints.append("apt has no package lists yet: start the command with 'apt-get update && '.")
    if "Read-only file system" in (out or "") or "ERROR on write" in (out or ""):
        hints.append("/work is read-only during ws_install: install into the system (apt, pip, /usr/local), then "
                     "make or download files in /work with ws_run_bash.")
    if any(x in (out or "") for x in ("Forbidden: not a public internet address", "Forbidden port",
                                       "CONNECT tunnel failed, response 403", "Tunnel connection failed: 403")):
        hints.append("ws_install reaches only the public internet on ports 80/443 (http/https through its proxy): "
                     "local or private addresses and other ports are blocked by design.")
    hints.append("The whole command is one step: nothing from it was kept, not even parts that worked. Put only "
                 "install steps in ws_install and check the result with ws_run_bash afterwards.")
    return "\n[hint: " + " ".join(hints) + "]"


_px = {"loop": None, "lock": threading.Lock()}


def _proxy_loop():
    with _px["lock"]:
        if _px["loop"] is None:
            import asyncio
            loop = asyncio.new_event_loop()
            threading.Thread(target=loop.run_forever, daemon=True, name="install-proxy").start()
            _px["loop"] = loop
        return _px["loop"]


def start_install_proxy(dirpath):
    """A public-internet-only proxy (br_proxy.handle: ports 80/443, every name resolved here and only global addresses
    used) on a socket file in dirpath, plus the forwarder the build container runs; -> the server (stop it after)."""
    import asyncio
    import br_proxy
    os.makedirs(dirpath, mode=0o700, exist_ok=True)
    sock = os.path.join(dirpath, "proxy.sock")
    if os.path.lexists(sock):
        os.unlink(sock)
    with open(os.path.join(dirpath, "fwd.py"), "w", encoding="utf-8") as f:
        f.write(PROXY_FWD)

    def log(msg):
        print(f"ws_install proxy: {msg}", file=sys.stderr, flush=True)

    async def start():
        return await asyncio.start_unix_server(lambda r, w: br_proxy.handle(r, w, log), sock,
                                               limit=br_proxy.MAX_HEAD + 1024)
    loop = _proxy_loop()
    return asyncio.run_coroutine_threadsafe(start(), loop).result(10)


def stop_install_proxy(server, dirpath):
    try:
        _px["loop"].call_soon_threadsafe(server.close)
    except Exception:  # noqa: BLE001
        pass
    shutil.rmtree(dirpath, ignore_errors=True)


def install(env, command, timeout, session=None):
    ok, why, waited = gate_ask(session, f"Install in this chat's workspace (public internet only):\n{command}")
    if not ok:
        return f"[not installed: {why or 'denied'}]", True
    # Odysseus gives up on the whole call after ~300 s, the wait for approval included
    budget = int(INSTALL_MAX_S - waited)
    if budget < 30:
        return ("[approved, but the approval took too long to also install within this call - "
                "call ws_install again with the same command]"), True
    t = max(1, min(int(timeout or budget), budget))
    build = f"{NAME_PREFIX}build-{env}"
    pod("rm", "-f", build, timeout=60)
    pxdir = os.path.join(STATE, "install-proxy", env)
    try:
        server = start_install_proxy(pxdir)
    except Exception as e:  # noqa: BLE001
        return f"[not installed: the install proxy did not start ({e})]", True
    try:
        rc, out = pod("run", "--name", build, "--network", "none", "--user", "0",
                      "--cap-drop", "ALL", "--cap-add", "CHOWN,DAC_OVERRIDE,FOWNER,SETUID,SETGID",
                      "--security-opt", "no-new-privileges", "--pids-limit", "2048", "--memory", MEM,
                      "-v", f"{os.path.join(WORK, env)}:/work:ro", "-v", f"{pxdir}:{PROXY_MNT}", "-w", "/work",
                      image_of(env), "timeout", "-s", "KILL", str(t), "bash", "-c",
                      PROXY_WRAP.format(mnt=PROXY_MNT, port=PROXY_PORT_IN), "install", command, timeout=t + 60)
    finally:
        stop_install_proxy(server, pxdir)
    if rc != 0:
        pod("rm", "-f", build, timeout=60)
        why = (f"stopped after {t} s - split it into smaller installs" if rc in (124, 137, 247, -9)
               else f"exit code {rc}")
        return f"[install failed: {why}; the environment is unchanged]\n" + (cap(out) or "(no output)") + install_hint(command, out), True
    rc2, out2 = pod("commit", "--quiet", build, f"localhost/ws-env-{env}:latest", timeout=600)
    pod("rm", "-f", build, timeout=60)
    if rc2 != 0:
        return f"[installed, but saving it failed: {out2.strip()[-300:]}]\n" + cap(out), True
    pod("rm", "-f", f"{NAME_PREFIX}{env}", timeout=60)              # recreated from the new layer on its next use
    touch(env, installs=load_state(env).get("installs", []) + [command])
    return "[installed; saved into this environment]\n" + cap(out), False


def auto_running():
    """True if 'h3img auto' (the supervisor that renders queued pictures) is running."""
    try:
        pid = int(open(os.path.join(H3, "auto.pid")).read().strip())
        cmd = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")
        return any(c.endswith(b"h3img") for c in cmd) and b"auto" in cmd
    except (OSError, ValueError):
        return False


def size_for(ar, mp):
    """Like ComfyUI's Resolution Selector: area = mp * 1024^2, both sides multiples of 32."""
    a, b = RATIOS[ar]
    w = math.sqrt(mp * 1024 * 1024 * a / b)
    return int(round(w / 32)) * 32, int(round(w * b / a / 32)) * 32


def repair_tiles(w, h, tile=1024, overlap=128):
    """How many tiles the detail-repair pass of 'h3img' uses for a w x h picture (as h3img_client.py does)."""
    def n(size):
        t = min(tile, size)
        return len(set(list(range(0, size - t, t - overlap)) + [size - t]))
    return n(w) * n(h)


def text_check_on():
    try:
        return open(os.path.join(H3, "text")).readline().strip() == "on"
    except OSError:
        return False


def face_pass_on():
    try:
        return open(os.path.join(H3, "faces")).readline().strip() == "on"
    except OSError:
        return False


def repair_on():
    try:
        v = open(os.path.join(H3, "refine")).readline().strip()
        return bool(re.fullmatch(r"0?\.\d+", v))
    except OSError:
        return False


def make_images(env, pictures, session, quality="best"):
    if not isinstance(pictures, list) or not 1 <= len(pictures) <= MAX_PICTURES:
        return f"[pictures must be a list of 1 to {MAX_PICTURES} items]", True
    if not auto_running():
        return ("[image generation is not available: titan's models must be started with 'safe-run h3img auto' "
                "(not 'glm53 serve' or 'qwen4 serve'). Tell the user; nothing was queued.]"), True
    quality = quality if quality in ("best", "fast") else "best"
    imgs = []
    for i, p in enumerate(pictures, 1):
        if not isinstance(p, dict) or not str(p.get("prompt") or "").strip():
            return f"[picture {i}: a prompt is required]", True
        ar = p.get("aspect") or "1:1"
        if ar not in RATIOS:
            return f"[picture {i}: aspect must be one of {', '.join(RATIOS)}]", True
        seed = p.get("seed")
        seed = int(seed) % 2**32 if isinstance(seed, int) else random.randrange(2**32)
        imgs.append({"prompt": str(p["prompt"]).strip()[:4000], "aspect": ar, "seed": seed})
    # rough (eval 12-08): best = prompt rewrite, one render per picture at 2K, two model swaps, text check, repairs
    mins = (8 + 4 * len(imgs)) if quality == "best" else (2 + 1.5 * len(imgs))
    mins = max(2, round(mins))
    lines = "\n".join(f"{i}. {x['aspect']}: {x['prompt'][:140]}{'...' if len(x['prompt']) > 140 else ''}"
                      for i, x in enumerate(imgs, 1))
    ok, why, _ = gate_ask(session, f"Make {len(imgs)} picture(s), {quality} quality. GLM goes offline while they "
                                   f"render (roughly {mins} min in all):\n{lines}", "ws_make_images")
    if not ok:
        return f"[not queued: {why or 'denied'}]", True
    job = queue_job(env, {"pipeline": 2, "mode": quality, "images": imgs})
    return (f"Queued job {job}: {len(imgs)} picture(s), {quality} quality, roughly {mins} min. Once your reply has "
            f"ended and you are idle, titan stops you, renders them" + (", starts you again to choose and inspect "
            f"them (that happens automatically, not in this chat), then repairs them" if quality == "best" else "")
            + f". End your reply now: tell the user the job id, that the chat is unavailable meanwhile, and that the "
            f"pictures will appear in this chat by themselves when they are finished, and are also saved in "
            f"~/Pictures/h3img/{job}/ and in this workspace under images/{job}/."), False


def queue_job(env, body):
    job = time.strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(3).hex()
    q = os.path.join(H3, "queue")
    os.makedirs(q, exist_ok=True)
    tmp = os.path.join(q, f".{job}.tmp")
    with open(tmp, "w") as f:
        json.dump({"id": job, "created": time.time(), "env": env, "workdir": os.path.join(WORK, env), **body}, f)
    os.replace(tmp, os.path.join(q, job + ".json"))
    os.makedirs(JOBS, mode=0o700, exist_ok=True)
    with open(os.path.join(JOBS, job), "w") as f:          # the watcher below hands the result to Odysseus
        f.write(env)
    return job


def export_job(job):
    """If the job is finished (or failed), put its pictures/videos into SHOW/<job>/ with done.json, for Odysseus
    to post into the chat. Returns True once exported. Only files h3img wrote into ~/Pictures/h3img/<job>/, only
    the finished ones (no links, no intermediate files), under fixed random-looking names."""
    d = os.path.join(PICS, job)
    try:
        status = open(os.path.join(d, "STATUS.txt"), encoding="utf-8", errors="replace").read()
    except OSError:
        return False
    first = status.split("\n", 1)[0].strip()
    failed = "FAILED" in first
    if not failed and not DONE_RE.match(first):
        return False
    out = os.path.join(SHOW, job)
    tmpdir = os.path.join(SHOW, f".{job}.part")
    shutil.rmtree(tmpdir, ignore_errors=True)
    os.makedirs(tmpdir)
    files = []
    if not failed:
        names = sorted(n for n in os.listdir(d) if OUT_RE.fullmatch(n)
                       and os.path.isfile(os.path.join(d, n)) and not os.path.islink(os.path.join(d, n)))
        for fn in names:
            src = os.path.join(d, fn)
            if os.path.getsize(src) > SHOW_MAX:
                continue
            ext = fn.rsplit(".", 1)[1]
            hexname = hashlib.sha256(f"{job}/{fn}".encode()).hexdigest()[:32] + "." + ext
            shutil.copyfile(src, os.path.join(tmpdir, hexname))
            os.chmod(os.path.join(tmpdir, hexname), 0o644)
            prompt, cur = "", None                     # the picture's prompt, from its block in STATUS.txt
            for line in status.splitlines():
                if line and not line.startswith(" "):
                    cur = line.split()[0]
                elif cur == fn and line.strip().startswith("prompt:") and not prompt:
                    prompt = " ".join(line.split("prompt:", 1)[1].split())[:300]
            files.append({"file": hexname, "name": fn, "kind": "video" if ext == "mp4" else "picture",
                          "prompt": prompt})
    with open(os.path.join(tmpdir, "done.json"), "w") as f:
        json.dump({"job": job, "status": first[:300], "failed": failed, "files": files}, f)
    os.chmod(os.path.join(tmpdir, "done.json"), 0o644)
    os.chmod(tmpdir, 0o755)
    shutil.rmtree(out, ignore_errors=True)
    os.replace(tmpdir, out)
    return True


def watch_jobs():
    """Every 5 s: hand finished chat jobs to Odysseus (export_job); forget old ones."""
    while True:
        time.sleep(5)
        try:
            take_uploads()
        except Exception as e:                         # the watcher must never die
            print(f"ws_mcp: uploads: {e}", flush=True)
        try:
            os.makedirs(SHOW, exist_ok=True)
            os.chmod(SHOW, 0o755)                      # the app's user (another uid in its container) reads it
            now = time.time()
            for job in os.listdir(JOBS) if os.path.isdir(JOBS) else []:
                rec = os.path.join(JOBS, job)
                if not JOB_RE.fullmatch(job):
                    continue
                try:
                    if export_job(job):
                        os.rename(rec, rec + ".done")
                    elif now - os.stat(rec).st_mtime > 2 * 86400:      # never finished: stop watching
                        os.rename(rec, rec + ".done")
                except OSError as e:
                    print(f"ws_mcp: job {job}: could not hand it to Odysseus: {e}", flush=True)
            for name in os.listdir(SHOW):
                p = os.path.join(SHOW, name)
                try:
                    if now - os.lstat(p).st_mtime > SHOW_KEEP_S:
                        shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
                except OSError:
                    pass
            for name in os.listdir(JOBS) if os.path.isdir(JOBS) else []:
                p = os.path.join(JOBS, name)
                if name.endswith(".done") and now - os.stat(p).st_mtime > 30 * 86400:
                    os.remove(p)
        except Exception as e:                         # the watcher must never die
            print(f"ws_mcp: job watcher: {e}", flush=True)


VIDEO_ASPECTS = ("16:9", "9:16", "1:1", "4:3", "3:4")


def make_video(env, videos, session):
    if not isinstance(videos, list) or not 1 <= len(videos) <= 2:
        return "[videos must be a list of 1 or 2 items]", True
    if not auto_running():
        return ("[video generation is not available: titan's models must be started with 'safe-run h3img auto'. "
                "Tell the user; nothing was queued.]"), True
    vids = []
    for i, v in enumerate(videos, 1):
        if not isinstance(v, dict) or not str(v.get("prompt") or "").strip():
            return f"[video {i}: a prompt is required]", True
        ar = v.get("aspect") or "16:9"
        if ar not in VIDEO_ASPECTS:
            return f"[video {i}: aspect must be one of {', '.join(VIDEO_ASPECTS)}]", True
        try:
            sec = max(2.0, min(float(v.get("seconds") or 5), 15.0))
        except (TypeError, ValueError):
            return f"[video {i}: seconds must be a number from 2 to 15]", True
        seed = v.get("seed")
        seed = int(seed) % 2**32 if isinstance(seed, int) else random.randrange(2**32)
        vids.append({"prompt": str(v["prompt"]).strip()[:6000], "aspect": ar, "seconds": sec, "seed": seed})
    mins = max(3, round(sum(2 + 1.5 * x["seconds"] for x in vids)))       # rough, to be measured
    lines = "\n".join(f"{i}. {x['aspect']}, {x['seconds']:g} s: {x['prompt'][:140]}..." for i, x in enumerate(vids, 1))
    ok, why, _ = gate_ask(session, f"Make {len(vids)} video(s) with sound. GLM goes offline while they render "
                                   f"(roughly {mins} min):\n{lines}", "ws_make_video")
    if not ok:
        return f"[not queued: {why or 'denied'}]", True
    job = queue_job(env, {"videos": vids})
    return (f"Queued job {job}: {len(vids)} video(s), roughly {mins} min. End your reply now: tell the user the job "
            f"id, that the chat is unavailable meanwhile, and that the videos (MP4 with sound) will be in "
            f"~/Pictures/h3img/{job}/ and in this workspace under images/{job}/, and that they will appear in this "
            f"chat by themselves when they are finished."), False


def host_file(env, rel, exts=None, what="file"):
    """A path the model gave (under /work) as the file on titan, only inside this chat's own folder."""
    r = str(rel or "")
    if r == "/work" or r.startswith("/work/"):           # the model writes /work/x; inside() takes it relative
        r = r[len("/work"):]
    p = inside(r)
    root = os.path.realpath(os.path.join(WORK, env))
    hp = os.path.realpath(os.path.join(root, p[len("/work/"):]))
    if not hp.startswith(root + os.sep) or not os.path.isfile(hp):
        raise ValueError(f"{rel} is not a {what} in /work")
    if exts and not hp.lower().endswith(exts):
        raise ValueError(f"{rel}: expected {', '.join(exts)}")
    return hp


SHOW_EXT = {".pdf": b"%PDF-", ".txt": None, ".md": None, ".csv": None, ".json": None}
MAX_SHOW_BYTES = 20 << 20
SHOW_KEEP_S = 3 * 86400


def show_file(env, rel, title=None):
    """ws_show_file: copy one file of this chat's folder into SHOW/files/<env>/<random>/ (read-only for Odysseus
    at /titan-show) and return a marker line Odysseus turns into a side-panel document. Same checks as figures:
    regular file inside the chat's own folder, opened without following symlinks, size and type checked."""
    import secrets
    try:
        hp = host_file(env, rel, tuple(SHOW_EXT), "file to show (pdf, txt, md, csv, json)")
        fd = os.open(hp, os.O_RDONLY | os.O_NOFOLLOW)
    except (ValueError, OSError) as e:
        return f"error: {e}", True
    try:
        st = os.fstat(fd)
        root = os.path.realpath(os.path.join(WORK, env))
        if not stat.S_ISREG(st.st_mode) or os.path.realpath(f"/proc/self/fd/{fd}") != hp \
                or not hp.startswith(root + os.sep):
            return f"error: {rel} is not a regular file in /work", True
        if st.st_size > MAX_SHOW_BYTES:
            return f"error: {rel} is {st.st_size >> 20} MB; at most {MAX_SHOW_BYTES >> 20} MB can be shown", True
        with os.fdopen(fd, "rb") as f:
            fd = None
            data = f.read(MAX_SHOW_BYTES + 1)
    finally:
        if fd is not None:
            os.close(fd)
    ext = os.path.splitext(hp)[1].lower()
    magic = SHOW_EXT[ext]
    if magic and not data.startswith(magic):
        return f"error: {rel} does not look like a {ext[1:].upper()} file", True
    if not magic:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return f"error: {rel} is not UTF-8 text", True
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(hp))[-100:].lstrip(".") or f"file{ext}"
    top = os.path.join(SHOW, "files")
    rid = secrets.token_hex(8)
    d = os.path.join(top, env, rid)
    os.makedirs(d, mode=0o755, exist_ok=True)
    for x in (SHOW, top, os.path.join(top, env), d):
        os.chmod(x, 0o755)                                # the app's user (another uid) reads it
    with open(os.path.join(d, base + ".part"), "wb") as f:
        f.write(data)
    os.chmod(os.path.join(d, base + ".part"), 0o644)
    meta = {"name": base, "title": str(title or os.path.basename(hp))[:120], "bytes": len(data), "path": inside(rel)}
    with open(os.path.join(d, "show.json"), "w") as f:
        json.dump(meta, f)
    os.chmod(os.path.join(d, "show.json"), 0o644)
    os.replace(os.path.join(d, base + ".part"), os.path.join(d, base))
    prune_shown(top)
    return (f"Shown in the side panel: {meta['path']} ({len(data)} bytes).\n"
            f"[titan-show-file] files/{env}/{rid}/{base}"), False


def prune_shown(top):
    """Shown copies older than SHOW_KEEP_S are removed (Odysseus keeps its own copy once displayed)."""
    now = time.time()
    try:
        for env in os.listdir(top):
            for rid in os.listdir(os.path.join(top, env)):
                d = os.path.join(top, env, rid)
                if now - os.lstat(d).st_mtime > SHOW_KEEP_S:
                    shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


PIC_EXT = (".png", ".jpg", ".jpeg", ".webp")
AUDIO_EXT = (".wav", ".mp3", ".m4a", ".ogg", ".flac")


def next_midnight():
    """'tonight': the coming midnight - or now if it is already between midnight and 6 in the morning."""
    t = time.localtime()
    if t.tm_hour < 6:
        return time.time()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday + 1, 0, 0, 0, 0, 0, -1))


def queue_vjob(env, body, when="now", where="queue"):
    job = time.strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(3).hex()
    if when == "tonight":
        where, body = "later", dict(body, not_before=next_midnight())
    q = os.path.join(H3, where)
    os.makedirs(q, exist_ok=True)
    tmp = os.path.join(q, f".{job}.tmp")
    with open(tmp, "w") as f:
        json.dump({"id": job, "created": time.time(), "env": env, "workdir": os.path.join(WORK, env), **body}, f)
    os.replace(tmp, os.path.join(q, job + ".json"))
    os.makedirs(JOBS, mode=0o700, exist_ok=True)
    with open(os.path.join(JOBS, job), "w") as f:
        f.write(env)
    return job


def video_people(env, a):
    if not auto_running():
        return "[not available: titan's models must run under 'safe-run h3img auto'. Tell the user.]", True
    try:
        src = host_file(env, a.get("video"), VIDEO_EXT, "video")
    except ValueError as e:
        return f"[{e}]", True
    job = queue_vjob(env, {"vjob": "cast", "source": src}, where="castq")
    return (f"Queued job {job}: finding the shots and people of {a.get('video')} on titan's CPU (you stay online). "
            f"The result appears in this chat by itself in a minute or more (longer for long videos) and in "
            f"/work/images/{job}/. Then ask the user who is who and what each person should become; pass "
            f"analysis=\"{job}\" to ws_video_edit."), False


def video_remember(a):
    name = str(a.get("name") or "").strip().lower()
    job = str(a.get("analysis") or "")
    ids = re.findall(r"C[0-9]{1,3}", str(a.get("who") or ""))
    if not re.fullmatch(r"[a-z0-9_-]{1,32}", name) or not JOB_RE.fullmatch(job) or not ids:
        return "[name (a-z 0-9 _ -), analysis (job id) and who (C2 or C2,C5) are required]", True
    dst = os.path.join(H3, "people", name)
    got = []
    for c in ids:
        f = os.path.join(H3, "vwork", job, "faces", c + ".npy")
        if not os.path.isfile(f):
            return f"[{c} of job {job} not found - is that a ws_video_people job id?]", True
        os.makedirs(dst, exist_ok=True)
        shutil.copyfile(f, os.path.join(dst, f"{job}-{c}.npy"))
        got.append(c)
    n = len([x for x in os.listdir(dst) if x.endswith(".npy")])
    return (f"Remembered {name} ({', '.join(got)} of job {job}; {n} face sample(s) now). In ws_video_edit use "
            f"people: [{{'person': '{name}', ...}}]."), False


def video_edit(env, a, session):
    if not auto_running():
        return "[not available: titan's models must run under 'safe-run h3img auto'. Tell the user.]", True
    task, when = a.get("task"), a.get("when") or "now"
    try:
        src = host_file(env, a.get("video"), VIDEO_EXT, "video")
        if os.path.getsize(src) > UPLOAD_MAX:
            return "[the video is larger than 4 GiB]", True
        body = {"vjob": task, "source": src}
        if task == "replace":
            people = a.get("people") or []
            if not 1 <= len(people) <= 4:
                return "[people: 1 to 4 entries]", True
            out = []
            for p in people:
                role = re.sub(r"\s+", " ", str(p.get("replaces") or "")).strip()[:200]
                if len(role.split()) < 2:
                    return ("[each person needs 'replaces': who the character replaces, in words a viewer could "
                            "point with, e.g. 'the man in the black hoodie holding the tray']"), True
                out.append({"reference": host_file(env, p.get("reference"), PIC_EXT, "picture"), "role": role})
            kind = re.sub(r"[^a-z0-9 -]", "", str(a.get("kind") or "").lower()).strip()[:40]
            if kind and kind not in ("person", "human") and len(out) > 1:
                return "[a non-human 'kind' works with one person per job]", True
            body.update(people=out, engine="h3", kind=kind)
        elif task == "swap":
            if not str(a.get("instruction") or "").strip():
                return "[swap needs an instruction]", True
            body["instruction"] = str(a["instruction"]).strip()[:1500]
            if a.get("reference"):
                body["reference"] = host_file(env, a["reference"], PIC_EXT, "picture")
        elif task == "upscale":
            body["target"] = a.get("target") if a.get("target") in ("2k", "4k") else "2k"
        else:
            return "[task must be replace, swap or upscale]", True
    except ValueError as e:
        return f"[{e}]", True
    if JOB_RE.fullmatch(str(a.get("analysis") or "")):
        body["analysis"] = a["analysis"]
    if isinstance(a.get("shots"), list):
        body["shots"] = [int(x) for x in a["shots"] if isinstance(x, int)][:500]
    if a.get("quality") in ("480p", "720p", "1080p"):
        body["quality"] = a["quality"]
    if task != "upscale" and a.get("upscale") in ("2k", "4k", "source"):
        body["upscale"] = a["upscale"]
    what = {"replace": "replace " + "; ".join(e["role"][:80] for e in body.get("people", [])),
            "swap": "change: " + body.get("instruction", "")[:200],
            "upscale": f"restore and enlarge to {body.get('target')}"}[task]
    ok, why, _ = gate_ask(session, f"Video {task} of {a.get('video')} ({body.get('quality', '480p')}"
                                   f"{', then ' + body['upscale'] if body.get('upscale') else ''}), "
                                   f"{'tonight after midnight' if when == 'tonight' else 'now'}: {what}. GLM goes "
                                   f"offline while it renders (pauses when you write).", "ws_video")
    if not ok:
        return f"[not queued: {why or 'denied'}]", True
    job = queue_vjob(env, body, when)
    return (f"Queued job {job}: video {task}, " + ("starts after midnight" if when == "tonight" else
            "renders once you are idle") + f". End your reply now: tell the user the job id, that you are offline "
            f"while it renders (a message pauses it after the current part), and that the finished video appears in "
            f"this chat by itself, also in ~/Pictures/h3img/{job}/ and /work/images/{job}/ (progress in STATUS.txt "
            f"there)."), False


def video_story(env, a, session):
    if not auto_running():
        return "[not available: titan's models must run under 'safe-run h3img auto'. Tell the user.]", True
    try:
        chars = []
        for c in (a.get("characters") or [])[:9]:
            name = str(c.get("name") or "").strip()[:40]
            if not name:
                return "[every character needs a name]", True
            e = {"name": name, "description": str(c.get("description") or "")[:400],
                 "picture": host_file(env, c.get("picture"), PIC_EXT, "picture")}
            if c.get("voice"):
                e["voice"] = host_file(env, c["voice"], AUDIO_EXT, "audio file")
            chars.append(e)
    except ValueError as e:
        return f"[{e}]", True
    if not chars:
        return "[at least one character with a picture]", True
    sec = max(5, min(int(a.get("clip_seconds") or 10), 15))
    body = {"vjob": "story", "title": str(a.get("title") or "")[:200], "style": str(a.get("style") or "")[:1000],
            "aspect": a.get("aspect") if a.get("aspect") in ("16:9", "9:16", "1:1", "4:3", "3:4") else "16:9",
            "quality": "480p" if a.get("quality") == "480p" else "768p", "characters": chars, "clip_seconds": sec}
    names = {c["name"] for c in chars}
    clips = []
    for cl in a.get("clips") or []:
        if not str(cl.get("prompt") or "").strip():
            continue
        clips.append({"prompt": str(cl["prompt"])[:8000],
                      "seconds": max(5, min(float(cl.get("seconds") or sec), 15)),
                      "characters": [n for n in (cl.get("characters") or []) if n in names] or sorted(names),
                      "continue": bool(cl.get("continue")) and bool(clips)})
    if clips:
        body["clips"] = clips
        minutes = sum(c["seconds"] for c in clips) / 60
    else:
        if not str(a.get("outline") or "").strip():
            return "[give an outline (and minutes) or the clips]", True
        try:
            minutes = max(0.2, min(float(a.get("minutes") or 1), 30))
        except (TypeError, ValueError):
            return "[minutes must be a number]", True
        body.update(outline=str(a["outline"])[:20000], minutes=minutes)
    if a.get("upscale") in ("2k", "4k"):
        body["upscale"] = a["upscale"]
    when = a.get("when") or "now"
    hours = minutes * 60 / 10 * (15 if body["quality"] == "768p" else 5) / 60
    ok, why, _ = gate_ask(session, f"Long video, about {minutes:.1f} min ({body['quality']}"
                                   f"{', then ' + body['upscale'] if body.get('upscale') else ''}), "
                                   f"{len(chars)} character(s), {'tonight' if when == 'tonight' else 'now'}; "
                                   f"roughly {hours:.0f} h or more of rendering (GLM offline meanwhile, pauses when "
                                   f"you write): {body['title'] or str(a.get('outline') or '')[:150]}", "ws_video")
    if not ok:
        return f"[not queued: {why or 'denied'}]", True
    job = queue_vjob(env, body, when)
    return (f"Queued job {job}: long video, about {minutes:.1f} min, roughly {hours:.0f} h of rendering. "
            + ("" if clips else "Before rendering, titan has you write each clip's prompt (automatic). ")
            + f"End your reply now: tell the user the job id, that you are offline while it renders (a message "
            f"pauses it after the current clip), and that the video appears in this chat by itself, also in "
            f"~/Pictures/h3img/{job}/ (progress in STATUS.txt there)."), False


def edit_picture(env, a, session):
    if not auto_running():
        return "[not available: titan's models must run under 'safe-run h3img auto'. Tell the user.]", True
    try:
        src = host_file(env, a.get("picture"), PIC_EXT, "picture")
    except ValueError as e:
        return f"[{e}]", True
    ins = str(a.get("instruction") or "").strip()[:2000]
    if not ins:
        return "[an instruction is required]", True
    mask = None
    if a.get("mask"):
        try:
            mask = host_file(env, a.get("mask"), PIC_EXT, "mask")
        except ValueError as e:
            return f"[{e}]", True
    where = f" inside the mask {a.get('mask')}" if mask else ""
    ok, why, _ = gate_ask(session, f"Edit the picture {a.get('picture')}{where}: {ins[:300]} (GLM offline a few "
                          f"minutes)", "ws_video")
    if not ok:
        return f"[not queued: {why or 'denied'}]", True
    job = queue_vjob(env, {"vjob": "picedit", "source": src, "instruction": ins, **({"mask": mask} if mask else {})})
    return (f"Queued job {job}: picture edit. End your reply now: tell the user the job id; the picture appears "
            f"in this chat by itself in a few minutes, also in /work/images/{job}/."), False


EDIT_PNG_RE = re.compile(r"titan-edit-[A-Za-z0-9-]{1,64}\.png")   # bar.js's "Paint & edit" (picture and mask)
EDIT_PNG_MAX = 64 << 20


def take_uploads():
    """Odysseus (patch 27) copies every video attached in a chat into INBOX as <id>.video, then writes <id>.json
    {session, name}. Move it into that chat's workspace as /work/uploads/<name>. Up to 4 GiB."""
    if not os.path.isdir(INBOX):
        return
    now = time.time()
    for fn in sorted(os.listdir(INBOX)):
        rec = os.path.join(INBOX, fn)
        m = re.fullmatch(r"([0-9a-f]{32})\.json", fn)
        if not m:
            try:                                       # an abandoned partial copy
                if fn.endswith((".part", ".video", ".image", ".tmp")) and now - os.lstat(rec).st_mtime > 86400:
                    os.remove(rec)
            except OSError:
                pass
            continue
        vid = os.path.join(INBOX, m.group(1) + ".video")
        img = os.path.join(INBOX, m.group(1) + ".image")   # a picture + mask painted in the chat (Odysseus patch 45)
        is_img = os.path.lexists(img) and not os.path.lexists(vid)
        if is_img:
            vid = img
        try:
            note = json.load(open(rec))
            st = os.lstat(vid)
            if not stat.S_ISREG(st.st_mode):
                raise ValueError("not a regular file")
            if st.st_size > (EDIT_PNG_MAX if is_img else UPLOAD_MAX):
                raise ValueError("too large")
            env = env_id(str(note.get("session") or ""))
            if is_img:
                name = str(note.get("name") or "")
                if not EDIT_PNG_RE.fullmatch(name):
                    raise ValueError("not a titan-edit-*.png name")
                with open(vid, "rb") as f:
                    if f.read(8) != b"\x89PNG\r\n\x1a\n":
                        raise ValueError("not a PNG")
            else:
                name = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(str(note.get("name") or "video")))[:120]
                name = name.lstrip(".") or "video"
                if not name.lower().endswith(VIDEO_EXT):
                    name += ".mp4"
            # the model controls /work: never write through an 'uploads' that is a symlink (it is resolved here, on
            # titan, not in the container) - open the folder without following links and work relative to it
            root = os.path.realpath(os.path.join(WORK, env))
            os.makedirs(root, exist_ok=True)
            try:
                os.mkdir(os.path.join(root, "uploads"))
            except FileExistsError:
                pass
            dfd = os.open(os.path.join(root, "uploads"), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                if os.path.realpath(f"/proc/self/fd/{dfd}") != os.path.join(root, "uploads"):
                    raise ValueError("uploads is not a plain folder in the workspace")

                def taken(n):
                    try:
                        return os.stat(n, dir_fd=dfd, follow_symlinks=False)
                    except FileNotFoundError:
                        return None
                cur, dst_name = taken(name), name
                if cur is not None and stat.S_ISREG(cur.st_mode) and cur.st_size == st.st_size:
                    os.remove(vid)                     # the same file attached again
                else:
                    base, ext = os.path.splitext(name)
                    k = 2
                    while taken(dst_name) is not None:
                        dst_name = f"{base}-{k}{ext}"; k += 1
                    os.replace(vid, dst_name, dst_dir_fd=dfd)
            finally:
                os.close(dfd)
            dst = os.path.join(root, "uploads", dst_name)
            print(f"ws_mcp: attached {'picture' if is_img else 'video'} -> {dst}", flush=True)
        except (OSError, ValueError) as e:
            print(f"ws_mcp: inbox {fn}: {e}", flush=True)
            try:
                os.remove(vid)
            except OSError:
                pass
        try:
            os.remove(rec)
        except OSError:
            pass


def reset(env, wipe):
    pod("rm", "-f", f"{NAME_PREFIX}{env}", timeout=60)
    pod("rmi", "-f", f"localhost/ws-env-{env}:latest", timeout=120)
    touch(env, installs=[])
    if wipe:
        run_in(env, ["sh", "-c", "find /work -mindepth 1 -delete"], 120)
        return "environment reset to the clean base; /work emptied", False
    return "environment reset to the clean base; /work kept", False


def call(name, a):
    sid = a.pop("_odysseus_session_id", None)
    env = env_id(sid)
    a.pop("_odysseus_owner", None)
    with lock_for(env):
        if name == "ws_run_bash":
            return run_in(env, ["bash", "-c", a["command"]], a.get("timeout_s"), track=True)
        if name == "ws_run_python":
            return run_python(env, a["code"], a.get("timeout_s"), bool(a.get("fresh")))
        if name == "ws_write_file":
            p = inside(a["path"])
            text, failed = run_in(env, ["sh", "-c", 'mkdir -p "$(dirname "$1")" && cat > "$1"', "sh", p], 60,
                                  stdin=a["content"].encode())
            return (text if failed else f"wrote {len(a['content'])} characters to {p}"), failed
        if name == "ws_edit_file":
            return edit_file(env, a)
        if name == "ws_read_file":
            n = max(1, min(int(a.get("max_chars") or MAX_OUT), MAX_OUT))
            return run_in(env, ["head", "-c", str(n * 4), inside(a["path"])], 60)
        if name == "ws_list_files":
            return run_in(env, ["sh", "-c", 'find "$1" -type f -printf "%P  (%s bytes)\\n" | head -n 500',
                                "sh", inside(a.get("path"))], 60)
        if name == "ws_view_image":
            return view_image(env, a["path"])
        if name == "ws_show_file":
            return show_file(env, a["path"], a.get("title"))
        if name == "ws_install":
            return install(env, a["command"], a.get("timeout_s"), sid)
        if name == "ws_reset":
            return reset(env, bool(a.get("wipe_files")))
    if name == "ws_make_images":                       # (outside the lock: it may wait for the user's approval)
        return make_images(env, a.get("pictures"), sid, a.get("quality") or "best")
    if name == "ws_make_video":
        return make_video(env, a.get("videos"), sid)
    if name == "ws_video_people":
        return video_people(env, a)
    if name == "ws_video_edit":
        return video_edit(env, a, sid)
    if name == "ws_video_remember":
        return video_remember(a)
    if name == "ws_video_story":
        return video_story(env, a, sid)
    if name == "ws_edit_picture":
        return edit_picture(env, a, sid)
    raise ValueError(f"unknown tool: {name}")


def housekeeping():
    """Every 5 minutes: stop idle containers; delete environments unused for KEEP_DAYS (unless .keep)."""
    while True:
        time.sleep(300)
        now = time.time()
        try:
            names = os.listdir(STATE)
        except OSError:
            names = []
        for fn in names:
            if not fn.endswith(".json"):
                continue
            env = fn[:-5]
            if not re.fullmatch(r"c-[0-9a-f]{12}|scratch", env):
                continue
            with lock_for(env):
                st = load_state(env)
                idle = now - st.get("last_used", now)
                if st.get("running") and idle > IDLE_STOP_S:
                    pod("stop", "-t", "5", f"{NAME_PREFIX}{env}", timeout=60)
                    set_state(env, running=False)
                if idle > KEEP_DAYS * 86400 and not os.path.exists(os.path.join(WORK, env, ".keep")):
                    pod("rm", "-f", f"{NAME_PREFIX}{env}", timeout=60)
                    pod("rmi", "-f", f"localhost/ws-env-{env}:latest", timeout=120)
                    shutil.rmtree(os.path.join(WORK, env), ignore_errors=True)
                    os.remove(state_path(env))


def handle(msg):
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion") or PROTOCOL,
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "titan-workspace", "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        args = dict(params.get("arguments") or {})
        schema = next((t.get("inputSchema") or {} for t in TOOLS if t.get("name") == params.get("name")), {})
        missing = [k for k in schema.get("required") or () if k not in args]
        try:
            if missing:   # 12-27: ws_write_file without "path" used to answer only "error: 'path'" (twice, then gave up)
                res = (f"error: {params.get('name')} needs the argument(s) {', '.join(missing)}; call it again with all "
                       f"of them", True)
            else:
                res = call(params.get("name"), args)
        except Exception as e:
            res = (f"error: {e}", True)
        text, failed = res[0], res[1]
        content = [{"type": "text", "text": text}]
        extra = res[2] if len(res) > 2 else None
        for b64 in (extra if isinstance(extra, list) else [extra] if extra else []):
            content.append({"type": "image", "data": b64, "mimeType": "image/png"})
        result = {"content": content, "isError": failed}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def address_string(self):
        return "local"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body=b""):
        self.send_response(code)
        if body:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
        except ValueError:
            return self._send(400, b'{"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"parse error"}}')
        msgs = data if isinstance(data, list) else [data]
        out = [r for r in (handle(m) for m in msgs if isinstance(m, dict)) if r is not None]
        if not out:
            return self._send(202)
        self._send(200, json.dumps(out if isinstance(data, list) else out[0]).encode())

    def do_GET(self):
        self._send(405)

    def do_DELETE(self):
        self._send(405)


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


if __name__ == "__main__":
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(STATE, exist_ok=True)
    if os.path.exists(SOCK):
        os.unlink(SOCK)
    old = os.umask(0o077)
    srv = Server(SOCK, Handler)
    os.umask(old)
    threading.Thread(target=housekeeping, daemon=True).start()
    threading.Thread(target=watch_jobs, daemon=True).start()
    print(f"ws_mcp: serving {SOCK}; workspaces in {WORK}", flush=True)
    srv.serve_forever()
