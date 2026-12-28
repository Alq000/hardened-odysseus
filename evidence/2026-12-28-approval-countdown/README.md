# Approval cards: 2-minute countdown, then the safe option (Deny) - 2026-12-28

## What was there before (checked in the code)
- **Odysseus approval cards** (web_fetch gate, memory writes, …): no countdown. The pending action silently
  expired after 10 min (`src/tool_approvals.py`, DEFAULT_APPROVAL_TTL_SECONDS). Nothing ran, but the card stayed
  clickable and the model was never told it was denied.
- **titan's gate** (`gate.py`: browser clicks/typing/keys, email, installs, image/video jobs): it denied after 4.5 min
  (WAIT_S = 270), with no timer shown.

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
- **Odysseus, patch 78** (odysseus-patches.py; applied to dev):
  - `src/tool_approvals.py`: APPROVAL_AUTO_DENY_SECONDS = 120 (env ODYSSEUS_APPROVAL_AUTO_DENY_S, minimum 10).
    The server forgets the sealed action 30 s after that (TTL 150 s, was 600), so a late click or a closed tab can
    never run it. The card payload carries `auto_deny_at` (epoch s).
  - `static/js/chatRenderer.js`: tool-approval cards show "No answer: Deny in m:ss". At 0 they click Deny by
    themselves, so the model is told "denied" and continues safely. A card re-rendered from history long after its
    deadline is just marked "Denied automatically (no answer in time)" with nothing submitted. Answering in time
    stops the timer.
  - The configuration reference got the new variable (patch 49's generator requires a note).
- **titan gate** (titan scripts: live only after `cc promote`):
  - `gate.py`: WAIT_S 270 -> 120. The timeout answer says "denied automatically: no answer within 2 minutes".
    `/pending` also returns `wait_s` and `now`.
  - `bar.js`: gate cards show "No answer: Deny in m:ss", computed from the gate's own clock. The gate denies by
    itself even with no page open.

## Tests (real output in the .txt files)
- Browser, on the dev Odysseus page (via `front.py`, a local proxy that gives dev its allowed origin):
  - `1-card-countdown.png`: real card, "Deny in 1:57".
  - `2-card-3s-left.png` -> `3-auto-denied.png`: a card due in 4 s submitted **deny** at **4.0 s** and shows
    "Answered: Deny" (`ap2.js`).
  - Stale card (deadline 5 min ago): **nothing submitted**, marked "Denied automatically" (`ap3.js`).
  - Approve clicked after 1 s on a 3 s card: only `approve_task` submitted, **no deny afterwards** (`ap4.js`).
  - `4-gate-card-countdown.png`: gate card from a stubbed `/pending` (gate.py doesn't run in dev), asked 15 s ago
    -> "Deny in 1:43" (`ap5.js`).
- Server: APPROVAL_AUTO_DENY_SECONDS = 120, store TTL = 150 s, payload includes auto_deny_at.
- `pytest-approval.txt`: Odysseus approval + titan tests: 268 passed, 2 failed. Both failures are in
  test_exact_approval_ungranted_process.py ("bash: containment unavailable" = this sandbox), and fail the same way
  on a clean upstream worktree (`pytest-upstream-containment.txt`).
- `tests/skillsApproval.test.mjs`: 3/3 pass.
- `tests-gate-auto-deny.txt`: new tests/test_gate_auto_deny.py (default 2 min; no answer -> deny + nothing left
  pending; answer in time counts): 3 passed.
- `tests-titan-browser.txt`: full titan-browser suite 227 passed, 1 skipped (run before the new test file).
- The patch set applies to a clean worktree; the 4 touched files are identical to dev.

## Not verified
- A real model-triggered approval end to end in dev: the dev model isn't running ("model: not running"). The card
  code path (renderAskUserCard -> the same click handler a person uses) is what was tested.
- In the screenshots the Odysseus card sits at the top because it was rendered on an empty page. In a chat it
  appears in the conversation as before.

## Files
odysseus-patches.py (patch 78), titan-browser/files/gate.py, titan-browser/files/bar.js,
titan-browser/tests/test_gate_auto_deny.py (new).
