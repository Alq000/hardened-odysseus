(() => {
  // stand-in for gate.py's /pending (gate.py itself only runs on titan): one item asked 15 s ago, wait_s 120
  const real = window.fetch, t0 = Date.now() / 1000 - 15;
  window.fetch = (u, o) => String(u).includes('/__overlay/gate/pending')
    ? Promise.resolve(new Response(JSON.stringify({ pending: [{ id: 'g1', tool: 'br_click', label: 'Click in the browser',
        session: (location.hash || '').replace(/^#/, '') || 'scratch', summary: 'click "Buy now" on shop.example', at: t0 }],
        wait_s: 120, now: Date.now() / 1000 }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    : real(u, o);
  return 'stubbed';
})()
