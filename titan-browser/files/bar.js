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
// 3. Live preview of the agent's browser (ody-browser), INLINE in the chat: a card under the agent's newest
//    browser tool call (br_open, br_click, ...) in the open chat, styled like Odysseus's own browser preview. It
//    shows the tab the agent is using, frame by frame (the agent's mouse is drawn in it). View only; the URL is
//    shown as text and never opened in your browser. "Browser" on the message bar shows the card at the end of a
//    chat that has no browser call yet (and scrolls to it otherwise). Frames are fetched only while the card is on
//    the page, unfolded and the tab visible.
(() => {
  if (window.__titanBrowserView) return;
  window.__titanBrowserView = true;
  const css = document.createElement('style');
  css.textContent = `
    #titan-br-inline { max-height: none; margin: 6px 0 4px; }
    #titan-br-inline .private-browser-preview-frame { min-height: 90px; }
    #titan-br-inline .private-browser-preview-frame img { transform: none; animation: none; max-height: min(520px, 55vh);
      object-fit: contain; cursor: default; }
    #titan-br-inline .private-browser-preview-empty[hidden] { display: none; }
    #titan-br-inline .titan-br-dot { width: 8px; height: 8px; border-radius: 50%; background: #666; flex: none; }
    #titan-br-inline.live .titan-br-dot { background: var(--red, #ff3b6b); box-shadow: 0 0 6px var(--red, #ff3b6b); }
    #titan-br-inline.titan-br-standalone { margin: 10px 0; }
    #titan-br-wrap .titan-br-live { color: var(--red, #ff3b6b); }`;
  document.head.appendChild(css);

  // ---- the inline card (one element, moved to wherever it belongs)
  const card = document.createElement('div');
  card.id = 'titan-br-inline';
  card.className = 'private-browser-preview';
  card.innerHTML = `
    <div class="private-browser-preview-header" title="Fold / unfold">
      <span class="titan-br-dot"></span>
      <span class="private-browser-preview-title">Agent browser</span>
      <span class="private-browser-preview-status">no page open yet</span>
      <button type="button" class="private-browser-preview-fold" title="Fold browser preview" aria-label="Fold browser preview">×</button>
    </div>
    <div class="private-browser-preview-frame">
      <div class="private-browser-preview-empty"><span>Waiting for the agent's browser…</span></div>
      <img class="private-browser-preview-img" alt="agent browser (live)">
    </div>`;
  const img = card.querySelector('img'), status = card.querySelector('.private-browser-preview-status');
  const empty = card.querySelector('.private-browser-preview-empty');
  // Odysseus's own delegated handler (chat.js) folds .private-browser-preview on header clicks; remember the choice
  try { if (localStorage.getItem('titanBrFolded') === '1') setFolded(true); } catch (e) { /* storage blocked */ }
  function setFolded(f) {
    card.classList.toggle('folded', f);
    const b = card.querySelector('.private-browser-preview-fold');
    b.textContent = f ? '+' : '×';
    b.title = f ? 'Unfold browser preview' : 'Fold browser preview';
    b.setAttribute('aria-label', b.title);
  }
  new MutationObserver(() => {
    try { localStorage.setItem('titanBrFolded', card.classList.contains('folded') ? '1' : '0'); } catch (e) { /* */ }
    pull();
  }).observe(card, { attributes: true, attributeFilter: ['class'] });

  // ---- where it goes: under the newest br_* tool call of the open chat
  const BR_TOOL = /(?:^|__)br_[a-z_]+$/;
  let manual = false;                          // "Browser" clicked in a chat without browser calls
  let shownSession = location.hash;
  const brNodes = () => [...document.querySelectorAll('#chat-history .agent-thread-node')].filter(n => {
    const t = n.querySelector('.agent-thread-tool');
    return t && BR_TOOL.test(t.textContent.trim());
  });
  function target() {
    const nodes = brNodes();
    if (nodes.length) {
      const node = nodes[nodes.length - 1];
      const content = node.querySelector(':scope > .agent-thread-content');
      return { parent: node, after: content || node.lastElementChild, standalone: false };
    }
    const hist = document.getElementById('chat-history');
    if (manual && hist) return { parent: hist, after: hist.lastElementChild, standalone: true };
    return null;
  }
  function place() {
    if (location.hash !== shownSession) { shownSession = location.hash; manual = false; }
    const t = target();
    if (!t) { if (card.parentElement) card.remove(); updateBtn(); return; }
    card.classList.toggle('titan-br-standalone', t.standalone);
    if (t.standalone) {
      if (card.parentElement !== t.parent) t.parent.appendChild(card);
    } else if (card.parentElement !== t.parent || card.previousElementSibling !== t.after) {
      t.after ? t.after.after(card) : t.parent.appendChild(card);
    }
    updateBtn();
    pull();
  }

  // ---- frames + state
  let seq = 0, objUrl = null, running = false, live = false, lastSeq = null, okState = false;
  const visible = () => card.isConnected && !card.classList.contains('folded') && !document.hidden;
  // Rate-limited, single polling chain. pull() is also called on every DOM change (place/fold); the old code started
  // a new self-rescheduling chain whenever no fetch was in flight, and with a fast 204 answer the chains piled up to
  // ~250 requests/s (measured 12-24). Outside calls now only schedule the next fetch, never sooner than POLL_MS after
  // the previous one.
  const POLL_MS = 200;
  let pullTimer = null, lastPull = 0;
  function pull() {
    if (running || pullTimer || !visible()) return;
    pullTimer = setTimeout(pullNow, Math.max(0, lastPull + POLL_MS - Date.now()));
  }
  async function pullNow() {
    pullTimer = null;
    if (running || !visible()) return;
    running = true; lastPull = Date.now();
    try {
      const r = await fetch('/__overlay/browser/frame?after=' + seq, { cache: 'no-store', credentials: 'omit' });
      if (r.status === 200) {
        seq = Number(r.headers.get('X-Frame-Seq') || seq + 1);
        const blob = await r.blob();
        if (blob.type === 'image/jpeg' || blob.type === 'image/png') {
          if (objUrl) URL.revokeObjectURL(objUrl);
          objUrl = URL.createObjectURL(blob);
          img.src = objUrl;
          empty.hidden = true;
        }
      }
    } catch (e) { /* browser not running */ }
    running = false;
    pull();
  }
  async function state() {
    try {
      const r = await fetch('/__overlay/browser/state', { cache: 'no-store', credentials: 'omit' });
      if (!r.ok) throw new Error();
      const s = await r.json();
      okState = true;
      live = lastSeq !== null && s.seq !== lastSeq;         // frames changing = agent is doing something
      lastSeq = s.seq;
      status.textContent = s.url || 'no page open yet';
      status.title = s.url || '';
      card.classList.toggle('live', live);
    } catch (e) { okState = false; live = false; status.textContent = 'agent browser not running'; card.classList.remove('live'); }
    updateBtn();
    setTimeout(state, document.hidden ? 5000 : 1500);
  }

  // ---- "Browser" on the message bar (next to Auto / Effort)
  const wrap = document.createElement('div');
  wrap.id = 'titan-br-wrap';
  wrap.className = 'reasoning-effort-wrap';
  wrap.style.cssText = 'position:relative;margin-right:6px;align-self:center;display:none';
  wrap.innerHTML = `<button type="button" class="reasoning-effort-btn" id="titan-br-btn"
    title="Show the agent's browser in this chat">Browser</button>`;
  const bbtn = wrap.querySelector('button');
  function updateBtn() {
    wrap.style.display = okState ? '' : 'none';
    bbtn.innerHTML = live ? '<span class="titan-br-live">●</span> Browser' : 'Browser';
    bbtn.classList.toggle('active', card.isConnected);
  }
  bbtn.addEventListener('click', (e) => {
    e.stopPropagation();
    if (card.isConnected && !card.classList.contains('titan-br-standalone')) {
      setFolded(false);                                     // it's under a tool call: just bring it into view
    } else {
      manual = !card.isConnected;
      if (manual) setFolded(false);
      place();
    }
    if (card.isConnected) card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  });
  const placeBtn = () => {
    const bar = document.querySelector('.chat-input-right');
    if (!bar) return;
    const anchor = document.getElementById('titan-gate-wrap') || document.getElementById('reasoning-effort-wrap')
      || bar.querySelector('.mode-toggle');
    if (wrap.parentElement !== bar || wrap.nextElementSibling !== anchor) bar.insertBefore(wrap, anchor || null);
  };

  let pending = false;
  new MutationObserver(() => {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => { pending = false; place(); placeBtn(); });
  }).observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener('visibilitychange', pull);
  const start = () => { place(); placeBtn(); state(); };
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
  const placeStack = () => {   // just above the message box: it is taller on phones (the bar wraps) and centred in a new chat
    const r = document.querySelector('.chat-input-bar')?.getBoundingClientRect();
    const ok = r && r.top > 0 && r.width > 0;
    stack.style.bottom = (ok ? Math.max(90, Math.round(innerHeight - r.top + 8)) : 90) + 'px';
    stack.style.left = ok ? Math.round(r.left + r.width / 2) + 'px' : '50%';   // centred on the box, not the window
  };
  addEventListener('resize', placeStack);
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
      <div style="display:flex;gap:6px;justify-content:flex-end;align-items:center">
        <span data-cd style="margin-right:auto;opacity:.75;font-variant-numeric:tabular-nums"></span>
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
    placeStack();
    try {
      const res = await fetch('/__overlay/gate/pending', { cache: 'no-store', credentials: 'omit' });
      if (res.ok) {
        const ids = new Set();
        const j = await res.json(), skew = j.now ? Date.now() / 1000 - j.now : 0;   // gate's clock vs ours
        for (const r of j.pending) {
          ids.add(r.id);
          if (!shown.has(r.id)) { const c = card(r); shown.set(r.id, c); stack.appendChild(c); }
          // countdown to the gate's own auto-deny (gate.py denies by itself; this only shows the time left)
          const left = Math.max(0, Math.ceil(r.at + (j.wait_s || 120) + skew - Date.now() / 1000));
          const cd = shown.get(r.id).querySelector('[data-cd]');
          if (cd) cd.textContent = `No answer: Deny in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`;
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
      right:0;z-index:1000;width:min(430px, calc(100vw - 24px));padding:10px 12px;display:flex;flex-direction:column;
      gap:6px;overflow-y:auto;overscroll-behavior:contain"></div>`;
  const menu = wrap.querySelector('#titan-gate-menu'), cur = wrap.querySelector('#titan-gate-cur');
  let policy = null;
  function render() {
    if (!policy) return;
    const on = Object.entries(policy.auto).filter(([, v]) => v).map(([k]) => k.replace(/^(br|mail)_/, ''));
    cur.textContent = on.length ? on.join(', ') : 'off';
    const pre = (policy.presets || {}).trusted || [];
    const preOn = pre.length && pre.every(t => policy.auto[t]);
    menu.innerHTML = `<div style="font-weight:600">Run without asking, in this chat</div>` +
      (pre.length ? `<button type="button" id="titan-gate-trusted" class="reasoning-effort-btn" style="justify-content:center;
        padding:6px 10px;margin:2px 0 4px;${preOn ? 'background:var(--accent,#3b82f6);color:#fff' : ''}"
        title="Browser clicks/typing/keys, installs in the workspace, pictures and videos. Mail stays separate. Secrets in
any of these still always ask.">${preOn ? '✓ Trusted autonomy on (click to turn off)' : 'Allow all trusted actions'}</button>` : '') +
      Object.entries(policy.tools).map(([k, label]) => `<label style="display:flex;gap:8px;align-items:center;cursor:pointer">
        <input type="checkbox" data-t="${k}" ${policy.auto[k] ? 'checked' : ''}> ${esc(label)}</label>`).join('') +
      `<div style="font-size:11px;opacity:.65">New chats start with your latest choices. Approval cards appear
       above the message box.</div>` +
      (afterWeb ? `<div style="font-weight:600;margin-top:6px;border-top:1px solid rgba(127,127,127,.25);padding-top:8px">
        After reading web pages <span style="font-weight:400;opacity:.65">(all chats)</span></div>` +
        AFTER_WEB.map(([k, label, tip]) => `<label title="${esc(tip)}" style="display:flex;gap:8px;align-items:center;cursor:pointer">
          <input type="checkbox" data-w="${k}" ${afterWeb.has(k) ? 'checked' : ''}> ${esc(label)}</label>`).join('') +
        `<div style="font-size:11px;opacity:.65">Odysseus normally asks for these once a web page is in the turn
         (a page could try to steer the agent). Secrets in anything going out always ask.</div>` : '') +
      (idleMin != null ? `<div style="font-weight:600;margin-top:6px;border-top:1px solid rgba(127,127,127,.25);padding-top:8px">
        Local model <span style="font-weight:400;opacity:.65">(all chats)</span></div>
        <label style="display:flex;gap:8px;align-items:center">Stop it after
          <select id="titan-idle-min">${IDLE_CHOICES.concat(IDLE_CHOICES.includes(idleMin) ? [] : [idleMin])
            .map(m => `<option value="${m}" ${m === idleMin ? 'selected' : ''}>${m ? m + ' min' : 'never'}</option>`).join('')}</select>
          without use</label>
        <div style="font-size:11px;opacity:.65">Stopped, it frees the RAM and the GPUs (games). It starts again when you
         type in the chat box; a message sent before it is up waits for it. Not when another program holds the GPUs.</div>` : '');
    menu.querySelectorAll('input[data-w]').forEach(i => i.addEventListener('change', async () => {
      const next = new Set(afterWeb || []);
      if (i.checked) next.add(i.dataset.w); else next.delete(i.dataset.w);
      try {
        await fetch('/api/auth/settings', { method: 'POST', credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ titan_auto_after_web: [...next].join(',') }) });
      } catch (e) { /* */ }
      loadAfterWeb();
    }));
    const sel = menu.querySelector('#titan-idle-min');
    if (sel) sel.addEventListener('change', async () => {
      try {
        await fetch('/__overlay/model/idle', { method: 'POST', credentials: 'same-origin', cache: 'no-store',
          headers: { 'Content-Type': 'application/json', 'X-Titan-Dial': '1' },
          body: JSON.stringify({ minutes: Number(sel.value) }) });
      } catch (e) { /* */ }
      loadIdle();
    });
    const tb = menu.querySelector('#titan-gate-trusted');
    if (tb) tb.addEventListener('click', async () => {
      try { await post('preset', { session: chatId(), preset: 'trusted', on: !preOn }); } catch (e) { /* */ }
      loadPolicy();
    });
    menu.querySelectorAll('input[data-t]').forEach(i => i.addEventListener('change', async () => {
      try { await post('policy', { session: chatId(), tool: i.dataset.t, on: i.checked }); } catch (e) { /* */ }
      loadPolicy();
    }));
  }
  // titan patch 73: Odysseus-side switches (setting titan_auto_after_web), shown when the setting exists
  const AFTER_WEB = [
    ['links', 'Open links it picks on any site', 'Plain links only: not when mail/vault/chat data is in the turn, not URLs carrying data, IPs or long queries'],
    ['documents', 'Create and edit documents', 'Documents in Odysseus (create_document / update_document)'],
    ['chat_search', 'Search my other chats', 'Read-only; after this, links count as "private data in the turn"'],
    ['research', 'Start deep research', 'trigger_research'],
    ['memory', 'Save memories', 'Riskier: a page could plant a lasting instruction in memory'],
  ];
  let afterWeb = null;
  // auto-idle of the local model (model_switch.py), shown when the switcher reports it
  const IDLE_CHOICES = [0, 5, 10, 15, 30, 60];
  let idleMin = null;
  async function loadIdle() {
    try {
      const r = await fetch('/__overlay/model/state', { cache: 'no-store', credentials: 'same-origin' });
      const d = r.ok ? await r.json() : null;
      idleMin = d && d.auto_idle && typeof d.auto_idle.minutes === 'number' ? d.auto_idle.minutes : null;
    } catch (e) { idleMin = null; }
    render();
  }
  async function loadAfterWeb() {
    try {
      const r = await fetch('/api/auth/settings', { cache: 'no-store', credentials: 'same-origin' });
      const d = r.ok ? await r.json() : null;
      afterWeb = d && 'titan_auto_after_web' in d
        ? new Set(String(d.titan_auto_after_web || '').split(',').map(x => x.trim()).filter(Boolean)) : null;
    } catch (e) { afterWeb = null; }
    render();
  }
  async function loadPolicy() {
    try {
      const r = await fetch('/__overlay/gate/policy?session=' + encodeURIComponent(chatId()), { cache: 'no-store', credentials: 'omit' });
      if (r.ok) { policy = await r.json(); wrap.style.display = ''; render(); } else wrap.style.display = 'none';
    } catch (e) { wrap.style.display = 'none'; }
  }
  wrap.querySelector('#titan-gate-btn').addEventListener('click', (e) => {
    e.stopPropagation();
    // the menu opens upwards: never taller than the room above the button (it scrolls instead of leaving the screen)
    menu.style.maxHeight = Math.max(160, e.currentTarget.getBoundingClientRect().top - 18) + 'px';
    menu.style.right = '0';
    if (menu.classList.toggle('hidden')) return;
    loadIdle();                                      // the idle setting may have changed elsewhere
    const r = menu.getBoundingClientRect();          // keep it inside the screen sideways too (phones)
    if (r.left < 12) menu.style.right = (r.left - 12) + 'px';
    else if (r.right > innerWidth - 12) menu.style.right = (r.right - innerWidth + 12) + 'px';
  });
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
  const start = () => { document.body.appendChild(stack); place(); poll(); loadPolicy(); loadAfterWeb(); loadIdle(); setInterval(loadPolicy, 10000); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

// 6. "Paint & edit" on pictures in the chat: paint the part to change, write what to do, and the picture + the mask
//    are attached to the message as titan-edit-<id>-picture.png / -mask.png (white = may change) with the request
//    prefilled. Nothing is sent until you press send. Odysseus (patch 45) hands those two files to the chat's
//    workspace (/work/uploads/), and the model passes them to ws_edit_picture(picture, mask, instruction); titan's
//    gate asks before anything renders, and only the painted part of the picture can change.
(() => {
  if (window.__titanPaint) return;
  window.__titanPaint = true;
  const css = document.createElement('style');
  css.textContent = `
    .titan-paint-host { position: relative; display: inline-block; }
    .titan-paint-btn { position: absolute; top: 6px; right: 6px; z-index: 5; padding: 3px 8px; font-size: 12px;
      border-radius: 6px; border: 1px solid rgba(255,255,255,.35); background: rgba(0,0,0,.55); color: #fff;
      cursor: pointer; opacity: 0; transition: opacity .15s; }
    .titan-paint-host:hover .titan-paint-btn, .titan-paint-btn:focus { opacity: 1; }
    @media (hover: none) { .titan-paint-btn { opacity: .85; } }
    #titan-paint { position: fixed; inset: 0; z-index: 2147483646; background: rgba(0,0,0,.78); display: flex;
      flex-direction: column; align-items: center; justify-content: center; gap: 10px; padding: 12px; }
    #titan-paint .tp-stage { position: relative; max-width: 96vw; max-height: 70vh; touch-action: none; }
    #titan-paint .tp-stage img, #titan-paint .tp-stage canvas { display: block; max-width: 96vw; max-height: 70vh; }
    #titan-paint .tp-stage canvas { position: absolute; inset: 0; width: 100%; height: 100%; cursor: crosshair; }
    #titan-paint .tp-bar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: center;
      color: #eee; font-size: 13px; max-width: 96vw; }
    #titan-paint .tp-bar button { padding: 5px 10px; border-radius: 6px; border: 1px solid #666; background: #2a2a2a;
      color: #eee; cursor: pointer; }
    #titan-paint .tp-bar button.on { background: #4a6; border-color: #4a6; }
    #titan-paint .tp-bar button.tp-go { background: #3a7bd5; border-color: #3a7bd5; }
    #titan-paint .tp-bar button:disabled { opacity: .5; cursor: default; }
    #titan-paint textarea { width: min(640px, 92vw); min-height: 54px; border-radius: 8px; padding: 8px;
      background: #1e1e1e; color: #eee; border: 1px solid #555; font: inherit; }
    #titan-paint .tp-note { color: #bbb; font-size: 12px; }`;
  document.head.appendChild(css);

  const PICS = '.generated-image-wrap img.generated-image, .msg .attach-image-preview img';
  function decorate() {
    for (const img of document.querySelectorAll(PICS)) {
      if (img.dataset.titanPaint || img.closest('#titan-paint') || img.closest('.chat-input, #chat-input-area')) continue;
      img.dataset.titanPaint = '1';
      const host = document.createElement('span');
      host.className = 'titan-paint-host';
      img.parentNode.insertBefore(host, img);
      host.appendChild(img);
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'titan-paint-btn'; b.textContent = 'Paint & edit';
      b.title = 'Paint the part to change, then say what to do with it';
      b.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); open(img.currentSrc || img.src); });
      host.appendChild(b);
    }
  }

  async function fileHandler() {
    // the same module instance the app uses: import it under the exact URL the page loaded
    const hit = performance.getEntriesByType('resource').map(r => r.name).find(n => /\/static\/js\/fileHandler\.js(\?|$)/.test(n));
    const mod = await import(hit || '/static/js/fileHandler.js');
    const add = mod.addFiles || (mod.default && mod.default.addFiles);
    if (!add) throw new Error('attachment handler unavailable');
    return add;
  }

  const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  const crc32 = (u8) => { let c = 0xffffffff; for (const b of u8) c = CRC[(c ^ b) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  function stampPng(u8, key, value) {   // insert a tEXt chunk right after IHDR (signature 8 + IHDR 25 bytes)
    const data = new TextEncoder().encode(key + '\0' + value);
    const chunk = new Uint8Array(12 + data.length), dv = new DataView(chunk.buffer);
    dv.setUint32(0, data.length);
    chunk.set(new TextEncoder().encode('tEXt'), 4); chunk.set(data, 8);
    dv.setUint32(8 + data.length, crc32(chunk.subarray(4, 8 + data.length)));
    const out = new Uint8Array(u8.length + chunk.length);
    out.set(u8.subarray(0, 33)); out.set(chunk, 33); out.set(u8.subarray(33), 33 + chunk.length);
    return new Blob([out], { type: 'image/png' });
  }

  function open(src) {
    if (document.getElementById('titan-paint')) return;
    const ov = document.createElement('div');
    ov.id = 'titan-paint';
    ov.innerHTML = `
      <div class="tp-note">Paint over the part to change (white in the mask). Everything else stays exactly as it is.</div>
      <div class="tp-stage"><img alt=""><canvas></canvas></div>
      <div class="tp-bar">
        <button type="button" data-t="brush" class="on">Brush</button><button type="button" data-t="erase">Eraser</button>
        <label>Size <input type="range" min="4" max="200" value="40"></label>
        <button type="button" data-a="undo">Undo</button><button type="button" data-a="clear">Clear</button>
      </div>
      <textarea placeholder="What should happen there? e.g. make the sky stormy, remove the car, a red scarf"></textarea>
      <div class="tp-bar"><button type="button" data-a="cancel">Cancel</button>
        <button type="button" data-a="go" class="tp-go" disabled>Attach to message</button>
        <span class="tp-err" style="color:#e88"></span></div>`;
    document.body.appendChild(ov);
    const img = ov.querySelector('img'), cv = ov.querySelector('canvas'), ctx = cv.getContext('2d');
    const size = ov.querySelector('input[type=range]'), text = ov.querySelector('textarea');
    const go = ov.querySelector('[data-a=go]'), err = ov.querySelector('.tp-err');
    let tool = 'brush', drawing = false, last = null, painted = false;
    const undo = [];
    let blob = null;
    const ready = () => { go.disabled = !(painted && text.value.trim() && blob); };
    fetch(src, { credentials: 'same-origin' }).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.blob(); })
      .then(b => { blob = b; img.src = URL.createObjectURL(b); })
      .catch(e => { err.textContent = 'Could not load the picture: ' + e.message; });
    img.onload = () => { cv.width = img.naturalWidth; cv.height = img.naturalHeight; ready(); };
    const pos = (e) => { const r = cv.getBoundingClientRect();
      return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; };
    const scale = () => cv.width / cv.getBoundingClientRect().width;
    function stroke(a, b) {
      ctx.globalCompositeOperation = tool === 'erase' ? 'destination-out' : 'source-over';
      ctx.strokeStyle = 'rgba(255,40,40,0.55)'; ctx.fillStyle = ctx.strokeStyle;
      ctx.lineWidth = Number(size.value) * scale(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
    }
    cv.addEventListener('pointerdown', (e) => {
      if (!cv.width) return;
      cv.setPointerCapture(e.pointerId); drawing = true; last = pos(e);
      undo.push(ctx.getImageData(0, 0, cv.width, cv.height)); if (undo.length > 30) undo.shift();
      stroke(last, last); if (tool === 'brush') painted = true; ready();
    });
    cv.addEventListener('pointermove', (e) => { if (!drawing) return; const p = pos(e); stroke(last, p); last = p; });
    const end = () => { drawing = false; };
    cv.addEventListener('pointerup', end); cv.addEventListener('pointercancel', end);
    ov.querySelectorAll('[data-t]').forEach(b => b.addEventListener('click', () => {
      tool = b.dataset.t; ov.querySelectorAll('[data-t]').forEach(x => x.classList.toggle('on', x === b)); }));
    ov.querySelector('[data-a=undo]').addEventListener('click', () => { const s = undo.pop(); if (s) ctx.putImageData(s, 0, 0); });
    ov.querySelector('[data-a=clear]').addEventListener('click', () => {
      undo.push(ctx.getImageData(0, 0, cv.width, cv.height)); ctx.clearRect(0, 0, cv.width, cv.height); painted = false; ready(); });
    text.addEventListener('input', ready);
    const close = () => { URL.revokeObjectURL(img.src); ov.remove(); removeEventListener('keydown', onKey, true); };
    const onKey = (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } };
    addEventListener('keydown', onKey, true);
    ov.querySelector('[data-a=cancel]').addEventListener('click', close);
    go.addEventListener('click', async () => {
      go.disabled = true; err.textContent = '';
      try {
        const W = cv.width, H = cv.height;
        const m = document.createElement('canvas'); m.width = W; m.height = H;   // mask: white where painted
        const mc = m.getContext('2d');
        const src = ctx.getImageData(0, 0, W, H), out = mc.createImageData(W, H);
        let any = 0;
        for (let i = 0; i < src.data.length; i += 4) {
          const v = src.data[i + 3] > 20 ? 255 : 0; any |= v;
          out.data[i] = out.data[i + 1] = out.data[i + 2] = v; out.data[i + 3] = 255;
        }
        if (!any) throw new Error('nothing painted');
        mc.putImageData(out, 0, 0);
        const p = document.createElement('canvas'); p.width = W; p.height = H;   // the picture itself, as PNG
        p.getContext('2d').drawImage(img, 0, 0);
        const id = Array.from(crypto.getRandomValues(new Uint8Array(4)), x => x.toString(16).padStart(2, '0')).join('');
        // Odysseus de-duplicates uploads by content (a repeat gets the FIRST upload's name), so every export carries
        // a tEXt chunk with this edit's id: unique bytes, same pixels.
        const png = (c) => new Promise((res, rej) => c.toBlob(b => b ? res(b) : rej(new Error('PNG export failed')), 'image/png'))
          .then(async (b) => stampPng(new Uint8Array(await b.arrayBuffer()), 'titan-edit', id));
        const pic = `titan-edit-${id}-picture.png`, mask = `titan-edit-${id}-mask.png`;
        const add = await fileHandler();
        await add([new File([await png(p)], pic, { type: 'image/png' }), new File([await png(m)], mask, { type: 'image/png' })],
                  { skipCrop: true });
        const box = document.getElementById('message');
        if (box) {
          box.value = `Edit /work/uploads/${pic} with ws_edit_picture, changing only the part inside the mask ` +
                      `/work/uploads/${mask}: ${text.value.trim()}`;
          box.dispatchEvent(new Event('input', { bubbles: true })); box.focus();
        }
        close();
        if (window.showToast) window.showToast('Picture and mask attached - check the message and send it');
      } catch (e) { err.textContent = 'Could not attach: ' + e.message; go.disabled = false; }
    });
  }

  let pending = false;
  new MutationObserver(() => { if (!pending) { pending = true; requestAnimationFrame(() => { pending = false; decorate(); }); } })
    .observe(document.documentElement, { childList: true, subtree: true });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', decorate); else decorate();
})();

// 7. "Files" on the message bar: this chat's workspace (/work) as a drawer - folders, sizes, dates; pictures, PDFs,
//    video and text open in a new tab, everything has a download link. Read-only. Data from Odysseus patch 47
//    (/api/titan/workspace/<chat>/files, owner-checked, confined to the chat's folder). Hidden where the
//    workspaces aren't mounted (the API answers 503).
(() => {
  if (window.__titanFiles) return;
  window.__titanFiles = true;
  const css = document.createElement('style');
  css.textContent = `
    #titan-files { position: fixed; top: 0; right: 0; bottom: 0; width: min(420px, 100vw); z-index: 2147483000;
      background: var(--bg-secondary, #1d1d1f); color: var(--text-primary, #eee); border-left: 1px solid rgba(128,128,128,.3);
      display: flex; flex-direction: column; box-shadow: -8px 0 24px rgba(0,0,0,.35); font-size: 13px; }
    #titan-files.hidden { display: none; }
    #titan-files .tf-head { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border-bottom: 1px solid rgba(128,128,128,.25); }
    #titan-files .tf-head b { flex: 1; }
    #titan-files .tf-head button, #titan-files .tf-row a.tf-dl { background: none; border: 1px solid rgba(128,128,128,.4);
      color: inherit; border-radius: 6px; padding: 2px 8px; cursor: pointer; text-decoration: none; font-size: 12px; }
    #titan-files .tf-crumbs { padding: 6px 12px; opacity: .8; word-break: break-all; }
    #titan-files .tf-crumbs a { color: inherit; cursor: pointer; text-decoration: underline; }
    #titan-files .tf-list { flex: 1; overflow: auto; padding: 4px 6px 12px; }
    #titan-files .tf-row { display: flex; align-items: center; gap: 8px; padding: 6px; border-radius: 6px; }
    #titan-files .tf-row:hover { background: rgba(128,128,128,.12); }
    #titan-files .tf-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; cursor: pointer; }
    #titan-files .tf-meta { opacity: .6; font-size: 11px; white-space: nowrap; }
    #titan-files .tf-msg { padding: 16px 12px; opacity: .75; }`;
  document.head.appendChild(css);
  const chatId = () => (location.hash || '').replace(/^#/, '');
  const esc = (t) => String(t).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const human = (n) => n == null ? '' : n < 1024 ? `${n} B` : n < 1 << 20 ? `${(n / 1024).toFixed(1)} KB`
    : n < 1 << 30 ? `${(n / 1048576).toFixed(1)} MB` : `${(n / 1073741824).toFixed(2)} GB`;
  // inline SVG icons: emoji need an emoji font, which many Linux desktops (and headless Chromium) don't have
  const svg = (d) => `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.3"
    stroke-linejoin="round" style="vertical-align:-2px;opacity:.8;pointer-events:none">${d}</svg>`;
  const ICON = { dir: svg('<path d="M1.5 3.5h4.5l1.5 1.5h7v8h-13z"/>'),
                 file: svg('<path d="M3.5 1.5h6l3 3v10h-9z"/><path d="M9.5 1.5v3h3"/>'),
                 up: svg('<path d="M8 13V3M4 7l4-4 4 4"/>') };
  const api = (sid, what, params) => `/api/titan/workspace/${encodeURIComponent(sid)}/${what}?` + new URLSearchParams(params);

  const panel = document.createElement('div');
  panel.id = 'titan-files'; panel.className = 'hidden';
  panel.innerHTML = `<div class="tf-head"><b>Workspace files</b><button type="button" data-a="refresh" title="Reload">↻</button>
    <button type="button" data-a="close" title="Close">✕</button></div><div class="tf-crumbs"></div><div class="tf-list"></div>`;
  const list = panel.querySelector('.tf-list'), crumbs = panel.querySelector('.tf-crumbs');
  let cwd = '/work', available = null;

  async function load(path) {
    const sid = chatId();
    if (!sid) { list.innerHTML = '<div class="tf-msg">Open a chat first.</div>'; crumbs.textContent = ''; return; }
    list.innerHTML = '<div class="tf-msg">Loading…</div>';
    let r;
    try { r = await fetch(api(sid, 'files', { path }), { credentials: 'same-origin', cache: 'no-store' }); }
    catch (e) { list.innerHTML = `<div class="tf-msg">${esc(e.message)}</div>`; return; }
    if (r.status === 404) { cwd = '/work'; crumbs.textContent = '/work';
      list.innerHTML = '<div class="tf-msg">No files in this chat\'s workspace yet.</div>'; return; }
    if (!r.ok) { list.innerHTML = `<div class="tf-msg">Could not list files (HTTP ${r.status}).</div>`; return; }
    const j = await r.json();
    cwd = j.path;
    const parts = j.path.split('/').filter(Boolean);
    crumbs.innerHTML = parts.map((p, i) => `<a data-path="${esc('/' + parts.slice(0, i + 1).join('/'))}">${esc(p)}</a>`).join(' / ');
    const rows = [];
    if (j.parent) rows.push(`<div class="tf-row"><span class="tf-name" data-dir="${esc(j.parent)}">${ICON.up} ..</span></div>`);
    for (const e of j.entries) {
      const when = new Date(e.mtime * 1000).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' });
      if (e.dir) rows.push(`<div class="tf-row"><span class="tf-name" data-dir="${esc(e.path)}">${ICON.dir} ${esc(e.name)}</span>
        <span class="tf-meta">${esc(when)}</span></div>`);
      else rows.push(`<div class="tf-row"><span class="tf-name" ${e.opens ? `data-open="${esc(e.path)}"` : ''}
        title="${e.opens ? 'Open' : 'This type downloads'}">${ICON.file} ${esc(e.name)}</span>
        <span class="tf-meta">${esc(human(e.size))} · ${esc(when)}</span>
        <a class="tf-dl" href="${esc(api(sid, 'file', { path: e.path, download: 1 }))}" download title="Download">↓</a></div>`);
    }
    if (!j.entries.length) rows.push('<div class="tf-msg">Empty folder.</div>');
    if (j.truncated) rows.push('<div class="tf-msg">Only the first 1000 entries are shown.</div>');
    list.innerHTML = rows.join('');
  }
  panel.addEventListener('click', (e) => {
    const t = e.target.closest('[data-dir],[data-open],[data-path],[data-a]');
    if (!t) return;
    if (t.dataset.a === 'close') panel.classList.add('hidden');
    else if (t.dataset.a === 'refresh') load(cwd);
    else if (t.dataset.dir) load(t.dataset.dir);
    else if (t.dataset.path) load(t.dataset.path);
    else if (t.dataset.open) window.open(api(chatId(), 'file', { path: t.dataset.open }), '_blank', 'noopener');
  });
  addEventListener('hashchange', () => { cwd = '/work'; if (!panel.classList.contains('hidden')) load(cwd); });

  const wrap = document.createElement('div');
  wrap.id = 'titan-files-wrap'; wrap.className = 'reasoning-effort-wrap';
  wrap.style.cssText = 'position:relative;margin-right:6px;align-self:center;display:none';
  wrap.innerHTML = '<button type="button" class="reasoning-effort-btn" title="This chat\'s workspace files (/work)">Files</button>';
  wrap.querySelector('button').addEventListener('click', (e) => {
    e.stopPropagation();
    if (panel.classList.toggle('hidden')) return;
    if (!panel.isConnected) document.body.appendChild(panel);
    load(cwd);
  });
  async function probe() {   // shown only where Odysseus has patch 47 and the workspaces are mounted
    try {
      const r = await fetch('/api/titan/workspace/status', { credentials: 'same-origin', cache: 'no-store' });
      available = r.ok && (await r.json()).available === true;
    } catch { available = false; }
    wrap.style.display = available ? '' : 'none';
  }
  const placeBtn = () => {
    const bar = document.querySelector('.chat-input-right');
    if (!bar) return;
    const anchor = document.getElementById('titan-br-wrap') || document.getElementById('titan-gate-wrap')
      || document.getElementById('reasoning-effort-wrap') || bar.querySelector('.mode-toggle');
    if (wrap.parentElement !== bar || wrap.nextElementSibling !== anchor) bar.insertBefore(wrap, anchor || null);
  };
  let pending = false;
  new MutationObserver(() => { if (!pending) { pending = true; requestAnimationFrame(() => { pending = false; placeBtn(); }); } })
    .observe(document.documentElement, { childList: true, subtree: true });
  const start = () => { document.body.appendChild(panel); placeBtn(); probe(); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

// 8. Phone-sized screens: titan's extra message-bar buttons (Files, Browser, Auto, ...) wrap onto a second row
//    instead of pushing Odysseus's Agent/Chat switch and Send button off the screen, the effort button drops its
//    "Effort:" label, and the speed bar moves from over the message box to the free top-left corner.
(() => {
  const css = document.createElement('style');
  css.textContent = `
    @media (max-width: 640px) {
      .chat-input-bottom { flex-wrap: wrap; row-gap: 6px; }
      .chat-input-right { flex-wrap: wrap; justify-content: flex-end; row-gap: 6px; min-width: 0; max-width: 100%; }
      .chat-input-right #reasoning-effort-wrap .reasoning-effort-btn::before { content: none; }
      #maya-overlay-bar { top: 6px !important; left: 8px !important; right: auto !important; bottom: auto !important;
        max-width: calc(50vw - 80px) !important; text-overflow: ellipsis; font-size: 11px !important;
        z-index: 300 !important; }   /* under Odysseus's sidebar (400) and dialogs, above the chat */
    }`;
  (document.head || document.documentElement).appendChild(css);
})();
