# ---- titan patch 70: autonomous but guarded web egress (src/titan_egress.py, written below): web_fetch and br_open
#      follow links the user or an earlier result showed without asking, plain public URLs too unless private data
#      (mail, vault, chats, memory, the open email) is in the turn; a secret in a URL or search query always asks;
#      br_open is checked at all now (before: never). Setting titan_web_autonomy (default on).
edit("src/tool_capabilities.py",
     "    delegated_credential: bool = False\n",
     "    delegated_credential: bool = False\n"
     "    # titan patch 70: URLs seen this run + whether private data entered it (src/titan_egress.py)\n"
     "    titan_egress: Any = field(default_factory=lambda: __import__(\"src.titan_egress\", fromlist=[\"x\"]).EgressState())\n",
     "titan patch 70: URLs seen this run")
edit("src/tool_capabilities.py",
     "        message_list = list(messages or ())\n",
     "        message_list = list(messages or ())\n"
     "        self.titan_egress.observe_messages(message_list)  # titan patch 70\n",
     "self.titan_egress.observe_messages(message_list)  # titan patch 70")
edit("src/tool_capabilities.py",
     "        if not TOOL_APPROVAL_GATE_ENABLED:\n"
     "            return ToolGateDecision(True)\n"
     "        if self.approval_gate_bypassed:\n",
     "        if not TOOL_APPROVAL_GATE_ENABLED:\n"
     "            return ToolGateDecision(True)\n"
     "        _titan_secret = self.titan_egress.secret_reason(tool_name, content)  # titan patch 70: never bypassed\n"
     "        if _titan_secret:\n"
     "            return ToolGateDecision(False, _titan_secret)\n"
     "        if self.approval_gate_bypassed:\n",
     "titan patch 70: never bypassed")
edit("src/tool_capabilities.py",
     "        if not self.external_untrusted_context_seen:\n"
     "            return ToolGateDecision(True)\n"
     "\n",
     "        if not self.external_untrusted_context_seen:\n"
     "            return ToolGateDecision(True)\n"
     "        _titan_ok, _titan_why = (None, None) if self.delegated_credential else self.titan_egress.decide(tool_name, content)  # titan patch 70: provenance (API-token runs keep the strict policy)\n"
     "        if _titan_ok is not None:\n"
     "            return ToolGateDecision(_titan_ok, None if _titan_ok else f\"external untrusted context blocks network_egress: {_titan_why}\")\n"
     "\n",
     "titan patch 70: provenance")
edit("src/tool_capabilities.py",
     "        if not tool_result_should_arm_gate(tool_name, result, content):\n",
     "        try:  # titan patch 70: remember URLs in results and private reads, even for results that don't arm the gate\n"
     "            self.titan_egress.observe_tool_result(tool_name, result, capabilities_for_action(tool_name, content))\n"
     "        except Exception:  # noqa: BLE001\n"
     "            pass\n"
     "        if not tool_result_should_arm_gate(tool_name, result, content):\n",
     "titan patch 70: remember URLs in results")
edit("src/settings.py",
     '    "titan_parallel_reads": False,  # titan patch 69: thin loop runs one reply\'s read-only calls at the same time\n',
     '    "titan_parallel_reads": False,  # titan patch 69: thin loop runs one reply\'s read-only calls at the same time\n'
     '    "titan_web_autonomy": True,  # titan patch 70: web_fetch/br_open follow seen links + plain public URLs without asking\n',
     "titan patch 70: web_fetch/br_open follow")
edit("src/titan_harness/thin.py",
     "                stable = caps.known and not (caps.effects & POST_EXTERNAL_BLOCKED_EFFECTS)\n",
     "                stable = caps.known and not (caps.effects & POST_EXTERNAL_BLOCKED_EFFECTS)\n"
     "                from src.titan_egress import is_egress_tool  # titan patch 70: br_open's decision depends on earlier results\n"
     "                stable = stable and not is_egress_tool(name)\n",
     "titan patch 70: br_open's decision depends")
# ---- titan patch 71: password managers (KeePassXC-Browser, browsers) see the first-run/sign-up password field as a NEW
#      password (offer to generate + save it); sign-in stays current-password (autofill)
edit("static/login.html",
     "  function setMode(m) {\n"
     "    mode = m;\n",
     "  function setMode(m) {\n"
     "    mode = m;\n"
     "    document.getElementById('password').autocomplete = (m === 'setup' || m === 'signup') ? 'new-password' : 'current-password';  // titan patch 71\n",
     "titan patch 71")
