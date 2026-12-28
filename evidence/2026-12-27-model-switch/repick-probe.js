(async () => {
  const mm = window.modelsModule, out = {};
  const orig = { r: mm.refreshModels, g: mm.getCachedItems };
  mm.refreshModels = async () => {};
  mm.getCachedItems = () => [{ endpoint_id: 'e5cdc2ce', url: 'http://127.0.0.1:8092/v1/chat/completions',
    endpoint_name: 'eval vLLM (proxy)', models: ['GLM-5.3-Flash', 'qwen4-35b-a3b'], models_display: [] }];
  const fire = d => document.dispatchEvent(new CustomEvent('odysseus:auto-select-model', { detail: d }));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const log = (k, v) => { out[k] = v; sessionStorage.setItem('msw-test', JSON.stringify(out)); };
  const cur = () => (window.__odysseusLastPickedRoute || {}).model || null;
  try {
    log('start', document.getElementById('model-picker-label').innerText.trim());
    delete window.__odysseusLastPickedRoute; sessionStorage.removeItem('msw-test');
    fire({ modelId: 'qwen4-35b-a3b', replaceModel: 'some-cloud-model' }); await wait(1500);
    log('otherModelChat_untouched', cur() === null);
    fire({ modelId: 'qwen4-35b-a3b' }); await wait(1500);
    log('noReplace_untouched', cur() === null);
    fire({ modelId: 'qwen4-35b-a3b', replaceModel: 'GLM-5.3-Flash' }); await wait(2500);
    log('replaced_to', cur());
    log('label_after', document.getElementById('model-picker-label').innerText.trim());
    fire({ modelId: 'GLM-5.3-Flash', replaceModel: 'qwen4-35b-a3b' }); await wait(2500);
    log('back_to', cur());
  } finally { mm.refreshModels = orig.r; mm.getCachedItems = orig.g; }
  return JSON.stringify(out);
})()
