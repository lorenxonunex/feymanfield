/* Keep the compact video controls interactive even when a monitor panel overlaps
   their grid area or an older app bundle is served from browser cache. */
(() => {
  if (window.__feymanfieldControlFixLoaded) return
  window.__feymanfieldControlFixLoaded = true
  // Keep logout reliable even if a later bundle fails before its normal
  // account-button binding runs.
  if (!window.__feymanfieldLogoutFix) {
    window.__feymanfieldLogoutFix = true;
    document.addEventListener('click', event => {
      const button = event.target.closest('#account-logout');
      if (!button) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      button.disabled = true;
      fetch('/api/auth/logout', {method: 'POST', credentials: 'same-origin'})
        .catch(() => {})
        .finally(() => { window.location.assign('/'); });
    }, true);
  }
  const closeMenus = (except = null) => {
    document.querySelectorAll('#resolution-menu, #ratio-menu, #duration-popover, #advanced-settings-panel').forEach(node => {
      if (node !== except) node.classList.add('hidden');
    });
    document.querySelectorAll('#resolution-toggle, #ratio-toggle, #duration-toggle, #advanced-settings-toggle').forEach(node => {
      if (!except || node.nextElementSibling !== except) node.setAttribute('aria-expanded', 'false');
    });
  };
  const setNative = (name, value) => {
    const select = document.querySelector(`#${name}`), display = document.querySelector(`#${name}-display`);
    if (!select) return;
    select.value = value;
    if (display) display.textContent = value;
    select.dispatchEvent(new Event('change', {bubbles: true}));
  };
  document.addEventListener('click', event => {
    const resolution = event.target.closest('#resolution-toggle');
    const ratio = event.target.closest('#ratio-toggle');
    const duration = event.target.closest('#duration-toggle');
    const advanced = event.target.closest('#advanced-settings-toggle');
    const advancedSection = event.target.closest('.advanced-section-toggle');
    const choice = event.target.closest('[data-control-select]');
    if (choice) {
      event.preventDefault();
      event.stopImmediatePropagation();
      setNative(choice.dataset.controlSelect, choice.dataset.value);
      closeMenus();
      return;
    }
    if (resolution || ratio) {
      event.preventDefault();
      event.stopImmediatePropagation();
      const menu = document.querySelector(resolution ? '#resolution-menu' : '#ratio-menu');
      const open = menu?.classList.contains('hidden');
      closeMenus(open ? menu : null);
      if (menu && open) menu.classList.remove('hidden');
      (resolution || ratio)?.setAttribute('aria-expanded', String(open));
      return;
    }
    if (duration) {
      event.preventDefault();
      event.stopImmediatePropagation();
      const menu = document.querySelector('#duration-popover'), open = menu?.classList.contains('hidden');
      closeMenus(open ? menu : null);
      if (menu && open) menu.classList.remove('hidden');
      duration.setAttribute('aria-expanded', String(open));
      return;
    }
    if (advanced) {
      event.preventDefault();
      event.stopImmediatePropagation();
      const panel = document.querySelector('#advanced-settings-panel'), open = panel?.classList.contains('hidden');
      closeMenus(open ? panel : null);
      if (panel && open) {
        panel.classList.remove('hidden');
        window.syncAdvancedSelectedModel?.();
        window.loadAdvancedOptions?.();
        document.dispatchEvent(new CustomEvent('feymanfield:advanced-open'));
      }
      advanced.setAttribute('aria-expanded', String(open));
      return;
    }
    if (advancedSection) {
      event.preventDefault();
      event.stopImmediatePropagation();
      const section = advancedSection.closest('.advanced-section');
      const body = section?.querySelector('.advanced-section-body');
      const open = body?.classList.contains('hidden');
      if (body) body.classList.toggle('hidden', !open);
      section?.classList.toggle('open', Boolean(open));
      advancedSection.setAttribute('aria-expanded', String(Boolean(open)));
      return;
    }
    if (!event.target.closest('#resolution-menu, #ratio-menu, #duration-popover, #advanced-settings-panel')) closeMenus();
  }, true);
  const bind = () => {
    const toolbar = document.querySelector('#generation-controls .control-toolbar');
    if (!toolbar) return;
    toolbar.style.position = 'relative';
    toolbar.style.zIndex = '300';
    toolbar.style.pointerEvents = 'auto';
    toolbar.querySelectorAll('.control-select-wrap, .duration-control, .control-icon-button').forEach(node => {
      node.style.position = 'relative';
      node.style.zIndex = '301';
      node.style.pointerEvents = 'auto';
    });
    toolbar.querySelectorAll('.control-select-menu, .duration-popover').forEach(node => {
      node.style.zIndex = '500';
      node.style.pointerEvents = 'auto';
      node.style.top = 'auto';
      node.style.bottom = node.id === 'duration-popover' ? '49px' : '48px';
    });
    const monitor = document.querySelector('#generation-controls .system-monitor');
    if (monitor) {
      monitor.style.pointerEvents = 'none';
      monitor.querySelectorAll('button').forEach(button => { button.style.pointerEvents = 'auto'; });
    }
  };
  const clearStaleMonitor = () => {
    fetch('/api/system', {cache: 'no-store'}).then(response => {
      if (!response.ok) throw new Error('system unavailable');
      const model = document.querySelector('#monitor-model');
      const opt = document.querySelector('#model option:checked');
      if (model && opt && (!model.textContent || model.textContent.trim() === 'Monitor no disponible' || model.textContent.trim() === 'Selecciona un modelo')) {
        model.textContent = opt.textContent.replace(' · descarga automática', '').replace(' · se descargará al usar', '').trim();
      }
    }).catch(() => {
      ['#monitor-gpu', '#monitor-vram', '#monitor-cpu', '#monitor-ram'].forEach(selector => {
        const node = document.querySelector(selector);
        if (node) node.textContent = '—';
      });
      ['#monitor-gpu-bar', '#monitor-vram-bar', '#monitor-cpu-bar', '#monitor-ram-bar'].forEach(selector => {
        const node = document.querySelector(selector);
        if (node) node.style.width = '0%';
      });
    });
  };
  let bindTimer = null;
  const scheduleBind = () => {
    if (bindTimer) return;
    bindTimer = window.setTimeout(() => {
      bindTimer = null;
      bind();
    }, 180);
  };
  bind();
  clearStaleMonitor();
  window.setInterval(() => {
    if (document.visibilityState === 'visible') clearStaleMonitor();
  }, 6000);
  window.addEventListener('resize', scheduleBind, {passive: true});
  const controlsRoot = document.querySelector('#generation-controls') || document.body;
  new MutationObserver(scheduleBind).observe(controlsRoot, {childList: true});
})();
