(() => {
  const esc = value => String(value ?? "").replace(/[&<>\"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[ch]))
  const createFallbackControls = () => {
    if (document.querySelector("#short-video-settings")) return
    const target = document.querySelector("#short-duration")?.closest(".youtube-card") || document.querySelector("#view-short-youtube .youtube-card")
    if (!target) return
    const box = document.createElement("section")
    box.id = "short-video-settings"
    box.className = "short-video-settings"
    box.innerHTML = `<div class="short-video-settings-grid"><label>Modelo de video<select id="short-video-model"><option value="h3_dwd">⚡ MiniMax H3 DWD · 4 pasos (0% VAE · 9.7×)</option><option value="h3">MiniMax H3 Fused · 4 pasos</option><option value="ltx25">LTX 2.5 Distilled</option></select></label><label>LoRA compatible con el modelo<select id="short-video-lora"><option value="">Sin LoRA</option></select></label><label>Intensidad de LoRA<input id="short-video-lora-strength" type="number" min="0" max="2" step="0.05" value="1"></label><label>Resolución del video<select id="short-video-resolution"><option value="480p">Estándar · 480 × 864 · más rápida</option><option value="720p">Alta · 1280 × 720 · más VRAM</option></select></label><label>Decodificador VAE de video<select id="short-video-vae"><option value="nad">NAD Diffusion · mejor limpieza</option><option value="fast">Fast Conv · más rápido</option></select><small>Solo aplica a LTX 2.5.</small></label><label>RTX Super Resolution por segmento<select id="short-video-rtx"><option value="">Desactivado</option><option value="1.5">NVIDIA RTX Super Resolution · 1.5×</option><option value="2">NVIDIA RTX Super Resolution · 2×</option><option value="3">NVIDIA RTX Super Resolution · 3×</option></select></label></div><small id="short-video-lora-status">Cargando LoRAs compatibles…</small>`
    target.appendChild(box)
    const model = box.querySelector("#short-video-model"), lora = box.querySelector("#short-video-lora"), strength = box.querySelector("#short-video-lora-strength"), resolution = box.querySelector("#short-video-resolution"), vae = box.querySelector("#short-video-vae"), rtx = box.querySelector("#short-video-rtx")
    const types = {h3_dwd:"minimax_h3_dwd",h3:"minimax_h3_fused_turbo",ltx25:"ltx2_25"}
    window.shortYouTubeVideoSettings = () => ({modelType:types[model.value]||model.value||"minimax_h3_fused_turbo",backend:model.value,lora:lora.value,loraStrength:Number(strength.value)||1,resolution:resolution.value,vae:vae.value === "fast" ? "fast" : "nad",rtx:rtx.value})
    const load = async () => { try { const response = await fetch(`/api/loras/${encodeURIComponent(types[model.value])}`); const data = await response.json(); const names = (data.loras||[]).filter(name=>typeof name === "string").sort(); lora.innerHTML = `<option value="">Sin LoRA</option>${names.map(name=>`<option value="${esc(name)}">${esc(name)}</option>`).join("")}`; box.querySelector("#short-video-lora-status").textContent = names.length ? `${names.length} LoRAs compatibles disponibles.` : "No hay LoRAs compatibles instaladas." } catch (_) { box.querySelector("#short-video-lora-status").textContent = "No se pudieron cargar las LoRAs compatibles." } }
    model.addEventListener("change", load); lora.addEventListener("change", ()=>{strength.disabled=!lora.value}); load()
  }
  const moveControlsToShortIntro = () => {
    createFallbackControls()
    const controls = document.querySelector("#short-video-settings")
    const target = document.querySelector("#short-duration")?.closest(".youtube-card") || document.querySelector("#view-short-youtube .youtube-card")
    if (controls && target && controls.parentElement !== target) target.appendChild(controls)
  }
  const originalFetch = window.fetch
  window.fetch = (input, init = {}) => {
    const url = typeof input === "string" ? input : input?.url || ""
    if (url.includes("/api/youtube/shorts/video") && String(init.method || "GET").toUpperCase() === "POST" && window.shortYouTubeVideoSettings) {
      try { const payload = JSON.parse(init.body || "{}"); if (!payload.long_form && payload.defer_assembly === undefined) { const settings = window.shortYouTubeVideoSettings(); const fallbackTypes = {h3_dwd:"minimax_h3_dwd",h3:"minimax_h3_fused_turbo",ltx25:"ltx2_25"}; payload.video_model = settings.modelType || fallbackTypes[settings.backend] || payload.video_model; payload.video_backend = settings.backend; payload.resolution = settings.resolution; payload.ltx25_video_vae = settings.vae || "fast"; payload.loras = settings.lora ? [{name:settings.lora,strength:settings.loraStrength}] : []; payload.rtx_video_super_resolution = settings.rtx || ""; init = {...init, body:JSON.stringify(payload)} } } catch (_) {}
    }
    return originalFetch(input, init)
  }
  moveControlsToShortIntro()
  setTimeout(moveControlsToShortIntro, 250)
  setTimeout(moveControlsToShortIntro, 1000)
  setTimeout(moveControlsToShortIntro, 3000)
})()
