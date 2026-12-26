(() => {
  const root = document.querySelector("#view-podcast-studio");
  if (!root || root.dataset.psInit === "1") return;
  root.dataset.psInit = "1";

  let catalog = { video_models: [], ratios: [], tones: [], durations: [] };
  let hosts = [];
  let voices = [];
  let projects = [];
  let currentProject = null;
  let pollTimer = null;

  const flowState = {
    scenePath: "",
    sceneName: "",
    scenePreview: "",
    host1: null, // { path, hostId?, name, preview }
    host2: null, // { path, hostId?, name, preview }
    autoFaceCrop: true,
    generateKeyframe: true,
    realismLora: true,
    crossviewLora: false,
    finalRtxScale: "1.5",
    audioMode: "omnivoice", // Tema -> guion editable -> OmniVoice -> H3 Ref2VA (~10s)
    omniSubMode: "ai", // "ai" | "manual"
    uploadedAudioPath: "",
    uploadedAudioName: "",
  };

  const esc = (s) =>
    String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  async function api(url, opts = {}) {
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Error HTTP ${res.status}`);
    return data;
  }

  async function uploadFile(file) {
    const fd = new FormData();
    fd.append("file", file, file.name);
    const res = await fetch("/api/uploads", { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.path) throw new Error(data.detail || "No se pudo subir el archivo.");
    return data;
  }

  root.innerHTML = `
    <div class="ps-header">
      <div>
        <p class="eyebrow">FEYMANFIELD · PODCAST STUDIO · FLOW HD</p>
        <h2>🎙️ Podcast Studio · Flow HD</h2>
        <p class="muted">Tema → guion editable → audio OmniVoice por tramos de ~10s → H3 Ref2VA Fused 4-Step por tramo, con audio guía y continuidad del último fotograma.</p>
      </div>
      <span class="ps-pill">● Flow HD + Lip-Sync · Audio Guiado / OmniVoice (1.0×)</span>
    </div>

    <div class="ps-grid">
      <div style="display:flex;flex-direction:column;gap:16px;">
        <!-- 1. ESCENARIO Y HOSTS (FLOW HD) -->
        <section class="ps-card">
          <div class="ps-card-title">
            <span>1. Escenario y Host(s) · Flow HD</span>
            <div style="display:flex;gap:6px;align-items:center;">
              <select id="ps-saved-host-pick" class="ps-mini-select" title="Cargar un Host guardado como Host 1">
                <option value="">Cargar host guardado…</option>
              </select>
              <button type="button" class="ps-btn" id="ps-save-host-btn" style="padding:5px 10px;font-size:12px;" title="Guardar Host 1 (y Host 2 si existe) para reutilizarlo">💾 Guardar Host</button>
            </div>
          </div>

          <div class="ps-flow-slots">
            <label class="ps-flow-drop" id="ps-scene-drop">
              <input type="file" id="ps-scene-input" accept="image/*" hidden>
              <div id="ps-scene-drop-inner" class="ps-flow-drop-inner"></div>
            </label>

            <label class="ps-flow-drop" id="ps-host1-drop">
              <input type="file" id="ps-host1-input" accept="image/*" hidden>
              <div id="ps-host1-drop-inner" class="ps-flow-drop-inner"></div>
            </label>

            <label class="ps-flow-drop" id="ps-host2-drop">
              <input type="file" id="ps-host2-input" accept="image/*" hidden>
              <div id="ps-host2-drop-inner" class="ps-flow-drop-inner"></div>
            </label>
          </div>

          <div class="ps-flow-opts">
            <label title="Recorta automáticamente el rostro del Host principal y lo escala a 1080p con RTX SR (<Pic 3>).">
              <input type="checkbox" id="ps-opt-face" checked> Rostro 1080p (&lt;Pic 3&gt;)
            </label>
            <label title="Genera un Keyframe HD compuesto con Qwen Image 2.1 Turbo integrando al Host(s) dentro del Escenario del podcast.">
              <input type="checkbox" id="ps-opt-kf" checked> Keyframe HD (Qwen)
            </label>
            <label title="Activa Realism People LoRA (0.65) en MiniMax H3.">
              <input type="checkbox" id="ps-opt-realism" checked> Realism LoRA
            </label>
            <label title="Activa CrossView Warp (0.75) en MiniMax H3.">
              <input type="checkbox" id="ps-opt-crossview"> CrossView Warp
            </label>
            <label class="ps-rtx-inline">
              RTX Final:
              <select id="ps-opt-rtx">
                <option value="1.5" selected>1080p (1.5×)</option>
                <option value="2">1440p (2×)</option>
                <option value="">Solo 720p</option>
              </select>
            </label>
          </div>

          <label class="ps-field">
            <span>Indicaciones visuales del estudio (opcional)</span>
            <input type="text" id="ps-notes" placeholder="Ej. Mesa de madera con micrófonos Shure, luz cálida de podcast, plano medio">
          </label>
        </section>

        <!-- 2. AUDIO GUIADO / OMNIVOICE & MOTOR -->
        <section class="ps-card">
          <div class="ps-card-title"><span>2. Audio de Guiado &amp; Motor</span></div>

          <div class="ps-tabs" role="tablist">
            <button type="button" class="ps-tab active" id="ps-tab-upload">🎧 Subir Audio (Seccionar)</button>
            <button type="button" class="ps-tab" id="ps-tab-omni">🎙️ Voz OmniVoice (1.0×)</button>
          </div>

          <!-- MODO A: SUBIR AUDIO Y SECCIONAR SIN CORTAR PALABRAS -->
          <div id="ps-panel-upload" class="ps-mode-panel">
            <label class="ps-field">
              <span>Título del episodio</span>
              <input type="text" id="ps-upload-title" placeholder="Ej. Episodio 1 — Inteligencia Artificial sin filtro">
            </label>
            <label class="ps-audio-drop" id="ps-audio-drop">
              <input type="file" id="ps-audio-input" accept="audio/*,.mp3,.wav,.m4a,.ogg,.flac" hidden>
              <span id="ps-audio-drop-label">📤 Haz clic para subir tu audio (.mp3, .wav, .m4a...)</span>
              <small class="muted">Whisper transcribe en CPU y divide cerca de 10s en límites entre palabras; Ref2VA Fused sincroniza cada tramo con su video.</small>
            </label>
          </div>

          <!-- MODO B: VOZ OMNIVOICE (EXISTENTE O CLONADA) POR PEDAZOS -->
          <div id="ps-panel-omni" class="ps-mode-panel ps-hidden">
            <div class="ps-voice-row">
              <label class="ps-field" style="flex:1;">
                <span>Voz OmniVoice (speed 1.0)</span>
                <select id="ps-voice"></select>
              </label>
              <button type="button" class="ps-btn" id="ps-toggle-clone-btn" style="align-self:flex-end;">➕ Clonar voz</button>
            </div>

            <div id="ps-clone-box" class="ps-clone-box ps-hidden">
              <div class="ps-two-col">
                <label class="ps-field">
                  <span>Nombre de la nueva voz</span>
                  <input type="text" id="ps-clone-name" placeholder="Ej. Voz Estudio Principal">
                </label>
                <label class="ps-field">
                  <span>Idioma</span>
                  <select id="ps-clone-lang">
                    <option value="Spanish" selected>Español</option>
                    <option value="English">Inglés</option>
                  </select>
                </label>
              </div>
              <label class="ps-field">
                <span>Muestra de voz (3 a 15s limpios)</span>
                <input type="file" id="ps-clone-file" accept="audio/*,.mp3,.wav,.m4a,.ogg,.flac">
              </label>
              <div class="ps-btn-row">
                <button type="button" class="ps-btn ps-btn-primary" id="ps-clone-save-btn">💾 Clonar y seleccionar</button>
                <button type="button" class="ps-btn" id="ps-clone-cancel-btn">Cancelar</button>
              </div>
            </div>

            <div class="ps-subtabs">
              <button type="button" class="ps-subtab active" id="ps-subtab-ai">✨ Tema con IA</button>
              <button type="button" class="ps-subtab" id="ps-subtab-manual">📝 Pegar Guion</button>
            </div>

            <div id="ps-omni-ai-box">
              <label class="ps-field">
                <span>Tema del podcast</span>
                <textarea id="ps-topic" placeholder="Ej. Cómo la IA está cambiando los negocios locales en 2026..."></textarea>
              </label>
              <div class="ps-two-col">
                <label class="ps-field">
                  <span>Duración</span>
                  <select id="ps-duration"></select>
                </label>
                <label class="ps-field">
                  <span>Tono</span>
                  <select id="ps-tone"></select>
                </label>
              </div>
            </div>

            <div id="ps-omni-manual-box" class="ps-hidden">
              <label class="ps-field">
                <span>Pega tu guion completo (se dividirá en pedazos por ventana sin cortar palabras)</span>
                <textarea id="ps-manual-script" style="min-height:110px;" placeholder="Pega aquí todo el texto que dirá el host..."></textarea>
              </label>
            </div>
          </div>

          <label class="ps-field">
            <span>Motor de Video Lip-Sync (Flow HD)</span>
            <select id="ps-model"></select>
          </label>
          <div class="ps-two-col">
            <label class="ps-field">
              <span>Formato / Ratio</span>
              <select id="ps-ratio"></select>
            </label>
            <label class="ps-field">
              <span>⚡ Pasos (Steps)</span>
              <select id="ps-steps">
                <option value="" selected>Auto (recomendado)</option>
                <option value="4">4 pasos · Turbo H3</option>
                <option value="6">6 pasos · Muy rápido</option>
                <option value="8">8 pasos · Distilled</option>
                <option value="12">12 pasos · Balance</option>
                <option value="16">16 pasos · Alta calidad</option>
              </select>
            </label>
          </div>

          <div class="ps-estimate" id="ps-estimate">Configura escenario, host y audio para preparar las ventanas.</div>
          <button type="button" class="ps-btn ps-btn-primary" id="ps-prepare-btn" style="width:100%;">✂️ Preparar Ventanas del Podcast</button>
          <small class="muted" id="ps-form-status"></small>
        </section>
      </div>

      <!-- 3. WORKSPACE DERECHO -->
      <section class="ps-card" id="ps-workspace">
        <div class="ps-card-title">
          <span id="ps-proj-heading">3. Guion editable, Audio y Video</span>
          <span class="ps-badge" id="ps-proj-badge">Sin episodio activo</span>
        </div>

        <div id="ps-empty-state" class="muted" style="padding:30px 10px;text-align:center;">
          Sube tu <b>Escenario</b> y <b>Host</b>, escribe el tema y pulsa <b>Desarrollar tema y preparar guion</b>.<br>
          Revisa o edita el guion en el panel derecho. Al producir, OmniVoice crea audio de ~10s por tramo y H3 Ref2VA genera el video guiado de cada tramo.
        </div>

        <div id="ps-active-panel" class="ps-hidden" style="display:flex;flex-direction:column;gap:14px;">
          <div class="ps-btn-row">
            <button type="button" class="ps-btn ps-btn-accent" id="ps-keyframe-btn">🎨 Previsualizar Keyframe HD</button>
            <button type="button" class="ps-btn ps-btn-success" id="ps-produce-btn">🎙️ Generar audio + video (~10s)</button>
            <button type="button" class="ps-btn" id="ps-regen-btn">🔄 Regenerar Guion</button>
            <button type="button" class="ps-btn" id="ps-save-script-btn">💾 Guardar ediciones</button>
            <button type="button" class="ps-btn ps-btn-danger ps-hidden" id="ps-cancel-prod-btn">⏹ Cancelar</button>
          </div>

          <div id="ps-script-review-hint" class="ps-estimate">Revisa el guion por ventanas antes de generar audio y video.</div>

          <div id="ps-keyframe-box" class="ps-keyframe-box ps-hidden">
            <div class="ps-keyframe-meta">
              <b>Keyframe Maestro HD (Qwen Image 2.1 Turbo · 1080p)</b>
              <small class="muted">Este fotograma ancla el escenario, iluminación y rostro del host en todo el podcast.</small>
            </div>
            <img id="ps-keyframe-img" alt="Keyframe HD del Podcast">
          </div>

          <div class="ps-progress-wrap" id="ps-progress-wrap">
            <div style="display:flex;justify-content:space-between;font-size:0.83rem;">
              <b id="ps-stage-text">Listo</b>
              <span id="ps-progress-pct">0%</span>
            </div>
            <div class="ps-progress-bar"><div class="ps-progress-fill" id="ps-progress-fill"></div></div>
            <div class="ps-logs ps-hidden" id="ps-logs"></div>
          </div>

          <div id="ps-final-box" class="ps-hidden" style="display:flex;flex-direction:column;gap:10px;">
            <video id="ps-final-video" class="ps-final-video" controls></video>
            <div class="ps-btn-row">
              <a class="ps-btn ps-btn-primary" id="ps-dl-mp4" download>⬇ Video MP4</a>
              <a class="ps-btn" id="ps-dl-mp3" download>⬇ Audio MP3</a>
              <a class="ps-btn" id="ps-dl-srt" download>⬇ Subtítulos SRT</a>
            </div>
          </div>

          <div class="ps-segments" id="ps-segments"></div>
        </div>
      </section>
    </div>

    <section class="ps-card">
      <div class="ps-card-title"><span>📚 Episodios Recientes</span></div>
      <div class="ps-history-grid" id="ps-history-grid"></div>
    </section>
  `;

  const el = (id) => root.querySelector(id);

  function renderSingleHostSlot(slotKey, dropId, innerId, title, subtitle) {
    const hostObj = flowState[slotKey];
    const drop = el(dropId);
    const inner = el(innerId);
    if (hostObj) {
      drop.classList.add("has-file");
      inner.innerHTML = `
        <img src="${esc(hostObj.preview)}" alt="${esc(title)}">
        <div class="ps-flow-slot-meta"><b>${title}</b><span>${esc(hostObj.name)}</span></div>
        <button type="button" class="ps-flow-rm" data-clear-host="${slotKey}" title="Quitar">×</button>
      `;
      inner.querySelector(`[data-clear-host="${slotKey}"]`)?.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        flowState[slotKey] = null;
        renderSlots();
      });
    } else {
      drop.classList.remove("has-file");
      inner.innerHTML = `<span class="ps-flow-plus">＋</span><b>${title}</b><small>${subtitle}</small>`;
    }
  }

  function renderSlots() {
    const sInner = el("#ps-scene-drop-inner");
    const sDrop = el("#ps-scene-drop");
    if (flowState.scenePath) {
      sDrop.classList.add("has-file");
      sInner.innerHTML = `
        <img src="${esc(flowState.scenePreview)}" alt="Escenario">
        <div class="ps-flow-slot-meta"><b>&lt;Pic 1&gt; Escenario</b><span>${esc(flowState.sceneName)}</span></div>
        <button type="button" class="ps-flow-rm" id="ps-scene-clear" title="Quitar escenario">×</button>
      `;
      el("#ps-scene-clear")?.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        flowState.scenePath = "";
        flowState.sceneName = "";
        flowState.scenePreview = "";
        renderSlots();
      });
    } else {
      sDrop.classList.remove("has-file");
      sInner.innerHTML = `<span class="ps-flow-plus">＋</span><b>&lt;Pic 1&gt; Escenario</b><small>Estudio (1080p RTX)</small>`;
    }

    renderSingleHostSlot("host1", "#ps-host1-drop", "#ps-host1-drop-inner", "&lt;Pic 2&gt; Host 1", "Principal (obligatorio)");
    renderSingleHostSlot("host2", "#ps-host2-drop", "#ps-host2-drop-inner", "&lt;Pic 3&gt; Host 2", "Opcional (2º host)");
  }

  function updateEstimate() {
    const modelId = el("#ps-model").value;
    const m = (catalog.video_models || []).find((x) => x.id === modelId) || {};
    const clipSec = Number(m.clip_seconds || 9.8);
    const windowLabel = m.id === "minimax_h3_ref2va_fused_turbo" ? "H3 Ref2VA Fused · ventana nativa 243 frames" : (m.engine === "ltx" ? "LTX" : "H3 ≤124 frames");
    if (flowState.audioMode === "upload") {
      el("#ps-estimate").textContent = `Audio subido · tramos de hasta ${clipSec.toFixed(1)}s (${windowLabel}), cortando entre palabras.`;
    } else if (flowState.omniSubMode === "manual") {
      const words = (el("#ps-manual-script").value || "").trim().split(/\s+/).filter(Boolean).length;
      const wpc = Number(m.words_per_clip || 12);
      const clips = Math.max(1, Math.ceil(words / wpc));
      el("#ps-estimate").textContent = `Guion pegado: ${words} palabras → ~${clips} audios y videos de ~${clipSec.toFixed(1)}s (OmniVoice speed 1.0).`;
    } else {
      const mins = Number(el("#ps-duration").value || 2);
      const clips = Math.max(4, Math.ceil((mins * 60) / clipSec));
      el("#ps-estimate").textContent = `Tema IA (${mins} min): ~${clips} ventanas de ~${clipSec.toFixed(1)}s · ${m.words_per_clip || 24} palabras por guion · audio OmniVoice → video H3 guiado.`;
    }
  }

  function syncAudioModeUI() {
    const isUpload = flowState.audioMode === "upload";
    el("#ps-tab-upload").classList.toggle("active", isUpload);
    el("#ps-tab-omni").classList.toggle("active", !isUpload);
    el("#ps-panel-upload").classList.toggle("ps-hidden", !isUpload);
    el("#ps-panel-omni").classList.toggle("ps-hidden", isUpload);
    el("#ps-prepare-btn").textContent = isUpload
      ? "✂️ Dividir Audio en Tramos de ~10s"
      : "✨ Desarrollar tema y preparar guion";
    updateEstimate();
  }

  function syncOmniSubModeUI() {
    const isAi = flowState.omniSubMode === "ai";
    el("#ps-subtab-ai").classList.toggle("active", isAi);
    el("#ps-subtab-manual").classList.toggle("active", !isAi);
    el("#ps-omni-ai-box").classList.toggle("ps-hidden", !isAi);
    el("#ps-omni-manual-box").classList.toggle("ps-hidden", isAi);
    updateEstimate();
  }

  async function loadAll() {
    try {
      const [cat, hRes, vRes, pRes] = await Promise.all([
        api("/api/podcast/catalog"),
        api("/api/podcast/hosts"),
        api("/api/audio/profiles"),
        api("/api/podcast/projects"),
      ]);
      catalog = cat;
      hosts = hRes.hosts || [];
      voices = vRes.profiles || [];
      projects = pRes.projects || [];

      el("#ps-duration").innerHTML = (catalog.durations || [])
        .map((d) => `<option value="${d.minutes}" ${d.minutes === 2 ? "selected" : ""}>${esc(d.label)}</option>`)
        .join("");
      el("#ps-tone").innerHTML = (catalog.tones || [])
        .map((t) => `<option value="${esc(t.id)}">${esc(t.label)}</option>`)
        .join("");
      el("#ps-model").innerHTML = (catalog.video_models || [])
        .map((m) => `<option value="${esc(m.id)}" ${m.recommended ? "selected" : ""}>${esc(m.name)}</option>`)
        .join("");
      el("#ps-ratio").innerHTML = (catalog.ratios || [])
        .map((r) => `<option value="${esc(r.id)}" ${r.id === "16:9" ? "selected" : ""}>${esc(r.label)}</option>`)
        .join("");

      renderVoicesSelect();
      renderSavedHostsSelect();
      renderHistory();
      updateEstimate();

      if (!currentProject && projects.length) {
        selectProject(projects[0]);
      }
    } catch (err) {
      el("#ps-form-status").textContent = err.message || "Error cargando Podcast Studio";
    }
  }

  function renderVoicesSelect(selectedId = "") {
    const sel = el("#ps-voice");
    if (!voices.length) {
      sel.innerHTML = `<option value="">Sin voces — usa ➕ Clonar voz</option>`;
      return;
    }
    const prev = selectedId || sel.value;
    sel.innerHTML = voices
      .map((v) => `<option value="${esc(v.id)}" ${v.id === prev ? "selected" : ""}>${esc(v.name)} (${esc(v.language || "Spanish")})</option>`)
      .join("");
  }

  function renderSavedHostsSelect() {
    const sel = el("#ps-saved-host-pick");
    sel.innerHTML = `<option value="">Cargar host guardado…</option>` +
      hosts.map((h) => `<option value="${esc(h.id)}">${esc(h.name)}</option>`).join("");
  }

  function selectProject(proj) {
    currentProject = proj;
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    if (!proj) {
      el("#ps-empty-state").classList.remove("ps-hidden");
      el("#ps-active-panel").classList.add("ps-hidden");
      el("#ps-proj-badge").textContent = "Sin episodio activo";
      return;
    }

    el("#ps-empty-state").classList.add("ps-hidden");
    el("#ps-active-panel").classList.remove("ps-hidden");
    const modelSelect = el("#ps-model");
    if (modelSelect && [...modelSelect.options].some((option) => option.value === proj.video_model)) {
      modelSelect.value = proj.video_model;
      updateEstimate();
    }
    el("#ps-proj-heading").textContent = `3. ${proj.title || "Episodio"}`;
    el("#ps-proj-badge").textContent = `${proj.video_model_name || proj.video_model || "Modelo sin guardar"} · ${(proj.segments || []).length} ventanas · ${proj.status || "planned"}`;

    const isRunning = proj.status === "running";
    el("#ps-produce-btn").disabled = isRunning;
    el("#ps-keyframe-btn").disabled = isRunning;
    el("#ps-regen-btn").classList.toggle("ps-hidden", proj.audio_mode === "upload");
    el("#ps-regen-btn").disabled = isRunning;
    el("#ps-save-script-btn").disabled = isRunning;
    el("#ps-cancel-prod-btn").classList.toggle("ps-hidden", !isRunning);
    el("#ps-script-review-hint").textContent = proj.audio_mode === "upload"
      ? `Audio existente dividido en ventanas para ${proj.video_model_name || "el modelo seleccionado"}. Revisa la transcripción; al producir, cada clip recibe su audio guía y referencias visuales.`
      : `Guion editable por ventanas para ${proj.video_model_name || "el modelo seleccionado"}. OmniVoice sintetiza el audio y el modelo elegido genera cada clip guiado, conservando la continuidad.`;

    if (proj.keyframe_url) {
      el("#ps-keyframe-box").classList.remove("ps-hidden");
      el("#ps-keyframe-img").src = `${proj.keyframe_url}?t=${Date.now()}`;
    } else {
      el("#ps-keyframe-box").classList.add("ps-hidden");
    }

    const pct = Math.max(0, Math.min(100, Number(proj.progress || 0)));
    el("#ps-progress-pct").textContent = `${pct}%`;
    el("#ps-progress-fill").style.width = `${pct}%`;
    el("#ps-stage-text").textContent = proj.stage || "Listo";

    const logs = proj.logs || [];
    el("#ps-logs").classList.toggle("ps-hidden", !logs.length);
    el("#ps-logs").textContent = logs.join("\n");
    el("#ps-logs").scrollTop = el("#ps-logs").scrollHeight;

    if (proj.final_video_url) {
      el("#ps-final-box").classList.remove("ps-hidden");
      if (el("#ps-final-video").getAttribute("src") !== proj.final_video_url) {
        el("#ps-final-video").src = proj.final_video_url;
      }
      el("#ps-dl-mp4").href = proj.final_video_url;
      el("#ps-dl-mp3").href = proj.final_audio_url || "#";
      el("#ps-dl-srt").href = proj.final_srt_url || "#";
    } else {
      el("#ps-final-box").classList.add("ps-hidden");
    }

    const segs = proj.segments || [];
    el("#ps-segments").innerHTML = segs
      .map(
        (s, idx) => `
      <div class="ps-seg" data-idx="${idx}">
        <div class="ps-seg-head">
          <b>Ventana #${s.index}</b>
          <span class="muted">${s.audio_duration ? `${s.audio_duration}s` : "~10s"} · ${esc(s.status || "pending")}</span>
        </div>
        <textarea class="ps-seg-text" ${isRunning ? "disabled" : ""}>${esc(s.text)}</textarea>
        ${s.audio_url ? `<audio controls src="${esc(s.audio_url)}" style="width:100%;height:32px;"></audio>` : ""}
        ${s.clip_url ? `<video controls src="${esc(s.clip_url)}" style="width:100%;max-height:200px;border-radius:8px;background:#000;"></video>` : ""}
      </div>`
      )
      .join("");

    if (isRunning) {
      pollTimer = setInterval(async () => {
        try {
          const fresh = await api(`/api/podcast/projects/${encodeURIComponent(proj.id)}`);
          selectProject(fresh);
          if (fresh.status !== "running") {
            const pRes = await api("/api/podcast/projects");
            projects = pRes.projects || [];
            renderHistory();
          }
        } catch (_) {}
      }, 2500);
    }
  }

  function renderHistory() {
    const grid = el("#ps-history-grid");
    if (!projects.length) {
      grid.innerHTML = `<div class="muted">Aún no hay episodios creados.</div>`;
      return;
    }
    grid.innerHTML = projects
      .map(
        (p) => `
      <div class="ps-hist-card">
        <div style="display:flex;justify-content:space-between;gap:8px;align-items:center;">
          <b style="font-size:0.9rem;">${esc(p.title || "Episodio")}</b>
          <span class="ps-badge">${esc(p.status || "planned")}</span>
        </div>
        <small class="muted">${esc(p.audio_mode === "upload" ? "Audio subido" : p.voice_name || "OmniVoice")} · ${(p.segments || []).length} ventanas</small>
        <div class="ps-btn-row">
          <button type="button" class="ps-btn" data-open-proj="${esc(p.id)}">Abrir</button>
          <button type="button" class="ps-btn ps-btn-danger" data-del-proj="${esc(p.id)}">Eliminar</button>
        </div>
      </div>`
      )
      .join("");

    grid.querySelectorAll("[data-open-proj]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const found = projects.find((x) => x.id === btn.dataset.openProj);
        if (found) selectProject(found);
      });
    });
    grid.querySelectorAll("[data-del-proj]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("¿Eliminar este episodio?")) return;
        await api(`/api/podcast/projects/${encodeURIComponent(btn.dataset.delProj)}/delete`, { method: "POST", body: "{}" });
        projects = projects.filter((x) => x.id !== btn.dataset.delProj);
        if (currentProject?.id === btn.dataset.delProj) selectProject(null);
        renderHistory();
      });
    });
  }

  // Event wiring
  el("#ps-scene-input").addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      el("#ps-form-status").textContent = "Subiendo escenario…";
      const up = await uploadFile(f);
      flowState.scenePath = up.path;
      flowState.sceneName = f.name;
      flowState.scenePreview = URL.createObjectURL(f);
      renderSlots();
      el("#ps-form-status").textContent = "Escenario cargado (<Picture 1>).";
    } catch (err) {
      el("#ps-form-status").textContent = err.message;
    }
  });

  async function handleHostUpload(slotKey, inputEl, label) {
    const f = inputEl.files?.[0];
    if (!f) return;
    try {
      el("#ps-form-status").textContent = `Subiendo ${label}…`;
      const up = await uploadFile(f);
      flowState[slotKey] = { path: up.path, name: f.name, preview: URL.createObjectURL(f) };
      renderSlots();
      el("#ps-form-status").textContent = `${label} cargado.`;
    } catch (err) {
      el("#ps-form-status").textContent = err.message;
    }
  }

  el("#ps-host1-input").addEventListener("change", (e) => handleHostUpload("host1", e.target, "Host 1"));
  el("#ps-host2-input").addEventListener("change", (e) => handleHostUpload("host2", e.target, "Host 2"));

  el("#ps-saved-host-pick").addEventListener("change", (e) => {
    const hid = e.target.value;
    if (!hid) return;
    const h = hosts.find((x) => x.id === hid);
    if (!h || !h.cameras?.length) return;
    flowState.host1 = { path: "", hostId: h.id, name: h.name, preview: h.cameras[0] };
    renderSlots();
    el("#ps-form-status").textContent = `Host '${h.name}' cargado en Host 1.`;
  });

  el("#ps-save-host-btn").addEventListener("click", async () => {
    const camPaths = [flowState.host1?.path, flowState.host2?.path].filter(Boolean);
    if (!camPaths.length) {
      el("#ps-form-status").textContent = flowState.host1?.hostId
        ? "Este Host ya está guardado."
        : "Sube primero una imagen en Host 1 para guardarlo.";
      return;
    }
    const defaultName = (flowState.host1?.name || "").replace(/\.[^.]+$/, "");
    const name = (window.prompt("Nombre del presentador / host:", defaultName) || "").trim();
    if (!name) return;
    const btn = el("#ps-save-host-btn");
    try {
      btn.disabled = true;
      el("#ps-form-status").textContent = "Guardando host…";
      const saved = await api("/api/podcast/hosts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, camera_images: camPaths }),
      });
      hosts.unshift(saved);
      renderSavedHostsSelect();
      el("#ps-saved-host-pick").value = saved.id;
      if (flowState.host1) {
        flowState.host1.hostId = saved.id;
        flowState.host1.name = saved.name;
      }
      renderSlots();
      el("#ps-form-status").textContent = `Host '${saved.name}' guardado.`;
    } catch (err) {
      el("#ps-form-status").textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });

  el("#ps-audio-input").addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      el("#ps-audio-drop-label").textContent = "⏳ Subiendo audio…";
      const up = await uploadFile(f);
      flowState.uploadedAudioPath = up.path;
      flowState.uploadedAudioName = f.name;
      el("#ps-audio-drop-label").textContent = `✅ Audio listo: ${f.name}`;
    } catch (err) {
      el("#ps-audio-drop-label").textContent = "❌ Error subiendo audio";
      el("#ps-form-status").textContent = err.message;
    }
  });

  el("#ps-tab-upload").addEventListener("click", () => {
    flowState.audioMode = "upload";
    syncAudioModeUI();
  });
  el("#ps-tab-omni").addEventListener("click", () => {
    flowState.audioMode = "omnivoice";
    syncAudioModeUI();
  });
  el("#ps-subtab-ai").addEventListener("click", () => {
    flowState.omniSubMode = "ai";
    syncOmniSubModeUI();
  });
  el("#ps-subtab-manual").addEventListener("click", () => {
    flowState.omniSubMode = "manual";
    syncOmniSubModeUI();
  });

  el("#ps-toggle-clone-btn").addEventListener("click", () => el("#ps-clone-box").classList.toggle("ps-hidden"));
  el("#ps-clone-cancel-btn").addEventListener("click", () => el("#ps-clone-box").classList.add("ps-hidden"));

  el("#ps-clone-save-btn").addEventListener("click", async () => {
    const name = el("#ps-clone-name").value.trim();
    const lang = el("#ps-clone-lang").value || "Spanish";
    const file = el("#ps-clone-file").files?.[0];
    if (!name || !file) {
      el("#ps-form-status").textContent = "Escribe un nombre y selecciona una muestra de voz.";
      return;
    }
    try {
      el("#ps-clone-save-btn").disabled = true;
      el("#ps-form-status").textContent = "Subiendo muestra y clonando voz…";
      const fd = new FormData();
      fd.append("file", file, file.name);
      const refRes = await fetch("/api/audio/references", { method: "POST", body: fd });
      const refData = await refRes.json();
      if (!refRes.ok || !refData.reference_id) throw new Error(refData.detail || "Error subiendo muestra de voz");

      const prof = await api("/api/audio/profiles", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          voice_type: "clone",
          reference_id: refData.reference_id,
          model_id: "omnivoice",
          language: lang,
        }),
      });
      const vRes = await api("/api/audio/profiles");
      voices = vRes.profiles || [];
      renderVoicesSelect(prof.id);
      el("#ps-clone-box").classList.add("ps-hidden");
      el("#ps-clone-name").value = "";
      el("#ps-form-status").textContent = `Voz '${name}' clonada y seleccionada.`;
    } catch (err) {
      el("#ps-form-status").textContent = err.message;
    } finally {
      el("#ps-clone-save-btn").disabled = false;
    }
  });

  ["#ps-model", "#ps-duration", "#ps-manual-script"].forEach((sel) => {
    el(sel).addEventListener("input", updateEstimate);
    el(sel).addEventListener("change", updateEstimate);
  });

  el("#ps-prepare-btn").addEventListener("click", async () => {
    if (!flowState.scenePath) {
      el("#ps-form-status").textContent = "Sube primero el Escenario de Podcast (<Picture 1>).";
      return;
    }
    const activeHosts = [flowState.host1, flowState.host2].filter(Boolean);
    if (!activeHosts.length) {
      el("#ps-form-status").textContent = "Sube al menos Host 1.";
      return;
    }

    const commonPayload = {
      scene_path: flowState.scenePath,
      person_paths: activeHosts.map((p) => p.path).filter(Boolean),
      host_id: activeHosts[0]?.hostId || "",
      video_model: el("#ps-model").value,
      ratio: el("#ps-ratio").value,
      steps: el("#ps-steps").value,
      notes: el("#ps-notes").value.trim(),
      auto_face_crop: el("#ps-opt-face").checked,
      generate_keyframe: el("#ps-opt-kf").checked,
      realism_lora: el("#ps-opt-realism").checked,
      crossview_lora: el("#ps-opt-crossview").checked,
      final_rtx_scale: el("#ps-opt-rtx").value,
    };

    try {
      el("#ps-prepare-btn").disabled = true;
      el("#ps-form-status").textContent =
        flowState.audioMode === "upload"
          ? "Transcribiendo con Whisper y dividiendo el audio en tramos cercanos a 10s…"
          : "Desarrollando el tema en un guion editable por tramos de ~10s…";

      let proj;
      if (flowState.audioMode === "upload") {
        if (!flowState.uploadedAudioPath) throw new Error("Sube primero el archivo de audio.");
        proj = await api("/api/podcast/plan-audio", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            ...commonPayload,
            audio_path: flowState.uploadedAudioPath,
            title: el("#ps-upload-title").value.trim() || flowState.uploadedAudioName,
          }),
        });
      } else {
        const voice_id = el("#ps-voice").value;
        if (!voice_id) throw new Error("Selecciona o clona una voz OmniVoice.");
        proj = await api("/api/podcast/plan", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            ...commonPayload,
            voice_id,
            topic: el("#ps-topic").value.trim(),
            manual_script: flowState.omniSubMode === "manual" ? el("#ps-manual-script").value.trim() : "",
            tone: el("#ps-tone").value,
            duration_minutes: Number(el("#ps-duration").value || 2),
          }),
        });
      }
      projects.unshift(proj);
      renderHistory();
      selectProject(proj);
      el("#ps-form-status").textContent = "Guion/ventanas listos para revisión. Edita los bloques y guárdalos; Producir generará audio OmniVoice y video H3 guiado por tramo.";
    } catch (err) {
      el("#ps-form-status").textContent = err.message;
    } finally {
      el("#ps-prepare-btn").disabled = false;
    }
  });

  el("#ps-keyframe-btn").addEventListener("click", async () => {
    if (!currentProject) return;
    try {
      el("#ps-keyframe-btn").disabled = true;
      el("#ps-stage-text").textContent = "Generando Keyframe HD (RTX 1080p + Qwen Image 2.1 Turbo)…";
      const updated = await api(`/api/podcast/projects/${encodeURIComponent(currentProject.id)}/keyframe`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      selectProject(updated);
    } catch (err) {
      el("#ps-stage-text").textContent = err.message;
    } finally {
      el("#ps-keyframe-btn").disabled = false;
    }
  });

  el("#ps-save-script-btn").addEventListener("click", async () => {
    if (!currentProject) return;
    const rows = [...el("#ps-segments").querySelectorAll(".ps-seg")];
    const segs = rows.map((row, i) => ({
      ...(currentProject.segments[i] || {}),
      text: row.querySelector(".ps-seg-text").value.trim(),
    }));
    const updated = await api(`/api/podcast/projects/${encodeURIComponent(currentProject.id)}/update`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        segments: segs,
        video_model: el("#ps-model").value,
        ratio: el("#ps-ratio").value,
        steps: el("#ps-steps").value,
      }),
    });
    selectProject(updated);
  });

  el("#ps-regen-btn").addEventListener("click", async () => {
    if (!currentProject) return;
    const updated = await api(`/api/podcast/projects/${encodeURIComponent(currentProject.id)}/regenerate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ video_model: el("#ps-model").value }),
    });
    selectProject(updated);
  });

  el("#ps-produce-btn").addEventListener("click", async () => {
    if (!currentProject) return;
    const updated = await api(`/api/podcast/projects/${encodeURIComponent(currentProject.id)}/produce`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        video_model: el("#ps-model").value,
        ratio: el("#ps-ratio").value,
        steps: el("#ps-steps").value,
        clip_seconds: Number((catalog.video_models || []).find((m) => m.id === el("#ps-model").value)?.clip_seconds || 9.5),
      }),
    });
    selectProject(updated);
  });

  el("#ps-cancel-prod-btn").addEventListener("click", async () => {
    if (!currentProject) return;
    const updated = await api(`/api/podcast/projects/${encodeURIComponent(currentProject.id)}/cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    selectProject(updated);
  });

  renderSlots();
  syncAudioModeUI();
  syncOmniSubModeUI();
  loadAll();
})();
