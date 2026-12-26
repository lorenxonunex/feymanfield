/* Independent Image workflow chooser. It intentionally does not use the
 * legacy mode-menu markup, styles, or event handlers. */
(() => {
  if (window.__feymanfieldImageOptionsRebuilt) return;
  window.__feymanfieldImageOptionsRebuilt = true;

  const imageOptions = [
    { group: 'CREATE', items: [
      ['Text2Image', 'Generate', 'Create from text or edit supplied images'],
      ['Image2Image', 'Image to Image', 'Edit a supplied image']
    ]},
    { group: 'TRANSFORM', items: [
      ['Inpaint', 'Inpaint', 'Regenerate only a masked area', 'Inpaint'],
      ['Outpaint', 'Outpaint', 'Expand beyond the original canvas', 'Outpaint']
    ]},
    { group: 'FINISH', items: [
      ['Upscale', 'Upscale', 'Enhance resolution and detail', 'Upscale']
    ]}
  ];

  const render = () => {
    const picker = document.querySelector('#mode-picker');
    const tabs = document.querySelector('.mode-tabs');
    if (!picker || !tabs || document.querySelector('#image-options-rebuilt')) return;

    const panel = document.createElement('section');
    panel.id = 'image-options-rebuilt';
    panel.className = 'image-options-rebuilt hidden';
    panel.setAttribute('aria-label', 'Opciones de imagen');
    panel.innerHTML = `<div class="image-options-head"><span>IMAGE WORKFLOWS</span><small>Elige cómo quieres crear</small></div>${imageOptions.map(section => `<div class="image-options-group"><h3>${section.group}</h3><div class="image-options-list">${section.items.map(([value, title, description, bridge]) => `<button type="button" class="image-option" data-image-new-value="${value}"${bridge ? ` data-image-bridge="${bridge}"` : ''}><span class="image-option-mark">${bridge ? '✦' : '▧'}</span><span><b>${title}</b><small>${description}</small></span></button>`).join('')}</div></div>`).join('')}`;
    tabs.after(panel);

    let workflowSelected = false;
    const show = () => {
      if (!workflowSelected) panel.classList.remove('hidden');
    };
    const hide = () => panel.classList.add('hidden');
    const prompt = document.querySelector('#prompt');
    const enhance = document.querySelector('#image-prompt-enhance-control');
    const generation = document.querySelector('#generation-controls');
    const references = document.querySelector('#references-control');
    const imagePanels = {
      Inpaint: document.querySelector('#image-inpaint-panel'),
      Outpaint: document.querySelector('#image-outpaint-panel'),
      Upscale: document.querySelector('#image-upscale-panel')
    };
    const originalPositions = new Map(Object.entries(imagePanels).map(([key, node]) => [key, node ? { parent: node.parentElement, next: node.nextElementSibling } : null]));
    const hidePanels = () => Object.values(imagePanels).forEach(node => node?.classList.add('hidden'));
    const restorePanel = key => {
      const node = imagePanels[key], position = originalPositions.get(key);
      if (!node || !position?.parent) return;
      if (position.next?.parentElement === position.parent) position.parent.insertBefore(node, position.next);
      else position.parent.append(node);
    };
    const cleanComposer = () => {
      hidePanels();
      Object.keys(imagePanels).forEach(restorePanel);
      prompt?.classList.remove('hidden');
      enhance?.classList.remove('hidden');
      generation?.classList.remove('hidden');
      references?.classList.add('hidden');
    };
    const openBase = value => {
      cleanComposer();
      hide();
      window.selectMode?.(value);
    };
    const openAdvanced = (key, bridgeName) => {
      cleanComposer();
      hide();
      prompt?.classList.add('hidden');
      enhance?.classList.add('hidden');
      generation?.classList.add('hidden');
      references?.classList.add('hidden');
      const target = imagePanels[key], anchor = picker.closest('.panel')?.querySelector('.panel-top');
      if (target && anchor) anchor.after(target);
      const bridge = document.querySelector(`[data-image-workflow="${bridgeName}"]`);
      if (bridge) {
        const scrollIntoView = Element.prototype.scrollIntoView;
        Element.prototype.scrollIntoView = () => {};
        try { bridge.click(); } finally { Element.prototype.scrollIntoView = scrollIntoView; }
      }
      target?.classList.remove('hidden');
    };
    Object.entries(imagePanels).forEach(([key, target]) => target?.querySelector('[id$="-close"]')?.addEventListener('click', () => {
      workflowSelected = false;
      cleanComposer();
      show();
    }));
    const panelObserver = new MutationObserver(() => {
      if (Object.values(imagePanels).some(node => node && !node.classList.contains('hidden'))) hide();
    });
    Object.values(imagePanels).forEach(node => node && panelObserver.observe(node, { attributes: true, attributeFilter: ['class'] }));
    const syncTab = () => {
      const imageTab = document.querySelector('.mode-tab[data-mode-category="image"]');
      if (imageTab?.classList.contains('selected')) {
        show();
      } else {
        workflowSelected = false;
        hide();
        cleanComposer();
      }
    };

    // Mode changes are also performed programmatically by the composer. Watch
    // the selected class instead of relying only on a user click.
    const tabsObserver = new MutationObserver(syncTab);
    tabsObserver.observe(tabs, { subtree: true, attributes: true, attributeFilter: ['class', 'aria-selected'] });

    document.addEventListener('click', event => {
      const tab = event.target.closest?.('.mode-tab[data-mode-category]');
      if (tab) {
        syncTab();
        requestAnimationFrame(syncTab);
      }
    });

    panel.addEventListener('click', event => {
      const button = event.target.closest('.image-option');
      if (!button) return;
      const value = button.dataset.imageNewValue;
      workflowSelected = true;
      hide();
      if (button.dataset.imageBridge) {
        openAdvanced(value, button.dataset.imageBridge);
      } else {
        openBase(value);
      }
      panel.querySelectorAll('.image-option').forEach(item => item.classList.toggle('selected', item === button));
    });

    syncTab();
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', render, { once: true });
  else render();
})();
