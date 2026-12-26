# Harness race, step 1: alternative agent backends inside Odysseus (patch 50, 2026-12-24)

## Shortlist (PyPI metadata fetched 2026-12-24: `*.json`)
| candidate | licence | latest / activity | weight | telemetry | verdict |
|---|---|---|---|---|---|
| Odysseus classic loop (+ titan patches 32-49) | MIT | - | - | none | arm A |
| Odysseus "clean v3 compact" runtime (already in the tree, per-model tool-schema mode "compact") | MIT | - | - | none | arm B (settings only) |
| titan "thin" loop (this patch, ~150 lines) | ours | - | httpx only | none | arm C (control) |
| OpenAI Agents SDK `openai-agents==0.29.0` | MIT | 2026-12-21, 9 releases / 90 days | openai, mcp, griffe, websockets... | tracing ON by default (uploads to OpenAI) -> switched off in code (`set_tracing_disabled`, env) | arm D |
| Pydantic AI `pydantic-ai-slim[openai]==2.84.0` | MIT | 2026-12-23, 40 releases / 90 days | slim core | OTel API only, no-op unless Logfire is configured (it isn't) | arm E |
| smolagents 1.26.1 | Apache-2.0 | 1 release / 90 days | hf-hub, rich | none by default | not now (code-agent style needs a separate sandbox design) |
| OpenHands SDK 1.73.1 | MIT | active | heavy: litellm, lmnr (Laminar tracing), fakeredis, tree-sitter | lmnr | excluded (telemetry + weight, coding-focused) |
| Hermes Agent 0.19.0 | MIT | last release 2026-07-20 | 120 pinned deps | - | excluded (stale, heavy) |

## Design: same tools, same gate, same model - only the loop differs
- Setting `titan_agent_backend` (odysseus | thin | openai_agents | pydantic_ai; default odysseus = unchanged).
  The chat route's single agent entry (`_stream_agent_with_execution_bridge`) hands the turn to the chosen backend.
- `src/titan_harness/turn.py` gives every backend Odysseus's exact tool surface (built-ins + MCP, minus disabled,
  limited to ODYSSEUS_FIXED_TOOLS), runs each call through `ToolRunSecurityContext.decision_for` -> exact pending
  approval (same ask_user card) or `execute_tool_block` (fails closed itself too) -> `observe_tool_result` (taint),
  and feeds results back inside Odysseus's untrusted-data guard. Approval continuations run the approved action first.
- The SDKs' tool exceptions are wrapped by the SDKs; the approval hand-off is remembered in state, so a pending
  approval always ends the turn with the card (tested).

## Tests (`tests_titan_harness.txt`): 11 passed
Each behaviour runs on all three backends against a fake streaming OpenAI-compatible server with Odysseus's real
gate objects: text + thinking streaming; tool call through the gate with guarded output; gate denial -> exact approval,
nothing executed, no further model round; round limit -> final answer without tools (thin); default selection.
Chat-route/settings tests with the patch: `chat_route_tests_with_patch50.txt` (only the known patch-16 failure).
Patch applies to a clean tree and is idempotent (second run changes nothing).

## Not yet done
- Dev image rebuild with the two pinned packages (needed for arms D/E live), then live smoke tests + the race itself
  (paused: the glm53 prefix-cache hunt has priority and the GPUs are busy with it).

## Race report (report.py race mode) - self-test
`python3 harness/report.py runs/A runs/B runs/C ...`: every arm vs the first, paired over tasks (mean over repeats per
task), 95% bootstrap CI, "CI excludes 0" column, success per category, GPU conditions. `race.sh` calls it at the end.
Self-test output: `race_report_selftest.md` (arms = the qwen4 baseline, the glm53 baseline, and the qwen4 baseline again;
the self-pair gives 0 with CI [0, 0], as it must). The glm53 numbers there are NOT results: that run lost part of
repeat 2 to the prefix-cache fault and its redo is paused during the cache hunt.

## Arm "v3" (Odysseus's compact runtime) is switched by the script now
`harness/toolmode.py compact|full|default` PATCHes the eval endpoint's `model_tool_modes` for the served model
(`/api/model-endpoints/{id}/models`, upstream API) and checks the answer; `race.sh` sets compact for the v3 arm and
default for every other arm and at the end. Tested on the dev Odysseus:
```
$ python3 harness/toolmode.py compact && python3 harness/toolmode.py default
GLM-5.3-Flash: tool mode compact
GLM-5.3-Flash: tool mode default
```
