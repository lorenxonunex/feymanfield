/* Independent Video workflow chooser. It delegates every selection to the
 * existing video pipeline so the controls and generation handlers stay intact. */
(() => {
  if (window.__feymanfieldVideoOptionsRebuilt) return;
  window.__feymanfieldVideoOptionsRebuilt = true;

  const videoOptions = [
    { group: 'CREATE', items: [
      ['MiniMaxH3DWD', 'MiniMax H3 DWD', 'H3 Pruned 20B · 0% Video VAE (SolH3 ~9s, 9.7×) · Audio + RTX Super Resolution VSR'],
      ['FlowHD', 'Flow HD (Escenario + Persona)', 'Refs 1080p RTX → Rostro 1080p → Keyframe HD → H3 720p → RTX VSR'],
      ['TenErosLTX', '10Eros LTX', 'Workflow DMD V5 · 9+3 pasos · I2V / T2V · 24fps'],
      ['Text2Video', 'Text to Video', 'Create a video from a text prompt'],
      ['Image2Video', 'Image to Video', 'Animate an image into a video'],
      ['Audio+Imagen2Video', 'Audio + Image to Video', 'Drive an image with an audio track'],
      ['LTX25MSR', 'LTX-2.5 MSR', 'Generate from multiple visual references'],
      ['Frames', 'Frames', 'Use start/end frames, audio or control video'],
      ['References', 'References', 'Generate with visual, audio and video references'],
      ['Avatar', 'Avatar', 'Animate an avatar with an image and voice'],
      ['Blend', 'Blend', 'Combine two visual anchors'],
      ['Animate', 'Animate', 'Follow movement from a control video'],
      ['10ErosMax', '10 HERO MAX', 'LTX-2.3 10Eros · FP8 · adulto'],
      ['PIH3NoVae', 'PI-H3 NO VAE DECODING', 'Direct pipeline · 2 / 4 steps']
    ]},
    { group: 'TRANSFORM', items: [
      ['Video2Extend', 'Extend Video', 'Continue an existing video'],
      ['Retake', 'Retake', 'Regenerate a selected section'],
      ['PromptEdit', 'Prompt Edit', 'Edit a clip with natural instructions'],
      ['Outpaint', 'Outpaint', 'Expand or reframe the canvas'],
      ['Repaint', 'Repaint', 'Replace objects or regions'],
      ['Recast', 'Recast', 'Replace people or characters'],
      ['Titles', 'Titles', 'Create titles and send them to the gallery']
    ]},
    { group: 'FINISH', items: [
      ['Upscale', 'Upscale', 'Enhance resolution and detail'],
      ['FilmGrain', 'Film Grain', 'Add cinematic grain']
    ]}
  ];

  const render = () => {
    const picker = document.querySelector('#mode-picker');
    const tabs = document.querySelector('.mode-tabs');
    if (!picker || !tabs || document.querySelector('#video-options-rebuilt')) return;

    const panel = document.createElement('section');
    panel.id = 'video-options-rebuilt';
    panel.className = 'video-options-rebuilt hidden';
    panel.setAttribute('aria-label', 'Opciones de video');
    panel.innerHTML = `<div class="video-options-head"><span>VIDEO WORKFLOWS</span><small>Elige cómo quieres crear</small></div>${videoOptions.map(section => `<div class="video-options-group"><h3>${section.group}</h3><div class="video-options-list">${section.items.map(([value, title, description]) => `<button type="button" class="video-option" data-video-new-value="${value}"><span class="video-option-mark">▣</span><span><b>${title}</b><small>${description}</small></span></button>`).join('')}</div></div>`).join('')}`;
    tabs.after(panel);

    let workflowSelected = false;
    const show = () => { if (!workflowSelected) panel.classList.remove('hidden'); };
    const hide = () => panel.classList.add('hidden');
    const selectSpecial = value => {
      const legacyButton = document.querySelector(`#mode-menu [data-mode="${value}"]`);
      if (legacyButton) legacyButton.click();
      else window.selectMode?.(value);
    };
    const choose = value => {
      if (value === 'TenErosLTX') {
        window.selectMode?.('Image2Video');
        const applyTenErosLtxModel = () => {
          const modelSelect = document.querySelector('#model');
          if (modelSelect) {
            const opt = [...modelSelect.options].find(o => o.value === 'maestro:ltx2_22B_10eros_ltx');
            if (opt) {
              opt.disabled = false;
              modelSelect.value = opt.value;
              modelSelect.dispatchEvent(new Event('change', { bubbles: true }));
            }
          }
          const lbl = document.querySelector('#mode-current-label');
          if (lbl) lbl.textContent = '10Eros LTX';
          const stage = document.querySelector('#stage-mode');
          if (stage) stage.textContent = '10Eros LTX · DMD V5';
          const mon = document.querySelector('#monitor-model');
          if (mon) mon.textContent = '10Eros LTX';
          const rtx = document.querySelector('#rtx-upscaling');
          if (rtx) {
            rtx.value = '3';
            rtx.dispatchEvent(new Event('change', { bubbles: true }));
          }
        };
        requestAnimationFrame(() => {
          applyTenErosLtxModel();
          setTimeout(applyTenErosLtxModel, 120);
        });
      } else if (value === 'TenErosMax' || value === 'PIH3NoVae') {
        selectSpecial(value);
      } else {
        window.selectMode?.(value);
      }
      // Selecting a workflow must reveal the composer immediately. The
      // legacy picker and its MutationObserver can otherwise reopen the
      // custom menu in the same event cycle and cover the reference dropzone.
      hide();
      document.querySelector('#mode-picker')?.classList.remove('open');
      requestAnimationFrame(() => {
        hide();
        if (value === 'Image2Video' || value === 'TenErosLTX') {
          document.querySelector('#references-control')?.classList.remove('hidden');
        }
      });
    };

    const syncTab = () => {
      const videoTab = document.querySelector('.mode-tab[data-mode-category="video"]');
      if (videoTab?.classList.contains('selected')) show();
      else { workflowSelected = false; hide(); }
    };
    const tabsObserver = new MutationObserver(syncTab);
    tabsObserver.observe(tabs, { subtree: true, attributes: true, attributeFilter: ['class', 'aria-selected'] });

    document.addEventListener('click', event => {
      const tab = event.target.closest?.('.mode-tab[data-mode-category]');
      if (tab) requestAnimationFrame(syncTab);
    });

    panel.addEventListener('click', event => {
      const button = event.target.closest('.video-option');
      if (!button) return;
      workflowSelected = true;
      hide();
      choose(button.dataset.videoNewValue);
      panel.querySelectorAll('.video-option').forEach(item => item.classList.toggle('selected', item === button));
    });

    syncTab();
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', render, { once: true });
  else render();
})();
