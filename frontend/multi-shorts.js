(() => {
  const id = name => document.getElementById(`multi-shorts-${name}`)
  const key = "feymanfield-multishorts-queue-v1"
  const settingsKey = `${key}-video-settings`
  const voiceKey = `${key}-voice-reference`
  const view = document.getElementById("view-multi-shorts")
  if (!view) return
  const count = id("count"), duration = id("duration"), topics = id("topics")
  const videoModel = id("video-model"), loraSelect = id("lora"), loraStrength = id("lora-strength")
  const resolutionSelect = id("resolution"), rtxSelect = id("rtx")
  const start = id("start"), stopButton=id("stop"), resetButton=id("reset"), status = id("status"), queuePanel = id("queue-panel")
  const queueList = id("queue-list"), results = id("results"), resultGrid = id("result-grid")
  const tabs = id("tabs"), workspace = id("workspace")
  let state = null
  let voiceReferenceId = ""
  let voiceReferenceName = ""
  let running = false
  let stopRequested = false
  let resetRequested = false
  let metricsBusy = false
  let renderedResultsSignature = ""
  let selectedTab = 0
  let workspaceSignature = ""
  let userSelectedTab = false
  let loraCatalogModel = ""
  let settingsBusy = false
  const modelSettings = {
    h3_dwd: {name:"⚡ MiniMax H3 DWD · 4 pasos (0% VAE · 9.7×)", type:"minimax_h3_dwd"},
    h3: {name:"MiniMax H3 Fused · 4 pasos", type:"minimax_h3_fused_turbo"},
    ltx25: {name:"LTX 2.5 Distilled", type:"ltx2_25"},
  }
  const currentSettings = () => ({
    videoBackend: modelSettings[videoModel.value] ? videoModel.value : "h3",
    lora: loraSelect.value || "",
    loraStrength: Math.max(0, Math.min(2, Number(loraStrength.value) || 1)),
    resolution: resolutionSelect.value === "720p" ? "720p" : "480p",
    rtx: ["1.5", "2", "3"].includes(rtxSelect.value) ? rtxSelect.value : "",
  })
  const readSavedSettings = () => {
    try { return JSON.parse(localStorage.getItem(settingsKey) || "null") || {} } catch (_) { return {} }
  }
  const persistSettings = () => {
    const settings = currentSettings()
    try { localStorage.setItem(settingsKey, JSON.stringify(settings)) } catch (_) {}
    if (state && state.status !== "running") { state.settings = settings; save() }
    renderSettingsSummary(state?.settings || settings)
  }
  const modelLabel = value => modelSettings[value]?.name || modelSettings.h3.name
  const renderSettingsSummary = settings => {
    const host = id("settings-summary")
    if (!host) return
    const model = modelSettings[settings?.videoBackend] ? settings.videoBackend : "h3"
    const lora = settings?.lora ? `${settings.lora} · ${Number(settings.loraStrength ?? 1).toFixed(2)}×` : "Sin LoRA"
    const resolution = settings?.resolution === "720p" ? "Alta · 1280 × 720" : "Estándar · 480 × 864 · más rápida"
    const rtx = settings?.rtx ? `NVIDIA RTX Super Resolution · ${settings.rtx}×` : "Desactivado"
    const finalDuration = Number(state?.duration || duration.value || 90)
    const cards = [["Modelo",modelLabel(model)],["LoRA compatible",lora],["Resolución",resolution],["RTX Super Resolution",rtx],["Duración",`${Math.floor(finalDuration/60)} min ${String(finalDuration%60).padStart(2,"0")} s · hasta ${Math.ceil(finalDuration/10)} segmentos`]]
    host.innerHTML = cards.map(([label,value]) => `<div class="multi-shorts-setting-card"><span>${esc(label)}</span><b>${esc(value)}</b></div>`).join("")
  }
  const loadCompatibleLoras = async ({preserve=true}={}) => {
    const backend = modelSettings[videoModel.value] ? videoModel.value : "h3"
    const model = modelSettings[backend]
    const previous = preserve ? loraSelect.value : ""
    loraCatalogModel = backend
    loraSelect.disabled = true
    loraSelect.innerHTML = '<option value="">Cargando LoRAs compatibles…</option>'
    try {
      const result = await request(`/api/loras/${encodeURIComponent(model.type)}`)
      const names = [...new Set((result.loras || []).filter(name => typeof name === "string" && name))].sort((a,b)=>a.localeCompare(b))
      loraSelect.innerHTML = '<option value="">Sin LoRA</option>' + names.map(name=>`<option value="${esc(name)}">${esc(name)}</option>`).join("")
      if (previous && names.includes(previous)) loraSelect.value = previous
      else if (state?.settings?.videoBackend === backend && names.includes(state.settings.lora)) loraSelect.value = state.settings.lora
      loraSelect.disabled = false
      id("lora-status").textContent = names.length ? `${names.length} LoRAs compatibles con ${model.name}.` : `No hay LoRAs compatibles instaladas para ${model.name}.`
    } catch (error) {
      loraSelect.innerHTML = '<option value="">Sin LoRA</option>'
      loraSelect.disabled = false
      id("lora-status").textContent = `No se pudieron cargar las LoRAs compatibles: ${error.message}`
    }
    loraStrength.disabled = !loraSelect.value
    persistSettings()
  }
  const applySettings = async settings => {
    const config=settings&&typeof settings==="object"?settings:{}
    videoModel.value=modelSettings[config.videoBackend]?config.videoBackend:"h3"
    resolutionSelect.value=config.resolution==="720p"?"720p":"480p"
    rtxSelect.value=["1.5","2","3"].includes(String(config.rtx||""))?String(config.rtx):""
    const strength=Number(config.loraStrength??1)
    loraStrength.value=String(Number.isFinite(strength)?Math.max(0,Math.min(2,strength)):1)
    await loadCompatibleLoras({preserve:false})
    if(config.lora&&[...loraSelect.options].some(option=>option.value===config.lora))loraSelect.value=config.lora
    loraStrength.disabled=!loraSelect.value
    persistSettings()
  }
  const uploadCompatibleLora = async () => {
    const file=id("lora-file").files?.[0]
    if(!file)return
    if(!/\.(safetensors|sft)$/i.test(file.name)){id("lora-status").textContent="El archivo debe ser .safetensors o .sft.";return}
    const model=modelSettings[modelSettings[videoModel.value]?videoModel.value:"h3"]
    const button=id("lora-save")
    settingsBusy=true;button.disabled=true;id("lora-status").textContent=`Guardando ${file.name} para ${model.name}…`
    try{
      const form=new FormData();form.append("file",file)
      const response=await fetch(`/api/youtube/shorts/loras/upload?model_type=${encodeURIComponent(model.type)}`,{method:"POST",body:form,credentials:"same-origin"})
      const data=await response.json().catch(()=>({}))
      if(!response.ok)throw new Error(data.detail||response.statusText||"No se pudo guardar la LoRA.")
      await loadCompatibleLoras({preserve:false})
      if([...loraSelect.options].some(option=>option.value===data.name))loraSelect.value=data.name
      loraStrength.disabled=!loraSelect.value
      id("lora-file").value=""
      id("lora-status").textContent=`${data.name} guardada en el catálogo compatible con ${model.name}.`
      persistSettings()
    }catch(error){id("lora-status").textContent=error.message}
    finally{settingsBusy=false;button.disabled=false;renderQueue()}
  }
  for (let i = 1; i <= 10; i++) count.add(new Option(String(i), String(i), false, i === 5))

  const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]))
  const save = () => { try { localStorage.setItem(key, JSON.stringify(state)) } catch (_) {} }
  const request = async (url, options = {}) => {
    const response = await fetch(url, {headers: {"Content-Type":"application/json"}, ...options})
    const data = await response.json().catch(() => ({}))
    if (response.status === 401) { location.assign("/"); const e = new Error("La sesión terminó. Inicia sesión para continuar la cola."); e.status = 401; throw e }
    if (!response.ok) { const e = new Error(data.detail || response.statusText || "La operación falló."); e.status = response.status; throw e }
    return data
  }
  const formTopics = () => [...topics.querySelectorAll("textarea")].map(x => x.value.trim())
  const formContexts = () => [...topics.querySelectorAll("[data-context]")].map(x => x.value.trim())
  const inferVisualContext = item => {
    const topic=String(item.topic||""),text=`${topic} ${item.script||""}`.normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase()
    let style="Estilo cinematográfico por defecto: recreación visual llamativa, composición deliberada, luz motivada y color expresivo, sin aspecto de foto genérica de stock."
    if(/\b(dibujos animados|cartoon|caricatura|animacion|animated)\b/.test(text))style="Estilo visual solicitado: animación 2D de alta calidad, personajes y fondos claramente ilustrados, siluetas legibles, color y movimiento expresivos; nunca fotorealista."
    else if(/\banime\b/.test(text))style="Estilo visual solicitado: anime cinematográfico, personajes ilustrados, composición dinámica y paleta deliberada; nunca fotorealista."
    else if(/\b(acuarela|watercolor)\b/.test(text))style="Estilo visual solicitado: ilustración y animación en acuarela, textura de papel y pigmento visibles, movimiento fluido sin aspecto fotográfico."
    else if(/\bstop[ -]?motion\b/.test(text))style="Estilo visual solicitado: animación stop-motion artesanal, materiales y texturas físicas visibles, movimientos cuadro a cuadro."
    else if(/\b(fotorealista|fotorealismo|photorealistic|realista)\b/.test(text))style="Estilo visual solicitado: recreación cinematográfica fotorealista."
    const audience=/\b(ninos|infantil|primaria|elementary|kids|children)\b/.test(text)?"Audiencia infantil/primaria: imágenes claras, lectura inmediata y emoción apropiada para su edad; no simplifiques ni alteres los hechos.":""
    if(/\b(adolf\s+hitler|hitler)\b/.test(text))return `${style} Biografía histórica educativa y neutral de Adolf Hitler. Mantén a Adolf Hitler como el protagonista identificable donde el guion lo representa; no lo sustituyas por un hombre genérico ni por Goebbels. Alemania y Europa entre 1889 y 1945; adapta edad, vestuario, arquitectura y objetos a cada año narrado. Usa banderas solo cuando correspondan exactamente al lugar y periodo; no inventes insignias. En discursos, muestra a Hitler hablando frente a su audiencia. Sin glorificación ni propaganda. ${audience}`
    if(/\b(joseph\s+goebbels|goebbels)\b/.test(text))return `${style} Biografía histórica educativa y neutral de Joseph Goebbels. Conserva a Joseph Goebbels como protagonista identificable donde corresponde; no lo sustituyas por Hitler ni por un hombre genérico. Alemania entre 1897 y 1945; adapta edad, vestuario, arquitectura y objetos al año de cada escena. Usa banderas solo si corresponden a ese lugar y periodo. En discursos, muéstralo hablando frente a su audiencia. Sin glorificación ni propaganda. ${audience}`
    return `${style} ${audience} Dirección visual para el tema: ${topic}. Respeta el estilo y la audiencia que pida la idea. Representa cada fragmento del guion de forma literal y específica, con el sujeto, objeto y acción correctos. Conserva personajes, objetos, vestuario, lugar, época, paleta y luz entre escenas. No sustituyas nombres u objetos centrales por equivalentes genéricos; no inventes eventos, marcas, patrocinadores, letreros ni banderas. Cada clip debe tener una acción clara, una composición cinematográfica y un movimiento de cámara realizable.`
  }
  const sceneGenerationPrompt=(item,plan,label,direction)=>[
    item.visualContext||inferVisualContext(item),
    plan.narration_excerpt?`Exact narration moment: ${plan.narration_excerpt}`:"",
    plan.visual_period?`Historical period / setting: ${plan.visual_period}`:"",
    plan.visual_purpose?`What this scene must communicate: ${plan.visual_purpose}`:"",
    `${label}: ${direction||""}`,
    label==="Static first-frame composition"?"IMAGE FRAME RULE: Create exactly ONE single, continuous, full-bleed vertical 9:16 still image for this scene. Show one moment and one composition only. Never make a storyboard, contact sheet, triptych, collage, grid, comic, split screen, inset, border, or multiple panels. The scene must fill the entire canvas edge to edge.":"",
  ].filter(Boolean).join("\n\n")
  const singleVideoPrompt=(item,plan,direction)=>sceneGenerationPrompt(item,plan,"Single-take movement and camera direction",direction).replace(/\s+/g," ").trim()
  const singleFrameNegativePrompt="collage, storyboard, contact sheet, triptych, comic strip, multiple panels, split screen, grid layout, inset image, picture-in-picture, borders, frames, multiple scenes in one image, duplicate subject, side-by-side images, stacked images, filmstrip"
  const renderTopics = (values, contexts=[]) => {
    const n = Number(count.value)
    topics.innerHTML = Array.from({length:n}, (_,i) => `<label class="multi-shorts-topic"><span>TEMA ${String(i+1).padStart(2,"0")}</span><textarea maxlength="500" data-topic="${i}" placeholder="Ejemplo: biografía de una figura histórica" required>${esc(values?.[i] || "")}</textarea><span>CONTEXTO VISUAL · OPCIONAL</span><input data-context="${i}" maxlength="1200" placeholder="Personaje, época, país, vestuario y detalles que deben mantenerse" value="${esc(contexts?.[i] || "")}"></label>`).join("")
    topics.querySelectorAll("textarea").forEach((box, i) => box.addEventListener("input", () => { updateEstimate(); if (state?.status !== "running") saveDraft() }))
    topics.querySelectorAll("[data-context]").forEach(box => box.addEventListener("input", () => { if (state?.status !== "running") saveDraft() }))
    updateEstimate()
  }
  const estimateClips = () => Math.ceil(Number(duration.value) / 10)
  const updateEstimate = () => {
    const n=Number(count.value), clips=estimateClips(), per=1+6*clips
    id("cost").textContent = `Estimado inicial: ~${n*per} Fotons · ${n} voces + hasta ${n*clips} imágenes y clips. El total final depende de la duración medida de cada narración.`
  }
  const saveDraft = () => {
    if (!state || state.status !== "running") {
      const old=state
      state={...(old||{}), status:old?.status||"draft", duration:Number(duration.value), settings:currentSettings(), topics:formTopics(), contexts:formContexts(),voiceReferenceId,voiceName:voiceReferenceName}
      save()
    }
  }
  const setItem = (item, stage, progress, message) => {
    item.stage=stage; item.progress=progress ?? item.progress ?? 0; item.message=message || stage
    state.currentTopic=item.index; save(); renderQueue()
  }
  const refreshHardwareMetrics = async () => {
    if (metricsBusy) return
    metricsBusy = true
    try {
      const response = await fetch("/api/system", {cache:"no-store", credentials:"same-origin"})
      if (!response.ok) throw new Error("Métricas no disponibles")
      const d = await response.json()
      const gpu = d.gpu_active === false ? null : Math.max(0, Math.min(100, Number(d.gpu_percent)||0))
      const vram = d.gpu_active === false ? null : (Number(d.vram_total_gb)||0) > 0 ? Math.max(0, Math.min(100, 100*(Number(d.vram_used_gb)||0)/Number(d.vram_total_gb))) : 0
      const setMetric = (name, value, percent) => {
        const valueNode=id(`metric-${name}`), bar=id(`metric-${name}-bar`)
        valueNode.textContent=value
        bar.style.width=`${Math.max(0,Math.min(100,Number(percent)||0))}%`
      }
      setMetric("gpu",gpu===null?"Sin señal":`${Math.round(gpu)}%`,gpu||0)
      setMetric("vram",gpu===null?"Sin señal":`${Number(d.vram_used_gb||0).toFixed(1)} / ${Number(d.vram_total_gb||0).toFixed(1)} GB`,vram||0)
      setMetric("cpu",`${Math.round(Number(d.cpu_percent)||0)}%`,d.cpu_percent)
      setMetric("ram",`${Number(d.ram_used_gb||0).toFixed(1)} / ${Number(d.ram_total_gb||0).toFixed(1)} GB`,d.ram_percent)
      id("metrics-status").textContent=`Actualizado ${new Date().toLocaleTimeString([], {hour:"2-digit",minute:"2-digit",second:"2-digit"})}`
    } catch (_) {
      id("metrics-status").textContent="No se pudieron actualizar las métricas. Reintentando…"
    } finally { metricsBusy=false }
  }
  setInterval(()=>{if((state?.status==="running"||state?.items?.some(item=>item.regenerationBusy))&&document.visibilityState==="visible")void refreshHardwareMetrics()},2000)
  const renderQueue = () => {
    if (!state) { queuePanel.classList.add("hidden"); return }
    const items=state.items||[]
    queuePanel.classList.remove("hidden")
    renderSettingsSummary(state.settings || currentSettings())
    const lockSettings=state.status==="running"
    for(const control of [videoModel,loraSelect,loraStrength,resolutionSelect,rtxSelect,id("lora-file"),id("lora-save")])if(control)control.disabled=lockSettings||settingsBusy
    const finished=items.filter(x=>["completed","failed"].includes(x.status)).length
    const current=items.find(x=>["running","awaiting_approval"].includes(x.status))
    if(current&&!userSelectedTab)selectedTab=current.index
    selectedTab=Math.min(Math.max(0,selectedTab),Math.max(0,items.length-1))
    const percent=items.length?Math.round((finished+(current?Math.max(0,Math.min(100,current.progress||0))/100:0))*100/items.length):0
    const regenerating=items.find(item=>item.regenerationBusy)
    id("overall").textContent=state.status==="running"?`Short ${Math.min((state.currentTopic||0)+1,items.length)} de ${items.length} · ${current?.message||"Procesando cola automáticamente…"}`:regenerating?`Short ${regenerating.index+1} de ${items.length} · ${regenerating.message||"Regenerando recurso…"}`:state.status==="awaiting_approval"?`Short ${Math.min((state.currentTopic||0)+1,items.length)} de ${items.length} · ensamblado automático pendiente`:state.status==="completed"?`${finished} Shorts procesados.`:state.status==="blocked"?state.message||"Cola detenida por un bloqueo.":state.status==="paused"?state.message||"Cola pausada.":state.status==="partial"?`${finished} de ${items.length} procesados; algunos fallaron.`:"Cola preparada."
    id("overall-percent").textContent=`${percent}%`; id("progress-fill").style.width=`${percent}%`
    queueList.innerHTML=items.map(item=>`<article class="multi-shorts-queue-item"><div><b>SHORT ${String(item.index+1).padStart(2,"0")} · voz clonada</b><p>${esc(item.topic)}</p></div><div class="multi-shorts-item-status ${esc(item.status)}"><strong>${esc(item.message||item.status||"Pendiente")}</strong><i><em style="width:${Math.max(0,Math.min(100,item.progress||0))}%"></em></i>${item.error?`<small>${esc(item.error)}</small>`:""}</div></article>`).join("")
    tabs.innerHTML=items.map(item=>`<button type="button" role="tab" aria-selected="${item.index===selectedTab}" class="multi-shorts-tab ${esc(item.status||"pending")} ${item.index===selectedTab?"active":""}" data-short-tab="${item.index}"><span>SHORT ${String(item.index+1).padStart(2,"0")}</span><small>${esc(item.genderLabel||item.status||"En espera")}</small></button>`).join("")
    renderWorkspace(items[selectedTab])
    renderResults()
  }
  const renderWorkspace = item => {
    if(!item){workspace.replaceChildren();workspaceSignature="";return}
    const key=`${item.index}:${item.topic}:${item.plans?.length||0}`
    if(key!==workspaceSignature){
      const scenes=(item.plans||[]).map((plan,index)=>`<article class="multi-shorts-scene" data-scene="${index}"><div class="multi-shorts-scene-head"><b>ESCENA ${String(index+1).padStart(2,"0")} / ${item.plans.length}</b><span>${Number(plan.duration_seconds||10).toFixed(1)} s</span></div><small class="multi-shorts-scene-beat" data-story-beat></small><div class="multi-shorts-scene-media"><div class="multi-shorts-scene-image" data-image-stage><span>Imagen pendiente</span></div><div class="multi-shorts-scene-video" data-video-stage><span>Clip pendiente</span></div></div><div class="multi-shorts-scene-prompts"><div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px;"><label style="padding:5px 9px;border-radius:7px;cursor:pointer;font-size:11px;border:1px solid var(--line);background:var(--panel2);">📎 Referencia (Image 1)<input type="file" accept="image/*" class="hidden" data-ref-input="${index}"></label><small class="muted" data-ref-label></small><button type="button" class="hidden" data-action="clear-ref" data-index="${index}" style="padding:3px 7px;font-size:11px;border-radius:6px;border:1px solid var(--line);background:var(--panel2);color:var(--text);cursor:pointer;">✕ Quitar</button></div><label>Prompt de imagen · 9:16 · editable<textarea data-edit-image-prompt="${index}" rows="4"></textarea></label><button type="button" class="primary" data-action="regenerate-image" data-index="${index}">Regenerar imagen ↻</button><small class="multi-shorts-image-status">Pendiente</small><label>Prompt de movimiento del clip · editable<textarea data-edit-video-prompt="${index}" rows="4"></textarea></label><button type="button" class="primary" data-action="regenerate-clip" data-index="${index}">Regenerar clip ↻</button><small class="multi-shorts-clip-status">Pendiente</small></div></article>`).join("")
      workspace.innerHTML=`<section class="multi-shorts-short-detail"><header><div><p class="eyebrow" data-detail-kicker></p><h3 data-detail-topic></h3></div><b class="multi-shorts-detail-status"></b></header><label class="multi-shorts-detail-field">Tema desarrollado<textarea readonly rows="7" data-developed-script></textarea></label><label class="multi-shorts-detail-field">Contexto visual para mantener identidad, época y país<textarea data-edit-context rows="3" placeholder="Personaje, época, país, vestuario, símbolos correctos y comportamiento de cada escena. En discursos, indica cómo debe aparecer hablando."></textarea></label><div class="multi-shorts-voice-detail"><div><b data-voice-title>Voz clonada · OmniVoice</b><span data-voice-duration>Audio pendiente</span></div><div data-voice-stage>La muestra se procesa con el clonador OmniVoice local.</div></div><div class="multi-shorts-scene-grid">${scenes||`<p class="muted">Las tarjetas de escena aparecerán cuando se mida la voz y se generen los prompts.</p>`}</div><div class="multi-shorts-assembly-approval" data-assembly-approval hidden><p>Clips listos. Ensamblando el Short automáticamente…</p><small>La cola continuará con el siguiente tema al terminar.</small></div><div class="multi-shorts-final-preview" data-final-preview hidden><b>Video final</b><p class="multi-shorts-stale-warning" data-final-warning hidden></p><video controls playsinline preload="metadata" data-final-video></video><a class="primary" data-final-download download>Descargar Short ↗</a></div></section>`
      workspaceSignature=key
    }
    const setIfChanged=(node,value)=>{if(node&&node.value!==value&&document.activeElement!==node)node.value=value}
    workspace.querySelector("[data-detail-kicker]").textContent=`SHORT ${String(item.index+1).padStart(2,"0")} · voz clonada`
    workspace.querySelector("[data-detail-topic]").textContent=item.topic||""
    workspace.querySelector(".multi-shorts-detail-status").textContent=item.message||item.status||"En espera"
    setIfChanged(workspace.querySelector("[data-developed-script]"),item.script||"")
    setIfChanged(workspace.querySelector("[data-edit-context]"),item.visualContext||"")
    workspace.querySelector("[data-voice-title]").textContent=`Voz clonada · OmniVoice`
    workspace.querySelector("[data-voice-duration]").textContent=item.audioDuration?`${Number(item.audioDuration).toFixed(1)} s medidos`:"Audio pendiente"
    const voiceStage=workspace.querySelector("[data-voice-stage]")
    if(item.audioUrl){if(voiceStage.dataset.src!==item.audioUrl){voiceStage.innerHTML=`<audio controls preload="metadata" src="${esc(item.audioUrl)}"></audio>`;voiceStage.dataset.src=item.audioUrl}}
    else if(voiceStage.dataset.src){voiceStage.textContent="La muestra se procesa con el clonador OmniVoice local.";delete voiceStage.dataset.src}
    const clips=item.videoState?.clip_statuses||[]
    workspace.querySelectorAll(".multi-shorts-scene").forEach((card,index)=>{
      const plan=item.plans?.[index]||{},clip=clips[index]||{}
      const storyBeat=card.querySelector("[data-story-beat]")
      storyBeat.textContent=plan.narration_excerpt?`GUION · ${plan.narration_excerpt}${plan.visual_purpose?` — ${plan.visual_purpose}`:""}`:""
      storyBeat.hidden=!storyBeat.textContent
      const image=plan.image_url||"",imageStage=card.querySelector("[data-image-stage]")
      if(imageStage.dataset.src!==image){imageStage.innerHTML=image?`<img loading="lazy" src="${esc(image)}" alt="Imagen del Short ${item.index+1}, escena ${index+1}">`:`<span>${plan.imageStatus==="running"?"Generando imagen…":plan.imageStatus==="paused"?"Imagen pausada · reanuda la cola":"Imagen pendiente"}</span>`;imageStage.dataset.src=image}
      const video=plan.clip_url||clip.output_url||"",videoStage=card.querySelector("[data-video-stage]")
      if(videoStage.dataset.src!==video){videoStage.innerHTML=video?`<video controls playsinline preload="none" src="${esc(video)}"></video>`:`<span>${clip.status==="running"?clip.message||"Generando clip…":clip.status==="failed"?clip.error||"Clip fallido":"Clip pendiente"}</span>`;videoStage.dataset.src=video}
      setIfChanged(card.querySelector("[data-edit-image-prompt]"),plan.image_prompt||plan.prompt||"")
      setIfChanged(card.querySelector("[data-edit-video-prompt]"),plan.video_prompt||"")
      const refLbl=card.querySelector("[data-ref-label]"),refClear=card.querySelector('[data-action="clear-ref"]')
      if(refLbl)refLbl.textContent=plan.reference_image_path?`Usando: ${plan.reference_image_name||"Image 1"}`:"Opcional: foto real"
      if(refClear)refClear.classList.toggle("hidden",!plan.reference_image_path)
      const imageStatus=card.querySelector(".multi-shorts-image-status"),clipStatus=card.querySelector(".multi-shorts-clip-status")
      imageStatus.textContent=plan.image_stale?"Prompt modificado · regenera la imagen":plan.image_url?"Imagen lista":plan.imageStatus==="paused"?"Pausada · reanuda la cola":plan.imageJobId?`${plan.imageStatus==="failed"?"Falló":plan.imageStatus==="running"?"Generando imagen":"Pendiente de reanudar"}${plan.imageProgress?` · ${Math.round(plan.imageProgress)}%`:""}`:"Pendiente"
      clipStatus.textContent=plan.clip_stale?"Clip anterior · regenera para usar esta imagen":clip.status==="completed"?"Clip listo":clip.status==="running"?clip.message||"Generando clip…":clip.status==="failed"?clip.error||"Clip fallido":"Pendiente"
      const canRegenerate=["completed","awaiting_approval"].includes(item.status)&&state.status!=="running"
      const busy=item.regenerationBusy&&Number(item.regenerationIndex)===index
      const imageButton=card.querySelector('[data-action="regenerate-image"]'),clipButton=card.querySelector('[data-action="regenerate-clip"]')
      imageButton.disabled=!canRegenerate||busy;imageButton.textContent=busy&&item.regenerationType==="image"?"Generando imagen…":"Regenerar imagen ↻"
      clipButton.disabled=!canRegenerate||busy||!plan.image_path||!item.videoJobId;clipButton.textContent=busy&&item.regenerationType==="clip"?"Generando clip…":"Regenerar clip ↻"
    })
    const approvalPanel=workspace.querySelector("[data-assembly-approval]")
    approvalPanel.hidden=!item.assemblyBusy&&item.status!=="awaiting_approval"
    approvalPanel.querySelector("p").textContent=item.assemblyBusy?"Ensamblando el Short automáticamente…":"Clips listos. La cola continuará el ensamblado automáticamente."
    const finalPanel=workspace.querySelector("[data-final-preview]"),finalVideo=workspace.querySelector("[data-final-video]"),download=workspace.querySelector("[data-final-download]"),warning=workspace.querySelector("[data-final-warning]")
    finalPanel.hidden=!item.outputUrl
    if(item.outputUrl){if(finalVideo.dataset.src!==item.outputUrl){finalVideo.src=item.outputUrl;finalVideo.dataset.src=item.outputUrl}download.href=item.outputUrl;download.download=`multishort-${String(item.index+1).padStart(2,"0")}.mp4`;warning.hidden=!item.outputStale;warning.textContent=item.outputStale?"El final conserva una escena anterior. Regenera los clips marcados para actualizarlo.":""}
  }
  const renderResults = () => {
    const done=(state?.items||[]).filter(x=>x.outputUrl)
    if(!done.length){results.classList.add("hidden");resultGrid.replaceChildren();return}
    results.classList.remove("hidden")
    const wanted=new Set(done.map(item=>String(item.index)))
    resultGrid.querySelectorAll("[data-result-index]").forEach(card=>{if(!wanted.has(card.dataset.resultIndex))card.remove()})
    done.forEach(item=>{
      const index=String(item.index),url=String(item.outputUrl),existing=resultGrid.querySelector(`[data-result-index="${index}"]`)
      if(existing&&existing.dataset.outputUrl===url)return
      const card=document.createElement("article")
      card.className="panel multi-shorts-result";card.dataset.resultIndex=index;card.dataset.outputUrl=url
      card.innerHTML=`<div class="multi-shorts-result-head"><b>SHORT ${String(item.index+1).padStart(2,"0")}</b><span>${esc(item.genderLabel||"")} · ${esc(item.durationText||"")}</span></div><p>${esc(item.topic)}</p>${item.outputStale?'<small class="multi-shorts-stale-warning">Final con escenas pendientes de actualizar.</small>':""}<video controls playsinline preload="none" src="${esc(url)}"></video><a class="primary multi-shorts-download" href="${esc(url)}" download="multishort-${String(item.index+1).padStart(2,"0")}.mp4">Descargar Short ↗</a>`
      if(existing)existing.replaceWith(card);else resultGrid.appendChild(card)
    })
  }
  const updateStatus = text => { status.textContent=text }
  const ensureVideoBackendReady=async()=>{
    const health=await request("/api/health",{cache:"no-store"})
    if(!(health.engine_ready??health.maestro_ready))throw new Error("Feyman Engine no está respondiendo. La cola no inició; espera a que el motor local esté disponible.")
  }
  const poll = async (url, terminal, onUpdate) => {
    let transientFailures=0
    while (true) {
      if(stopRequested)throw Object.assign(new Error(resetRequested?"Cola reiniciada por el usuario.":"Cola detenida por el usuario."),{cancelled:true})
      let result
      try {
        result=await request(url)
        transientFailures=0
      } catch(error) {
        const message=String(error?.message||"").toLowerCase()
        const transient=(!error.status&&/failed to fetch|networkerror|connection reset|load failed|fetch failed/.test(message))||[502,503,504].includes(error.status)
        if(!transient||++transientFailures>30)throw error
        updateStatus(`Conexión temporal con FeymanField; reintentando (${transientFailures}/30)…`)
        await new Promise(resolve=>setTimeout(resolve,Math.min(5000,750*transientFailures)))
        continue
      }
      if(stopRequested)throw Object.assign(new Error(resetRequested?"Cola reiniciada por el usuario.":"Cola detenida por el usuario."),{cancelled:true})
      if (onUpdate) onUpdate(result)
      if (terminal.includes(result.status)) return result
      await new Promise(resolve=>setTimeout(resolve,1500))
    }
  }
  const activeItem=()=>state?.items?.[selectedTab]
  const updateEditedState=(event)=>{
    const item=activeItem();if(!item)return
    const index=Number(event.target.dataset.editImagePrompt??event.target.dataset.editVideoPrompt)
    if(event.target.hasAttribute("data-edit-context")){item.visualContext=event.target.value;for(const plan of item.plans||[]){plan.image_stale=true;plan.clip_stale=true}}
    else if(item.plans?.[index]){
      if(event.target.hasAttribute("data-edit-image-prompt")){item.plans[index].image_prompt=event.target.value;item.plans[index].image_stale=true;item.plans[index].clip_stale=Boolean(item.plans[index].clip_url||item.videoState?.clip_statuses?.[index]?.output_url)}
      if(event.target.hasAttribute("data-edit-video-prompt")){item.plans[index].video_prompt=event.target.value;item.plans[index].clip_stale=true}
    }
    save()
    if(item.status==="awaiting_approval")renderQueue()
  }
  const regenerateImage=async index=>{
    const item=activeItem(),plan=item?.plans?.[index]
    if(!item||!plan||!["completed","awaiting_approval"].includes(item.status)||state.status==="running"){updateStatus("Espera a que termine toda la cola antes de regenerar recursos.");return}
    const button=workspace.querySelector(`[data-action="regenerate-image"][data-index="${index}"]`),prompt=plan.image_prompt||plan.prompt||""
    if(!prompt.trim()){updateStatus("Escribe un prompt para esta imagen.");return}
    button.disabled=true;button.blur();item.regenerationBusy=true;item.regenerationType="image";item.regenerationIndex=index;plan.imageStatus="queued";item.message=`Regenerando imagen ${index+1}/${item.plans.length}…`;updateStatus(item.message);renderQueue()
    try{
      const refPath=plan.reference_image_path||""
      const refModel=plan.reference_model||"maestro:krea2_turbo_edit"
      const basePrompt=refPath&&!/\bimage\s*1\b|imagen de referencia/i.test(prompt)?`${prompt.trim()}. The main object/weapon in the scene MUST be the exact one shown in Image 1, preserving the exact silhouette, proportions and details of Image 1.`:prompt.trim()
      const fullPrompt=sceneGenerationPrompt(item,plan,"Static first-frame composition",basePrompt)
      const job=await request("/api/generations",{method:"POST",body:JSON.stringify({prompt:fullPrompt,negative_prompt:refPath&&refModel==="maestro:krea2_turbo_edit"?"":singleFrameNegativePrompt,model_id:refPath?refModel:"maestro:qwen_image_21_7B_turbo",kind:"image",mode:refPath?"Image2Image":"Text2Image",ratio:"9:16",resolution:"720p",duration:5,references:refPath?[refPath]:[]})})
      plan.imageJobId=job.id;save()
      const result=await poll(`/api/generations/${job.id}`,["completed","error"],r=>{plan.imageStatus=r.status;plan.imageProgress=Number(r.progress)||0;item.message=`Regenerando imagen ${index+1}/${item.plans.length} · ${Math.round(r.progress||0)}%`;setItem(item,"image-regeneration",item.progress,item.message)})
      if(result.status!=="completed"||!result.output_files?.length)throw new Error(result.error||"No se generó la imagen.")
      const oldClip=item.videoState?.clip_statuses?.[index]?.output_url||plan.clip_url
      plan.image_path=result.output_files[0];plan.image_url=result.output_url||"";plan.imageStatus="completed";plan.image_stale=false
      if(oldClip){plan.clip_url=oldClip;plan.clip_stale=true}
      item.outputStale=(item.plans||[]).some(x=>x.clip_stale)
      item.message=`Imagen ${index+1} regenerada. Revisa la tarjeta y vuelve a generar su clip si te gusta.`;save();renderQueue()
    }catch(error){plan.imageStatus="failed";item.message=error.message;updateStatus(`No se pudo regenerar la imagen: ${error.message}`);save();renderQueue()}
    finally{item.regenerationBusy=false;item.regenerationType="";item.regenerationIndex=-1;button.disabled=false;save();renderQueue()}
  }
  const assembleShortAutomatically=async item=>{
    if(!item?.videoJobId)throw new Error("No se encontró la operación de video para ensamblar automáticamente.")
    item.assemblyBusy=true;item.status="awaiting_approval";item.message="Clips listos; ensamblando el Short automáticamente…";save();renderQueue();updateStatus(item.message)
    try{
      await request(`/api/youtube/shorts/video/${item.videoJobId}/assemble`,{method:"POST",body:JSON.stringify({review_image_paths:item.plans.map(plan=>plan.image_path)})})
      const result=await poll(`/api/youtube/shorts/video/${item.videoJobId}`,["completed","failed"],r=>{item.videoState=r;item.message=r.message||"Ensamblando el Short automáticamente…";save();renderQueue()})
      if(result.status!=="completed"||!result.output_url)throw new Error(result.error||"No se pudo ensamblar el Short automáticamente.")
      item.outputUrl=result.output_url;item.videoState=result;item.durationText=`${(Number(item.audioDuration)||Number(result.duration)||0).toFixed(1)} s`;item.status="completed";item.progress=100;item.message="Short ensamblado automáticamente y listo para descargar.";item.error="";save();renderQueue();updateStatus(item.message)
      return result
    }catch(error){item.error=error.message;item.message=`Falló el ensamblado automático: ${error.message}`;save();renderQueue();updateStatus(item.message);throw error}
    finally{item.assemblyBusy=false;save();renderQueue()}
  }
  const regenerateClip=async index=>{
    const item=activeItem(),plan=item?.plans?.[index]
    if(!item||!plan||!["completed","awaiting_approval"].includes(item.status)||state.status==="running"){updateStatus("Espera a que termine toda la cola antes de regenerar recursos.");return}
    if(!plan.image_path||!item.videoJobId){updateStatus("Primero genera la imagen y el video de este Short.");return}
    const button=workspace.querySelector(`[data-action="regenerate-clip"][data-index="${index}"]`)
    button.disabled=true;button.blur();item.regenerationBusy=true;item.regenerationType="clip";item.regenerationIndex=index;item.message=`Regenerando clip ${index+1}/${item.plans.length} con H3…`;updateStatus(item.message);renderQueue()
    try{
      const started=await request("/api/youtube/shorts/clip/regenerate",{method:"POST",body:JSON.stringify({video_operation_id:item.videoJobId,clip_index:index,image_path:plan.image_path,video_prompt:singleVideoPrompt(item,plan,plan.video_prompt||""),duration:Number(plan.duration_seconds||10)})})
      plan.clipRegenOperationId=started.operation_id;save()
      const result=await poll(`/api/youtube/shorts/video/${started.operation_id}`,["completed","failed"],r=>{plan.clipRegenState=r;item.message=r.message||`Regenerando clip ${index+1}…`;setItem(item,"clip-regeneration",item.progress,item.message)})
      if(result.status!=="completed"||!result.clip_url)throw new Error(result.error||"No se pudo regenerar el clip.")
      plan.clip_url=`${result.clip_url}?v=${Date.now()}`;plan.clip_stale=false;plan.image_stale=false
      if(result.final_output_url)item.outputUrl=`${result.final_output_url}${result.final_output_url.includes("?")?"&":"?"}v=${Date.now()}`
      item.outputStale=(item.plans||[]).some(x=>x.clip_stale);item.status=item.videoState?.status==="awaiting_approval"?"awaiting_approval":item.status;item.message=result.final_output_url?`Clip ${index+1} regenerado y video final actualizado.`:`Clip ${index+1} regenerado. Revisa los cambios antes de aceptar el ensamblado.`;save();renderQueue()
    }catch(error){item.message=error.message;updateStatus(`No se pudo regenerar el clip: ${error.message}`);save();renderQueue()}
    finally{item.regenerationBusy=false;item.regenerationType="";item.regenerationIndex=-1;button.disabled=false;save();renderQueue()}
  }
  tabs.addEventListener("click",event=>{const button=event.target.closest("[data-short-tab]");if(!button)return;selectedTab=Number(button.dataset.shortTab);userSelectedTab=true;workspaceSignature="";renderQueue()})
  workspace.addEventListener("input",updateEditedState)
  workspace.addEventListener("click",event=>{const button=event.target.closest("[data-action]");if(!button)return;const index=Number(button.dataset.index);if(button.dataset.action==="regenerate-image")void regenerateImage(index);if(button.dataset.action==="regenerate-clip")void regenerateClip(index);if(button.dataset.action==="clear-ref"){const item=activeItem(),plan=item?.plans?.[index];if(!plan)return;delete plan.reference_image_path;delete plan.reference_image_name;save();renderQueue()}})
  workspace.addEventListener("change",async event=>{const input=event.target.closest("[data-ref-input]");if(!input)return;const index=Number(input.dataset.refInput),file=input.files?.[0],item=activeItem(),plan=item?.plans?.[index];if(!file||!plan)return;const card=input.closest(".multi-shorts-scene"),lbl=card?.querySelector("[data-ref-label]");if(lbl)lbl.textContent="Subiendo…";try{const form=new FormData();form.append("file",file,file.name);const res=await fetch("/api/uploads",{method:"POST",body:form,credentials:"same-origin"});const up=await res.json();if(!res.ok)throw new Error(up.detail||"Error subiendo referencia.");plan.reference_image_path=up.path;plan.reference_image_name=file.name;const cur=String(plan.image_prompt||plan.prompt||"").trim();if(!/\bimage\s*1\b|imagen de referencia/i.test(cur))plan.image_prompt=`Using the exact subject, shape, proportions and details from Image 1, ${cur}`;save();renderQueue()}catch(e){if(lbl)lbl.textContent=e.message}})
  const processItem = async item => {
    item.status="running"; item.progress=2; item.message="Desarrollando el tema…"; renderQueue(); save()
    const targetSeconds=Math.max(60,Math.min(115,Number(state.duration)||90))
    const wordCount=text=>String(text||"").trim().split(/\s+/).filter(Boolean).length
    const extractSpokenScript=raw=>{
      let text=String(raw||"").trim()
      if(!text)return ""
      text=text.replace(/^```(?:json)?\s*/i,"").replace(/\s*```$/,"").trim()
      if(text.startsWith("{")){
        try{
          const parsed=JSON.parse(text)
          const inner=parsed?.script||parsed?.narration||parsed?.developed||parsed?.text
          if(typeof inner==="string"&&inner.trim())return inner.trim()
        }catch(_){
          const m=text.match(/"(?:script|narration|developed|text)"\s*:\s*"((?:\\.|[^"\\])*)"/)
          if(m){try{return JSON.parse(`"${m[1]}"`).trim()}catch(__){return m[1].replace(/\\n/g," ").replace(/\\"/g,'"').trim()}}
        }
      }
      return text
    }
    if(item.script)item.script=extractSpokenScript(item.script)
    let voiceWps=Number(state.voiceWps)||3.15
    if(state.voiceReferenceId && (!state.voicePaceRef || state.voicePaceRef!==state.voiceReferenceId)){
      setItem(item,"writing",3,"Midiendo el ritmo natural (ppm) de la muestra de voz…")
      try{
        const pace=await request("/api/youtube/shorts/voice-pace",{method:"POST",body:JSON.stringify({voice_reference_id:state.voiceReferenceId})})
        if(Number(pace.spoken_wps)>0){voiceWps=Number(pace.spoken_wps);state.voiceWps=voiceWps;state.voiceWpm=Number(pace.wpm)||Math.round(voiceWps*60);state.voicePaceRef=state.voiceReferenceId;save()}
      }catch(_){}
    }
    const targetWords=Math.round(targetSeconds*voiceWps)
    const minWords=Math.max(120,Math.round(targetWords*0.90))
    const maxWords=Math.round(targetWords*1.12)
    if (!item.script || wordCount(item.script)<minWords || wordCount(item.script)>maxWords) {
      setItem(item,"writing",5,`Desarrollando guion calibrado a ${targetSeconds} s (~${Math.round(voiceWps*60)} ppm · ${minWords}–${maxWords} palabras)`)
      const oldScript=String(item.script||"").trim()
      let plan=await request("/api/youtube/shorts/plan",{method:"POST",body:JSON.stringify(oldScript?{idea:item.topic,adjust_script:oldScript,duration:targetSeconds,long_form:false,voice_reference_id:state.voiceReferenceId||"",spoken_wps:voiceWps}:{idea:item.topic,duration:targetSeconds,long_form:false,voice_reference_id:state.voiceReferenceId||"",spoken_wps:voiceWps})})
      let script=extractSpokenScript(plan.developed)
      for(let attempt=0;attempt<2&&(wordCount(script)<minWords||wordCount(script)>maxWords);attempt++){
        setItem(item,"writing",5,`Calibrando guion a ${targetSeconds} s (intento ${attempt+2}/3)`)
        plan=await request("/api/youtube/shorts/plan",{method:"POST",body:JSON.stringify({idea:item.topic,adjust_script:script||item.topic,duration:targetSeconds,long_form:false,voice_reference_id:state.voiceReferenceId||"",spoken_wps:voiceWps})})
        script=extractSpokenScript(plan.developed)
      }
      if(!script)throw new Error("El planificador no devolvió un guion.")
      const hardMinWords=Math.max(80,Math.round(targetWords*0.65))
      if(wordCount(script)<hardMinWords)throw new Error(`El guion quedó demasiado corto (${wordCount(script)} palabras; mínimo ${hardMinWords} para ${targetSeconds} s).`)
      const changed=script!==item.script
      item.script=script
      if(changed){
        item.audioPath="";item.audioUrl="";item.audioDuration=0;item.cloneVoiceJobId=""
        item.plans=[];item.videoJobId="";item.videoState=null;item.outputUrl="";item.durationText=""
      }
      save()
    }
    if(!item.visualContext)item.visualContext=inferVisualContext(item)
    item.genderLabel="voz clonada"
    if (!item.audioPath) {
      if(!state.voiceReferenceId)throw new Error("Sube primero la muestra de voz que quieres clonar.")
      let voiceJob
      if(item.cloneVoiceJobId)voiceJob=await poll(`/api/audio/jobs/${item.cloneVoiceJobId}`,["completed","failed"],r=>setItem(item,"voice",12+Math.round((r.progress||0)*.18),r.message||"Clonando la voz con OmniVoice local"))
      else{
        setItem(item,"voice",12,`Clonando voz con OmniVoice local (objetivo ${targetSeconds} s)`)
        const started=await request("/api/audio/synthesize",{method:"POST",body:JSON.stringify({text:item.script,voice_type:"clone",reference_id:state.voiceReferenceId,model_id:"omnivoice",language:"Spanish",spell_dates:true,target_duration:targetSeconds})})
        item.cloneVoiceJobId=started.id;save()
        voiceJob=await poll(`/api/audio/jobs/${item.cloneVoiceJobId}`,["completed","failed"],r=>setItem(item,"voice",12+Math.round((r.progress||0)*.18),r.message||"Clonando la voz con OmniVoice local"))
      }
      if(voiceJob.status!=="completed")throw new Error(voiceJob.error||"OmniVoice no pudo clonar la muestra de voz.")
      item.audioPath=voiceJob.output_path
      item.audioUrl=voiceJob.output_url
      item.audioDuration=Number(voiceJob.duration_seconds)||0
      if(!item.audioPath) throw new Error("La síntesis no devolvió la ruta de audio para sincronizar clips.")
      save()
    }
    const normalizePlanImagePrompt = (p, currentItem) => String(
      p?.image_prompt || p?.imagePrompt || p?.prompt || p?.visual_prompt || p?.video_prompt || p?.visual_purpose || p?.title || currentItem?.topic || ""
    ).trim()
    if(!item.plans?.length){
      setItem(item,"prompts",34,"Midiendo narración y creando prompts visuales")
      let promptResult=await request("/api/youtube/shorts/prompts",{method:"POST",body:JSON.stringify({script:item.script,narration_audio_path:item.audioPath,visual_context:item.visualContext,long_form:false})})
      let rawPlans=promptResult.clip_plans||[]
      if(rawPlans.some(p=>!String(p?.image_prompt||p?.imagePrompt||p?.prompt||"").trim())){
        setItem(item,"prompts",35,"Reintentando prompts visuales incompletos…")
        try{
          const retryResult=await request("/api/youtube/shorts/prompts",{method:"POST",body:JSON.stringify({script:item.script,narration_audio_path:item.audioPath,visual_context:item.visualContext,long_form:false})})
          if((retryResult.clip_plans||[]).length===rawPlans.length)promptResult=retryResult
        }catch(_){}
      }
      item.audioDuration=Number(promptResult.duration_seconds)||item.audioDuration
      item.plans=(promptResult.clip_plans||[]).map((p,i)=>{
        const resolvedImagePrompt=normalizePlanImagePrompt(p,item)
        return {...p,image_prompt:resolvedImagePrompt,index:i,image_path:""}
      })
      if(!item.plans.length) throw new Error("No se crearon prompts para la narración.")
      save()
    }
    for(let i=0;i<item.plans.length;i++){
      const plan=item.plans[i]
      if(plan.image_path) continue
      let imageJob
      if(plan.imageJobId) imageJob=await poll(`/api/generations/${plan.imageJobId}`,["completed","error"],r=>{plan.imageProgress=Number(r.progress)||0;plan.imageStatus=r.status;setItem(item,"images",38+Math.round(30*(i+Math.max(0,(r.progress||0)/100))/item.plans.length),`Generando imagen ${i+1}/${item.plans.length}`)})
      else {
        setItem(item,"images",38+Math.round(30*i/item.plans.length),`Generando imagen ${i+1}/${item.plans.length}`)
        const scenePrompt=normalizePlanImagePrompt(plan,item)
        if(!scenePrompt) throw new Error(`La escena ${i+1} no tiene prompt de imagen.`)
        plan.image_prompt=scenePrompt
        const refPath=plan.reference_image_path||""
        const refModel=plan.reference_model||"maestro:krea2_turbo_edit"
        const basePrompt=refPath&&!/\bimage\s*1\b|imagen de referencia/i.test(scenePrompt)?`${scenePrompt}. The main object/weapon in the scene MUST be the exact one shown in Image 1, preserving the exact silhouette, proportions and details of Image 1.`:scenePrompt
        const prompt=sceneGenerationPrompt(item,plan,"Static first-frame composition",basePrompt)
        const started=await request("/api/generations",{method:"POST",body:JSON.stringify({prompt,negative_prompt:refPath&&refModel==="maestro:krea2_turbo_edit"?"":singleFrameNegativePrompt,model_id:refPath?refModel:"maestro:qwen_image_21_7B_turbo",kind:"image",mode:refPath?"Image2Image":"Text2Image",ratio:"9:16",resolution:"720p",duration:5,references:refPath?[refPath]:[]})})
        plan.imageJobId=started.id; save()
        imageJob=await poll(`/api/generations/${plan.imageJobId}`,["completed","error"],r=>{plan.imageProgress=Number(r.progress)||0;plan.imageStatus=r.status;setItem(item,"images",38+Math.round(30*(i+Math.max(0,(r.progress||0)/100))/item.plans.length),`Generando imagen ${i+1}/${item.plans.length}`)})
      }
      if(imageJob.status!=="completed"||!imageJob.output_files?.length) throw new Error(imageJob.error||`No se generó la imagen ${i+1}.`)
      plan.image_path=imageJob.output_files[0]; plan.image_url=imageJob.output_url||""; save()
    }
    if(!item.videoJobId){
      setItem(item,"video",72,"Generando clips H3 para revisión")
      const clips=item.plans.map(p=>({image_path:p.image_path,video_prompt:singleVideoPrompt(item,p,p.video_prompt||p.prompt||""),duration:Number(p.duration_seconds||10)}))
      const settings=state.settings||{videoBackend:"h3",lora:"",loraStrength:1,resolution:"480p",rtx:""}
      const started=await request("/api/youtube/shorts/video",{method:"POST",body:JSON.stringify({clips,narration_audio_path:item.audioPath,duration:targetSeconds,long_form:false,defer_assembly:false,review_image_paths:item.plans.map(p=>p.image_path),video_backend:settings.videoBackend,loras:settings.lora?[{name:settings.lora,strength:Number(settings.loraStrength)||1}]:[],resolution:settings.resolution,rtx_video_super_resolution:settings.rtx})})
      item.videoJobId=started.operation_id; save()
    }
    const video=await poll(`/api/youtube/shorts/video/${item.videoJobId}`,["completed","failed","cancelled","awaiting_approval"],r=>{item.videoState=r;setItem(item,"video",74+Math.round((r.progress||0)*.25),r.message||"Generando clips y ensamblando Short")})
    item.videoState=video
    if(video.status==="cancelled"){const error=new Error("Generación cancelada.");error.cancelled=true;throw error}
    if(video.status==="awaiting_approval"){item.status="awaiting_approval";item.progress=90;item.error="";save();renderQueue();await assembleShortAutomatically(item);return}
    if(video.status!=="completed"||!video.output_url) throw new Error(video.error||"No se pudo ensamblar el Short final.")
    item.outputUrl=video.output_url
    item.videoState=video
    item.durationText=`${(Number(item.audioDuration)||Number(video.duration)||0).toFixed(1)} s`
    item.status="completed";item.progress=100;item.message="Short listo para reproducir y descargar";item.error="";save();renderQueue()
  }
  const cancelActiveWork=async item=>{
    const tasks=[]
    for(const queuedItem of state?.items||[]){
      if(queuedItem.voiceJobId)tasks.push([`/api/audio/jobs/${queuedItem.voiceJobId}/cancel`,{}])
      if(queuedItem.cloneVoiceJobId)tasks.push([`/api/audio/jobs/${queuedItem.cloneVoiceJobId}/cancel`,{}])
      for(const plan of queuedItem.plans||[])if(plan.imageJobId&&!plan.image_path)tasks.push([`/api/generations/${plan.imageJobId}/cancel`,{}])
      if(queuedItem.videoJobId)tasks.push([`/api/youtube/shorts/video/${queuedItem.videoJobId}/cancel`,{}])
      for(const plan of queuedItem.plans||[])if(plan.clipRegenOperationId)tasks.push([`/api/youtube/shorts/video/${plan.clipRegenOperationId}/cancel`,{}])
    }
    const results=await Promise.allSettled(tasks.map(([url,body])=>request(url,{method:"POST",body:JSON.stringify(body)})))
    const errors=results.filter(result=>result.status==="rejected"&&result.reason?.status!==404)
    if(errors.length)throw errors[0].reason
  }
  const stopQueue=async()=>{
    if(!running||stopRequested)return
    stopRequested=true;stopButton.disabled=true;stopButton.textContent="Deteniendo…"
    try{await cancelActiveWork(state?.items?.find(item=>item.status==="running"))}catch(error){updateStatus(`No se pudo confirmar la cancelación del trabajo actual: ${error.message}`)}
  }
  const resetQueue=async()=>{
    if(running&& !confirm("¿Reiniciar toda la cola? Se cancelarán los trabajos activos y se borrará el progreso guardado. Los archivos ya generados seguirán en Resultados/Outputs."))return
    if(!running&&state&&!confirm("¿Reiniciar toda la cola? Se borrará el progreso guardado. Los archivos ya generados seguirán en Resultados/Outputs."))return
    resetRequested=true;stopRequested=true;resetButton.disabled=true;resetButton.textContent="Cancelando y limpiando…"
    try{
      if(state){try{await cancelActiveWork()}catch(error){updateStatus(`Cancelación en curso: ${error.message}`)}}
      if(running){
        while(running)await new Promise(resolve=>setTimeout(resolve,100))
        try{await cancelActiveWork()}catch(error){updateStatus(`Cancelación en curso: ${error.message}`)}
      }
      state=null;localStorage.removeItem(key);count.value="5";duration.value="90";renderTopics([])
      queuePanel.classList.add("hidden");queueList.replaceChildren();tabs.replaceChildren();workspace.replaceChildren();resultGrid.replaceChildren();results.classList.add("hidden")
      renderedResultsSignature="";workspaceSignature="";selectedTab=0;userSelectedTab=false;start.disabled=false;start.textContent="Generar otra cola automáticamente ↗"
      updateStatus("Cola reiniciada. Escribe los temas para empezar de nuevo.")
    }finally{resetRequested=false;stopRequested=false;running=false;resetButton.disabled=false;resetButton.textContent="↻ Reiniciar todo";stopButton.classList.add("hidden")}
  }
  const MAX_PEAK_RETRIES = 6
  const isPeakDemandError = error => {
    const msg = String(error?.message || "")
    if ([429, 503, 504].includes(error?.status)) return true
    if (error?.status === 502 && /503|429|UNAVAILABLE|RESOURCE_EXHAUSTED|high demand|spikes in demand|overloaded|rate limit|try again later|temporarily unavailable|peak/i.test(msg)) return true
    return /"code"\s*:\s*(503|429)|"status"\s*:\s*"UNAVAILABLE"|"status"\s*:\s*"RESOURCE_EXHAUSTED"|high demand|spikes in demand|temporarily unavailable|overloaded|rate limit|try again later/i.test(msg)
  }
  const waitCancellable = async ms => {
    const deadline = Date.now() + ms
    while (Date.now() < deadline) {
      if (stopRequested || resetRequested) return false
      await new Promise(resolve => setTimeout(resolve, Math.min(500, deadline - Date.now())))
    }
    return !stopRequested && !resetRequested
  }
  const runQueue = async () => {
    if(running||!state)return
    if(!state.voiceReferenceId){state.status="paused";state.message="Sube la muestra de voz para clonar y reanudar la cola.";save();renderQueue();updateStatus(state.message);return}
    stopRequested=false;running=true;start.disabled=true;stopButton.classList.remove("hidden");stopButton.disabled=false;stopButton.textContent="Detener cola"
    state.status="running";state.message="Procesando cola";save();renderQueue();void refreshHardwareMetrics()
    let queueBlocked=false
    const deferredQueue=[]
    const runOne = async idx => {
      const item=state.items[idx]
      item.index=idx;state.currentTopic=idx;save()
      try {
        await processItem(item)
        return "completed"
      } catch(error){
        if(resetRequested)return "stopped"
        if(error.cancelled&&!stopRequested){stopRequested=true;item.status="cancelled";item.error="";item.message="Short cancelado.";state.status="stopped";state.message="Cola detenida para que puedas cambiar el flujo.";save();renderQueue();updateStatus(state.message);return "stopped"}
        if(stopRequested||error.cancelled){item.status="paused";item.message="En pausa; se conserva el progreso.";state.status="paused";state.message="Cola detenida. Puedes reanudarla o iniciar una nueva prueba.";save();renderQueue();return "stopped"}
        if(error.status===402||error.status===401){
          item.status="failed";item.error=error.message;item.message="Este Short falló; cola detenida.";item.progress=100
          queueBlocked=true;state.status="blocked";state.message=error.status===402?"Saldo de Fotons insuficiente; cola detenida sin iniciar más trabajos.":error.message;save();renderQueue();return "blocked"
        }
        if(/(?:maestro|feyman engine|motor).*no respondió|connection refused|urlopen error|cuda.*out of memory|out of memory|connection reset/i.test(error.message||"")){
          item.status="failed";item.error=error.message;item.progress=100
          item.message="El motor local dejó de responder; la cola se pausó para evitar fallos en los siguientes Shorts."
          queueBlocked=true;state.status="paused";state.message="La cola se pausó porque el motor local dejó de responder. Se conserva el resto de los Shorts para reanudar después de recuperar el motor."
          for(const remaining of state.items)if(!["completed","failed"].includes(remaining.status)){remaining.status="paused";remaining.message="En espera: la cola se detuvo porque el motor local no responde."}
          save();renderQueue();updateStatus(state.message);return "blocked"
        }
        if(isPeakDemandError(error)&&(item.peakRetries||0)<MAX_PEAK_RETRIES){
          item.peakRetries=(item.peakRetries||0)+1
          item.status="pending"
          item.error=error.message
          item.message=`Demanda alta en API (reintento ${item.peakRetries}/${MAX_PEAK_RETRIES}); continúa el siguiente Short y se reintentará al terminar.`
          save();renderQueue()
          return "deferred"
        }
        item.status="failed";item.error=error.message;item.message="Este Short falló; continúa el siguiente.";item.progress=100;save();renderQueue()
        return "failed"
      }
    }
    try {
      for(let i=0;i<state.items.length;i++){
        if(stopRequested||queueBlocked)break
        const item=state.items[i]
        if(item.status==="completed"||item.status==="failed")continue
        const outcome=await runOne(i)
        if(outcome==="deferred"){
          deferredQueue.push(i)
        }else if(outcome==="completed"&&deferredQueue.length>0&&!stopRequested&&!queueBlocked){
          while(deferredQueue.length>0&&!stopRequested&&!queueBlocked){
            const retryIdx=deferredQueue.shift()
            const retryOutcome=await runOne(retryIdx)
            if(retryOutcome==="deferred"){
              deferredQueue.push(retryIdx)
              break
            }
          }
        }
      }
      while(deferredQueue.length>0&&!stopRequested&&!queueBlocked){
        const retryIdx=deferredQueue.shift()
        const retryItem=state.items[retryIdx]
        if(!retryItem||retryItem.status==="completed"||retryItem.status==="failed")continue
        retryItem.message="Esperando 15 s para reintentar tras pico de demanda…"
        save();renderQueue()
        if(!(await waitCancellable(15000)))break
        const retryOutcome=await runOne(retryIdx)
        if(retryOutcome==="deferred")deferredQueue.push(retryIdx)
      }
      if(!stopRequested&&!queueBlocked){const failed=state.items.filter(x=>x.status==="failed").length
      state.status=failed?"partial":"completed";state.message=failed?`${failed} Short(s) requieren reintento.`:"Toda la cola terminó.";save();renderQueue()
      updateStatus(state.message)}
    } finally {running=false;if(state){start.disabled=state.status==="awaiting_approval";start.textContent=state.status==="paused"?"Reanudar cola ↻":state.status==="awaiting_approval"?"Esperando aprobación…":"Generar otra cola automáticamente ↗"}stopButton.classList.add("hidden");stopButton.disabled=false}
  }
  const startQueue = async () => {
    if(state?.status==="paused"||state?.status==="awaiting_approval"){
      if(!voiceReferenceId){updateStatus("Selecciona una muestra de voz para clonar antes de reanudar.");return}
      try{await ensureVideoBackendReady()}catch(error){updateStatus(error.message);return}
      if(state.settings)await applySettings(state.settings)
      state.voiceReferenceId=voiceReferenceId;state.voiceName=voiceReferenceName;save();void runQueue();return
    }
    if(!voiceReferenceId){updateStatus("Selecciona la muestra de voz que se clonará en todos los Shorts.");return}
    const topicValues=formTopics()
    const contextValues=formContexts()
    if(topicValues.some(x=>x.length<3)){updateStatus("Escribe un tema de al menos 3 caracteres para cada Short.");return}
    try{await ensureVideoBackendReady()}catch(error){updateStatus(error.message);return}
    state={status:"draft",duration:Number(duration.value),settings:currentSettings(),topics:topicValues,contexts:contextValues,voiceReferenceId,voiceName:voiceReferenceName,currentTopic:0,items:topicValues.map((topic,index)=>({index,topic,visualContext:contextValues[index]||"",status:"pending",stage:"pending",progress:0,message:"En espera"}))}
    save();renderQueue();updateStatus("Cola iniciada: procesaré cada tema en orden sin pedir aprobaciones entre etapas.");void runQueue()
  }
  const hydrateCompletedVideoStates=async()=>{
    if(!state?.items?.length)return
    for(const item of state.items){
      if(!item.videoJobId)continue
      try{
        const video=await request(`/api/youtube/shorts/video/${item.videoJobId}`)
        item.videoState=video
        if(video.status==="completed"&&video.output_url){item.status="completed";item.outputUrl=video.output_url;item.progress=100;item.message="Short listo para reproducir y descargar";item.error="";item.durationText=`${(Number(item.audioDuration)||Number(video.duration)||0).toFixed(1)} s`}
        else if(video.status==="awaiting_approval")item.status="awaiting_approval"
        else if(["queued","running","assembling"].includes(video.status)&&item.status==="failed")item.status="paused"
        save();renderQueue()
      }catch(error){if(error.status===404&&item.status==="paused"){item.videoJobId="";item.videoState=null;save()}}
    }
  }
  const restoreBackendHistory=async()=>{
    try{
      const response=await request("/api/youtube/shorts/video/history")
      const operations=Array.isArray(response.operations)?response.operations:[]
      if(!operations.length)return
      const existingByOperation=new Map((state?.items||[]).filter(item=>item.videoJobId).map(item=>[item.videoJobId,item]))
      const recovered=operations.map((operation,index)=>{
        const previous=existingByOperation.get(operation.id)||{}
        const plans=(operation.clips||[]).map((clip,clipIndex)=>{
          const status=(operation.clip_statuses||[])[clipIndex]||{}
          return {index:clipIndex,...clip,image_path:clip.image_path||"",image_url:previous.plans?.[clipIndex]?.image_url||"",clip_url:status.output_url||previous.plans?.[clipIndex]?.clip_url||"",imageStatus:"Imagen lista"}
        })
        return {...previous,index,topic:previous.topic||`Short recuperado · ${new Date(Number(operation.updated_at||0)*1000).toLocaleString()}`,status:"completed",progress:100,message:"Short listo para reproducir y descargar",videoJobId:operation.id,outputUrl:operation.output_url,videoState:operation,plans,outputStale:false}
      })
      if(!state||!state.items?.length){state={status:"completed",duration:90,settings:readSavedSettings(),topics:recovered.map(item=>item.topic),contexts:recovered.map(()=>""),items:recovered};save()}
      else{
        const recoveredIds=new Set(recovered.map(item=>item.videoJobId))
        state.items=[...recovered,...state.items.filter(item=>!item.videoJobId||!recoveredIds.has(item.videoJobId))]
        state.items.forEach((item,index)=>{item.index=index})
        if(state.status!=="running")state.status="completed"
        save()
      }
      renderQueue()
    }catch(error){console.warn("No se pudo recuperar el historial de Shorts",error)}
  }
  count.addEventListener("change",()=>renderTopics(formTopics(),formContexts()))
  videoModel.addEventListener("change",()=>void loadCompatibleLoras({preserve:false}))
  loraSelect.addEventListener("change",()=>{loraStrength.disabled=!loraSelect.value;persistSettings()})
  loraStrength.addEventListener("change",()=>{const value=Math.max(0,Math.min(2,Number(loraStrength.value)||0));loraStrength.value=String(value);persistSettings()})
  resolutionSelect.addEventListener("change",persistSettings)
  rtxSelect.addEventListener("change",persistSettings)
  id("lora-save").addEventListener("click",()=>void uploadCompatibleLora())
  id("voice-input").addEventListener("change",async event=>{
    const file=event.target.files?.[0];if(!file)return
    const label=id("voice-label");label.textContent="Guardando muestra en FeymanField…";start.disabled=true
    try{
      const form=new FormData();form.append("file",file)
      const response=await fetch("/api/audio/references",{method:"POST",body:form,credentials:"same-origin"})
      const uploaded=await response.json().catch(()=>({}))
      if(!response.ok)throw new Error(uploaded.detail||response.statusText||"No se pudo guardar la muestra.")
      voiceReferenceId=uploaded.reference_id;voiceReferenceName=uploaded.name||file.name;label.textContent=voiceReferenceName
      localStorage.setItem(voiceKey,JSON.stringify({id:voiceReferenceId,name:voiceReferenceName}))
      if(state){state.voiceReferenceId=voiceReferenceId;state.voiceName=voiceReferenceName;save()}
      updateStatus("Muestra guardada en la aplicación. OmniVoice clonará esta voz para cada Short.")
    }catch(error){voiceReferenceId="";voiceReferenceName="";label.textContent="Seleccionar muestra de voz";updateStatus(error.message)}
    finally{start.disabled=false}
  })
  duration.addEventListener("change",()=>{updateEstimate();if(state?.status!=="running")saveDraft()})
  start.addEventListener("click",startQueue)
  stopButton.addEventListener("click",()=>void stopQueue())
  resetButton.addEventListener("click",()=>void resetQueue())
  const restore=async()=>{
    try{
      state=JSON.parse(localStorage.getItem(key)||"null")
      await applySettings(state?.settings||readSavedSettings())
      const savedVoice=JSON.parse(localStorage.getItem(voiceKey)||"null")
      voiceReferenceId=state?.voiceReferenceId||savedVoice?.id||"";voiceReferenceName=state?.voiceName||savedVoice?.name||""
      if(voiceReferenceId){id("voice-label").textContent=voiceReferenceName||"Muestra de voz guardada";if(state){state.voiceReferenceId=voiceReferenceId;state.voiceName=voiceReferenceName;save()}}
      const startSevenTopicDraft=state?.status==="draft"&&state?.topics?.length===7&&state.topics.every(topic=>String(topic||"").trim().length>=3)
      const sessionInterrupted=state?.status==="blocked"&&/sesión|session/i.test(state.message||"")
      if(sessionInterrupted){state.status="paused";state.message="Sesión recuperada; verificando y retomando la cola automáticamente.";for(const item of state.items||[])if(item.status==="failed"&&/sesión|session/i.test(item.error||"")){item.status="paused";item.error=""}}
      const resumeAutomatically=( ["running","awaiting_approval","paused"].includes(state?.status)||state?.status==="draft"&&state?.items?.length>0 )&&state?.items?.some(item=>!["completed","failed"].includes(item.status))
      if(state?.topics?.length){count.value=String(Math.min(10,Math.max(1,state.topics.length)));duration.value=String(state.duration||90);renderTopics(state.topics,state.contexts||[])}else renderTopics([])
      if(state?.items?.length){if(state.status==="running"){state.status="paused";state.message="Recarga detectada; retomando automáticamente la cola.";for(const item of state.items){if(item.status==="running")item.status="paused"}}renderQueue();updateStatus(state.message||"Cola guardada.");const hydration=hydrateCompletedVideoStates();if(resumeAutomatically)void hydration.then(()=>setTimeout(()=>void runQueue(),700))}
      else if(startSevenTopicDraft)setTimeout(()=>startQueue(),700)
      await restoreBackendHistory()
    }catch(_){renderTopics([])}
  }
  renderTopics([]);void restore()
})()
