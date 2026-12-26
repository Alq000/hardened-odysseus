# Thin loop: email context (titan patch 64)

## What was wrong
Odysseus's own loop gives the model email context that the thin loop didn't:
- the email open in the reader window (UID, folder, account, sender, subject, body preview), so "reply to this",
  "tell them thanks" or "summarize it" go to that email;
- an email draft open in the editor. The thin loop skipped email drafts completely, so with a draft open the model
  saw nothing;
- a form-backed PDF in the editor. It got the plain line-numbered view, without the form rules;
- the saved writing styles (per mail account, general email, documents) on email turns, plus the fixed
  identity/mechanics rules (write as the mailbox owner, no em dash).

> The screenshots in `shots/` were re-taken with the `bar.js` published in this repository (same flows, second run); the state logs (`*.txt`) are from the first run.

## What changed
`src/titan_harness/turn.py`, written by patch 50 (diff: `turn.diff`):
- `_add_active_email()`
- `_add_active_document()` now has three branches: email draft, PDF form, plain document. The plain branch is unchanged.
- `doc_is_email` uses Odysseus's test for a draft.
- `_add_email_style()` and `EMAIL_RULES`.

How it follows Odysseus's loop:
- The rule text is condensed from Odysseus's text.
- Mail content and the user's style text are wrapped as untrusted data and placed next to the request. They never
  go in the system prompt.
- Only the fixed identity rules go in the system prompt, as in Odysseus.
- If an email draft is open, it wins over the reader email, as in Odysseus.

Not ported: Odysseus's "recent email tool context" summary. The thin loop's history keeps only user and assistant
turns.

Tests: new `tests/test_titan_harness_email.py` (7 tests). Patch 57's "email drafts are left to Odysseus" test now
checks for the draft block instead.

## Results
- Before/after (`before-after.txt`): 5 of the 7 new tests fail on the old turn.py. All pass with patch 64.
- Clean tree with all patches, applied twice (idempotent): 153 passed, i.e. 118+7 titan tests plus 28 upstream
  ownership tests (`clean-tree-tests.txt`).

## Not verified yet
I haven't checked this live in the dev Odysseus. The overnight eval is running, and applying the patch set to the
dev tree reloads uvicorn. A screenshot of the open email → "reply" flow comes after the queue finishes.
The dev Odysseus also has no mail account, so that check will use a draft document plus a stubbed reader email.

Files: titan-browser/files/odysseus-patches.py (patch 50 literal, patch 57 test literal, new patch 64 block).

## Review fix (later the same morning)
On review, two problems with the first version:
- The fixed identity rules went into the system prompt, but only on email turns. Toggling the system prompt between
  turns makes the model server recompute the whole conversation (lost prefix cache), and the thin loop's stable
  system prompt is one of its advantages.
- The trigger word "reply" also fired on requests like "reply in German".

What changed:
- The rules now come as a plain message (not wrapped as untrusted) right next to the request. The system prompt is
  byte-identical on email and non-email turns, and a test checks this.
- The trigger words are now email/mail/inbox/"reply to"/"draft a reply".

Results:
- The updated style test fails on the first version (1 failed, 6 passed) and passes with the fix.
- Clean tree: 159 passed (`clean-tree-tests-after-review.txt`). Diff: `review-fix.diff`.
