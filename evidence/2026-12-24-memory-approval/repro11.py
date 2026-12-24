import sys, functools; sys.path.insert(0,"/work/odysseus")
import src.agent_runtime.owned_resources as orr, src.agent_runtime.remote_resources as rr, src.agent_runtime.process_resources as pr, src.browser_identity as bi
def wrap(mod, name):
    f=getattr(mod,name)
    @functools.wraps(f)
    def w(*a,**k):
        try: r=f(*a,**k); print("  ok  ", name, "->", type(r).__name__); return r
        except Exception as e: print("  FAIL", name, type(e).__name__, e); raise
    setattr(mod,name,w)
for m,n in [(orr,"resolve_owned_operation"),(orr,"needs_owned_binding"),(rr,"resolve_backend"),(pr,"needs_process_binding"),(pr,"resolve_process_operation"),(bi,"native_browser"),(bi,"resolve_browser_operation")]: wrap(m,n)
from src.tool_approvals import ToolApprovalStore
from src.tool_capabilities import capabilities_for_action
for owner in sys.argv[1:]:
    print("owner=%r" % owner)
    s=ToolApprovalStore()
    p=s.create(owner=owner, session_id="561d6aeb", origin_run_id="run1", tool_name="manage_memory",
        content="search\nuser location city home", workspace="", external_untrusted_context_seen=True,
        capabilities=capabilities_for_action("manage_memory","search\nuser location city home"), request_text="where am I")
    print("  owned_operation:", p.owned_operation is not None)
