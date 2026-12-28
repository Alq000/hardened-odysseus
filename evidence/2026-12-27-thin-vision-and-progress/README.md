# Thin agent loop: the model can see tool images (patch 75); long turns with progress checks (patch 76)

## Patch 75: images reach the model
- **Bug found (12-27):** the thin loop (titan's default agent loop) passed tool results to the model as text only.
  - ws_view_image screenshots therefore arrived as the line "Image /work/x.png (W x H px)", never as pixels.
  - So the model could not see anything it "checked". The 12-27 GUI self-check A/B is corrected accordingly.
- **Now:** the images of a round's tool results follow the tool messages as one guarded (untrusted) user message,
  the same approach as Odysseus's own loop.
  - Old images are dropped first when the server's per-request image limit is reached
    (`ODYSSEUS_MAX_VISUAL_EVIDENCE_FRAMES`, default 3, the same variable as Odysseus).
  - The user's own images are never dropped; dropped tool images become a short text note.
- **Text-only endpoints** (titan's glm53 without vision mode, Odysseus's own rule `TITAN_TEXT_ONLY_ENDPOINTS`):
  no pixels are sent. Instead the model is told "You cannot see this image … check it with code instead", so it
  doesn't claim it looked.
  - If that rule can't be read, no pixels are sent (fail closed).
- **NOTE:** on titan today GLM runs text-only, so the model will be told it can't see. Seeing needs vision mode;
  its cost (VRAM, context, speed) is to be measured (BACKLOG 1.12b).

## Patch 76: no 20-step wall, but stuck turns stop
- **Step limit:** setting `titan_agent_max_rounds`, default 150 (0 = Odysseus's `agent_max_rounds`; saved settings
  files keep that at 20).
- **Repeats:** the same call (same tool, same arguments) with the same result.
  - 3rd time: a note is added to the result ("repeating it won't change anything").
  - 5th time: the turn stops with one last call without tools, telling the user honestly what works and what
    blocks.
  - The same call with a new result counts as progress (e.g. polling a job).
- **Failures:** 6 failed steps in a row get a "step back" note; after 10 the turn stops the same way.
- **Cut-off reply** (finish_reason "length", at the 32K-per-call cap): the reply continues where it stopped, up to
  3 times per turn. A long legitimate answer is no longer lost, and garbage is still bounded per call.
- **Cut-off tool call** (incomplete JSON arguments): it does not run. The model is told to do it in smaller parts.
  Complete calls in the same reply still run.
- **Long turns:** when the prompt passes 60 % of the context, outputs of tool calls older than the newest 8 are
  shortened.
  - The head (with the guard header) and the tail (with the guard close) are kept.
  - The model's own messages and the newest results stay whole.

## Tests
- `tests-new.txt`: 16 new tests pass (5 vision + 11 progress).
  - Against the previous code, 4 of the 5 vision tests fail (the 5th, "no pixels", passes trivially there) and
    11 of 11 progress tests fail.
- All 211 titan tests pass on a clean Odysseus tree with the whole patch set.
- Two existing tests that check the step limit of 3 now pin it explicitly (`_round_limit` → Odysseus's value).
- Diffs against the dev tree: `turn.py.diff`, `thin.py.diff`.

## Not done yet / not verified
- **Not applied to the dev Odysseus yet:** a start-time benchmark is running and must not see a server reload.
  It gets applied after that, with a live check.
- **Not measured on GLM:** the values (5 repeats, 6/10 failures, 3 continuations, 60 %, keep 8) are starting
  points. They will be checked in the dogfooding run (stuck turns, false stops).
- **Not built yet:** the thinking budget and the nudge from the runaway design (BACKLOG 1.9), which need an eval run
  to pick the budget.

## Update: layered context management (patches 76 + 77) and Odysseus's own compactor
**Layer 1 (patch 76, revised):** at 60 % of the context, outputs of tool calls older than the newest 8 keep their first
~800 and last ~500 characters of the OUTPUT, as whole lines.
- The untrusted-data wrapper stays intact and isn't counted. (The first version counted the wrapper: of its 600-char
  head, ~470 chars were the wrapper itself, and it cut mid-line.)
- A note says how many lines were removed and that the model can re-run or re-read them.
- Example: `layer1-shortening-example.txt`. A 48-test pytest run of 2718 chars becomes 1902: the command, the first
  16 results, then "[... 24 lines (959 characters) … removed …]", then the last results, the failure, the error line and
  the summary.

**Layer 2 (patch 77):** if the request is still above 85 % after layer 1, this turn's older rounds are replaced by one
summary from the same model. The newest 6 rounds stay whole, and the summary goes in as a user-role note, so the
system prompt and the prefix cache before it stay unchanged.
- Format: Task / Done so far / Current state / Open problems / Next steps / Key facts.
- If the answer is empty, has no structure, or the call fails, nothing changes (layer 1's result stays).

**Odysseus's own compactor** (`src/context_compactor.py`, between messages only, at 85 %): it summarizes the older
half of the messages with a well-structured prompt (goal, what was done, current state, next steps, key context,
< 1000 tokens). For agent work it has 4 weaknesses, which layer 2 avoids:
1. Tool calls are invisible to it. It summarizes message text, and the model's tool calls have none, so "which file
   was written / which command ran" never reaches the summarizer. Layer 2 renders every call with its arguments
   (long values shortened, length kept).
2. It keeps only the first 2000 characters of each message, so errors and results at the end are lost. Layer 2 uses
   first + last lines.
3. Its summary limit is 1024 tokens including thinking. GLM thinks ~940 tokens per task on average, so the summary
   may come back empty or cut off. Layer 2 sends `thinking_token_budget: 1024` and `max_tokens: 4096`.
   **Unverified on GLM; test on the GPU.**
4. It gives up after 30 s. Summarizing tens of thousands of tokens on GLM takes longer, and then it silently falls
   back to dropping old messages. Layer 2 waits up to 900 s.

Tests: `tests-new.txt`, 21 new tests (5 vision, 11 progress, 5 summary). All 216 titan tests pass on a clean tree
with the whole patch set.
