(() => {
  const root = document.querySelector("#view-vision-prompt");
  if (!root || root.dataset.vpInit === "1") return;
  root.dataset.vpInit = "1";

  const HISTORY_KEY = "feymanfield_vision_prompt_history_v1";

  root.innerHTML = `
    <div class="vp-header">
      <div>
        <p class="eyebrow">FEYMANFIELD · VISIÓN IA LOCAL</p>
        <h2>🔍 Imagen → Prompt</h2>
        <p class="muted">Sube, arrastra o pega (Ctrl+V) cualquier imagen y Qwen3-VL genera el prompt más exacto posible para replicarla.</p>
      </div>
      <div class="vp-header-badges">
        <span class="vp-pill" id="vp-engine-pill">● Qwen3-VL 4B · Local</span>
        <button type="button" class="vp-pill-btn" id="vp-unload-btn" title="Liberar VRAM ahora">🧹 Liberar VRAM</button>
      </div>
    </div>

    <div class="vp-grid">
      <section class="vp-card">
        <div class="vp-dropzone" id="vp-dropzone" tabindex="0" role="button" aria-label="Subir o pegar imagen">
          <div class="vp-drop-empty" id="vp-drop-empty">
            <span class="vp-drop-icon">🖼️</span>
            <strong>Haz clic, arrastra una imagen o presiona Ctrl+V</strong>
            <span class="muted">PNG, JPG o WebP · Hasta 20 MB</span>
          </div>
          <img class="vp-preview hidden" id="vp-preview" alt="Vista previa">
          <input type="file" id="vp-file-input" accept="image/png,image/jpeg,image/webp" class="hidden">
        </div>

        <div class="vp-img-bar">
          <span id="vp-img-info">Sin imagen seleccionada</span>
          <button type="button" class="vp-pill-btn hidden" id="vp-clear-img">✕ Quitar</button>
        </div>

        <div class="vp-controls">
          <div class="vp-field">
            <label for="vp-mode">Tipo de prompt</label>
            <select id="vp-mode">
              <option value="exact_image" selected>🎯 Replicación Exacta (Imagen · Flux / Qwen / Z-Image)</option>
              <option value="video_prompt">🎬 Prompt para Video (MiniMax H3 / LTX-2.5)</option>
              <option value="structured">📋 Ficha Técnica + Prompt Final</option>
            </select>
          </div>

          <div class="vp-row">
            <div class="vp-field">
              <label for="vp-lang">Idioma</label>
              <select id="vp-lang">
                <option value="en" selected>🇬🇧 Inglés (Más fiel en IA)</option>
                <option value="es">🇪🇸 Español</option>
              </select>
            </div>
            <div class="vp-field">
              <label for="vp-detail">Velocidad / Detalle</label>
              <select id="vp-detail">
                <option value="ultra" selected>🔬 Ultra-Exacto (~14s)</option>
                <option value="fast">⚡ Rápido (~6s)</option>
              </select>
            </div>
          </div>

          <div class="vp-field">
            <label for="vp-extra">Enfoque extra (opcional)</label>
            <input type="text" id="vp-extra" maxlength="300" placeholder="Ej: prioriza rasgos faciales, lentes e iluminación...">
          </div>

          <button type="button" class="vp-primary-btn" id="vp-analyze-btn" disabled>
            ✨ Extraer Prompt Exacto
          </button>
        </div>
      </section>

      <section class="vp-card">
        <div class="vp-status-bar">
          <span id="vp-status-text">Sube una imagen para comenzar</span>
          <span class="vp-status-meta" id="vp-status-meta"></span>
        </div>

        <textarea id="vp-output" class="vp-output-area" placeholder="Aquí aparecerá el prompt exacto generado por Qwen3-VL..."></textarea>

        <div class="vp-actions">
          <button type="button" class="vp-action-btn" id="vp-copy-btn" disabled>📋 Copiar Prompt</button>
          <button type="button" class="vp-action-btn" id="vp-send-image-btn" disabled>🖼️ Enviar a Crear → Imagen</button>
          <button type="button" class="vp-action-btn" id="vp-send-video-btn" disabled>⚡ Enviar a MiniMax H3 DWD</button>
        </div>
      </section>
    </div>

    <section class="vp-history-section">
      <div class="vp-history-head">
        <h3 style="margin:0;font-size:1rem;">🕒 Prompts extraídos recientes</h3>
        <button type="button" class="vp-pill-btn" id="vp-clear-history">Limpiar historial</button>
      </div>
      <div class="vp-history-grid" id="vp-history-grid"></div>
    </section>
  `;

  const dropzone = root.querySelector("#vp-dropzone");
  const dropEmpty = root.querySelector("#vp-drop-empty");
  const preview = root.querySelector("#vp-preview");
  const fileInput = root.querySelector("#vp-file-input");
  const imgInfo = root.querySelector("#vp-img-info");
  const clearImgBtn = root.querySelector("#vp-clear-img");
  const modeSel = root.querySelector("#vp-mode");
  const langSel = root.querySelector("#vp-lang");
  const detailSel = root.querySelector("#vp-detail");
  const extraInput = root.querySelector("#vp-extra");
  const analyzeBtn = root.querySelector("#vp-analyze-btn");
  const statusText = root.querySelector("#vp-status-text");
  const statusMeta = root.querySelector("#vp-status-meta");
  const outputEl = root.querySelector("#vp-output");
  const copyBtn = root.querySelector("#vp-copy-btn");
  const sendImageBtn = root.querySelector("#vp-send-image-btn");
  const sendVideoBtn = root.querySelector("#vp-send-video-btn");
  const enginePill = root.querySelector("#vp-engine-pill");
  const unloadBtn = root.querySelector("#vp-unload-btn");
  const histGrid = root.querySelector("#vp-history-grid");
  const clearHistBtn = root.querySelector("#vp-clear-history");

  let currentDataUrl = "";
  let currentFileName = "";
  let busy = false;
  let timerHandle = null;

  function showToast(msg) {
    const t = document.getElementById("toast");
    if (!t) return;
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(t._vpTimer);
    t._vpTimer = setTimeout(() => t.classList.remove("show"), 2600);
  }

  function formatMMSS(sec) {
    const s = Math.max(0, Math.floor(sec));
    const mm = String(Math.floor(s / 60)).padStart(2, "0");
    const ss = String(s % 60).padStart(2, "0");
    return `${mm}:${ss}`;
  }

  function updateActionButtons() {
    const hasPrompt = Boolean((outputEl.value || "").trim());
    copyBtn.disabled = !hasPrompt;
    sendImageBtn.disabled = !hasPrompt;
    sendVideoBtn.disabled = !hasPrompt;
    analyzeBtn.disabled = busy || !currentDataUrl;
  }

  function extractFinalPrompt(text) {
    const raw = (text || "").trim();
    const m = raw.match(/PROMPT FINAL\s*:\s*([\s\S]+)$/i);
    return m ? m[1].trim() : raw;
  }

  function setImageFromFile(file) {
    if (!file || !file.type || !file.type.startsWith("image/")) {
      showToast("Selecciona una imagen PNG, JPG o WebP.");
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      showToast("La imagen debe pesar menos de 20 MB.");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = String(reader.result || "");
      const img = new Image();
      img.onload = () => {
        currentDataUrl = dataUrl;
        currentFileName = file.name || "imagen.png";
        preview.src = dataUrl;
        preview.classList.remove("hidden");
        dropEmpty.classList.add("hidden");
        clearImgBtn.classList.remove("hidden");
        imgInfo.textContent = `${currentFileName} · ${img.naturalWidth}×${img.naturalHeight}`;
        statusText.textContent = "Imagen lista · presiona Extraer Prompt Exacto";
        statusMeta.textContent = "";
        updateActionButtons();
      };
      img.src = dataUrl;
    };
    reader.readAsDataURL(file);
  }

  function clearImage() {
    currentDataUrl = "";
    currentFileName = "";
    preview.src = "";
    preview.classList.add("hidden");
    dropEmpty.classList.remove("hidden");
    clearImgBtn.classList.add("hidden");
    fileInput.value = "";
    imgInfo.textContent = "Sin imagen seleccionada";
    updateActionButtons();
  }

  async function refreshStatus() {
    try {
      const res = await fetch("/api/vision-prompt/status", { credentials: "same-origin" });
      if (!res.ok) return;
      const st = await res.json();
      if (!st.available) {
        enginePill.textContent = "● Qwen3-VL 4B · No encontrado";
      } else if (st.loaded) {
        const dev = st.device === "cuda" ? "GPU lista" : "CPU";
        enginePill.textContent = `● Qwen3-VL 4B · Activo (${dev})`;
      } else {
        enginePill.textContent = "● Qwen3-VL 4B · En espera (0 VRAM)";
      }
    } catch (_) {}
  }

  function makeThumb(dataUrl) {
    return new Promise((resolve) => {
      const img = new Image();
      img.onload = () => {
        const maxS = 140;
        const scale = Math.min(1, maxS / Math.max(img.width, img.height));
        const c = document.createElement("canvas");
        c.width = Math.max(1, Math.round(img.width * scale));
        c.height = Math.max(1, Math.round(img.height * scale));
        const ctx = c.getContext("2d");
        ctx.drawImage(img, 0, 0, c.width, c.height);
        resolve(c.toDataURL("image/jpeg", 0.72));
      };
      img.onerror = () => resolve("");
      img.src = dataUrl;
    });
  }

  function loadHistory() {
    try {
      const parsed = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch (_) {
      return [];
    }
  }

  function saveHistory(items) {
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(items.slice(0, 15)));
    } catch (_) {}
  }

  function renderHistory() {
    const items = loadHistory();
    if (!items.length) {
      histGrid.innerHTML = `<p class="muted" style="font-size:13px;margin:0;">Todavía no hay prompts extraídos.</p>`;
      return;
    }
    histGrid.innerHTML = "";
    items.forEach((item) => {
      const card = document.createElement("div");
      card.className = "vp-hist-item";
      card.innerHTML = `
        <img class="vp-hist-thumb" src="${item.thumb || ""}" alt="">
        <div class="vp-hist-body">
          <div class="vp-hist-meta">${item.mode || "Imagen"} · ${item.gen_s || 0}s · ${item.when || ""}</div>
          <div class="vp-hist-text"></div>
        </div>
      `;
      card.querySelector(".vp-hist-text").textContent = item.prompt || "";
      card.addEventListener("click", () => {
        outputEl.value = item.prompt || "";
        statusText.textContent = "Prompt cargado desde historial";
        statusMeta.textContent = `${item.mode || ""} · ${item.gen_s || 0}s`;
        updateActionButtons();
        showToast("Prompt cargado");
      });
      histGrid.appendChild(card);
    });
  }

  async function runAnalyze() {
    if (busy || !currentDataUrl) return;
    busy = true;
    updateActionButtons();
    analyzeBtn.textContent = "⏳ Analizando con Qwen3-VL...";
    const t0 = Date.now();
    statusText.textContent = "Analizando imagen con Qwen3-VL · 00:00";
    statusMeta.textContent = "";

    clearInterval(timerHandle);
    timerHandle = setInterval(() => {
      const elapsed = (Date.now() - t0) / 1000;
      statusText.textContent = `Analizando imagen con Qwen3-VL · ${formatMMSS(elapsed)}`;
    }, 250);

    try {
      const res = await fetch("/api/vision-prompt/analyze", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          image_data_url: currentDataUrl,
          mode: modeSel.value,
          language: langSel.value,
          detail: detailSel.value,
          extra_notes: extraInput.value.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || `Error HTTP ${res.status}`);
      }
      outputEl.value = data.prompt || "";
      const totalS = ((Date.now() - t0) / 1000).toFixed(1);
      const devLabel = String(data.device || "").startsWith("cuda") ? "GPU" : "CPU";
      statusText.textContent = `Prompt listo · ${totalS}s`;
      statusMeta.textContent = `${devLabel} · ${data.tokens_out || 0} tokens${data.cached ? " · en memoria" : ""}`;

      const thumb = await makeThumb(currentDataUrl);
      const hist = loadHistory();
      hist.unshift({
        thumb,
        prompt: data.prompt || "",
        mode: modeSel.options[modeSel.selectedIndex]?.textContent?.slice(0, 22) || modeSel.value,
        gen_s: totalS,
        when: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      });
      saveHistory(hist);
      renderHistory();
      refreshStatus();
    } catch (err) {
      statusText.textContent = `Error: ${err.message || err}`;
      statusMeta.textContent = "";
      showToast(err.message || "Error analizando imagen");
    } finally {
      clearInterval(timerHandle);
      busy = false;
      analyzeBtn.textContent = "✨ Extraer Prompt Exacto";
      updateActionButtons();
    }
  }

  function sendToCreate(targetKind) {
    const promptVal = extractFinalPrompt(outputEl.value);
    if (!promptVal) return;
    const createNav = document.querySelector('.nav[data-view="create"]');
    if (createNav) createNav.click();

    setTimeout(() => {
      if (targetKind === "image") {
        const imgTab = document.querySelector('#kind-tabs [data-kind="image"], button[data-kind="image"]');
        if (imgTab) imgTab.click();
      } else if (targetKind === "video_h3dwd") {
        const vidTab = document.querySelector('#kind-tabs [data-kind="video"], button[data-kind="video"]');
        if (vidTab) vidTab.click();
        setTimeout(() => {
          const h3Btn = document.querySelector('[data-mode="MiniMaxH3DWD"]');
          if (h3Btn) h3Btn.click();
        }, 120);
      }
      const promptBox = document.getElementById("prompt");
      if (promptBox) {
        promptBox.value = promptVal;
        promptBox.dispatchEvent(new Event("input", { bubbles: true }));
        promptBox.focus();
      }
      showToast(targetKind === "image" ? "Prompt enviado a Crear → Imagen" : "Prompt enviado a MiniMax H3 DWD");
    }, 80);
  }

  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });
  fileInput.addEventListener("change", (e) => {
    const f = e.target.files && e.target.files[0];
    if (f) setImageFromFile(f);
  });

  ["dragenter", "dragover"].forEach((ev) => {
    dropzone.addEventListener(ev, (e) => {
      e.preventDefault();
      dropzone.classList.add("dragover");
    });
  });
  ["dragleave", "drop"].forEach((ev) => {
    dropzone.addEventListener(ev, (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
    });
  });
  dropzone.addEventListener("drop", (e) => {
    const f = e.dataTransfer?.files?.[0];
    if (f) setImageFromFile(f);
  });

  // Global Ctrl+V paste when this view is active
  document.addEventListener("paste", (e) => {
    if (!root.classList.contains("active")) return;
    const items = e.clipboardData?.items;
    if (!items) return;
    for (const it of items) {
      if (it.type && it.type.startsWith("image/")) {
        const f = it.getAsFile();
        if (f) {
          setImageFromFile(f);
          showToast("Imagen pegada desde el portapapeles");
          e.preventDefault();
          break;
        }
      }
    }
  });

  clearImgBtn.addEventListener("click", clearImage);
  analyzeBtn.addEventListener("click", runAnalyze);
  outputEl.addEventListener("input", updateActionButtons);

  copyBtn.addEventListener("click", async () => {
    const val = extractFinalPrompt(outputEl.value);
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
      showToast("Prompt copiado al portapapeles");
    } catch (_) {
      outputEl.select();
      document.execCommand("copy");
      showToast("Prompt copiado");
    }
  });

  sendImageBtn.addEventListener("click", () => sendToCreate("image"));
  sendVideoBtn.addEventListener("click", () => sendToCreate("video_h3dwd"));

  unloadBtn.addEventListener("click", async () => {
    try {
      await fetch("/api/vision-prompt/unload", { method: "POST", credentials: "same-origin" });
      showToast("VRAM de Qwen3-VL liberada");
      refreshStatus();
    } catch (_) {}
  });

  clearHistBtn.addEventListener("click", () => {
    saveHistory([]);
    renderHistory();
  });

  const navBtn = document.getElementById("vision-prompt-nav");
  if (navBtn) {
    navBtn.addEventListener("click", () => refreshStatus());
  }

  renderHistory();
  refreshStatus();
  updateActionButtons();
})();
