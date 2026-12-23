// Odysseus overlay (served by the local nginx, not part of Odysseus):
//  1. puts Odysseus's per-chat "Reasoning effort" control on the message bar (next to Agent/Chat), as "Effort: High"
//  2. a slim bar with live numbers: Maya's (speed, prompt reading, expert tiers, GPUs) or vLLM's (speed, prompt
//     reading, requests). Click the bar to switch between the full and the short version.
(() => {
  // Odysseus's own effort control, moved onto the message bar
  const css = document.createElement('style');
  css.textContent = `
    .chat-input-right #reasoning-effort-wrap { position: relative; margin-right: 6px; align-self: center; }
    .chat-input-right #reasoning-effort-wrap .reasoning-effort-prefix { display: none; }
    .chat-input-right #reasoning-effort-wrap .reasoning-effort-btn::before { content: 'Effort: '; opacity: .7; }
    .chat-input-right #reasoning-effort-menu { position: absolute; bottom: calc(100% + 6px); top: auto; right: 0;
      left: auto; z-index: 1000; min-width: 220px; }`;
  document.head.appendChild(css);
  const place = () => {
    const bar = document.querySelector('.chat-input-right');
    if (!bar) return;
    const toggle = bar.querySelector('.mode-toggle');
    const effort = document.getElementById('reasoning-effort-wrap');
    if (effort && effort.parentElement !== bar) bar.insertBefore(effort, toggle || bar.firstChild);
  };
  let pending = false;
  new MutationObserver(() => { if (!pending) { pending = true; requestAnimationFrame(() => { pending = false; place(); }); } })
    .observe(document.documentElement, { childList: true, subtree: true });
  place();
})();
(() => {
  if (window.__mayaBar) return;
  window.__mayaBar = true;
  const bar = document.createElement('div');
  bar.id = 'maya-overlay-bar';
  Object.assign(bar.style, {
    position: 'fixed', right: '8px', bottom: '8px', zIndex: '2147483647',
    font: '12px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace', color: '#e6e6e6',
    background: 'rgba(20,20,24,.88)', border: '1px solid #444', borderRadius: '6px',
    padding: '3px 8px', cursor: 'pointer', whiteSpace: 'nowrap', maxWidth: '96vw', overflow: 'hidden',
    userSelect: 'none'
  });
  bar.title = 'Live model numbers - click to shorten or expand';
  let small = false;
  try { small = localStorage.getItem('mayaBarSmall') === '1'; } catch (e) { /* storage blocked */ }
  let last = null;
  const num = (v, d = 0) => (v === null || v === undefined || Number.isNaN(Number(v))) ? '–' : Number(v).toFixed(d);

  function renderMaya(m) {
    const live = m.live || {};
    const tiers = (m.tiers || {}).now || {};
    const gpus = (m.hardware || {}).gpus || [];
    let head;
    if (live.state === 'generating') head = `${num(live.tok_s, 1)} t/s`;
    else if (live.state === 'reading') head = `reading prompt ${live.prompt_read ?? '?'}/${live.prompt_total ?? '?'}`;
    else head = live.state || '?';
    const parts = [`Maya ${head}`];
    if (!small) {
      if (live.prefill_tok_s_mean) parts.push(`prompt ${num(live.prefill_tok_s_mean)} t/s`);
      if (tiers.vram_hit !== undefined && tiers.vram_hit !== null) parts.push(`VRAM hit ${num(tiers.vram_hit * 100)}%`);
      if (tiers.ram_fetch !== undefined && tiers.ram_fetch !== null) parts.push(`RAM ${num(tiers.ram_fetch)}/tok`);
      if (tiers.disk) parts.push(`SSD ${num(tiers.disk)}/tok`);
      gpus.forEach((g, i) => parts.push(`GPU${g.index ?? i} ${num(g.temp)}°C ${num(g.power)}W ${num(g.util)}%`));
    }
    return parts.join('  ·  ');
  }

  // vLLM: Prometheus counters -> rates between two polls
  let prev = null;
  const metric = (txt, name) => {
    let sum = null;
    for (const line of txt.split('\n')) {
      if (line.startsWith(name + '{') || line.startsWith(name + ' ')) {
        const v = Number(line.slice(line.lastIndexOf(' ') + 1));
        if (!Number.isNaN(v)) sum = (sum ?? 0) + v;
      }
    }
    return sum;
  };
  function renderVllm(txt) {
    const now = performance.now();
    const cur = { t: now, gen: metric(txt, 'vllm:generation_tokens_total'), pr: metric(txt, 'vllm:prompt_tokens_total'),
                  run: metric(txt, 'vllm:num_requests_running'), wait: metric(txt, 'vllm:num_requests_waiting') };
    let gen = null, pr = null;
    if (prev && cur.gen !== null && prev.gen !== null) {
      const dt = (now - prev.t) / 1000;
      gen = (cur.gen - prev.gen) / dt; pr = (cur.pr - prev.pr) / dt;
    }
    prev = cur;
    let head = 'idle';
    if (pr !== null && pr > 1) head = `reading prompt ${num(pr)} t/s`;
    else if (gen !== null && gen > 0.5) head = `${num(gen, 1)} t/s`;
    else if (cur.run) head = 'working';
    const parts = [`vLLM ${head}`];
    if (!small) {
      if (cur.run !== null) parts.push(`${num(cur.run)} running`);
      if (cur.wait) parts.push(`${num(cur.wait)} waiting`);
    }
    return parts.join('  ·  ');
  }

  function render() {
    if (!last) { bar.textContent = 'model: not running'; bar.style.opacity = '0.6'; return; }
    bar.style.opacity = '1';
    bar.textContent = last.kind === 'maya' ? renderMaya(last.data) : renderVllm(last.data);
  }

  bar.addEventListener('click', () => {
    small = !small;
    try { localStorage.setItem('mayaBarSmall', small ? '1' : '0'); } catch (e) { /* storage blocked */ }
    render();
  });

  async function poll() {
    last = null;
    try {
      const r = await fetch('/__overlay/metrics', { cache: 'no-store', credentials: 'omit' });
      if (r.ok) last = { kind: 'maya', data: await r.json() };
    } catch (e) { /* Maya not running */ }
    if (!last) {
      try {
        const r = await fetch('/__overlay/vmetrics', { cache: 'no-store', credentials: 'omit' });
        if (r.ok) last = { kind: 'vllm', data: await r.text() };
      } catch (e) { /* vLLM not running */ }
    }
    render();
    setTimeout(poll, document.hidden ? 5000 : 1500);
  }

  const start = () => { document.body.appendChild(bar); poll(); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
// 3. Live preview of the agent's browser (ody-browser): a "Browser" button bottom-left; opens a floating panel
//    that shows the tab the agent is using, frame by frame (the agent's mouse is drawn in it). View only.
(() => {
  if (window.__titanBrowserView) return;
  window.__titanBrowserView = true;
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.textContent = 'Agent browser';
  btn.title = 'Show the agent\'s browser live';
  Object.assign(btn.style, {
    position: 'fixed', left: '8px', bottom: '8px', zIndex: '2147483646', display: 'none',
    font: '12px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace', color: '#e6e6e6',
    background: 'rgba(20,20,24,.88)', border: '1px solid #444', borderRadius: '6px', padding: '3px 8px',
    cursor: 'pointer'
  });
  const panel = document.createElement('div');
  Object.assign(panel.style, {
    position: 'fixed', left: '8px', bottom: '40px', width: 'min(720px, 60vw)', zIndex: '2147483646',
    background: '#0b0d10', border: '1px solid #444', borderRadius: '8px', display: 'none',
    boxShadow: '0 8px 30px rgba(0,0,0,.5)', overflow: 'hidden', resize: 'both', minWidth: '320px'
  });
  panel.innerHTML = `
    <div id="tb-head" style="display:flex;align-items:center;gap:8px;padding:4px 8px;cursor:move;
      font:12px/1.4 ui-monospace,monospace;color:#ccc;background:#15181d;border-bottom:1px solid #333">
      <span id="tb-dot" style="width:8px;height:8px;border-radius:50%;background:#555;flex:none"></span>
      <span id="tb-url" style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">agent browser</span>
      <button id="tb-close" type="button" style="background:none;border:0;color:#aaa;cursor:pointer">✕</button>
    </div>
    <img id="tb-img" alt="agent browser" style="display:block;width:100%;height:auto;background:#000">`;
  const img = panel.querySelector('#tb-img'), url = panel.querySelector('#tb-url'), dot = panel.querySelector('#tb-dot');
  let open = false, seq = 0, lastFrameAt = 0, objUrl = null, running = false;

  btn.addEventListener('click', () => { open = !open; panel.style.display = open ? 'block' : 'none'; if (open) pull(); });
  panel.querySelector('#tb-close').addEventListener('click', () => { open = false; panel.style.display = 'none'; });
  // drag by the header
  const head = panel.querySelector('#tb-head');
  head.addEventListener('mousedown', (e) => {
    if (e.target.id === 'tb-close') return;
    const r = panel.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
    const mv = (ev) => { panel.style.left = (ev.clientX - dx) + 'px'; panel.style.top = (ev.clientY - dy) + 'px';
                         panel.style.bottom = 'auto'; };
    const up = () => { removeEventListener('mousemove', mv); removeEventListener('mouseup', up); };
    addEventListener('mousemove', mv); addEventListener('mouseup', up);
  });

  async function pull() {
    if (running || !open) return;
    running = true;
    try {
      const r = await fetch('/__overlay/browser/frame?after=' + seq, { cache: 'no-store', credentials: 'omit' });
      if (r.status === 200) {
        seq = Number(r.headers.get('X-Frame-Seq') || seq + 1);
        const blob = await r.blob();
        if (objUrl) URL.revokeObjectURL(objUrl);
        objUrl = URL.createObjectURL(blob);
        img.src = objUrl;
        lastFrameAt = Date.now();
      }
    } catch (e) { /* browser not running */ }
    running = false;
    if (open) setTimeout(pull, document.hidden ? 1500 : 200);
  }

  async function state() {
    try {
      const r = await fetch('/__overlay/browser/state', { cache: 'no-store', credentials: 'omit' });
      if (r.ok) {
        const s = await r.json();
        btn.style.display = '';
        url.textContent = s.url || 'agent browser (no page open yet)';
        const live = s.seq !== window.__tbLastSeq;           // frames changing = agent is doing something
        window.__tbLastSeq = s.seq;
        dot.style.background = live ? '#ff3b6b' : '#555';
        btn.textContent = live ? '● Agent browser' : 'Agent browser';
        btn.style.color = live ? '#ff8aa5' : '#e6e6e6';
      } else { btn.style.display = 'none'; }
    } catch (e) { btn.style.display = 'none'; }
    setTimeout(state, document.hidden ? 5000 : 1500);
  }
  const start = () => { document.body.appendChild(panel); document.body.appendChild(btn); state(); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
// 4. titan's approval gate (gate.py): cards for the agent's clicks / typing / key presses / emails, with
//    "Approve once", "Always in this chat" and "Deny"; and an "Auto-approve" button next to Effort with this
//    chat's switches (a switch you flip also becomes the starting point for new chats).
(() => {
  if (window.__titanGate) return;
  window.__titanGate = true;
  const H = { 'Content-Type': 'application/json', 'X-Titan-Dial': '1' };
  const chatId = () => (location.hash || '').replace(/^#/, '') || 'scratch';
  const esc = (t) => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const post = (path, body) => fetch('/__overlay/gate/' + path, { method: 'POST', headers: H, credentials: 'omit',
                                                                    cache: 'no-store', body: JSON.stringify(body) });

  // ---- approval cards
  const stack = document.createElement('div');
  Object.assign(stack.style, { position: 'fixed', left: '50%', transform: 'translateX(-50%)', bottom: '90px',
    zIndex: '2147483647', display: 'flex', flexDirection: 'column', gap: '8px', width: 'min(560px, 92vw)' });
  const shown = new Map();
  function card(r) {
    const el = document.createElement('div');
    Object.assign(el.style, { background: '#15181d', color: '#e6e6e6', border: '1px solid #ff3b6b',
      borderRadius: '8px', padding: '10px 12px', boxShadow: '0 8px 30px rgba(0,0,0,.5)',
      font: '13px/1.45 system-ui, sans-serif' });
    const other = r.session !== chatId() ? ` <span style="opacity:.6">(another chat: ${esc(r.session.slice(0, 8))})</span>` : '';
    el.innerHTML = `<div style="font-weight:600;margin-bottom:4px">${esc(r.label)}?${other}</div>
      <pre style="white-space:pre-wrap;max-height:200px;overflow:auto;margin:0 0 8px;font:12px/1.4 ui-monospace,monospace;
        background:#0b0d10;border:1px solid #333;border-radius:6px;padding:6px">${esc(r.summary)}</pre>
      <div style="display:flex;gap:6px;justify-content:flex-end">
        <button data-d="deny">Deny</button><button data-d="chat">Always in this chat</button>
        <button data-d="once" style="font-weight:600">Approve once</button></div>`;
    el.querySelectorAll('button').forEach(b => {
      Object.assign(b.style, { background: '#22262d', color: '#e6e6e6', border: '1px solid #444', borderRadius: '6px',
                               padding: '4px 10px', cursor: 'pointer', font: 'inherit' });
      b.addEventListener('click', async () => {
        el.querySelectorAll('button').forEach(x => { x.disabled = true; });
        try { await post('decide', { id: r.id, decision: b.dataset.d }); } catch (e) { /* gone */ }
        el.remove(); shown.delete(r.id);
        if (b.dataset.d === 'chat') loadPolicy();
      });
    });
    return el;
  }
  async function poll() {
    try {
      const res = await fetch('/__overlay/gate/pending', { cache: 'no-store', credentials: 'omit' });
      if (res.ok) {
        const ids = new Set();
        for (const r of (await res.json()).pending) {
          ids.add(r.id);
          if (!shown.has(r.id)) { const c = card(r); shown.set(r.id, c); stack.appendChild(c); }
        }
        for (const [id, el] of shown) if (!ids.has(id)) { el.remove(); shown.delete(id); }   // timed out
      }
    } catch (e) { /* gate not running */ }
    setTimeout(poll, document.hidden ? 3000 : 1000);
  }

  // ---- per-chat switches, next to Effort
  const wrap = document.createElement('div');
  wrap.id = 'titan-gate-wrap';
  wrap.className = 'reasoning-effort-wrap';
  wrap.style.cssText = 'position:relative;margin-right:6px;align-self:center';
  wrap.innerHTML = `<button type="button" class="reasoning-effort-btn" id="titan-gate-btn"
      title="Which of the agent's actions run without asking, in this chat"><span style="opacity:.7">Auto: </span>
      <span id="titan-gate-cur">off</span></button>
    <div id="titan-gate-menu" class="reasoning-effort-menu hidden" style="position:absolute;bottom:calc(100% + 6px);
      right:0;z-index:1000;min-width:290px;padding:10px 12px;display:flex;flex-direction:column;gap:6px"></div>`;
  const menu = wrap.querySelector('#titan-gate-menu'), cur = wrap.querySelector('#titan-gate-cur');
  let policy = null;
  function render() {
    if (!policy) return;
    const on = Object.entries(policy.auto).filter(([, v]) => v).map(([k]) => k.replace(/^(br|mail)_/, ''));
    cur.textContent = on.length ? on.join(', ') : 'off';
    menu.innerHTML = `<div style="font-weight:600">Run without asking, in this chat</div>` +
      Object.entries(policy.tools).map(([k, label]) => `<label style="display:flex;gap:8px;align-items:center;cursor:pointer">
        <input type="checkbox" data-t="${k}" ${policy.auto[k] ? 'checked' : ''}> ${esc(label)}</label>`).join('') +
      `<div style="font-size:11px;opacity:.65">New chats start with your latest choices. Approval cards appear
       above the message box.</div>`;
    menu.querySelectorAll('input').forEach(i => i.addEventListener('change', async () => {
      try { await post('policy', { session: chatId(), tool: i.dataset.t, on: i.checked }); } catch (e) { /* */ }
      loadPolicy();
    }));
  }
  async function loadPolicy() {
    try {
      const r = await fetch('/__overlay/gate/policy?session=' + encodeURIComponent(chatId()), { cache: 'no-store', credentials: 'omit' });
      if (r.ok) { policy = await r.json(); wrap.style.display = ''; render(); } else wrap.style.display = 'none';
    } catch (e) { wrap.style.display = 'none'; }
  }
  wrap.querySelector('#titan-gate-btn').addEventListener('click', (e) => { e.stopPropagation(); menu.classList.toggle('hidden'); });
  menu.addEventListener('click', (e) => e.stopPropagation());
  document.addEventListener('click', () => menu.classList.add('hidden'));
  addEventListener('hashchange', loadPolicy);
  const place = () => {
    const bar = document.querySelector('.chat-input-right');
    if (!bar) return;
    const eff = document.getElementById('reasoning-effort-wrap');
    const anchor = (eff && eff.parentElement === bar) ? eff
      : bar.querySelector('.mode-toggle');   // order: Auto, Effort
    if (wrap.parentElement !== bar || wrap.nextElementSibling !== anchor) bar.insertBefore(wrap, anchor || null);
  };
  let pending = false;
  new MutationObserver(() => { if (!pending) { pending = true; requestAnimationFrame(() => { pending = false; place(); }); } })
    .observe(document.documentElement, { childList: true, subtree: true });
  const start = () => { document.body.appendChild(stack); place(); poll(); loadPolicy(); setInterval(loadPolicy, 10000); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
