window.__fx = null; (async () => {
  const UP = null;
  const mods = { patched: await import('/static/js/theme.js'),
                 upstream: await import('/static/js/zz_theme_upstream_tmp.js') };
  const proto = CanvasRenderingContext2D.prototype; let dirty = false;
  for (const k of ['clearRect','fillRect','drawImage','fill','stroke','fillText','putImageData']) {
    const o = proto[k]; if (o.__w) continue;
    proto[k] = function(...a) { if (this.canvas && this.canvas.id && this.canvas.id !== 'x') dirty = true; return o.apply(this, a); };
    proto[k].__w = true;
  }
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  async function measure(ms) {
    let frames = 0, drawn = 0, busy = 0; const t0 = performance.now();
    await new Promise(res => { function f(now) { frames++; if (dirty) { drawn++; dirty = false; } if (now - t0 < ms) requestAnimationFrame(f); else res(); } requestAnimationFrame(f); });
    return { display_fps: +(frames * 1000 / ms).toFixed(1), drawn_fps: +(drawn * 1000 / ms).toFixed(1) };
  }
  localStorage.setItem('odysseus.fx.pauseUnfocused', '0');
  const out = [];
  for (const p of ['rain','synapse','constellations','perlin-flow','petals','sparkles','embers','starfield-depth']) {
    for (const v of ['upstream','patched']) {
      mods.patched.applyBgPattern('none'); mods.upstream.applyBgPattern('none'); await sleep(300); dirty = false;
      mods[v].applyBgPattern(p); await sleep(1500); dirty = false;
      out.push({ pattern: p, version: v, ...(await measure(4000)) });
    }
  }
  mods.patched.applyBgPattern('none'); mods.upstream.applyBgPattern('none');
  window.__fx = JSON.stringify(out);
})(); "started"
