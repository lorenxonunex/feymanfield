(() => {
  const state = { model: null, job: null, prompt: "", negativePrompt: "", duration: 5, seed: 0, video: null, previewUrl: "" };
  const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
  const root = document.createElement("div"); root.id = "audio-sfx-overlay-root"; document.body.append(root);
  async function api(path, options = {}) {
    const response = await fetch(path, { credentials: "same-origin", ...options });
    const data = await response.json().catch(() => ({}));
    if (response.status === 401) { location.assign("/"); throw new Error("La sesión terminó. Inicia sesión de nuevo."); }
    if (response.status === 402) { document.querySelector("#credits-open")?.click(); throw new Error(data.detail || "No tienes Fotons suficientes."); }
    if (!response.ok) throw new Error(data.detail || `Error ${response.status}`);
    return data;
  }
  const post = body => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  function modelPanel() {
    const model = state.model || {};
    if (model.status === "ready") return `<div class="sfx-model ready" role="status">● ${esc(model.name || "MMAudio v2 · 44 kHz")} listo</div>`;
    if (model.status === "downloading") return `<div class="sfx-model loading" role="status"><i></i> Preparando MMAudio; la descarga no consume Fotons.</div>`;
    if (model.status === "insufficient-space") return `<div class="sfx-model error" role="alert">No hay espacio suficiente para instalar MMAudio. Libera al menos ${Math.ceil((model.required_bytes || 0) / 1024 ** 3)} GiB en ${esc(model.destination || "la carpeta de modelos")}.</div>`;
    if (model.status === "unavailable") return `<div class="sfx-model error" role="alert">${esc(model.message || "Feyman Engine no está disponible.")}</div>`;
    return `<div class="sfx-model missing" role="status"><span>${esc(model.error || "MMAudio requiere varios archivos de modelo para la primera ejecución.")}</span><button id="sfx-install-model" type="button">Preparar modelo</button></div>`;
  }
  function resultMarkup() {
    const job = state.job; if (!job) return "";
    const done = job.status === "completed", failed = job.status === "failed";
    return `<section class="sfx-job ${esc(job.status)}" aria-live="polite"><div class="sfx-job-head"><div><b>${done ? "Efectos listos" : failed ? "No se pudo generar" : "Generando sonido…"}</b><small>${esc(job.message || "MMAudio está procesando el sonido.")}</small></div><strong>${Math.round(Number(job.progress) || 0)}%</strong></div><div class="sfx-progress"><i style="width:${Math.max(0,Math.min(100,Number(job.progress)||0))}%"></i></div>${job.error ? `<p class="sfx-error">${esc(job.error)}</p>` : ""}${done && job.output_url ? `<div class="sfx-output">${job.video_url ? `<video controls playsinline preload="metadata" src="${esc(job.video_url)}"></video>` : ""}<audio controls preload="metadata" src="${esc(job.output_url)}"></audio><a href="${esc(job.output_url)}" download="feymanfield-sound-effect.wav">Descargar audio ↓</a>${job.video_url ? `<a href="${esc(job.video_url)}" download="feymanfield-sound-effect-synced.mp4">Descargar video sincronizado ↓</a>` : ""}</div>` : ""}</section>`;
  }
  function render() {
    root.innerHTML = `<div class="sfx-overlay"><section class="sfx-dialog" role="dialog" aria-modal="true" aria-labelledby="sfx-title"><header class="sfx-head"><div><p>FEYMANFIELD · AUDIO</p><h1 id="sfx-title">Efectos de sonido</h1><small>Genera audio desde una descripción o sincronízalo con un video.</small></div><button id="sfx-close" type="button" aria-label="Cerrar">×</button></header>${modelPanel()}<label class="sfx-label" for="sfx-prompt">Describe el sonido</label><textarea id="sfx-prompt" maxlength="2000" placeholder="Ej. olas suaves rompiendo en la playa, aves tropicales a lo lejos, sin música">${esc(state.prompt)}</textarea><label class="sfx-label" for="sfx-negative">Evitar (opcional)</label><input id="sfx-negative" maxlength="1000" value="${esc(state.negativePrompt)}" placeholder="música, voz, ruido digital"><div class="sfx-options"><label>Duración<select id="sfx-duration"><option value="3" ${state.duration===3?"selected":""}>3 segundos</option><option value="5" ${state.duration===5?"selected":""}>5 segundos · prueba rápida</option><option value="10" ${state.duration===10?"selected":""}>10 segundos</option><option value="15" ${state.duration===15?"selected":""}>15 segundos</option><option value="20" ${state.duration===20?"selected":""}>20 segundos</option></select></label><label>Semilla<input id="sfx-seed" type="number" min="0" max="2147483647" value="${Number(state.seed)||0}"></label></div><label class="sfx-upload" for="sfx-video-input"><b>Sincronizar con video (opcional)</b><span id="sfx-video-name">${state.video ? esc(state.video.name) : "Selecciona MP4, MOV, WebM, MKV o AVI · máximo 20 segundos"}</span><input id="sfx-video-input" type="file" accept="video/mp4,video/quicktime,video/webm,video/x-matroska,video/x-msvideo"></label>${state.previewUrl ? `<video class="sfx-source-preview" src="${esc(state.previewUrl)}" controls playsinline preload="metadata"></video><button class="sfx-remove-video" type="button" id="sfx-remove-video">Quitar video guía</button>` : ""}<div class="sfx-footer"><span>1 Foton por generación</span><button id="sfx-generate" type="button" ${state.model?.status!=="ready"||["queued","running"].includes(state.job?.status)?"disabled":""}>♫ Generar efectos</button></div><div id="sfx-job-area">${resultMarkup()}</div></section></div>`;
    root.querySelector("#sfx-close").onclick = close;
    root.querySelector(".sfx-overlay").onclick = event => { if (event.target.classList.contains("sfx-overlay")) close(); };
    root.querySelector("#sfx-prompt").oninput = event => { state.prompt = event.target.value; syncGenerate(); };
    root.querySelector("#sfx-negative").oninput = event => { state.negativePrompt = event.target.value; };
    root.querySelector("#sfx-duration").onchange = event => { state.duration = Number(event.target.value); };
    root.querySelector("#sfx-seed").oninput = event => { state.seed = Number(event.target.value); };
    root.querySelector("#sfx-generate").onclick = generate;
    root.querySelector("#sfx-install-model")?.addEventListener("click", prepareModel);
    root.querySelector("#sfx-video-input").onchange = uploadVideo;
    root.querySelector("#sfx-remove-video")?.addEventListener("click", () => { state.video = null; if(state.previewUrl)URL.revokeObjectURL(state.previewUrl); state.previewUrl=""; render(); });
    syncGenerate();
  }
  function syncGenerate() { const b=root.querySelector("#sfx-generate"); if(b)b.disabled=state.model?.status!=="ready"||!state.prompt.trim()||["queued","running"].includes(state.job?.status); }
  async function loadModel() {
    try { state.model = await api("/api/audio/sfx/model"); }
    catch(error) { state.model={status:"unavailable",message:error.message}; }
    if(root.querySelector(".sfx-overlay")) { const node=root.querySelector(".sfx-model");if(node)node.outerHTML=modelPanel();root.querySelector("#sfx-install-model")?.addEventListener("click",prepareModel);syncGenerate(); }
  }
  async function prepareModel() {
    const b=root.querySelector("#sfx-install-model");if(b)b.disabled=true;
    try {
      await api("/api/audio/sfx/models/download",{method:"POST"});
      state.model={...(state.model||{}),status:"downloading"};render();
      for(let i=0;i<3600;i++){await new Promise(r=>setTimeout(r,3000));await loadModel();if(state.model?.status==="ready")return;if(["failed","insufficient-space"].includes(state.model?.status))throw new Error(state.model.error||"No se pudo preparar MMAudio.");}
      throw new Error("La preparación de MMAudio sigue en curso; vuelve a consultar el estado.");
    } catch(error) { toast(error.message); await loadModel(); }
  }
  async function uploadVideo(event) {
    const file=event.target.files?.[0];if(!file)return;
    if(file.size>500*1024*1024){toast("El video supera el límite de carga de 500 MB.");return;}
    const label=root.querySelector("#sfx-video-name");if(label)label.textContent=`Subiendo ${file.name}…`;
    try { const form=new FormData();form.append("file",file);const uploaded=await api("/api/uploads",{method:"POST",body:form});if(!uploaded.path)throw new Error("Feyman Engine no devolvió la ruta del video.");state.video={path:uploaded.path,name:file.name};if(state.previewUrl)URL.revokeObjectURL(state.previewUrl);state.previewUrl=URL.createObjectURL(file);const video=document.createElement("video");video.preload="metadata";video.src=state.previewUrl;await new Promise((resolve,reject)=>{video.onloadedmetadata=resolve;video.onerror=()=>reject(new Error("No se puede leer la duración del video."));});if(!Number.isFinite(video.duration)||video.duration<=0||video.duration>20){state.video=null;throw new Error("El video debe durar entre 0 y 20 segundos.");}render(); }
    catch(error){if(label)label.textContent="No se pudo cargar el video.";toast(error.message);}
  }
  async function loadLatestJob(){try{const data=await api("/api/audio/sfx/jobs");const job=(data.jobs||[])[0];if(job){state.job=job;const area=root.querySelector("#sfx-job-area");if(area)area.innerHTML=resultMarkup();if(["queued","running"].includes(job.status))pollJob(job.id);}}catch{}}
  async function generate(){
    const body={prompt:root.querySelector("#sfx-prompt").value.trim(),negative_prompt:root.querySelector("#sfx-negative").value.trim(),duration_seconds:Number(root.querySelector("#sfx-duration").value),seed:Number(root.querySelector("#sfx-seed").value),video_guide:state.video?.path||""};
    if(!body.prompt){toast("Describe el sonido antes de generar.");return;}
    const button=root.querySelector("#sfx-generate");button.disabled=true;button.textContent="Enviando…";
    try{const job=await api("/api/audio/sfx/generate",post(body));state.job={...job,status:"queued",progress:0,message:"En espera de MMAudio…"};await refreshCredits();render();pollJob(job.id);}
    catch(error){toast(error.message);await loadModel();button.disabled=false;button.textContent="♫ Generar efectos";}
  }
  async function pollJob(id){for(let i=0;i<1800;i++){await new Promise(r=>setTimeout(r,2000));try{state.job=await api(`/api/audio/sfx/jobs/${encodeURIComponent(id)}`);}catch{return;}if(!root.querySelector(".sfx-overlay"))return;const area=root.querySelector("#sfx-job-area");if(area)area.innerHTML=resultMarkup();syncGenerate();if(["completed","failed"].includes(state.job.status))return;}}
  async function refreshCredits(){try{const data=await api("/api/credits");const node=document.querySelector("#credits-balance");if(node)node.textContent=Number(data.balance||0).toLocaleString("en-US");}catch{}}
  const toast=message=>typeof window.toast==="function"?window.toast(message):alert(message);
  function close(){root.innerHTML="";}
  async function open(){document.querySelector("#mode-picker")?.classList.remove("open");state.job=null;state.model=null;render();await Promise.all([loadModel(),loadLatestJob()]);}
  document.addEventListener("click",event=>{const button=event.target.closest?.('[data-audio-workflow="Sound Effects"]');if(!button)return;event.preventDefault();event.stopImmediatePropagation();open();},true);
  document.addEventListener("keydown",event=>{if(event.key==="Escape"&&root.querySelector(".sfx-overlay"))close();});
})();
