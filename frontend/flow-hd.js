/* Flow HD (Google Flow-style local workflow) UI & submission controller.
 * Independent script loaded after app.js and h3-identity.js.
 */
(() => {
  if (window.__feymanFlowHdLoaded) return;
  window.__feymanFlowHdLoaded = true;

  const PREFS_KEY = "feymanfield_flow_hd_prefs_v1";
  const state = {
    scenePath: "",
    sceneName: "",
    scenePreview: "",
    persons: [], // [{ path, name, preview }] max 2
    generateKeyframe: true,
    autoFaceCrop: true,
    realismLora: true,
    crossviewLora: false,
    finalRtxScale: "1.5",
  };

  function loadPrefs() {
    try {
      const raw = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}");
      if (typeof raw.generateKeyframe === "boolean") state.generateKeyframe = raw.generateKeyframe;
      if (typeof raw.autoFaceCrop === "boolean") state.autoFaceCrop = raw.autoFaceCrop;
      if (typeof raw.realismLora === "boolean") state.realismLora = raw.realismLora;
      if (typeof raw.crossviewLora === "boolean") state.crossviewLora = raw.crossviewLora;
      if (typeof raw.finalRtxScale === "string") state.finalRtxScale = raw.finalRtxScale;
    } catch (_) {}
  }

  function savePrefs() {
    try {
      localStorage.setItem(
        PREFS_KEY,
        JSON.stringify({
          generateKeyframe: state.generateKeyframe,
          autoFaceCrop: state.autoFaceCrop,
          realismLora: state.realismLora,
          crossviewLora: state.crossviewLora,
          finalRtxScale: state.finalRtxScale,
        })
      );
    } catch (_) {}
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

  async function uploadImageFile(file) {
    const fd = new FormData();
    fd.append("file", file, file.name);
    const res = await fetch("/api/uploads", { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.path) {
      throw new Error(data.detail || "No se pudo subir la imagen.");
    }
    return data;
  }

  function renderPanel() {
    const panel = document.querySelector("#flow-hd-panel");
    if (!panel) return;
    const modelSel = document.querySelector("#model");
    const curModelVal = String(modelSel?.value || "");
    const curModelLabel = String(modelSel?.selectedOptions?.[0]?.textContent || "H3 720p").trim();
    const isLtx = /ltx|10eros/i.test(curModelVal);
    panel.innerHTML = `
      <div class="flow-hd-head">
        <div>
          <span class="flow-hd-badge">FLOW HD · 1 CLIC</span>
          <strong id="flow-hd-pipeline-label">Escenario + Persona → 1080p RTX → Keyframe HD → ${escapeText(curModelLabel)} → RTX VSR</strong>
        </div>
        <button type="button" class="flow-hd-lib-btn" id="flow-hd-load-char" title="Cargar la foto principal del personaje seleccionado en la Biblioteca H3">
          👤 Usar personaje H3
        </button>
      </div>
      <div class="flow-hd-slots">
        <label class="flow-hd-drop ${state.scenePath ? "has-file" : ""}" id="flow-hd-scene-drop">
          <input type="file" id="flow-hd-scene-input" accept="image/*" hidden>
          ${
            state.scenePath
              ? `<img src="${state.scenePreview}" alt="Escenario"><div class="flow-hd-slot-meta"><b>&lt;Picture 1&gt; Escenario</b><span>${escapeText(state.sceneName)}</span></div><button type="button" class="flow-hd-clear" id="flow-hd-scene-clear" title="Quitar escenario">×</button>`
              : `<span class="flow-hd-plus">＋</span><b>&lt;Picture 1&gt; Escenario</b><small>Si es &lt;1080p se escala con RTX</small>`
          }
        </label>
        <label class="flow-hd-drop ${state.persons.length ? "has-file" : ""}" id="flow-hd-person-drop">
          <input type="file" id="flow-hd-person-input" accept="image/*" multiple hidden>
          ${
            state.persons.length
              ? `<div class="flow-hd-thumbs">${state.persons
                  .map(
                    (p, i) =>
                      `<div class="flow-hd-thumb"><img src="${p.preview}" alt="Persona ${i + 1}"><button type="button" class="flow-hd-thumb-rm" data-rm-person="${i}" title="Quitar">×</button></div>`
                  )
                  .join("")}</div><div class="flow-hd-slot-meta"><b>&lt;Picture 2&gt; Persona (${state.persons.length}/2)</b><span>${escapeText(state.persons.map((p) => p.name).join(", "))}</span></div>`
              : `<span class="flow-hd-plus">＋</span><b>&lt;Picture 2&gt; Persona(s)</b><small>Hasta 2 · Auto-rostro 1080p</small>`
          }
        </label>
      </div>
      <div class="flow-hd-opts">
        <label title="Recorta automáticamente el rostro de la persona principal y lo escala a 1080p con RTX SR como <Picture 3> para conservar ojos, nariz, labios y piel.">
          <input type="checkbox" id="flow-hd-opt-face" ${state.autoFaceCrop ? "checked" : ""}> Rostro 1080p (&lt;Pic 3&gt;)
        </label>
        <label title="Genera primero un Keyframe HD compuesto con Qwen Image 2.1 Turbo integrando a la persona en el escenario antes de animar en H3.">
          <input type="checkbox" id="flow-hd-opt-kf" ${state.generateKeyframe ? "checked" : ""}> Keyframe HD (Qwen)
        </label>
        <label title="Activa Realism People LoRA (0.65) para piel, iluminación y rasgos faciales naturales." id="flow-hd-wrap-realism" class="${isLtx ? "hidden" : ""}">
          <input type="checkbox" id="flow-hd-opt-realism" ${state.realismLora ? "checked" : ""}> Realism LoRA
        </label>
        <label title="Activa CrossView Warp v1 (0.75) cuando haya giros o desplazamientos laterales de cámara." id="flow-hd-wrap-crossview" class="${isLtx ? "hidden" : ""}">
          <input type="checkbox" id="flow-hd-opt-crossview" ${state.crossviewLora ? "checked" : ""}> CrossView Warp
        </label>
        <button type="button" class="flow-hd-lib-btn ${isLtx ? "" : "hidden"}" id="flow-hd-open-loras" title="Abrir el panel avanzado para activar y ajustar las LoRAs compatibles con este modelo LTX">
          🎛️ LoRAs LTX
        </button>
        <label class="flow-hd-rtx-select" title="Escalado final automático con NVIDIA RTX Video Super Resolution tras generar en 720p.">
          RTX Final:
          <select id="flow-hd-opt-rtx">
            <option value="1.5" ${state.finalRtxScale === "1.5" ? "selected" : ""}>1080p (1.5×)</option>
            <option value="2" ${state.finalRtxScale === "2" ? "selected" : ""}>1440p (2×)</option>
            <option value="" ${state.finalRtxScale === "" ? "selected" : ""}>Solo 720p</option>
          </select>
        </label>
      </div>
    `;

    panel.querySelector("#flow-hd-scene-input")?.addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      try {
        showToast("Subiendo escenario…");
        const up = await uploadImageFile(f);
        if (state.scenePreview && state.scenePreview.startsWith("blob:")) URL.revokeObjectURL(state.scenePreview);
        state.scenePath = up.path;
        state.sceneName = f.name;
        state.scenePreview = URL.createObjectURL(f);
        renderPanel();
        showToast("Escenario listo (<Picture 1>)");
      } catch (err) {
        showToast(err.message || "Error subiendo escenario");
      }
    });

    panel.querySelector("#flow-hd-scene-clear")?.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (state.scenePreview && state.scenePreview.startsWith("blob:")) URL.revokeObjectURL(state.scenePreview);
      state.scenePath = "";
      state.sceneName = "";
      state.scenePreview = "";
      renderPanel();
    });

    panel.querySelector("#flow-hd-person-input")?.addEventListener("change", async (e) => {
      const files = [...(e.target.files || [])].slice(0, Math.max(0, 2 - state.persons.length));
      if (!files.length) {
        showToast("Máximo 2 imágenes de persona en Flow HD");
        return;
      }
      try {
        showToast("Subiendo persona…");
        for (const f of files) {
          const up = await uploadImageFile(f);
          state.persons.push({ path: up.path, name: f.name, preview: URL.createObjectURL(f) });
        }
        renderPanel();
        showToast("Persona lista (<Picture 2>)");
      } catch (err) {
        showToast(err.message || "Error subiendo persona");
      }
    });

    panel.querySelectorAll("[data-rm-person]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        const idx = Number(btn.getAttribute("data-rm-person"));
        const removed = state.persons.splice(idx, 1)[0];
        if (removed?.preview?.startsWith("blob:")) URL.revokeObjectURL(removed.preview);
        renderPanel();
      });
    });

    panel.querySelector("#flow-hd-load-char")?.addEventListener("click", async () => {
      try {
        const res = await fetch("/api/h3/identities");
        const data = await res.json();
        const profiles = data.profiles || [];
        if (!profiles.length) {
          showToast("Aún no tienes personajes guardados en Avanzado → Identidad H3.");
          return;
        }
        const activeId = document.querySelector("#h3-id-profile-select")?.value;
        const prof = profiles.find((p) => p.id === activeId) || profiles[0];
        const photos = [
          ...(prof.photos?.main || []),
          ...(prof.photos?.front || []),
          ...(prof.photos?.three_quarter || []),
        ].filter((ph) => ph && ph.upload_path);
        if (!photos.length) {
          showToast(`El personaje "${prof.name}" aún no tiene fotos subidas.`);
          return;
        }
        state.persons = photos.slice(0, 2).map((ph) => ({
          path: ph.upload_path,
          name: `${prof.name} (${ph.name || "foto"})`,
          preview: ph.url || prof.thumbnail_url || "",
        }));
        renderPanel();
        showToast(`Personaje "${prof.name}" cargado en Flow HD (<Picture 2>)`);
      } catch (err) {
        showToast("No se pudo cargar la Biblioteca de personajes H3.");
      }
    });

    panel.querySelector("#flow-hd-opt-face")?.addEventListener("change", (e) => {
      state.autoFaceCrop = !!e.target.checked;
      savePrefs();
    });
    panel.querySelector("#flow-hd-opt-kf")?.addEventListener("change", (e) => {
      state.generateKeyframe = !!e.target.checked;
      savePrefs();
    });
    panel.querySelector("#flow-hd-opt-realism")?.addEventListener("change", (e) => {
      state.realismLora = !!e.target.checked;
      savePrefs();
    });
    panel.querySelector("#flow-hd-opt-crossview")?.addEventListener("change", (e) => {
      state.crossviewLora = !!e.target.checked;
      savePrefs();
    });
    panel.querySelector("#flow-hd-opt-rtx")?.addEventListener("change", (e) => {
      state.finalRtxScale = String(e.target.value || "");
      savePrefs();
    });
    panel.querySelector("#flow-hd-open-loras")?.addEventListener("click", () => {
      const advBtn = document.querySelector("#advanced-settings-toggle");
      const advPanel = document.querySelector("#advanced-settings-panel");
      if (advPanel && advPanel.classList.contains("hidden") && advBtn) {
        advBtn.click();
      } else if (typeof loadAdvancedOptions === "function") {
        loadAdvancedOptions();
      }
      advPanel?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  }

  function escapeText(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function isFlowHdActive() {
    return typeof selectedMode !== "undefined" && selectedMode === "FlowHD";
  }

  let flowHdWasActive = false;

  function isFlowHdCompatibleModel(val) {
    return /minimax_h3|ltx2_|ltxv_/i.test(String(val || ""));
  }

  function syncFlowHdModelUI() {
    const modelSel = document.querySelector("#model");
    if (!modelSel) return;
    const val = String(modelSel.value || "");
    const labelText = String(modelSel.selectedOptions?.[0]?.textContent || "H3 720p").trim();
    const isLtx = /ltx|10eros/i.test(val);
    const pipeLabel = document.querySelector("#flow-hd-pipeline-label");
    if (pipeLabel) {
      pipeLabel.textContent = `Escenario + Persona → 1080p RTX → Keyframe HD → ${labelText}${isLtx ? " + LoRAs" : ""} → RTX VSR`;
    }
    document.querySelector("#flow-hd-wrap-realism")?.classList.toggle("hidden", isLtx);
    document.querySelector("#flow-hd-wrap-crossview")?.classList.toggle("hidden", isLtx);
    document.querySelector("#flow-hd-open-loras")?.classList.toggle("hidden", !isLtx);
    if (isLtx) {
      const kfCb = document.querySelector("#flow-hd-opt-kf");
      if (kfCb && !kfCb.checked) {
        kfCb.checked = true;
        state.generateKeyframe = true;
      }
    }
  }

  function syncFlowHdVisibility() {
    const panel = document.querySelector("#flow-hd-panel");
    if (!panel) return;
    const active = isFlowHdActive();
    panel.classList.toggle("hidden", !active);
    if (active) {
      // Hide duplicate reference panels when Flow HD dedicated panel is active
      document.querySelector("#references-control")?.classList.add("hidden");
      document.querySelector("#h3-reference-control")?.classList.add("hidden");
      const label = document.querySelector("#mode-current-label");
      if (label) label.textContent = "Flow HD (Escenario + Persona)";
      // Only set default model on initial entry into FlowHD if current model isn't an H3 or LTX video model
      const modelSel = document.querySelector("#model");
      if (modelSel && !flowHdWasActive && !isFlowHdCompatibleModel(modelSel.value)) {
        const opt = [...modelSel.options].find((o) => !o.disabled && o.value.includes("minimax_h3_ref2va_fused_turbo"));
        if (opt) {
          modelSel.value = opt.value;
          modelSel.dispatchEvent(new Event("change", { bubbles: true }));
        }
      }
      syncFlowHdModelUI();
    }
    flowHdWasActive = active;
  }

  async function submitFlowHdJob(btn) {
    const promptText = String(document.querySelector("#prompt")?.value || "").trim();
    if (!promptText) {
      showToast("Escribe el prompt describiendo qué hace la persona en la escena.");
      return;
    }
    if (!state.scenePath) {
      showToast("Sube primero la imagen de Escenario (<Picture 1>).");
      return;
    }
    if (!state.persons.length) {
      showToast("Sube al menos una imagen de Persona (<Picture 2>) o carga un personaje H3.");
      return;
    }

    btn.disabled = true;
    btn.textContent = "Iniciando Flow HD…";
    try {
      const modelSel = document.querySelector("#model");
      const selectedModelId = String(modelSel?.value || "maestro:minimax_h3_ref2va_fused_turbo");
      const selectedModelName = String(modelSel?.selectedOptions?.[0]?.textContent || "H3 720p").trim();
      const isLtx = /ltx|10eros/i.test(selectedModelId);
      const ratio = document.querySelector("#ratio")?.value || "16:9";
      const resolution = document.querySelector("#resolution")?.value || "720p";
      const duration = Number(document.querySelector("#duration")?.value || 5);
      const gpuId = document.querySelector("#gpu-select")?.value || "auto";
      const precision = document.querySelector("#precision-select")?.value || "auto";
      const stepsRaw = document.querySelector("#steps")?.value;
      const steps = stepsRaw ? Number(stepsRaw) : null;
      const ltx25VideoVae = document.querySelector('input[name="advanced-vae"]:checked')?.value || (typeof advancedVideoVae !== "undefined" ? advancedVideoVae : "fast");
      const loras = typeof selectedLoras !== "undefined" && selectedLoras instanceof Map
        ? [...selectedLoras.entries()].map(([name, strength]) => ({ name, strength }))
        : [];
      const seedRandom = document.querySelector("#advanced-seed-random")?.checked;
      const seedRaw = document.querySelector("#advanced-seed")?.value;
      const seed = seedRandom || seedRaw === "" || seedRaw == null ? null : Number(seedRaw);

      const res = await fetch("/api/generations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode: "FlowHD",
          kind: "video",
          model_id: selectedModelId,
          prompt: promptText,
          ratio,
          resolution,
          duration,
          gpu_id: gpuId,
          precision,
          steps,
          ltx25_video_vae: ltx25VideoVae,
          loras,
          seed,
          flow_hd: {
            scene_path: state.scenePath,
            person_paths: state.persons.map((p) => p.path),
            generate_keyframe: isLtx ? true : state.generateKeyframe,
            auto_face_crop: state.autoFaceCrop,
            realism_lora: isLtx ? false : state.realismLora,
            realism_strength: 0.65,
            crossview_lora: isLtx ? false : state.crossviewLora,
            crossview_strength: 0.75,
            final_rtx_scale: state.finalRtxScale,
          },
        }),
      });
      const job = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(job.detail || "No se pudo iniciar Flow HD.");
      }
      if (typeof activeJob !== "undefined") activeJob = job.id;
      if (typeof showStage === "function") {
        showStage({
          ...job,
          mode: "FlowHD",
          status: "queued",
          message: "Preparando pipeline automático Flow HD…",
          model_name: job.model_name || `Flow HD · Keyframe Qwen + ${selectedModelName} + RTX VSR`,
        });
      }
      if (typeof pollJob === "function") pollJob(job.id);
      showToast(`Flow HD iniciado (1080p refs → Keyframe → ${selectedModelName} → RTX VSR)`);
    } catch (err) {
      showToast(err.message || "Error al iniciar Flow HD");
    } finally {
      btn.disabled = false;
      btn.innerHTML = "Generar <span>↗</span>";
    }
  }

  function init() {
    loadPrefs();
    if (typeof videoModes !== "undefined" && videoModes instanceof Set) {
      videoModes.add("FlowHD");
    }
    renderPanel();
    syncFlowHdVisibility();

    // Intercept #generate in capture phase when FlowHD is active
    const genBtn = document.querySelector("#generate");
    if (genBtn && !genBtn.dataset.flowHdBound) {
      genBtn.dataset.flowHdBound = "1";
      genBtn.addEventListener(
        "click",
        (ev) => {
          if (!isFlowHdActive()) return;
          ev.preventDefault();
          ev.stopImmediatePropagation();
          submitFlowHdJob(genBtn);
        },
        true
      );
    }

    // Observe mode clicks (both native #mode-menu and #video-options-rebuilt)
    document.addEventListener("click", (ev) => {
      const btn = ev.target?.closest?.("[data-mode], .video-option-item");
      if (!btn) return;
      setTimeout(syncFlowHdVisibility, 40);
      setTimeout(syncFlowHdVisibility, 180);
    });

    // Sync Flow HD header/options when the user switches between H3 and LTX models
    document.querySelector("#model")?.addEventListener("change", () => {
      if (isFlowHdActive()) syncFlowHdModelUI();
    });

    // Periodic lightweight sync in case mode changes programmatically
    setInterval(syncFlowHdVisibility, 600);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
