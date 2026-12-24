# Patch 43: images sent to a text-only model no longer kill the agent turn

## Problem (found in the glm53 baseline, repeat 1)
H02, W06 and X06 failed with "Model request failed (HTTP 400)". In each case:
1. The model called `ws_view_image`.
2. Odysseus attached the picture to the next request.
3. vLLM, serving glm53 without image input, answered:
   `400 {"error":{"message":"At most 0 image(s) may be provided in one prompt. (parameter=image)"}}`
   (proxy logs of those runs).

On titan, patch 17 strips pixels for the endpoints in `TITAN_TEXT_ONLY_ENDPOINTS` (launcher default 127.0.0.1:8091). That list is keyed by endpoint, not by what the model can do: any other text-only endpoint, such as the dev eval endpoint here or a new one added later, has the same failure.

## Fix
New `src/titan_vision.py` + one anchored edit in `llm_core.stream_llm`, in the OpenAI-compatible branch. The `client.stream(...)` call goes through `titan_vision.stream(...)`:
- On exactly that kind of 400, and only if the request had images, it retries once. Each image is replaced by the note "[Image omitted: this model has no image input. Check the file with tools instead.]".
- It remembers endpoint+model for the life of the process, so later requests go out without images straight away (no failed request each round).
- Other 400s pass through unchanged, with their body.
- Vision servers are untouched.
- The caller's message history is not modified (only copies are changed).
- No model, endpoint or GPU is hardcoded. Patch 17 still applies first.

## Tests
- `tests_patched_tree.txt`: **309 passed**. That's the 5 new unit tests plus the titan_messages/titan_thinking and all `test_llm_core*` files on a clean worktree with every patch applied. The memory-heavy upstream file `test_llm_core_reasoning_content_fallback.py` is excluded; it fails with MemoryError on pure upstream too.
- `patch_apply_clean_tree.txt`: applies to a clean tree; a second run is idempotent.
- End-to-end, `e2e43.py`: the real `stream_llm` against a fake text-only vLLM that returns that exact 400 when a request has images.
  - Patched (`e2e43_patched.txt`):
    - turn 1 sends [1 image → 400, retry with 0 → answer];
    - turn 2 sends [0], with no failing request;
    - no error events.
  - Unpatched (`e2e43_without_patch.txt`): both turns end in an error event with no answer.

## Not yet verified
- Not live in the dev Odysseus yet. Applying it reloads uvicorn, which must wait until the running glm53 benchmark finishes.
- After that: replay W06 (red PNG + ws_view_image) on glm53 through the dev endpoint and confirm it now answers.

## Files changed
- `titan-browser/files/odysseus-patches.py`: patch 43 (docstring entry + new files + one `edit()` on llm_core). See `odysseus-patches.diff`.
- New in Odysseus: `src/titan_vision.py`, `tests/test_titan_vision.py`.
