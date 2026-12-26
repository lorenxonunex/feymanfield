(() => {
  const showModelSelector = () => {
    if (!document.body.classList.contains('ten-eros-active')) return
    const model = document.querySelector('#model-toggle')?.closest('.model-select-wrap') || document.querySelector('.model-select-wrap')
    if (!model) return
    model.classList.remove('hidden')
    model.style.display = ''
  }
  document.addEventListener('click', event => {
    if (event.target.closest('[data-mode="TenErosMax"]')) requestAnimationFrame(showModelSelector)
  })
  document.addEventListener('click', event => {
    const tab = event.target.closest('.mode-tab[data-mode-category="image"]')
    if (!tab) return
    event.preventDefault()
    event.stopImmediatePropagation()
    const picker = document.querySelector('#mode-picker')
    const alreadyOpen = tab.classList.contains('selected') && picker?.classList.contains('open')
    document.querySelectorAll('.mode-tab').forEach(item => {
      const selected = item === tab
      item.classList.toggle('selected', selected)
      item.setAttribute('aria-selected', String(selected))
    })
    document.querySelectorAll('.mode-category-list').forEach(list => {
      list.classList.toggle('hidden', list.dataset.categoryList !== 'image')
    })
    picker?.classList.toggle('open', !alreadyOpen)
    setTimeout(() => {
      if (typeof window.selectMode !== 'function') return
      window.selectMode('Text2Image')
      if (!alreadyOpen) picker?.classList.add('open')
    }, 0)
  }, true)
  new MutationObserver(showModelSelector).observe(document.body, {attributes: true, attributeFilter: ['class']})
  showModelSelector()

  const filterTenErosLoras = async () => {
    if (!document.body.classList.contains('ten-eros-active')) return
    const host = document.querySelector('#advanced-lora-list')
    if (!host || host.dataset.tenErosLorasFiltered === 'loading') return
    host.dataset.tenErosLorasFiltered = 'loading'
    try {
      const response = await fetch('/api/loras/ltx2_22B_10eros/details', {credentials: 'same-origin'})
      if (!response.ok) throw new Error('No se pudo consultar el catálogo de LoRAs de 10 HERO MAX')
      const data = await response.json()
      const allowed = new Set((data.loras || []).filter(item => {
        const text = `${item.filename || ''} ${item.version_label || ''}`.toLowerCase()
        return /ltx\s*2?[._-]?3|ltx23/.test(text) && !/ltx\s*2?[._-]?5|ltx2-19b|ltx-video-13b/.test(text)
      }).map(item => item.filename).filter(Boolean))
      host.querySelectorAll('[data-lora-check]').forEach(input => {
        const row = input.closest('.advanced-lora-row')
        if (row && !allowed.has(input.dataset.loraCheck)) row.remove()
      })
      if (!host.querySelector('.advanced-lora-row') && !host.querySelector('.advanced-required-lora')) {
        host.innerHTML = '<small>No hay LoRAs LTX 2.3 instaladas para 10 HERO MAX.</small>'
      }
      host.dataset.tenErosLorasFiltered = 'done'
    } catch (error) {
      host.dataset.tenErosLorasFiltered = ''
      console.warn(error)
    }
  }
  document.addEventListener('click', event => {
    if (event.target.closest('#advanced-settings-toggle')) {
      document.querySelector('#advanced-lora-list')?.removeAttribute('data-ten-eros-loras-filtered')
      setTimeout(filterTenErosLoras, 500)
    }
  }, true)
})()
