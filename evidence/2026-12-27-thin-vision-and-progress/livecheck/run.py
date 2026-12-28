"""Live check of thin-loop patches 75-77 on the dev Odysseus with the dev GLM (one chat per prompt)."""
import json, sys, time
sys.path.insert(0, "/work/evals/harness")
import run as H
PROMPTS = {
  "build": "In your workspace, write a Python module stats.py with mean, median and mode functions plus a pytest "
           "test file covering normal cases and an empty list. Run the tests, fix anything that fails, and tell me "
           "the final test result.",
  "image": "In your workspace, use Pillow to draw a 300x150 PNG: dark blue background with the word HELLO in white. "
           "Then look at the picture with ws_view_image and tell me whether it looks right.",
}
ep_id, model = H.ensure_endpoint()
gate = H.GateApprover(); gate.start()
out = {}
for name, msg in PROMPTS.items():
    sid = H.new_chat(f"livecheck 75-77 {name}", ep_id, model)
    gate.sid, gate.log = sid, []
    events, t0 = [], time.time()
    pending, n = H.stream_turn(sid, ep_id, model, msg, "", events, t0), 0
    while pending is not None and pending.get("kind") == "tool_approval" and n < 6:
        n += 1
        pending = H.stream_turn(sid, ep_id, model, "", "", events, t0, approval=pending["approval_id"])
    st, hist = H.request(H.ODY, "GET", f"/api/history/{sid}")
    answer = H.final_answer(hist)
    metrics = next((e.get("data") for e in events if e.get("type") == "metrics"), {})
    tools = [e.get("tool") for e in events if e.get("type") == "tool_start"]
    errors = [e for e in events if e.get("type") in ("error", "_http_error", "stream_error")]
    outs = [str(e.get("output", ""))[:300] for e in events if e.get("type") == "tool_output"]
    out[name] = {"sid": sid, "wall_s": round(time.time() - t0, 1), "backend": metrics.get("backend"),
                 "rounds": metrics.get("rounds"), "tools": tools, "errors": errors[:3],
                 "notes": [e.get("note") for e in events if e.get("type") == "agent_step" and e.get("note")],
                 "metrics_extra": {k: metrics.get(k) for k in ("continued", "compacted", "summarized", "stalled",
                                                               "exhausted")},
                 "tool_outputs_head": outs[:12], "answer": answer[:1500]}
    print(json.dumps({k: v for k, v in out[name].items() if k not in ("tool_outputs_head",)}, indent=1), flush=True)
json.dump(out, open("/work/evals/livecheck/result.json", "w"), indent=1)
