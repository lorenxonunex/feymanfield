(() => {
  const isTenEros = () => document.body.classList.contains('ten-eros-active') || /10Eros/i.test(document.querySelector('#model-display')?.textContent || '')
  const sync = () => {
    const active = isTenEros()
    if (!active) return
    document.querySelectorAll('input[name="advanced-vae"]').forEach(input => { input.disabled = false })
    const note = document.querySelector('#advanced-vae-choices')?.nextElementSibling
    if (note?.classList.contains('advanced-performance-note')) note.textContent = 'También disponible para 10 HERO MAX · LTX-2.3.'
  }
  document.addEventListener('feymanfield:advanced-open', () => setTimeout(sync, 0))
  new MutationObserver(sync).observe(document.body, { attributes: true, attributeFilter: ['class'] })
  sync()
})()
