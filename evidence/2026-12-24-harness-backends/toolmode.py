#!/usr/bin/env python3
"""Set the eval endpoint's tool-schema mode for the served model (Phase 2 race arm "v3" = Odysseus's compact
runtime). Mode: compact | full | default (removes the override). Prints the mode Odysseus now reports.
  python3 harness/toolmode.py compact"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run  # noqa: E402  (no side effects on import beyond reading config.toml)


def main(mode):
    want = {"compact": "compact", "full": "full", "default": ""}[mode]
    ep_id, model = run.ensure_endpoint()
    st, out = run.request(run.ODY, "PATCH", f"/api/model-endpoints/{ep_id}/models", js={"model_tool_modes": {model: want}})
    if st != 200:
        sys.exit(f"PATCH failed: {st} {out}")
    got = (out.get("model_tool_modes") or {}).get(model, "")
    print(f"{model}: tool mode {got or 'default'}")
    if got != want:
        sys.exit("the mode did not take")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("compact", "full", "default"):
        sys.exit(__doc__)
    main(sys.argv[1])
