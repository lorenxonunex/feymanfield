(() => {
  const control = document.querySelector('#image-prompt-enhance-control')
  const prompt = document.querySelector('#prompt')
  if (!control || !prompt) return

  // Replace legacy Flux-only bar with universal Cinematic Producer (Image & Video · SFW / NSFW +18)
  control.classList.add('producer-enhance-box')
  control.setAttribute('aria-label', 'Productor Cinematográfico · Mejora de prompt')
  control.innerHTML = `
    <div class="producer-enhance-top">
      <div class="producer-enhance-title">
        <span>🎬 Productor Cinematográfico</span>
        <span class="producer-badge" id="producer-kind-badge">Imagen</span>
        <small class="producer-model-tag">Dolphin 3.0 8B · CPU</small>
      </div>
      <div class="producer-safety-group" role="group" aria-label="Modo de contenido">
        <button type="button" class="producer-safety-btn active" data-producer-safety="sfw">🎬 SFW</button>
        <button type="button" class="producer-safety-btn nsfw" data-producer-safety="nsfw">🔞 NSFW (+18)</button>
      </div>
    </div>
    <div class="producer-age-warning hidden" id="producer-age-warning" role="alert">
      <span class="producer-age-icon">⚠️</span>
      <div class="producer-age-text">
        <b>Advertencia de mayoría de edad (+18):</b> El modo NSFW es exclusivamente para personas adultas mayores de 18 años y contenido adulto consensuado.
        <label class="producer-age-check">
          <input type="checkbox" id="producer-age-confirm">
          <span>Confirmo que soy mayor de 18 años (+18)</span>
        </label>
      </div>
    </div>
    <div class="producer-enhance-actions">
      <button type="button" class="secondary" id="image-prompt-enhance">✨ Mejorar prompt (Productor Cinematográfico) ↗</button>
      <small id="image-prompt-enhance-status">Listo en CPU (no ocupa VRAM de la GPU).</small>
    </div>
  `

  const button = control.querySelector('#image-prompt-enhance')
  const status = control.querySelector('#image-prompt-enhance-status')
  const kindBadge = control.querySelector('#producer-kind-badge')
  const warningBox = control.querySelector('#producer-age-warning')
  const ageConfirm = control.querySelector('#producer-age-confirm')
  const safetyButtons = Array.from(control.querySelectorAll('[data-producer-safety]'))

  let selectedSafety = 'sfw'
  const AGE_KEY = 'feymanfield_producer_age18_confirmed'
  if (sessionStorage.getItem(AGE_KEY) === '1' && ageConfirm) {
    ageConfirm.checked = true
  }
  ageConfirm?.addEventListener('change', () => {
    sessionStorage.setItem(AGE_KEY, ageConfirm.checked ? '1' : '0')
  })

  const detectKind = () => {
    const imageTabSelected = Boolean(document.querySelector('.mode-tab[data-mode-category="image"].selected'))
    const videoTabSelected = Boolean(document.querySelector('.mode-tab[data-mode-category="video"].selected'))
    if (videoTabSelected && !imageTabSelected) return 'video'
    if (imageTabSelected && !videoTabSelected) return 'image'
    const label = (document.querySelector('#mode-current-label')?.textContent || document.querySelector('#stage-mode')?.textContent || '').toLowerCase()
    if (/video|frames|extend|retake|prompt edit|lip sync|outpaint.*video|10 hero|t2v|i2v|a2v/.test(label)) return 'video'
    if (/image|imagen|inpaint|upscale|t2i|i2i/.test(label)) return 'image'
    return document.body.classList.contains('ten-eros-active') ? 'video' : 'image'
  }

  const syncSafetyUI = () => {
    safetyButtons.forEach(btn => {
      btn.classList.toggle('active', btn.dataset.producerSafety === selectedSafety)
    })
    warningBox?.classList.toggle('hidden', selectedSafety !== 'nsfw')
    control.classList.toggle('is-nsfw', selectedSafety === 'nsfw')
  }

  const sync = () => {
    const promptHidden = prompt.classList.contains('hidden') || getComputedStyle(prompt).display === 'none'
    control.classList.toggle('hidden', promptHidden)
    const kind = detectKind()
    if (kindBadge) {
      kindBadge.textContent = kind === 'video' ? 'Video' : 'Imagen'
      kindBadge.dataset.kind = kind
    }
    syncSafetyUI()
  }

  safetyButtons.forEach(btn => {
    btn.addEventListener('click', () => {
      selectedSafety = btn.dataset.producerSafety === 'nsfw' ? 'nsfw' : 'sfw'
      syncSafetyUI()
    })
  })

  const observer = new MutationObserver(() => requestAnimationFrame(sync))
  observer.observe(document.querySelector('#mode-current-label') || document.body, { childList: true, subtree: true, characterData: true })
  observer.observe(prompt, { attributes: true, attributeFilter: ['class', 'style'] })
  document.addEventListener('click', (event) => {
    if (event.target?.closest?.('.mode-tab, #mode-menu [data-mode], #image-options-rebuilt button, #video-options-rebuilt button')) {
      setTimeout(sync, 20)
      setTimeout(sync, 120)
    }
  })
  sync()

  button?.addEventListener('click', async () => {
    const source = prompt.value.trim()
    if (!source) {
      window.toast?.('Escribe primero un prompt para mejorar.')
      return
    }
    if (selectedSafety === 'nsfw' && ageConfirm && !ageConfirm.checked) {
      status.textContent = 'Confirma primero la casilla de mayoría de edad (+18) para usar el modo NSFW.'
      window.toast?.('Debes confirmar que eres mayor de 18 años (+18) para activar el modo NSFW.')
      ageConfirm.focus()
      return
    }
    const kind = detectKind()
    const kindLabel = kind === 'video' ? 'Video' : 'Imagen'
    const safetyLabel = selectedSafety === 'nsfw' ? 'NSFW +18' : 'SFW'
    button.disabled = true
    status.textContent = `Productor Cinematográfico (${kindLabel} · ${safetyLabel}) trabajando en CPU…`
    try {
      const hasScene = Boolean(document.querySelector('#flow-hd-scene-drop.has-file'))
      const hasPerson = Boolean(document.querySelector('#flow-hd-person-drop.has-file'))
      const hasKeyframe = Boolean(document.querySelector('#flow-hd-opt-kf')?.checked)
      const opts = (hasScene || hasPerson)
        ? { flow_hd: true, has_scene: hasScene, has_person: hasPerson, has_keyframe: hasKeyframe }
        : null
      const tagHeader = opts
        ? `[[FEYMAN_PRODUCER:${kind}:${selectedSafety}|${JSON.stringify(opts)}]]`
        : `[[FEYMAN_PRODUCER:${kind}:${selectedSafety}]]`
      const taggedPrompt = `${tagHeader}\n${source}`
      const response = await window.api('/api/prompt-enhance-xxx', {
        method: 'POST',
        body: JSON.stringify({ prompt: taggedPrompt }),
      })
      prompt.value = response.prompt || source
      prompt.dispatchEvent(new Event('input', { bubbles: true }))
      status.textContent = `Prompt mejorado · Productor Cinematográfico (${kindLabel} · ${safetyLabel}) con Dolphin 3.0 8B · CPU.`
    } catch (error) {
      status.textContent = error.message || 'No se pudo mejorar el prompt.'
      window.toast?.(status.textContent)
    } finally {
      button.disabled = false
    }
  })
})()
