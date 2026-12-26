# Thin loop: workspace context and AGENTS.md (titan patch 66)

## Problem
The chat route hands an agent turn to the alternative loop (thin) before Odysseus's loop runs. Some context is built
inside Odysseus's loop, not by the route, so thin never had it:
- the workspace coding rules: the active workspace path, inspect before editing, which edit tools to use, verify after;
- the workspace's AGENTS.md files;
- the client's runtime facts and the backend container's capabilities.

In a workspace chat, thin therefore did not know the workspace path or the project's AGENTS.md. An earlier docstring
of mine (patch 56) wrongly said AGENTS.md came from the route; that is corrected here.

## Change
Turn now uses Odysseus's own helpers:
- `_workspace_coding_rules` in the system prompt. These are fixed rules plus the path, the same every turn, so the
  prefix cache is kept.
- `_workspace_agents_context_message`, `_client_runtime_context_message` and `_backend_runtime_context_message` as
  untrusted data next to the request.
- Odysseus's `suppress_local_context` flag now turns all local context off in thin, as in Odysseus's loop: the open
  document and email, the styles, the workspace rules and the runtime context.

## Results
- New tests (4): 3 fail on the patch 65 turn.py; all 4 pass with patch 66.
- Clean tree, patches applied twice: 159 passed, i.e. 131 titan tests plus 28 upstream ownership tests
  (`clean-tree-tests.txt`).
- The count-based tests of patches 57, 63, 64 and 65 now also stub the backend runtime message. It only appears in
  Docker containers that have /.dockerenv.
- Not verified live yet (overnight eval running). Planned: a dev workspace chat with an AGENTS.md, on thin, after
  the queue.
