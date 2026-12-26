/* Keep video duration controls synchronized even if another UI layer captures clicks. */
(() => {
  const range = document.querySelector('#duration-range')
  const number = document.querySelector('#duration-number')
  const hidden = document.querySelector('#duration')
  const display = document.querySelector('#duration-display')
  const popoverValue = document.querySelector('#duration-popover-value')
  const autoLabel = document.querySelector('#duration-auto-label')
  const autoButton = document.querySelector('#duration-auto')
  if (!range || !number || !hidden || !display || !popoverValue) return

  const sync = (raw, automatic = false) => {
    const value = Math.min(300, Math.max(1, Number(raw) || 5))
    const clean = Math.round(value * 10) / 10
    range.value = String(clean)
    number.value = clean.toFixed(1)
    hidden.value = String(clean)
    display.textContent = `${clean.toFixed(1)}s`
    popoverValue.textContent = `${clean.toFixed(1)}s`
    if (autoLabel) autoLabel.textContent = automatic ? 'Auto' : 'Time'
    autoButton?.classList.toggle('selected', automatic)
    document.querySelectorAll('[data-duration]').forEach(button => {
      button.classList.toggle('active', Number(button.dataset.duration) === clean)
    })
  }

  range.addEventListener('input', event => sync(event.target.value, false), true)
  range.addEventListener('change', event => sync(event.target.value, false), true)
  number.addEventListener('input', event => sync(event.target.value, false), true)
  number.addEventListener('change', event => sync(event.target.value, false), true)
  document.addEventListener('click', event => {
    const preset = event.target.closest('[data-duration]')
    if (preset) sync(preset.dataset.duration, false)
    if (event.target.closest('#duration-auto')) sync(5, true)
  }, true)
})()
