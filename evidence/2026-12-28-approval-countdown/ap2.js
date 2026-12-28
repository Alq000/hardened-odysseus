(async () => {
  const m = await import('/static/js/chatRenderer.js?v=' + Date.now());
  window.__apLog = [];
  const now = Date.now() / 1000, box = document.getElementById('chat-history');
  const mk = (id, due) => ({ kind: 'tool_approval', approval_id: id, question: 'Allow this task to continue?',
    options: [{ label: 'Allow for this task', value: 'approve_task' }, { label: 'Allow for this chat session', value: 'approve' },
              { label: 'Deny', value: 'deny', description: 'Do not execute the proposed action.' }],
    action: { tool: 'web_fetch', content: 'https://example.org/' }, auto_deny_at: due });
  const sub = (d) => { window.__apLog.push({ id: d.approval_id, decision: d.decision, after_s: +((Date.now() / 1000 - now).toFixed(1)) }); return true; };
  window.__apCard = m.renderAskUserCard(mk('due-in-4s', now + 4), { onSubmit: sub });
  return 'rendered';
})()
