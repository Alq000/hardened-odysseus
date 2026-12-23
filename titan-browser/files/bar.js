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
  async function pull() {
    if (running || !visible()) return;
    running = true;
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
    if (visible()) setTimeout(pull, 200);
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
