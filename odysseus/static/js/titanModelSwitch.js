// titan patch 74: switch titan's local model (GLM-5.3 / Qwen4) from the chat bar, next to Agent / Chat.
// Talks to titan's model switcher (launcher nginx /__overlay/model/state|switch -> model_switch.py, a unix socket
// that only the launcher's nginx reaches; writes need the X-Titan-Dial header + an allowed Origin, like the gate).
// Hidden when the switcher isn't there (plain Odysseus, phone without it): nothing changes then.
// Auto-idle: a model the switcher stopped after idle ("parked") shows dimmed; typing in the chat box starts it
// (POST warm, at most every 30 s), so it is usually up by the time the message is sent. A message sent earlier
// just waits for it (the switcher holds the request).
(() => {
  const BASE = '/__overlay/model/';
  let wrap = null, status = null, keys = [], models = {}, last = null, prevServed = null, timer = null, warmedAt = 0;
  let tick = null, gotAt = 0;          // countdown: ticks every second between polls, from the last state's eta

  const css = `
    .titan-msw { margin-right: 6px; }
    .chat-input-bottom > .chat-input-right:has(.titan-msw-status) { flex: 0 1 auto; min-width: 0; }
    .titan-msw.titan-msw-none::before { opacity: 0; }
    .titan-msw .mode-toggle-btn:disabled { cursor: progress; }
    .titan-msw.titan-msw-parked::before { opacity: .35; }
    .titan-msw.titan-msw-parked .mode-toggle-btn.active { outline: 1px dashed currentColor; outline-offset: -3px;
      border-radius: 999px; }
    .titan-msw.titan-msw-busy::before { animation: titan-msw-pulse 1.2s ease-in-out infinite; }
    @keyframes titan-msw-pulse { 50% { opacity: .35; } }
    .titan-msw-status { font-size: 11px; margin-right: 6px; white-space: nowrap; min-width: 0; flex: 0 1 auto;
      overflow: hidden; text-overflow: ellipsis;
      color: color-mix(in srgb, var(--fg) 55%, transparent); font-variant-numeric: tabular-nums; }
    .titan-msw-status.err { color: var(--danger, #e5484d); }
    .titan-msw-status { position: relative; padding-bottom: 3px; }
    .titan-msw-status.titan-msw-cd { display: inline-flex; align-items: baseline; gap: 4px; text-overflow: clip; }
    .titan-msw-status .titan-msw-lbl { min-width: 0; flex: 0 1 auto; overflow: hidden; text-overflow: ellipsis; }
    .titan-msw-status .titan-msw-t { flex: none; }          /* the time never gets cut off; the label goes first */
    .titan-msw-status .titan-msw-bar { position: absolute; left: 0; bottom: 0; height: 2px; border-radius: 1px;
      background: color-mix(in srgb, var(--accent, #3b82f6) 80%, transparent); transition: width 1s linear; }
    .titan-msw-status .titan-msw-track { position: absolute; left: 0; right: 0; bottom: 0; height: 2px; border-radius: 1px;
      background: color-mix(in srgb, var(--fg) 12%, transparent); }
    @container chatbar (max-width: 520px) { .titan-msw-status .titan-msw-lbl { display: none; } }
    @container chatbar (max-width: 400px) { .titan-msw { display: none !important; } }`;

  async function getState() {
    const r = await fetch(BASE + 'state', { credentials: 'same-origin', cache: 'no-store' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const s = await r.json();
    if (!s || !s.models || !s.phase) throw new Error('not a model switcher');
    return s;
  }

  function build(s) {
    const right = document.querySelector('.chat-input-right');
    const mode = right && right.querySelector('.mode-toggle');
    if (!right || !mode) return false;
    const st = document.createElement('style');
    st.textContent = css;
    document.head.appendChild(st);
    models = s.models;
    keys = Object.keys(models).slice(0, 3);
    wrap = document.createElement('div');
    wrap.id = 'titan-model-switch';
    wrap.className = 'mode-toggle titan-msw' + (keys.length === 3 ? ' mode-toggle-three' : '');
    wrap.setAttribute('role', 'group');
    wrap.setAttribute('aria-label', 'Local model');
    keys.forEach(k => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'mode-toggle-btn';
      b.dataset.model = k;
      b.textContent = models[k].label;
      b.addEventListener('click', () => ask(k));
      wrap.appendChild(b);
    });
    status = document.createElement('span');
    status.className = 'titan-msw-status';
    status.setAttribute('aria-live', 'polite');
    right.insertBefore(status, mode);
    right.insertBefore(wrap, mode);
    return true;
  }

  const fmt = sec => { const r = Math.round(sec);
    return r >= 60 ? `${Math.floor(r / 60)}:${String(r % 60).padStart(2, '0')}` : `${r}s`; };

  function render(s) {
    const busy = s.phase === 'stopping' || s.phase === 'starting';
    const parked = s.phase === 'parked' && s.parked;
    const shown = busy ? s.target : (parked ? s.parked : s.current);
    const wasBusy = last && (last.phase === 'stopping' || last.phase === 'starting');
    if (busy && !wasBusy) {
      const prev = last && (last.current || (last.phase === 'parked' && last.parked));   // a parked model counts
      prevServed = prev ? models[prev].served : null;
    }
    const i = keys.indexOf(shown);
    wrap.classList.toggle('titan-msw-busy', busy);
    wrap.classList.toggle('titan-msw-parked', !!parked);
    wrap.classList.toggle('mode-right', keys.length === 2 && i === 1);
    wrap.classList.toggle('mode-mid', keys.length === 3 && i === 1);
    wrap.classList.toggle('mode-third', keys.length === 3 && i === 2);
    wrap.classList.toggle('titan-msw-none', i < 0);
    wrap.querySelectorAll('button').forEach(b => {
      const on = b.dataset.model === shown;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', String(on));
      b.disabled = busy;
    });
    status.classList.remove('err');
    clearInterval(tick);
    status.title = '';
    status.classList.remove('titan-msw-cd');
    gotAt = Date.now();
    if (busy) {
      countdown(s);
      tick = setInterval(() => countdown(s), 1000);
    } else if (parked) {
      status.textContent = 'idle · starts when you type';
    } else if (s.phase === 'failed') {
      status.textContent = 'switch failed';
      status.classList.add('err');
    } else if (!s.current) {
      status.textContent = 'no model running';
    } else {
      status.textContent = '';
    }
    const ram = s.ram ? ` · RAM free ${Math.round(s.ram.available_gb)} of ${Math.round(s.ram.total_gb)} GB` : '';
    const idle = s.auto_idle && s.auto_idle.minutes ? ` · stops after ${s.auto_idle.minutes} min without use` : '';
    wrap.title = (busy ? `Switching to ${models[s.target].label}` :
      parked ? `${models[s.parked].label} stopped after idle - it starts again when you type or send` :
      s.current ? `Local model: ${models[s.current].label}${idle}` : 'No local model running') +
      (s.error ? ` - last error: ${s.error}` : '') + ram + (s.simulated ? ' (dev: simulated switch)' : '');
    // A finished switch: chats that used the previous local model move to the new one (others are left alone).
    // Not after a parked model woke up (same model: nothing to change). Picking a model on the welcome screen reloads
    // the page in Odysseus, so a draft in the message box is kept across that reload (restored in start()).
    if (wasBusy && s.phase === 'ready' && s.current) {
      const served = models[s.current].served;
      const box = document.getElementById('message');
      if (box && box.value) {
        sessionStorage.setItem('titan-msw-draft', box.value);
        setTimeout(() => sessionStorage.removeItem('titan-msw-draft'), 3000);   // no reload happened
      }
      if (served !== prevServed) {
        document.dispatchEvent(new CustomEvent('odysseus:auto-select-model', { detail: { modelId: served, replaceModel: prevServed } }));
      }
      toast(`${models[s.current].label} is ready`);
    }
    last = s;
    return busy;
  }

  // Approximate countdown: the switcher's estimate for the whole switch (stop + start; median of this machine's last
  // starts, or a first estimate) minus the time since. Past the estimate it says so instead of sitting at 0.
  let cd = null;                       // persistent nodes, so the bar's width transition stays smooth
  function countdown(s) {
    const label = models[s.target] ? models[s.target].label : 'Model';
    const what = s.phase === 'stopping' ? 'switching' : 'loading';
    const whole = s.switch_eta_s != null && s.switch_elapsed_s != null;
    const total = whole ? s.switch_eta_s : s.eta_s;
    const el = (whole ? s.switch_elapsed_s : s.elapsed_s) + (Date.now() - gotAt) / 1000;
    let t, frac = null;
    if (total == null) {
      t = `${fmt(el)} so far`;
    } else {
      const left = total - el;
      frac = Math.min(1, Math.max(0, el / total));
      if (left > 0) t = `about ${fmt(Math.max(1, left))} left`;
      else if (-left < Math.max(20, 0.5 * total)) t = 'almost ready…';
      else t = `${fmt(el)} · slower than usual`;   // time first: a crowded bar cuts the end
    }
    if (!cd || cd.lbl.parentNode !== status) {
      status.textContent = '';
      cd = { lbl: document.createElement('span'), txt: document.createElement('span'),
             track: document.createElement('span'), bar: document.createElement('span') };
      cd.lbl.className = 'titan-msw-lbl';
      cd.txt.className = 'titan-msw-t';
      cd.track.className = 'titan-msw-track';
      cd.bar.className = 'titan-msw-bar';
      status.append(cd.lbl, cd.txt, cd.track, cd.bar);
    }
    status.classList.add('titan-msw-cd');
    cd.lbl.textContent = `${label} ${what} ·`;
    cd.txt.textContent = t;
    cd.track.style.display = cd.bar.style.display = frac == null ? 'none' : '';
    cd.bar.style.width = `${Math.round((frac || 0) * 100)}%`;
    status.title = total != null ? `Estimate: about ${fmt(total)} in all (from the last starts on this machine)` : '';
  }

  function toast(msg) {
    try { window.uiModule && window.uiModule.showToast(msg); } catch (_) {}
  }

  async function poll() {
    clearTimeout(timer);
    let busy = false;
    try { busy = render(await getState()); } catch (_) { /* keep the last view; retry */ }
    timer = setTimeout(poll, busy ? 1000 : 15000);
  }

  async function ask(k) {
    if (!last || k === last.current || last.phase === 'stopping' || last.phase === 'starting') return;
    const from = last.current ? models[last.current].label : null;
    const eta = models[k].eta_s ? ` It takes about ${fmt(models[k].eta_s)}.` : '';
    const msg = `Switch the local model to ${models[k].label}?${eta}` +
      (from ? ` ${from} stops first; replies it is writing right now are cut off.` : '');
    const ok = window.uiModule && window.uiModule.styledConfirm
      ? await window.uiModule.styledConfirm(msg, { confirmText: `Switch to ${models[k].label}` })
      : window.confirm(msg);
    if (!ok) return;
    try {
      const r = await fetch(BASE + 'switch', {
        method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', 'X-Titan-Dial': '1' },
        body: JSON.stringify({ model: k }),
      });
      if (r.status === 409) toast('A model switch is already running');
      else if (!r.ok) toast(`Model switch refused (HTTP ${r.status})`);
    } catch (e) {
      toast('Model switch failed: ' + e.message);
    }
    poll();
  }

  async function warm() {
    // the switcher decides (nothing to do unless a model is parked); the view may be up to 15 s old
    if (!last || last.phase === 'starting' || last.phase === 'stopping' || Date.now() - warmedAt < 30000) return;
    warmedAt = Date.now();
    try {
      const r = await fetch(BASE + 'warm', {
        method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', 'X-Titan-Dial': '1' }, body: '{}',
      });
      const j = await r.json().catch(() => ({}));
      if (r.status === 503) toast(j.error || 'The local model can\'t start right now');
      if (j.nothing_to_do) return;
    } catch (_) { /* the next poll shows the state */ }
    poll();
  }

  async function start() {
    let s;
    try { s = await getState(); } catch (_) { return; }  // no switcher here: stay invisible
    if (!build(s)) return;
    const draft = sessionStorage.getItem('titan-msw-draft');
    const box = document.getElementById('message');
    if (draft && box && !box.value) {
      box.value = draft;
      box.dispatchEvent(new Event('input', { bubbles: true }));
    }
    sessionStorage.removeItem('titan-msw-draft');
    render(s);
    poll();
    document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
    document.addEventListener('input', e => { if (e.target && e.target.id === 'message') warm(); }, true);
  }
  start();
})();
