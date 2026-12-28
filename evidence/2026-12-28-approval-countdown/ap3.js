(async () => {
  const m = await import('/static/js/chatRenderer.js?v=' + Date.now());
  window.__apLog = [];
  const now = Date.now() / 1000;
  const c = m.renderAskUserCard({ kind: 'tool_approval', approval_id: 'stale', question: 'Allow this task to continue?',
    options: [{ label: 'Allow for this task', value: 'approve_task' }, { label: 'Deny', value: 'deny' }],
    action: { tool: 'web_fetch', content: 'x' }, auto_deny_at: now - 300 }, { onSubmit: (d) => { window.__apLog.push(d.decision); return true; } });
  await new Promise(r => setTimeout(r, 1500));
  return JSON.stringify({ submitted: window.__apLog, answered: c.classList.contains('ask-user-answered'), text: c.querySelector('.ask-user-answer')?.textContent });
})()
