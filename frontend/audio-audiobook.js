(() => {
  if (window.__feymanfieldAudioLibroInit) return;
  window.__feymanfieldAudioLibroInit = true;

  const $ = (sel) => document.querySelector(sel);
  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let catalog = null;
  let voices = [];
  let novels = [];
  let jobs = [];
  let currentPlan = null;
  let coverId = "";
  let rendered = false;
  let pollTimer = null;

  async function apiJson(url, opts = {}) {
    const res = await fetch(url, {
      ...opts,
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Error HTTP ${res.status}`);
    return data;
  }

  function showToast(msg) {
    const el = $("#toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(window.__abToastTimer);
    window.__abToastTimer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  function renderShell() {
    const root = $("#audio-audiobook-root");
    if (!root || rendered) return;
    rendered = true;
    root.innerHTML = `
      <div class="ab-root">
        <div class="section-head" style="margin:0 0 6px">
          <div>
            <p class="eyebrow">FEYMANFIELD · MOTOR VOICESTUDIO AUDIOLIBRO PRO</p>
            <h2>🎧 AudioLibro Studio (Capítulos M4B / MP3 · Multi-Voz · ACX)</h2>
            <p class="muted">Impulsado por el motor completo de VoiceStudio (OmniVoice Cached-Ref · speed = 1.0 · normalización de texto en español · caché de segmentos · masterización ACX/Podcast).</p>
          </div>
          <span class="ab-chip" id="ab-engine-chip">⚡ VoiceStudio OmniVoice Pro</span>
        </div>

        <div class="ab-panel">
          <h3>1. Guion del Audiolibro (Capítulos <code># Título</code>, <code>[voice:Personaje]</code>, <code>[pause 1.0s]</code>)</h3>
          <div class="ab-actions" style="margin:0 0 12px">
            <label class="secondary" for="ab-import-file" style="cursor:pointer;padding:8px 13px;border-radius:10px;border:1px solid var(--line);font-size:12px">📥 Importar .PDF / .EPUB / .TXT / .MD</label>
            <input id="ab-import-file" type="file" accept=".txt,.md,.epub,.pdf" class="hidden">
            <select id="ab-novel-import-select" style="background:var(--panel2);border:1px solid var(--line);color:var(--text);border-radius:10px;padding:8px 10px;font-size:12px">
              <option value="">— Cargar desde 🖋️ Novelas —</option>
            </select>
            <button type="button" class="secondary" id="ab-load-novel-btn">📖 Cargar Novela</button>
            <button type="button" class="secondary" id="ab-plan-btn">🔍 Analizar Capítulos y Voces</button>
            <span id="ab-import-status" class="muted" style="font-size:12px"></span>
          </div>

          <textarea id="ab-script" class="ab-script-area" placeholder="# Capítulo 1: El Comienzo&#10;Escribe o importa tu novela aquí.&#10;&#10;Puedes usar [voice:Gabriel] para cambiar de voz por personaje y [pause 0.8s] para pausas dramáticas."></textarea>

          <div id="ab-plan-summary" class="ab-actions" style="margin-top:10px"></div>
        </div>

        <div class="ab-panel">
          <h3>2. Voces, Formato y Masterización Profesional</h3>
          <div class="ab-grid-3">
            <div class="ab-field">
              <label for="ab-title">Título del Audiolibro</label>
              <input id="ab-title" type="text" placeholder="Ej. EL UMBRAL — Temporada 1">
            </div>
            <div class="ab-field">
              <label for="ab-author">Autor</label>
              <input id="ab-author" type="text" value="Autor">
            </div>
            <div class="ab-field">
              <label for="ab-default-voice">Voz Principal / Narrador (Biblioteca)</label>
              <select id="ab-default-voice"></select>
            </div>
            <div class="ab-field">
              <label for="ab-format">Formato de Salida</label>
              <select id="ab-format"></select>
            </div>
            <div class="ab-field">
              <label for="ab-loudness">Masterización de Volumen</label>
              <select id="ab-loudness"></select>
            </div>
            <div class="ab-field">
              <label for="ab-language">Idioma</label>
              <select id="ab-language"></select>
            </div>
            <div class="ab-field">
              <label for="ab-bitrate">Calidad / Bitrate</label>
              <select id="ab-bitrate"></select>
            </div>
            <div class="ab-field">
              <label for="ab-para-gap">Pausa entre párrafos (ms)</label>
              <input id="ab-para-gap" type="number" min="0" max="2000" step="50" value="350">
            </div>
            <div class="ab-field">
              <label>Portada incrustada (M4B / MP3)</label>
              <div style="display:flex;gap:8px;align-items:center">
                <label class="secondary" for="ab-cover-file" style="cursor:pointer;padding:8px 11px;border-radius:10px;border:1px solid var(--line);font-size:12px;margin:0">🖼️ Subir Portada</label>
                <input id="ab-cover-file" type="file" accept="image/png,image/jpeg" class="hidden">
                <span id="ab-cover-status" class="muted" style="font-size:11px">Opcional</span>
              </div>
            </div>
          </div>

          <div id="ab-cast-box" class="hidden" style="margin-top:14px;padding-top:12px;border-top:1px solid var(--line)">
            <strong style="font-size:12px;color:var(--accent)">🎭 REPARTO MULTI-VOZ DETECTADO ([voice:Nombre])</strong>
            <div id="ab-cast-grid" class="ab-grid-3" style="margin-top:8px"></div>
          </div>

          <div class="ab-actions" style="margin-top:16px">
            <button type="button" class="primary" id="ab-generate-btn">🎙️ Generar Audiolibro Completo (Motor VoiceStudio) <span>↗</span></button>
            <span id="ab-gen-status" class="muted" style="font-size:12px">OmniVoice speed = 1.0 · Caché de segmentos activa.</span>
          </div>
        </div>

        <div class="ab-panel">
          <h3>3. Tus Audiolibros Generados</h3>
          <div id="ab-jobs-list"></div>
        </div>
      </div>
    `;

    bindEvents();
  }

  async function loadData() {
    renderShell();
    try {
      if (!catalog) catalog = await apiJson("/api/audiobooks/catalog");
      if ($("#ab-engine-chip")) {
        $("#ab-engine-chip").textContent = catalog.engine_available
          ? "⚡ VoiceStudio OmniVoice Pro · Activo"
          : "⚠ Motor VoiceStudio no detectado";
      }
      fillSelect("#ab-format", catalog.formats, "m4b");
      fillSelect("#ab-loudness", catalog.loudness_presets, "acx");
      fillSelect("#ab-language", (catalog.languages || ["Spanish"]).map((x) => ({ id: x, label: x })), "Spanish");
      fillSelect("#ab-bitrate", (catalog.bitrates || ["128k"]).map((x) => ({ id: x, label: x })), "128k");
    } catch {}

    try {
      const vd = await apiJson("/api/audio/profiles");
      voices = Array.isArray(vd.profiles) ? vd.profiles : [];
      const vsel = $("#ab-default-voice");
      if (vsel) {
        vsel.innerHTML = voices.length
          ? voices.map((v) => `<option value="${esc(v.id)}">${esc(v.name)} (${esc(v.language || "ES")})</option>`).join("")
          : `<option value="">Voz por defecto del motor</option>`;
      }
    } catch {}

    try {
      const nd = await apiJson("/api/novels");
      novels = Array.isArray(nd.novels) ? nd.novels : [];
      const nsel = $("#ab-novel-import-select");
      if (nsel) {
        nsel.innerHTML =
          `<option value="">— Cargar desde 🖋️ Novelas —</option>` +
          novels.map((n) => `<option value="${esc(n.id)}">${esc(n.title)} (${n.episodes_total} ep.)</option>`).join("");
      }
    } catch {}

    await loadJobs();
  }

  function fillSelect(sel, items, defId) {
    const el = $(sel);
    if (!el || !Array.isArray(items)) return;
    el.innerHTML = items
      .map((i) => `<option value="${esc(i.id)}"${i.id === defId ? " selected" : ""}>${esc(i.label)}</option>`)
      .join("");
  }

  async function loadJobs() {
    try {
      const data = await apiJson("/api/audiobooks");
      jobs = Array.isArray(data.jobs) ? data.jobs : [];
      renderJobs();
      const anyRunning = jobs.some((j) => j.status === "running");
      clearInterval(pollTimer);
      if (anyRunning) {
        pollTimer = setInterval(loadJobs, 3000);
      }
    } catch {}
  }

  function renderJobs() {
    const el = $("#ab-jobs-list");
    if (!el) return;
    if (!jobs.length) {
      el.innerHTML = `<p class="muted" style="margin:0">Todavía no has generado ningún audiolibro aquí.</p>`;
      return;
    }
    el.innerHTML = jobs
      .map((j) => {
        const running = j.status === "running";
        const done = j.status === "completed" && j.output_file;
        const fileUrl = done ? `/api/audiobooks/${encodeURIComponent(j.id)}/file/${encodeURIComponent(j.output_file)}` : "";
        return `
          <div class="ab-job-row">
            <div style="flex:1;min-width:240px">
              <strong>${esc(j.title)}</strong> <span class="muted" style="font-size:12px">· ${esc(j.narrator)} · .${esc((j.format || "m4b").toUpperCase())} · ${esc((j.loudness || "acx").toUpperCase())}</span>
              <div class="muted" style="font-size:12px;margin-top:4px">${esc(j.message || j.status)}</div>
              ${running ? `<div class="ab-progress"><div style="width:${j.progress || 5}%"></div></div>` : ""}
              ${done ? `<audio controls src="${fileUrl}" style="margin-top:8px;width:100%;max-width:440px"></audio>` : ""}
            </div>
            <div style="display:flex;gap:8px;align-items:center">
              ${done ? `<a class="primary" href="${fileUrl}" download style="padding:8px 13px;border-radius:9px;text-decoration:none;font-size:12px">⬇ Descargar .${esc((j.format || "m4b").toUpperCase())}</a>` : ""}
              ${running ? `<button type="button" class="secondary ab-cancel-btn" data-id="${esc(j.id)}">Cancelar</button>` : ""}
              <button type="button" class="secondary ab-del-btn" data-id="${esc(j.id)}">×</button>
            </div>
          </div>`;
      })
      .join("");

    el.querySelectorAll(".ab-cancel-btn").forEach((b) =>
      b.addEventListener("click", async () => {
        await apiJson(`/api/audiobooks/${encodeURIComponent(b.dataset.id)}/cancel`, { method: "POST", body: "{}" });
        loadJobs();
      })
    );
    el.querySelectorAll(".ab-del-btn").forEach((b) =>
      b.addEventListener("click", async () => {
        await apiJson(`/api/audiobooks/${encodeURIComponent(b.dataset.id)}/delete`, { method: "POST", body: "{}" });
        loadJobs();
      })
    );
  }

  function renderCastUI(detectedVoices) {
    const box = $("#ab-cast-box");
    const grid = $("#ab-cast-grid");
    if (!box || !grid) return;
    if (!Array.isArray(detectedVoices) || !detectedVoices.length) {
      box.classList.add("hidden");
      grid.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    const optsHtml =
      `<option value="">(Usar Voz Principal)</option>` +
      voices.map((v) => `<option value="${esc(v.id)}">${esc(v.name)}</option>`).join("");
    grid.innerHTML = detectedVoices
      .map(
        (name) => `
        <div class="ab-field">
          <label>[voice:${esc(name)}]</label>
          <select class="ab-cast-select" data-char="${esc(name)}">${optsHtml}</select>
        </div>`
      )
      .join("");
  }

  async function analyzePlan() {
    const text = ($("#ab-script")?.value || "").trim();
    const sum = $("#ab-plan-summary");
    if (!text) {
      if (sum) sum.innerHTML = `<span class="muted">Escribe o importa texto primero.</span>`;
      return;
    }
    if (sum) sum.innerHTML = `<span class="muted">Analizando capítulos con motor VoiceStudio…</span>`;
    try {
      currentPlan = await apiJson("/api/audiobooks/plan", {
        method: "POST",
        body: JSON.stringify({ text }),
      });
      if (sum) {
        sum.innerHTML = `
          <span class="ab-chip">📑 ${currentPlan.chapter_count} capítulo(s)</span>
          <span class="ab-chip">📝 ${(currentPlan.total_words || 0).toLocaleString()} palabras</span>
          <span class="ab-chip">⏱️ ~${currentPlan.estimated_minutes || 0} min estimados</span>
          ${(currentPlan.detected_voices || []).length ? `<span class="ab-chip">🎭 ${currentPlan.detected_voices.length} personaje(s)</span>` : ""}
        `;
      }
      renderCastUI(currentPlan.detected_voices || []);
    } catch (err) {
      if (sum) sum.innerHTML = `<span class="muted">Error: ${esc(err.message)}</span>`;
    }
  }

  function bindEvents() {
    $("#ab-plan-btn")?.addEventListener("click", analyzePlan);

    $("#ab-import-file")?.addEventListener("change", async (ev) => {
      const file = ev.target?.files?.[0];
      if (!file) return;
      const st = $("#ab-import-status");
      if (st) st.textContent = `Importando ${file.name}…`;
      try {
        const b64 = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result || ""));
          reader.onerror = () => reject(new Error("No se pudo leer el archivo."));
          reader.readAsDataURL(file);
        });
        const res = await apiJson("/api/audiobooks/import", {
          method: "POST",
          body: JSON.stringify({ filename: file.name, file_data: b64 }),
        });
        if ($("#ab-script")) $("#ab-script").value = res.text || "";
        if ($("#ab-title") && !$("#ab-title").value.trim()) {
          $("#ab-title").value = file.name.replace(/\.[^.]+$/, "");
        }
        if (st) st.textContent = `✓ Importado: ${res.chapters} capítulo(s) · ${(res.total_words || 0).toLocaleString()} palabras.`;
        analyzePlan();
      } catch (err) {
        if (st) st.textContent = `Error: ${err.message}`;
      } finally {
        ev.target.value = "";
      }
    });

    $("#ab-load-novel-btn")?.addEventListener("click", async () => {
      const nid = $("#ab-novel-import-select")?.value || "";
      const st = $("#ab-import-status");
      if (!nid) return;
      try {
        const nov = await apiJson(`/api/novels/${encodeURIComponent(nid)}`);
        const eps = (nov.episodes || []).filter((e) => (e.word_count || 0) > 0);
        if (!eps.length) {
          if (st) st.textContent = "Esta novela aún no tiene episodios redactados.";
          return;
        }
        const script = eps
          .map((e) => `# Temporada ${e.season} · Episodio ${String(e.episode_number).padStart(2, "0")}: ${e.title}\n\n${e.manuscript}`)
          .join("\n\n");
        if ($("#ab-script")) $("#ab-script").value = script;
        if ($("#ab-title")) $("#ab-title").value = nov.title || "";
        if ($("#ab-author")) $("#ab-author").value = nov.author || "";
        if (st) st.textContent = `✓ Cargados ${eps.length} episodio(s) de "${nov.title}".`;
        analyzePlan();
      } catch (err) {
        if (st) st.textContent = `Error: ${err.message}`;
      }
    });

    $("#ab-cover-file")?.addEventListener("change", async (ev) => {
      const file = ev.target?.files?.[0];
      if (!file) return;
      const st = $("#ab-cover-status");
      if (st) st.textContent = "Subiendo portada…";
      try {
        const dataUrl = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result || ""));
          reader.onerror = () => reject(new Error("Error al leer imagen."));
          reader.readAsDataURL(file);
        });
        const res = await apiJson("/api/audiobooks/cover", {
          method: "POST",
          body: JSON.stringify({ image_data: dataUrl }),
        });
        coverId = res.cover_id || "";
        if (st) st.textContent = `✓ Portada lista (${file.name})`;
      } catch (err) {
        if (st) st.textContent = `Error: ${err.message}`;
      } finally {
        ev.target.value = "";
      }
    });

    $("#ab-generate-btn")?.addEventListener("click", async () => {
      const text = ($("#ab-script")?.value || "").trim();
      const st = $("#ab-gen-status");
      const btn = $("#ab-generate-btn");
      if (!text) {
        if (st) st.textContent = "Escribe o importa un guion primero.";
        return;
      }
      const voiceMap = {};
      document.querySelectorAll(".ab-cast-select").forEach((sel) => {
        if (sel.value) voiceMap[sel.dataset.char] = sel.value;
      });
      btn.disabled = true;
      if (st) st.textContent = "Iniciando motor VoiceStudio OmniVoice Pro…";
      try {
        await apiJson("/api/audiobooks/generate", {
          method: "POST",
          body: JSON.stringify({
            text,
            title: ($("#ab-title")?.value || "Audiolibro").trim(),
            author: ($("#ab-author")?.value || "Autor").trim(),
            default_voice_id: $("#ab-default-voice")?.value || "",
            voice_map: voiceMap,
            format: $("#ab-format")?.value || "m4b",
            loudness: $("#ab-loudness")?.value || "acx",
            language: $("#ab-language")?.value || "Spanish",
            bitrate: $("#ab-bitrate")?.value || "128k",
            paragraph_gap_ms: Number($("#ab-para-gap")?.value || 350),
            line_gap_ms: 180,
            trim_edges: true,
            cover_id: coverId,
          }),
        });
        showToast("Audiolibro iniciado en motor VoiceStudio Pro");
        if (st) st.textContent = "✓ Generación en curso. Sigue el progreso abajo.";
        await loadJobs();
      } catch (err) {
        if (st) st.textContent = `Error: ${err.message}`;
      } finally {
        btn.disabled = false;
      }
    });
  }

  function handleModuleSwitch(moduleName) {
    const isAb = moduleName === "AudioLibro";
    const root = $("#audio-audiobook-root");
    if (root) root.classList.toggle("hidden", !isAb);
    if (isAb) {
      $("#audio-clone-root")?.classList.add("hidden");
      $("#audio-design-root")?.classList.add("hidden");
      $("#audio-vault-root")?.classList.add("hidden");
      $("#audio-module-header")?.classList.add("hidden");
      $("#audio-module-placeholder")?.classList.add("hidden");
      loadData();
    }
  }

  // Hook into AudioStudio module buttons & custom events
  document.addEventListener("click", (ev) => {
    const btn = ev.target?.closest?.("[data-audio-module]");
    if (!btn) return;
    const mod = btn.dataset.audioModule;
    setTimeout(() => handleModuleSwitch(mod), 0);
  });

  // Allow Novel Studio to send a novel straight into AudioLibro Pro
  window.openAudioLibroWithScript = async ({ title = "", author = "", text = "" } = {}) => {
    const abBtn = document.querySelector('.audio-subnav[data-audio-module="AudioLibro"]');
    if (abBtn) abBtn.click();
    await loadData();
    if ($("#ab-title") && title) $("#ab-title").value = title;
    if ($("#ab-author") && author) $("#ab-author").value = author;
    if ($("#ab-script") && text) $("#ab-script").value = text;
    if (text) analyzePlan();
  };
})();
