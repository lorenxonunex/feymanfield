/* MiniMax H3 DWD (0% Video VAE Decoder + NVIDIA RTX Super Resolution VSR)
 * Independent UI & submission controller for Crear -> Video -> MiniMax H3 DWD.
 */
(() => {
  if (window.__feymanMiniMaxH3DwdLoaded) return;
  window.__feymanMiniMaxH3DwdLoaded = true;

  const PREFS_KEY = "feymanfield_minimax_h3_dwd_prefs_v1";
  const state = {
    steps: 4,
    rtxScale: "1.5",
    rtxQuality: "ULTRA",
    colorCalibration: true,
    faceLock: true,
    firstFramePath: "",
    firstFrameName: "",
    firstFramePreview: "",
    lastFramePath: "",
    lastFrameName: "",
    lastFramePreview: "",
    faceRefPath: "",
    faceRefName: "",
    faceRefPreview: "",
  };

  let wasActive = false;

  function injectStyles() {
    if (document.getElementById("h3-dwd-scoped-style")) return;
    const style = document.createElement("style");
    style.id = "h3-dwd-scoped-style";
    style.textContent = `
      .composer.h3-dwd-active {
        overflow-y: auto !important;
        scrollbar-width: thin;
        scrollbar-color: #3a4458 transparent;
      }
      .composer.h3-dwd-active textarea#prompt {
        height: 96px !important;
        min-height: 76px !important;
        padding: 12px 0 8px !important;
        font-size: 16px !important;
      }
      .composer.h3-dwd-active .control-bottom-row {
        grid-template-columns: 1fr !important;
      }
      .composer.h3-dwd-active .model-and-precision-col {
        display: none !important;
      }
      .composer.h3-dwd-active .image-prompt-enhance {
        margin: 6px 0 !important;
        padding: 8px 10px !important;
      }
      #h3-dwd-panel {
        margin: 8px 0 4px !important;
        padding: 10px 12px !important;
        border: 1px solid rgba(16, 185, 129, 0.35);
        border-radius: 12px;
        background: linear-gradient(155deg, rgba(14, 24, 30, 0.94), rgba(16, 20, 26, 0.96));
      }
      .h3-dwd-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        flex-wrap: wrap;
        margin-bottom: 8px;
      }
      .h3-dwd-badge {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        padding: 3px 8px;
        border-radius: 999px;
        font-size: 10px;
        font-weight: 800;
        letter-spacing: 0.04em;
        background: linear-gradient(135deg, #0ea5e9, #10b981);
        color: #041017;
      }
      .h3-dwd-sub {
        font-size: 11px;
        color: #b7c2d0;
      }
      .h3-dwd-grid {
        display: grid;
        grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr) minmax(0, 1fr);
        gap: 8px;
        align-items: end;
      }
      @media (max-width: 720px) {
        .h3-dwd-grid { grid-template-columns: 1fr; }
      }
      .h3-dwd-field {
        display: flex;
        flex-direction: column;
        gap: 3px;
        font-size: 11px;
        color: #aeb8c7;
        min-width: 0;
      }
      .h3-dwd-field select {
        width: 100%;
        height: 32px;
        padding: 0 8px;
        border: 1px solid #343c48;
        border-radius: 8px;
        background: #141820;
        color: #f1f5f9;
        font: inherit;
        font-size: 11px;
        outline: 0;
      }
      .h3-dwd-field select:disabled {
        opacity: 0.45;
        cursor: not-allowed;
      }
      .h3-dwd-row2 {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-top: 8px;
        flex-wrap: wrap;
      }
      .h3-dwd-frame-btn {
        flex: 1 1 150px;
        min-width: 0;
        display: inline-flex;
        align-items: center;
        gap: 7px;
        height: 34px;
        padding: 0 10px;
        border: 1px dashed #3b4656;
        border-radius: 8px;
        background: rgba(255, 255, 255, 0.025);
        color: #cbd5e1;
        font-size: 11px;
        cursor: pointer;
        position: relative;
        overflow: hidden;
      }
      .h3-dwd-frame-btn:hover {
        border-color: #10b981;
        color: #f8fafc;
      }
      .h3-dwd-frame-btn.has-file {
        border-style: solid;
        border-color: rgba(16, 185, 129, 0.55);
        background: rgba(16, 185, 129, 0.08);
      }
      .h3-dwd-frame-btn img {
        width: 24px;
        height: 24px;
        border-radius: 4px;
        object-fit: cover;
        flex: 0 0 24px;
      }
      .h3-dwd-frame-btn span {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        flex: 1;
      }
      .h3-dwd-frame-clear {
        border: 0;
        background: rgba(0, 0, 0, 0.45);
        color: #fca5a5;
        width: 20px;
        height: 20px;
        border-radius: 999px;
        font-size: 13px;
        line-height: 1;
        cursor: pointer;
        flex: 0 0 20px;
      }
      .h3-dwd-cal {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        height: 34px;
        padding: 0 10px;
        border-radius: 8px;
        border: 1px solid rgba(255, 255, 255, 0.09);
        background: rgba(255, 255, 255, 0.03);
        font-size: 11px;
        color: #cbd5e1;
        cursor: pointer;
        white-space: nowrap;
      }
      .h3-dwd-cal input {
        accent-color: #10b981;
        margin: 0;
      }
    `;
    document.head.appendChild(style);
  }

  function loadPrefs() {
    try {
      const raw = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}");
      if ([2, 4, 6, 8].includes(Number(raw.steps))) state.steps = Number(raw.steps);
      if (["", "1.5", "2", "3"].includes(String(raw.rtxScale ?? ""))) state.rtxScale = String(raw.rtxScale ?? "");
      if (["ULTRA", "HIGH", "MEDIUM"].includes(String(raw.rtxQuality || ""))) state.rtxQuality = String(raw.rtxQuality);
      if (typeof raw.colorCalibration === "boolean") state.colorCalibration = raw.colorCalibration;
      if (typeof raw.faceLock === "boolean") state.faceLock = raw.faceLock;
    } catch (_) {}
  }

  function savePrefs() {
    try {
      localStorage.setItem(
        PREFS_KEY,
        JSON.stringify({
          steps: state.steps,
          rtxScale: state.rtxScale,
          rtxQuality: state.rtxQuality,
          colorCalibration: state.colorCalibration,
          faceLock: state.faceLock,
        })
      );
    } catch (_) {}
  }

  function esc(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function showToast(msg) {
    if (typeof toast === "function") return toast(msg);
    const el = document.querySelector("#toast");
    if (el) {
      el.textContent = msg;
      el.classList.add("show");
      setTimeout(() => el.classList.remove("show"), 2600);
    }
  }

  function isActive() {
    return typeof selectedMode !== "undefined" && selectedMode === "MiniMaxH3DWD";
  }

  function pipelineSummary() {
    const rtxTxt = state.rtxScale
      ? ` → RTX VSR ${state.rtxScale}× (${state.rtxQuality})`
      : " · Nativo H3";
    const faceTxt = state.faceLock ? " · 🔒 Rostro HD 1080p" : "";
    return `SolH3DWDHead (~9s, 9.7×)${faceTxt}${rtxTxt}`;
  }

  async function uploadFrame(file) {
    const fd = new FormData();
    fd.append("file", file, file.name);
    const res = await fetch("/api/uploads", { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.path) {
      throw new Error(data.detail || `No se pudo subir ${file.name}`);
    }
    return data;
  }

  function renderPanel() {
    const panel = document.querySelector("#h3-dwd-panel");
    if (!panel) return;

    panel.innerHTML = `
      <div class="h3-dwd-head">
        <span class="h3-dwd-badge">⚡ MINIMAX H3 DWD · 0% VIDEO VAE</span>
        <span class="h3-dwd-sub" id="h3-dwd-pipeline-label">${esc(pipelineSummary())}</span>
      </div>

      <div class="h3-dwd-grid">
        <label class="h3-dwd-field">
          <span>✨ NVIDIA RTX Super Resolution (VSR)</span>
          <select id="h3-dwd-rtx-scale">
            <option value="" ${state.rtxScale === "" ? "selected" : ""}>Desactivado (nativo H3)</option>
            <option value="1.5" ${state.rtxScale === "1.5" ? "selected" : ""}>RTX VSR · 1.5× (720p→1080p)</option>
            <option value="2" ${state.rtxScale === "2" ? "selected" : ""}>RTX VSR · 2× (480p→960p / 720p→1440p)</option>
            <option value="3" ${state.rtxScale === "3" ? "selected" : ""}>RTX VSR · 3× (Máx. escalado)</option>
          </select>
        </label>

        <label class="h3-dwd-field">
          <span>Calidad RTX VSR</span>
          <select id="h3-dwd-rtx-quality" ${state.rtxScale ? "" : "disabled"}>
            <option value="ULTRA" ${state.rtxQuality === "ULTRA" ? "selected" : ""}>ULTRA (recomendado)</option>
            <option value="HIGH" ${state.rtxQuality === "HIGH" ? "selected" : ""}>HIGH · Balance</option>
            <option value="MEDIUM" ${state.rtxQuality === "MEDIUM" ? "selected" : ""}>MEDIUM · Rápido</option>
          </select>
        </label>

        <label class="h3-dwd-field">
          <span>Pasos H3 Pruned</span>
          <select id="h3-dwd-steps">
            <option value="4" ${state.steps === 4 ? "selected" : ""}>4 pasos · Turbo</option>
            <option value="6" ${state.steps === 6 ? "selected" : ""}>6 pasos · Detalle</option>
            <option value="8" ${state.steps === 8 ? "selected" : ""}>8 pasos · Máx.</option>
          </select>
        </label>
      </div>

      <div class="h3-dwd-row2">
        <label class="h3-dwd-frame-btn ${state.firstFramePath ? "has-file" : ""}" title="Opcional · Primer fotograma (I2V)">
          <input type="file" id="h3-dwd-start-input" accept="image/*" hidden>
          ${
            state.firstFramePath
              ? `<img src="${state.firstFramePreview}" alt=""><span>1er frame: ${esc(state.firstFrameName)}</span><button type="button" class="h3-dwd-frame-clear" id="h3-dwd-start-clear" title="Quitar">×</button>`
              : `<b>＋</b><span>Primer frame (opcional)</span>`
          }
        </label>

        <label class="h3-dwd-frame-btn ${state.lastFramePath ? "has-file" : ""}" title="Opcional · Último fotograma">
          <input type="file" id="h3-dwd-end-input" accept="image/*" hidden>
          ${
            state.lastFramePath
              ? `<img src="${state.lastFramePreview}" alt=""><span>Últ. frame: ${esc(state.lastFrameName)}</span><button type="button" class="h3-dwd-frame-clear" id="h3-dwd-end-clear" title="Quitar">×</button>`
              : `<b>＋</b><span>Último frame (opcional)</span>`
          }
        </label>

        <label class="h3-dwd-frame-btn ${state.faceRefPath ? "has-file" : ""}" title="Opcional · Foto extra del rostro (si se deja vacío se recorta automáticamente del Primer frame a 1080p RTX)">
          <input type="file" id="h3-dwd-face-input" accept="image/*" hidden>
          ${
            state.faceRefPath
              ? `<img src="${state.faceRefPreview}" alt=""><span>Rostro: ${esc(state.faceRefName)}</span><button type="button" class="h3-dwd-frame-clear" id="h3-dwd-face-clear" title="Quitar">×</button>`
              : `<b>👤</b><span>Rostro ref (auto)</span>`
          }
        </label>

        <label class="h3-dwd-cal" title="Técnica Flow HD: recorta automáticamente la cara, la estandariza a 1080p con RTX SR y la fija con H3 Ref2VA para que no cambie el rostro.">
          <input type="checkbox" id="h3-dwd-face-lock" ${state.faceLock ? "checked" : ""}>
          <span>🔒 Rostro HD 1080p</span>
        </label>

        <label class="h3-dwd-cal" title="Calibración afín RGB de SolH3DWDHead sobre H3 Pruned Fused Turbo8 (0 ms extra, elimina velo gris).">
          <input type="checkbox" id="h3-dwd-color-cal" ${state.colorCalibration ? "checked" : ""}>
          <span>Color H3 Cal.</span>
        </label>
      </div>
    `;

    panel.querySelector("#h3-dwd-rtx-scale")?.addEventListener("change", (e) => {
      state.rtxScale = String(e.target.value || "");
      savePrefs();
      const qSel = panel.querySelector("#h3-dwd-rtx-quality");
      if (qSel) qSel.disabled = !state.rtxScale;
      const lbl = panel.querySelector("#h3-dwd-pipeline-label");
      if (lbl) lbl.textContent = pipelineSummary();
    });

    panel.querySelector("#h3-dwd-rtx-quality")?.addEventListener("change", (e) => {
      state.rtxQuality = String(e.target.value || "ULTRA");
      savePrefs();
      const lbl = panel.querySelector("#h3-dwd-pipeline-label");
      if (lbl) lbl.textContent = pipelineSummary();
    });

    panel.querySelector("#h3-dwd-steps")?.addEventListener("change", (e) => {
      state.steps = Number(e.target.value || 4);
      savePrefs();
      const lbl = panel.querySelector("#h3-dwd-pipeline-label");
      if (lbl) lbl.textContent = pipelineSummary();
    });

    panel.querySelector("#h3-dwd-color-cal")?.addEventListener("change", (e) => {
      state.colorCalibration = !!e.target.checked;
      savePrefs();
    });

    panel.querySelector("#h3-dwd-face-lock")?.addEventListener("change", (e) => {
      state.faceLock = !!e.target.checked;
      savePrefs();
      const lbl = panel.querySelector("#h3-dwd-pipeline-label");
      if (lbl) lbl.textContent = pipelineSummary();
    });

    panel.querySelector("#h3-dwd-face-input")?.addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      try {
        const up = await uploadFrame(f);
        state.faceRefPath = up.path;
        state.faceRefName = f.name;
        state.faceRefPreview = URL.createObjectURL(f);
        state.faceLock = true;
        savePrefs();
        renderPanel();
      } catch (err) {
        showToast(err.message || "Error al subir referencia de rostro");
      }
    });

    panel.querySelector("#h3-dwd-face-clear")?.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      state.faceRefPath = "";
      state.faceRefName = "";
      state.faceRefPreview = "";
      renderPanel();
    });

    panel.querySelector("#h3-dwd-start-input")?.addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      try {
        const up = await uploadFrame(f);
        state.firstFramePath = up.path;
        state.firstFrameName = f.name;
        state.firstFramePreview = URL.createObjectURL(f);
        renderPanel();
      } catch (err) {
        showToast(err.message || "Error al subir primer frame");
      }
    });

    panel.querySelector("#h3-dwd-end-input")?.addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      try {
        const up = await uploadFrame(f);
        state.lastFramePath = up.path;
        state.lastFrameName = f.name;
        state.lastFramePreview = URL.createObjectURL(f);
        renderPanel();
      } catch (err) {
        showToast(err.message || "Error al subir último frame");
      }
    });

    panel.querySelector("#h3-dwd-start-clear")?.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      state.firstFramePath = "";
      state.firstFrameName = "";
      state.firstFramePreview = "";
      renderPanel();
    });

    panel.querySelector("#h3-dwd-end-clear")?.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      state.lastFramePath = "";
      state.lastFrameName = "";
      state.lastFramePreview = "";
      renderPanel();
    });
  }

  function applyResolutionAndDurationLimits(active) {
    document.querySelectorAll("#resolution-menu [data-control-select='resolution']").forEach((btn) => {
      const v = btn.dataset.value || "";
      if (active) {
        btn.classList.toggle("hidden", !["480p", "580p", "720p"].includes(v));
      } else {
        btn.classList.remove("hidden");
      }
    });
    if (active) {
      const resSel = document.querySelector("#resolution");
      const resDisp = document.querySelector("#resolution-display");
      if (resSel && !["480p", "580p", "720p"].includes(resSel.value)) {
        resSel.value = "720p";
        if (resDisp) resDisp.textContent = "720p";
      }
      const durInput = document.querySelector("#duration");
      const durRange = document.querySelector("#duration-range");
      const durNum = document.querySelector("#duration-number");
      const durDisp = document.querySelector("#duration-display");
      const curDur = Number(durInput?.value || 5);
      const clamped = Math.max(5, Math.min(15, curDur || 5));
      if (durRange) {
        durRange.min = "5";
        durRange.max = "15";
        durRange.value = String(clamped);
      }
      if (durNum) {
        durNum.min = "5";
        durNum.max = "15";
        durNum.value = clamped.toFixed(1);
      }
      if (durInput) durInput.value = String(clamped);
      if (durDisp) durDisp.textContent = `${clamped.toFixed(1)}s`;
    } else if (wasActive) {
      const durRange = document.querySelector("#duration-range");
      const durNum = document.querySelector("#duration-number");
      if (durRange) {
        durRange.min = "1";
        durRange.max = "300";
      }
      if (durNum) {
        durNum.min = "1";
        durNum.max = "300";
      }
    }
  }

  function syncVisibility() {
    const active = isActive();
    const panel = document.querySelector("#h3-dwd-panel");
    const composer = document.querySelector(".composer");
    if (!panel) return;
    panel.classList.toggle("hidden", !active);
    composer?.classList.toggle("h3-dwd-active", active);

    if (active) {
      const lbl = document.querySelector("#mode-current-label");
      if (lbl) lbl.textContent = "MiniMax H3 DWD";
      const stageMode = document.querySelector("#stage-mode");
      if (stageMode) stageMode.textContent = "MINIMAX H3 DWD · 0% VAE";
      const monModel = document.querySelector("#monitor-model");
      if (monModel) monModel.textContent = "MiniMax H3 DWD · SolH3";
      const promptEl = document.querySelector("#prompt");
      if (promptEl) {
        promptEl.placeholder = "Describe el video con audio sincronizado (MiniMax H3 DWD · 0% Video VAE)…";
      }
      document.querySelector("#profile-picker")?.classList.add("hidden");
      document.querySelector("#steps-toggle")?.closest(".control-select-wrap")?.classList.add("hidden");
      document.querySelector("#ratio-toggle")?.closest(".control-select-wrap")?.classList.remove("hidden");
      document.querySelector("#system-monitor")?.classList.remove("hidden");
      document.querySelector("#references-control")?.classList.add("hidden");
      document.querySelector("#pi-h3-control")?.classList.add("hidden");
      document.querySelector("#flow-hd-panel")?.classList.add("hidden");
      applyResolutionAndDurationLimits(true);
    } else if (wasActive) {
      document.querySelector("#profile-picker")?.classList.remove("hidden");
      document.querySelector("#steps-toggle")?.closest(".control-select-wrap")?.classList.remove("hidden");
      applyResolutionAndDurationLimits(false);
    }
    wasActive = active;
  }

  async function submitJob(btn) {
    const promptText = String(document.querySelector("#prompt")?.value || "").trim();
    if (!promptText) {
      showToast("Escribe un prompt describiendo el video para MiniMax H3 DWD.");
      return;
    }

    btn.disabled = true;
    btn.textContent = "Iniciando H3 DWD…";
    try {
      const ratio = document.querySelector("#ratio")?.value || "16:9";
      const rawRes = document.querySelector("#resolution")?.value || "720p";
      const resolution = ["480p", "580p", "720p"].includes(rawRes) ? rawRes : "720p";
      const rawDur = Number(document.querySelector("#duration")?.value || 5);
      const duration = Math.max(5, Math.min(15, Number.isFinite(rawDur) ? rawDur : 5));
      const gpuId = document.querySelector("#gpu-select")?.value || "auto";
      const seedRandom = document.querySelector("#advanced-seed-random")?.checked;
      const seedRaw = document.querySelector("#advanced-seed")?.value;
      const seed = seedRandom || seedRaw === "" || seedRaw == null ? null : Number(seedRaw);

      const res = await fetch("/api/generations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode: "MiniMaxH3DWD",
          kind: "video",
          model_id: "local:minimax-h3-dwd",
          prompt: promptText,
          ratio,
          resolution,
          duration,
          gpu_id: gpuId,
          seed,
          h3_dwd_steps: state.steps,
          h3_dwd_color_calibration: state.colorCalibration,
          h3_dwd_face_lock: state.faceLock,
          rtx_video_super_resolution: state.rtxScale,
          rtx_vsr_quality: state.rtxQuality,
          image_start: state.firstFramePath,
          image_end: state.lastFramePath,
          face_ref: state.faceRefPath,
        }),
      });
      const job = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(job.detail || "No se pudo iniciar MiniMax H3 DWD.");
      }

      if (typeof activeJob !== "undefined") activeJob = job.id;
      const rtxTag = state.rtxScale ? ` + RTX VSR ${state.rtxScale}×` : "";
      if (typeof showStage === "function") {
        showStage({
          ...job,
          mode: "MiniMaxH3DWD",
          status: "queued",
          message: `Preparando MiniMax H3 DWD (0% Video VAE${rtxTag})…`,
          model_name: job.model_name || `MiniMax H3 DWD · 0% VAE${rtxTag}`,
        });
      }
      if (typeof pollJob === "function") pollJob(job.id);
      showToast(`MiniMax H3 DWD iniciado (${resolution}, ${state.steps} pasos, 0% VAE${rtxTag})`);
    } catch (err) {
      showToast(err.message || "Error al iniciar MiniMax H3 DWD");
    } finally {
      btn.disabled = false;
      btn.innerHTML = "Generar <span>↗</span>";
    }
  }

  function init() {
    injectStyles();
    loadPrefs();
    if (typeof videoModes !== "undefined" && videoModes instanceof Set) {
      videoModes.add("MiniMaxH3DWD");
    }
    renderPanel();
    syncVisibility();

    const genBtn = document.querySelector("#generate");
    if (genBtn && !genBtn.dataset.h3DwdBound) {
      genBtn.dataset.h3DwdBound = "1";
      genBtn.addEventListener(
        "click",
        (ev) => {
          if (!isActive()) return;
          ev.preventDefault();
          ev.stopImmediatePropagation();
          submitJob(genBtn);
        },
        true
      );
    }

    document.addEventListener("click", (ev) => {
      const btn = ev.target?.closest?.("[data-mode], .video-option, .video-option-item");
      if (!btn) return;
      setTimeout(syncVisibility, 30);
      setTimeout(syncVisibility, 150);
    });

    setInterval(syncVisibility, 600);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
