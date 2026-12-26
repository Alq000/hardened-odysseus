window.__fxp = null; (async () => {
  const mods = { patched: await import('/static/js/theme.js'), upstream: await import('/static/js/zz_theme_upstream_tmp.js') };
  const proto = CanvasRenderingContext2D.prototype; let dirty = false;
  for (const k of ['clearRect','fillRect','drawImage','fill','stroke','fillText']) { const o = proto[k]; if (o.__p) continue;
    proto[k] = function(...a) { dirty = true; return o.apply(this, a); }; proto[k].__p = true; }
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  async function measure(ms) { let drawn = 0; const t0 = performance.now();
    await new Promise(res => { function f(now) { if (dirty) { drawn++; dirty = false; } if (now - t0 < ms) requestAnimationFrame(f); else res(); } requestAnimationFrame(f); });
    return +(drawn * 1000 / ms).toFixed(1); }
  const out = { note: 'document.hasFocus stubbed to false + blur event = window visible but unfocused' };
  localStorage.setItem('odysseus.fx.pauseUnfocused', '1');
  for (const v of ['upstream', 'patched']) {
    mods.patched.applyBgPattern('none'); mods.upstream.applyBgPattern('none'); await sleep(300);
    delete document.hasFocus; window.dispatchEvent(new Event('focus'));
    mods[v].applyBgPattern('rain'); await sleep(1000); dirty = false;
    out[v + '_focused_or_recent'] = await measure(2000);
    document.hasFocus = () => false; window.dispatchEvent(new Event('blur')); await sleep(3500); dirty = false;
    out[v + '_unfocused_after_3s'] = await measure(4000);
  }
  // refocus: does it resume?
  delete document.hasFocus; window.dispatchEvent(new Event('focus')); await sleep(1500); dirty = false;
  out.patched_refocused = await measure(2000);
  localStorage.setItem('odysseus.fx.pauseUnfocused', '0');
  mods.patched.applyBgPattern('none'); mods.upstream.applyBgPattern('none');
  window.__fxp = JSON.stringify(out);
})(); "started"
