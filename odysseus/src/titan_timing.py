"""titan patch 40: per-reply timing for the Message stats popup - thinking time, thinking tokens (one stream delta
~ one token, so "~"), and tool wall time (overlapping tool calls counted once). Observes the agent stream in
chat_routes (already-parsed event dicts, no extra JSON work); summary() is merged into the reply's metrics, so it is
saved with the message and shown again after a reload."""
import time


class Timer:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.thinking_s = 0.0
        self.thinking_deltas = 0
        self.tool_s = 0.0
        self._think_since = None
        self._open_tools = 0
        self._tools_since = None

    def _end_thinking(self, now):
        if self._think_since is not None:
            self.thinking_s += max(0.0, now - self._think_since)
            self._think_since = None

    def observe(self, ev):
        if not isinstance(ev, dict):
            return
        now = self._clock()
        if "delta" in ev and ev.get("type") in (None, "token"):
            if ev.get("thinking"):
                self.thinking_deltas += 1
                if self._think_since is None:
                    self._think_since = now
            elif ev.get("delta"):
                self._end_thinking(now)
            return
        kind = ev.get("type")
        if kind == "tool_start":
            self._end_thinking(now)
            if self._open_tools == 0:
                self._tools_since = now
            self._open_tools += 1
        elif kind == "tool_output" and self._open_tools > 0:
            self._open_tools -= 1
            if self._open_tools == 0 and self._tools_since is not None:
                self.tool_s += max(0.0, now - self._tools_since)
                self._tools_since = None
        elif kind in ("agent_step", "final_response", "metrics", "ask_user", "tool_resolution_audit"):
            self._end_thinking(now)

    def summary(self):
        self._end_thinking(self._clock())
        out = {}
        if self.thinking_deltas:
            out["thinking_time_s"] = round(self.thinking_s, 2)
            out["thinking_tokens_est"] = self.thinking_deltas
        if self.tool_s > 0:
            out["tool_time_s"] = round(self.tool_s, 2)
        return out
