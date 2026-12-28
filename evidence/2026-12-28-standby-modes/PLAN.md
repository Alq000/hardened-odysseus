# User's plan (2026-12-27, verbatim)

Plan for qwen4 standby (and glm53 later), chosen automatically by free RAM so it works now and gets faster when I add RAM:

1. Three standby modes, best first:
   - Sleep L1: GPU weights parked in pinned RAM, wake ~1 s. Only when plenty of RAM stays free.
   - Keep the process, drop the weights: the process stays alive (imports, engine, compiled graphs, CUDA setup kept). The weights are thrown away and reloaded from the files, ideally from page cache, on wake. This is what vLLM sleep level 2 is meant to do. It was broken on both models on 12-24: find out why, check whether a newer vLLM or a small fix solves it, or build our own (free the weights, reload them via the loader / the preprocessed cache).
   - Full stop + fast cold start (the preprocessed cache plan).
2. The switcher picks the mode from MemAvailable at the moment qwen4 goes to standby, and moves it down a level if RAM gets tight later (a game starts): L1 → drop weights → stop. Nothing should ever be killed for lack of memory; a full stop must happen before that. Pick the thresholds from measurements and tell me what you picked.
3. Measure for each mode: RAM it holds (and how much is locked or unswappable), VRAM, time to go to standby, wake/ready time (median of 3, with spread), first-answer time, decode tok/s, and a check that outputs are identical after wake (logprobs).
4. glm53: retest whether sleep mode works with the current settings, only to record the facts for later with more RAM. No pressure if it doesn't fit.
5. Security, unchanged: sleep/wake need VLLM_SERVER_DEV_MODE (dev endpoints). Only the launcher/switcher may call them: block those paths for Odysseus, the agent and cc-llm, and show the test proving it.
6. Sandbox first. Changes to titan's launchers go to NEEDS-KING with numbers, for cc promote. Evidence with a before/after table as usual.
