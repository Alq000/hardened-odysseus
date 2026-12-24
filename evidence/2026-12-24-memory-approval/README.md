# BACKLOG 1.1: "Approved action has no sealed owned resource identity" (manage_memory)

**Finding: dev-only (auth off). Titan is not affected (its launcher sets AUTH=true). No patch.**

- With AUTH_ENABLED=false, `effective_user(request)` is None, so the approval's owner is "".
- `ToolApprovalStore.create()` (src/tool_approvals.py ~446) calls `resolve_owned_operation`. That raises
  "Owned operations require an owner and invocation thread". The bare `except ...: pass` swallows it, so
  `owned_operation` stays None. At execution, src/tool_execution.py:1789 then refuses the approved action.
- Upstream has a reserved auth-off owner (`DEFAULT_LOCAL_OWNER` in src/owner_identity.py), but the owned-resource
  layer (memory/notes/documents/vault tools) never uses it. Owner-bound tools are broken in no-login mode.
- repro11.py calls the real `create()` with each step instrumented. repro_output.txt shows owner "" → FAIL,
  owner "admin" → sealed OK.
- Eval tasks affected (environment artifact, not a model loss): X07 (all 3 baselines), T04 glm53 r1.
  The Phase 1 report marks them.
- Fixing it for dev would mean mapping None→local owner in every owner comparison (authority, approvals,
  sessions). That is invasive for one task, so it is not done.
