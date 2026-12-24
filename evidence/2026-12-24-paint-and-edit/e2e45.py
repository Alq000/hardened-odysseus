"""Paint & edit hand-off end to end (no containers): the real Odysseus build_user_content (patched tree) gets a chat
message with three attachments (painted picture, painted mask, an ordinary photo), then titan's real ws_mcp
take_uploads empties the inbox into the chat's workspace."""
import importlib.util, json, os, sys, tempfile
tree, files = sys.argv[1], sys.argv[2]
sys.path.insert(0, tree)
tmp = tempfile.mkdtemp()
inbox, up = os.path.join(tmp, "inbox"), os.path.join(tmp, "uploads")
os.makedirs(inbox); os.makedirs(up)
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
uploads = {}
for fid, name in (("f1", "titan-edit-7f3a-picture.png"), ("f2", "titan-edit-7f3a-mask.png"), ("f3", "holiday.png")):
    p = os.path.join(up, fid + ".png"); open(p, "wb").write(PNG)
    uploads[fid] = {"path": p, "name": name, "mime": "image/png", "size": len(PNG)}
class Handler:
    def _inside_upload_dir(self, p): return p.startswith(up)
    def is_image_file(self, n, m): return m.startswith("image/")
    def is_audio_file(self, n, m): return False
    def is_document_file(self, n, m): return False
from src import document_processor as D
D._TITAN_INBOX = inbox
content = D.build_user_content("Edit it", ["f1", "f2", "f3"], up, Handler(), session_id="chat-A", resolved_uploads=uploads)
print("model gets text:", json.dumps(content[0]["text"]))
print("model gets inline images:", sum(1 for c in content if c.get("type") == "image_url"), "(only holiday.png)")
print("inbox after Odysseus:", sorted(os.path.splitext(f)[1] for f in os.listdir(inbox)))
os.environ.update(WS_WORK=os.path.join(tmp, "work"), WS_STATE=os.path.join(tmp, "state"), WS_SHOW=os.path.join(tmp, "show"))
sys.argv = ["ws_mcp.py", os.path.join(tmp, "ws.sock")]
spec = importlib.util.spec_from_file_location("ws_mcp", os.path.join(files, "ws_mcp.py"))
W = importlib.util.module_from_spec(spec); spec.loader.exec_module(W)
W.INBOX = inbox
W.take_uploads()
env = W.env_id("chat-A")
print("chat workspace /work/uploads:", sorted(os.listdir(os.path.join(tmp, "work", env, "uploads"))))
print("inbox after titan:", os.listdir(inbox))
