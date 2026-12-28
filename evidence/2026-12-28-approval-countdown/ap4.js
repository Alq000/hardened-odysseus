(async () => {
  const m = await import('/static/js/chatRenderer.js?v=' + Date.now());
  const log = [], now = Date.now() / 1000;
  const c = m.renderAskUserCard({ kind: 'tool_approval', approval_id: 'clicked', question: 'Allow this task to continue?',
    options: [{ label: 'Allow for this task', value: 'approve_task' }, { label: 'Deny', value: 'deny' }],
    action: { tool: 'web_fetch', content: 'x' }, auto_deny_at: now + 3 }, { onSubmit: (d) => { log.push(d.decision); return true; } });
  await new Promise(r => setTimeout(r, 1000));
  c.querySelector('button[data-value="approve_task"]').click();
  await new Promise(r => setTimeout(r, 4000));
  return JSON.stringify({ submitted: log });
})()
