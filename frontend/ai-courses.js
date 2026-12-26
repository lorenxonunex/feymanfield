(() => {
  if (window.__feymanfieldAiCoursesInit) return;
  window.__feymanfieldAiCoursesInit = true;

  const $ = (sel) => document.querySelector(sel);
  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let catalog = null;
  let voices = [];
  let videoModels = [];
  let ideas = [];
  let selectedIdea = null;
  let currentCourse = null;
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
    clearTimeout(window.__aicToastTimer);
    window.__aicToastTimer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  async function loadCatalog() {
    if (!catalog) {
      catalog = await apiJson("/api/courses/catalog");
    }
    fillSelect("#aic-level", catalog.levels, "beginner");
    fillSelect("#aic-focus", catalog.focus_areas, "ia_esencial");
    fillSelect("#aic-video-mode", catalog.video_modes, "hybrid_pro");
    fillSelect("#aic-trim", catalog.trim_sizes, "8.5x11");
    fillSelect("#aic-theme", catalog.color_themes, "executive_blue");
  }

  function fillSelect(sel, items, defaultId) {
    const el = $(sel);
    if (!el || !Array.isArray(items)) return;
    el.innerHTML = items
      .map((item) => `<option value="${esc(item.id)}"${item.id === defaultId ? " selected" : ""}>${esc(item.label)}</option>`)
      .join("");
  }

  async function loadVoices(selectId = "") {
    try {
      const data = await apiJson("/api/audio/profiles");
      voices = Array.isArray(data.profiles) ? data.profiles : [];
    } catch {
      voices = [];
    }
    const sel = $("#aic-voice");
    if (!sel) return;
    if (!voices.length) {
      sel.innerHTML = `<option value="">— Sin voces guardadas (usa "+ Clonar nueva voz") —</option>`;
      updateVoicePreview();
      return;
    }
    const chosen = selectId || sel.value || voices[0].id;
    sel.innerHTML = voices
      .map((v) => {
        const tag = v.voice_type === "design" ? "Diseñada" : "Clonada";
        return `<option value="${esc(v.id)}"${v.id === chosen ? " selected" : ""}>${esc(v.name)} (${tag} · ${esc(v.language || "ES")})</option>`;
      })
      .join("");
    updateVoicePreview();
  }

  function updateVoicePreview() {
    const id = $("#aic-voice")?.value || "";
    const voice = voices.find((v) => v.id === id);
    const audioEl = $("#aic-voice-preview");
    if (!audioEl) return;
    if (voice && voice.reference_url && voice.voice_type !== "design") {
      audioEl.src = voice.reference_url;
      audioEl.classList.remove("hidden");
    } else {
      audioEl.removeAttribute("src");
      audioEl.classList.add("hidden");
    }
  }

  async function loadVideoModels() {
    try {
      const data = await apiJson("/api/models");
      const all = Array.isArray(data.models) ? data.models : [];
      videoModels = all.filter(
        (m) =>
          (m.kind === "video" || m.category === "video" || (Array.isArray(m.modes) && m.modes.some((x) => /video/i.test(x)))) &&
          (m.status === "ready" || m.is_downloaded || m.available !== false)
      );
    } catch {
      videoModels = [];
    }
    const sel = $("#aic-video-model");
    if (!sel) return;
    if (!videoModels.length) {
      sel.innerHTML = `<option value="">(Sin modelo de video detectado — usará Diapositivas Pro)</option>`;
      return;
    }
    sel.innerHTML = videoModels
      .map((m) => {
        const id = m.maestro_model_type || m.id || "";
        const label = m.name || id;
        return `<option value="${esc(id)}">${esc(label)}</option>`;
      })
      .join("");
  }

  // ---------- Inline Voice Cloner (saves directly to FeymanField Voice Library) ----------

  async function handleSaveNewVoice() {
    const nameInput = $("#aic-new-voice-name");
    const fileInput = $("#aic-new-voice-file");
    const statusEl = $("#aic-new-voice-status");
    const btn = $("#aic-save-voice-btn");

    const name = (nameInput?.value || "").trim();
    const file = fileInput?.files?.[0];
    if (!name) {
      statusEl.textContent = "Escribe un nombre para identificar esta voz.";
      return;
    }
    if (!file) {
      statusEl.textContent = "Selecciona un archivo de audio limpio (5–15 s en MP3, WAV o M4A).";
      return;
    }

    btn.disabled = true;
    statusEl.textContent = "Subiendo audio de referencia…";
    try {
      const upRes = await fetch("/api/audio/references", {
        method: "POST",
        headers: {
          "Content-Type": file.type || "application/octet-stream",
          "X-Filename": encodeURIComponent(file.name || "voice.wav"),
        },
        body: file,
      });
      const upData = await upRes.json().catch(() => ({}));
      if (!upRes.ok || !upData.reference_id) {
        throw new Error(upData.detail || "No se pudo subir la muestra de audio.");
      }

      statusEl.textContent = "Transcribiendo muestra automáticamente con Whisper…";
      let referenceText = "";
      try {
        const trData = await apiJson("/api/audio/transcriptions", {
          method: "POST",
          body: JSON.stringify({ reference_id: upData.reference_id, language: "Spanish" }),
        });
        if (trData.job_id) {
          for (let i = 0; i < 45; i++) {
            await new Promise((r) => setTimeout(r, 1200));
            const poll = await apiJson(`/api/audio/transcriptions/${trData.job_id}`);
            if (poll.status === "completed") {
              referenceText = String(poll.text || "").trim();
              break;
            }
            if (poll.status === "failed") break;
          }
        } else if (trData.text) {
          referenceText = String(trData.text).trim();
        }
      } catch {
        referenceText = "";
      }

      statusEl.textContent = "Guardando voz en tu Biblioteca de Voces…";
      const created = await apiJson("/api/audio/profiles", {
        method: "POST",
        body: JSON.stringify({
          name,
          voice_type: "clone",
          reference_id: upData.reference_id,
          reference_text: referenceText,
          model_id: "omnivoice",
          language: "Spanish",
        }),
      });

      await loadVoices(created.id);
      if (nameInput) nameInput.value = "";
      if (fileInput) fileInput.value = "";
      statusEl.textContent = `✓ Voz "${created.name}" guardada y seleccionada.`;
      showToast(`Voz "${created.name}" agregada a tu biblioteca`);
      setTimeout(() => $("#aic-voice-drawer")?.classList.add("hidden"), 1100);
    } catch (err) {
      statusEl.textContent = `Error: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  }

  // ---------- Step 1: Develop Ideas ----------

  async function handleDevelopIdeas() {
    const seed = ($("#aic-topic-seed")?.value || "").trim();
    const statusEl = $("#aic-ideas-status");
    const btn = $("#aic-develop-btn");
    if (!seed) {
      statusEl.textContent = "Escribe primero una idea base (por ejemplo: Usar IA con Excel).";
      return;
    }
    btn.disabled = true;
    statusEl.textContent = "Desarrollando propuestas de cursos vendibles…";
    try {
      const data = await apiJson("/api/courses/ideas", {
        method: "POST",
        body: JSON.stringify({
          topic_seed: seed,
          level: $("#aic-level")?.value || "zero_to_expert",
          focus: $("#aic-focus")?.value || "office",
          duration_minutes: Number($("#aic-duration")?.value || 12),
          language: "es",
        }),
      });
      ideas = Array.isArray(data.ideas) ? data.ideas : [];
      selectedIdea = ideas[0] || null;
      renderIdeas();
      if (selectedIdea) applyIdeaToForm(selectedIdea);
      statusEl.textContent = `${ideas.length} ideas generadas. Haz clic en la que prefieras para planificar el curso.`;
    } catch (err) {
      statusEl.textContent = `Error: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  }

  function applyIdeaToForm(idea) {
    selectedIdea = idea;
    if ($("#aic-course-title")) $("#aic-course-title").value = idea.title || "";
    if ($("#aic-course-subtitle")) $("#aic-course-subtitle").value = idea.subtitle || "";
    renderIdeas();
  }

  function renderIdeas() {
    const grid = $("#aic-ideas-grid");
    if (!grid) return;
    if (!ideas.length) {
      grid.classList.add("hidden");
      grid.innerHTML = "";
      return;
    }
    grid.classList.remove("hidden");
    grid.innerHTML = ideas
      .map((idea) => {
        const active = selectedIdea && selectedIdea.id === idea.id;
        return `
          <article class="aic-idea-card${active ? " selected" : ""}" data-idea-id="${esc(idea.id)}">
            <div class="aic-idea-top">
              <span class="aic-badge">${esc(idea.angle || "Curso IA")}</span>
              ${active ? `<span class="aic-selected-pill">✓ Seleccionada</span>` : ""}
            </div>
            <h4>${esc(idea.title)}</h4>
            <p class="aic-idea-sub">${esc(idea.subtitle)}</p>
            <p class="aic-idea-promise"><strong>Promesa:</strong> ${esc(idea.promise)}</p>
            <p class="aic-idea-aud"><strong>Público:</strong> ${esc(idea.target_audience)}</p>
            <ul class="aic-idea-mods">${(idea.module_titles || [])
              .slice(0, 6)
              .map((m) => `<li>${esc(m)}</li>`)
              .join("")}</ul>
            <div class="aic-idea-bonus">🎁 Bonus: ${esc(idea.bonus_idea)}</div>
          </article>
        `;
      })
      .join("");
    grid.querySelectorAll(".aic-idea-card").forEach((card) => {
      card.addEventListener("click", () => {
        const found = ideas.find((i) => i.id === card.dataset.ideaId);
        if (found) applyIdeaToForm(found);
      });
    });
  }

  // ---------- Step 2 & 3: Plan & Produce Course ----------

  async function handlePlanCourse() {
    const title = ($("#aic-course-title")?.value || $("#aic-topic-seed")?.value || "").trim();
    const statusEl = $("#aic-plan-status");
    const btn = $("#aic-plan-btn");
    if (!title) {
      statusEl.textContent = "Escribe un tema o selecciona una idea desarrollada primero.";
      return;
    }
    btn.disabled = true;
    statusEl.textContent = "Planificando manual KDP a color, prompts y guion calibrado en duración…";
    try {
      const course = await apiJson("/api/courses/plan", {
        method: "POST",
        body: JSON.stringify({
          title,
          subtitle: ($("#aic-course-subtitle")?.value || "").trim(),
          topic_seed: ($("#aic-topic-seed")?.value || title).trim(),
          level: $("#aic-level")?.value || "zero_to_expert",
          focus: $("#aic-focus")?.value || "office",
          duration_minutes: Math.max(10, Number($("#aic-duration")?.value || 12)),
          num_modules: Math.max(4, Math.min(8, Number($("#aic-modules-count")?.value || 6))),
          voice_profile_id: $("#aic-voice")?.value || "",
          video_model: $("#aic-video-model")?.value || "",
          cover_model: $("#aic-cover-model")?.value || "qwen_image_21_7B_turbo",
          video_mode: $("#aic-video-mode")?.value || "hybrid_pro",
          trim_size: $("#aic-trim")?.value || "8.5x11",
          color_theme: $("#aic-theme")?.value || "emerald_office",
          author: ($("#aic-author")?.value || "PC Plus Academy").trim(),
          module_titles: selectedIdea?.module_titles || [],
          language: "es",
        }),
      });
      currentCourse = course;
      statusEl.textContent = `✓ Plan listo: ${course.modules.length} módulos · ~${course.estimated_minutes} min estimados (${course.total_words} palabras a ${course.spoken_ppm} PPM).`;
      renderWorkspace();
      loadCourseHistory();
      $("#aic-workspace")?.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      statusEl.textContent = `Error: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  }

  async function startProduction(skipVideo = false) {
    if (!currentCourse) return;
    try {
      const updated = await apiJson(`/api/courses/${currentCourse.id}/start`, {
        method: "POST",
        body: JSON.stringify({
          voice_profile_id: $("#aic-voice")?.value || currentCourse.voice_profile_id,
          video_model: $("#aic-video-model")?.value || currentCourse.video_model,
          cover_model: $("#aic-cover-model")?.value || currentCourse.cover_model || "qwen_image_21_7B_turbo",
          video_mode: $("#aic-video-mode")?.value || currentCourse.video_mode,
          trim_size: $("#aic-trim")?.value || currentCourse.trim_size,
          color_theme: $("#aic-theme")?.value || currentCourse.color_theme,
          duration_minutes: Math.max(10, Number($("#aic-duration")?.value || currentCourse.duration_minutes || 12)),
          skip_video: skipVideo,
        }),
      });
      currentCourse = updated;
      renderWorkspace();
      startPolling();
    } catch (err) {
      showToast(`Error al iniciar producción: ${err.message}`);
    }
  }

  async function cancelProduction() {
    if (!currentCourse) return;
    try {
      currentCourse = await apiJson(`/api/courses/${currentCourse.id}/cancel`, { method: "POST", body: "{}" });
      stopPolling();
      renderWorkspace();
    } catch (err) {
      showToast(err.message);
    }
  }

  function startPolling() {
    stopPolling();
    if (!currentCourse || currentCourse.status !== "running") return;
    pollTimer = setInterval(async () => {
      if (!currentCourse) return stopPolling();
      try {
        const fresh = await apiJson(`/api/courses/${currentCourse.id}`);
        currentCourse = fresh;
        renderWorkspace();
        if (fresh.status !== "running") {
          stopPolling();
          loadCourseHistory();
          if (fresh.status === "completed") showToast("¡Curso generado con éxito!");
        }
      } catch {
        // keep polling transiently
      }
    }, 2500);
  }

  function stopPolling() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function fileUrl(courseId, filename) {
    return `/api/courses/${encodeURIComponent(courseId)}/file/${encodeURIComponent(filename)}`;
  }

  function renderWorkspace() {
    const ws = $("#aic-workspace");
    if (!ws) return;
    if (!currentCourse) {
      ws.classList.add("hidden");
      ws.innerHTML = "";
      return;
    }
    const c = currentCourse;
    const isRunning = c.status === "running";
    const files = c.files || {};
    ws.classList.remove("hidden");

    const downloads = [];
    if (files.curso_video_mp4) downloads.push({ icon: "🎬", label: "Video Curso 1080p (.mp4)", file: files.curso_video_mp4, primary: true });
    if (files.libro_completo_pdf) downloads.push({ icon: "📘", label: "Libro Digital Completo Color 300 DPI (.pdf)", file: files.libro_completo_pdf, primary: true });
    if (files.manual_kdp_pdf) downloads.push({ icon: "📖", label: "Interior KDP a Color 300 DPI (.pdf)", file: files.manual_kdp_pdf });
    if (files.portada_kdp_pdf) downloads.push({ icon: "🎨", label: "Portada KDP Wrap 300 DPI (.pdf)", file: files.portada_kdp_pdf });
    if (files.hoja_prompts_pdf) downloads.push({ icon: "⚡", label: "Bonus: Hoja de Prompts (.pdf)", file: files.hoja_prompts_pdf });
    if (files.evaluacion_html) downloads.push({ icon: "🧠", label: "Test y Cuestionarios Interactivos (.html)", file: files.evaluacion_html, primary: true });
    if (files.cuestionarios_json) downloads.push({ icon: "📋", label: "Banco de Preguntas Campus (.json)", file: files.cuestionarios_json });
    if (files.subtitulos_srt) downloads.push({ icon: "💬", label: "Subtítulos (.srt)", file: files.subtitulos_srt });
    if (files.copy_venta_txt) downloads.push({ icon: "📝", label: "Copy de Venta Web + KDP (.txt)", file: files.copy_venta_txt });

    ws.innerHTML = `
      <div class="aic-ws-card">
        <div class="aic-ws-header">
          <div>
            <span class="aic-badge">${esc(c.tagline || "CURSO IA · COLOR KDP")}</span>
            <h3>${esc(c.title)}</h3>
            <p class="muted">${esc(c.subtitle)}</p>
          </div>
          <div class="aic-ws-meta">
            <span>🎙️ Voz: <strong>${esc(c.voice_name || "—")}</strong> (${esc(c.spoken_ppm || 159)} PPM)</span>
            <span>⏱️ Objetivo: <strong>${esc(c.duration_minutes)} min</strong> (est. ${esc(c.estimated_minutes)} min · ${esc(c.total_words)} palabras)</span>
            <span>🎬 Video: <strong>${esc(c.video_mode)}</strong> ${c.video_model ? `· ${esc(c.video_model)}` : ""}</span>
          </div>
        </div>

        <div class="aic-actions-bar">
          <button type="button" class="primary" id="aic-start-full-btn"${isRunning ? " disabled" : ""}>▶ Generar Curso Completo (PDF Color + Video 1080p)</button>
          <button type="button" class="secondary" id="aic-start-pdf-btn"${isRunning ? " disabled" : ""}>📘 Generar Solo PDF KDP a Color</button>
          <button type="button" class="secondary" id="aic-gen-quizzes-btn"${isRunning ? " disabled" : ""}>🧠 Generar Cuestionarios y Test</button>
          ${isRunning ? `<button type="button" class="danger" id="aic-cancel-btn">✕ Cancelar</button>` : ""}
        </div>

        <div class="aic-progress-wrap">
          <div class="aic-progress-bar"><div class="aic-progress-fill" style="width:${Math.max(0, Math.min(100, Number(c.progress || 0)))}%"></div></div>
          <div class="aic-progress-text"><strong>${esc(c.status.toUpperCase())}</strong> · ${esc(c.progress || 0)}% — ${esc(c.message || "")}</div>
          ${c.error ? `<div class="aic-error-box">${esc(c.error)}</div>` : ""}
        </div>

        ${
          downloads.length
            ? `
          <div class="aic-deliverables">
            <h4>📦 Archivos listos para vender en tu página online y Amazon KDP</h4>
            <div class="aic-media-preview">
              ${files.portada_web_png ? `<img class="aic-cover-thumb" src="${fileUrl(c.id, files.portada_web_png)}" alt="Portada del curso">` : ""}
              ${
                files.curso_video_mp4
                  ? `<video class="aic-video-player" controls preload="metadata" src="${fileUrl(c.id, files.curso_video_mp4)}"></video>`
                  : ""
              }
            </div>
            <div class="aic-download-grid">
              ${downloads
                .map(
                  (d) =>
                    `<a class="aic-dl-btn${d.primary ? " primary" : ""}" href="${fileUrl(c.id, d.file)}" download="${esc(d.file)}" target="_blank">${d.icon} ${esc(d.label)}</a>`
                )
                .join("")}
            </div>
          </div>`
            : ""
        }

        <div class="aic-modules-section">
          <h4>📚 Estructura del Curso (${(c.modules || []).length} Módulos)</h4>
          <div class="aic-modules-list">
            ${(c.modules || [])
              .map((m) => {
                const videoWords = String(m.narration_script || "").split(/\s+/).filter(Boolean).length;
                const dc = m.deep_chapter && typeof m.deep_chapter === "object" ? m.deep_chapter : null;
                const bookWords = dc
                  ? JSON.stringify(dc)
                      .replace(/[{}\[\]"':,]+/g, " ")
                      .split(/\s+/)
                      .filter(Boolean).length
                  : 0;
                const metaLabel = dc
                  ? `Libro: ~${bookWords} palabras (8 págs + 2 ilustraciones) · Guion video: ${videoWords} palabras`
                  : `Guion video: ${videoWords} palabras · Libro: 8 págs completas + 2 ilustraciones al generar`;
                return `
              <details class="aic-module-item">
                <summary><strong>Módulo ${m.index}:</strong> ${esc(m.title)} <span class="muted">(${metaLabel})</span></summary>
                <div class="aic-module-body">
                  <p><strong>Objetivo:</strong> ${esc(m.objective)}</p>
                  <p>${esc(m.summary)}</p>
                  <p><strong>Caso de oficina:</strong> ${esc(m.office_example)}</p>
                  <div class="aic-prompt-preview"><strong>Prompt listo para copiar:</strong><pre>${esc(m.prompt_box)}</pre></div>
                  <p><strong>Pro Tip:</strong> ${esc(m.pro_tip)}</p>
                  <p><strong>Ejercicio:</strong> ${esc(m.exercise)}</p>
                  <details><summary class="muted">Ver guion narrado del módulo (${videoWords} palabras)</summary><p class="aic-narration-preview">${esc(m.narration_script)}</p></details>
                </div>
              </details>`;
              })
              .join("")}
          </div>
        </div>
      </div>
    `;

    $("#aic-start-full-btn")?.addEventListener("click", () => startProduction(false));
    $("#aic-start-pdf-btn")?.addEventListener("click", () => startProduction(true));
    $("#aic-gen-quizzes-btn")?.addEventListener("click", async () => {
      if (!currentCourse) return;
      const btn = $("#aic-gen-quizzes-btn");
      if (btn) { btn.disabled = true; btn.textContent = "⏳ Generando cuestionarios y formularios test…"; }
      try {
        currentCourse = await apiJson(`/api/courses/${currentCourse.id}/quizzes`, { method: "POST", body: "{}" });
        renderWorkspace();
      } catch (err) {
        alert("Error al generar cuestionarios: " + (err.message || err));
        if (btn) { btn.disabled = false; btn.textContent = "🧠 Generar Cuestionarios y Test"; }
      }
    });
    $("#aic-cancel-btn")?.addEventListener("click", () => cancelProduction());
  }

  async function loadCourseHistory() {
    const listEl = $("#aic-history-list");
    if (!listEl) return;
    try {
      const data = await apiJson("/api/courses");
      const list = Array.isArray(data.courses) ? data.courses : [];
      if (!list.length) {
        listEl.innerHTML = `<p class="muted">Aún no has creado cursos. Escribe una idea arriba y pulsa "Desarrollar ideas".</p>`;
        return;
      }
      listEl.innerHTML = list
        .map(
          (c) => `
        <div class="aic-history-row" data-course-id="${esc(c.id)}">
          <div>
            <strong>${esc(c.title)}</strong>
            <small class="muted">${esc(c.status)} · ${(c.modules || []).length} módulos · ${esc(c.duration_minutes)} min · Voz: ${esc(c.voice_name || "—")}</small>
          </div>
          <div class="aic-history-actions">
            <button type="button" class="secondary aic-open-btn" data-id="${esc(c.id)}">Abrir</button>
            <button type="button" class="danger aic-del-btn" data-id="${esc(c.id)}">Eliminar</button>
          </div>
        </div>`
        )
        .join("");

      listEl.querySelectorAll(".aic-open-btn").forEach((b) =>
        b.addEventListener("click", async () => {
          const found = await apiJson(`/api/courses/${b.dataset.id}`);
          currentCourse = found;
          renderWorkspace();
          if (found.status === "running") startPolling();
          $("#aic-workspace")?.scrollIntoView({ behavior: "smooth" });
        })
      );
      listEl.querySelectorAll(".aic-del-btn").forEach((b) =>
        b.addEventListener("click", async () => {
          if (!confirm("¿Quitar este curso de la lista?")) return;
          await apiJson(`/api/courses/${b.dataset.id}/delete`, { method: "POST", body: "{}" });
          if (currentCourse && currentCourse.id === b.dataset.id) {
            currentCourse = null;
            renderWorkspace();
          }
          loadCourseHistory();
        })
      );
    } catch {
      listEl.innerHTML = `<p class="muted">No se pudo cargar el historial de cursos.</p>`;
    }
  }

  async function handleBrandLogoUpload(ev) {
    const file = ev.target?.files?.[0];
    if (!file) return;
    const statusEl = $("#aic-brand-logo-status");
    const previewEl = $("#aic-brand-logo-preview");
    if (statusEl) statusEl.textContent = "Subiendo logo…";
    try {
      const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(new Error("No se pudo leer el archivo."));
        reader.readAsDataURL(file);
      });
      const res = await apiJson("/api/courses/brand-logo", {
        method: "POST",
        body: JSON.stringify({ image_data: dataUrl }),
      });
      if (previewEl && res.logo_url) {
        previewEl.src = res.logo_url;
        previewEl.style.opacity = "1";
      }
      if (statusEl) statusEl.textContent = "✓ Logo guardado para todas tus portadas";
      showToast("Logo de academia actualizado");
    } catch (err) {
      if (statusEl) statusEl.textContent = `Error: ${err.message}`;
    } finally {
      ev.target.value = "";
    }
  }

  function bindEvents() {
    $("#aic-develop-btn")?.addEventListener("click", handleDevelopIdeas);
    $("#aic-plan-btn")?.addEventListener("click", handlePlanCourse);
    $("#aic-voice")?.addEventListener("change", updateVoicePreview);
    $("#aic-refresh-voices-btn")?.addEventListener("click", () => loadVoices());
    $("#aic-toggle-voice-drawer-btn")?.addEventListener("click", () => {
      $("#aic-voice-drawer")?.classList.toggle("hidden");
    });
    $("#aic-save-voice-btn")?.addEventListener("click", handleSaveNewVoice);
    $("#aic-brand-logo-file")?.addEventListener("change", handleBrandLogoUpload);

    $("#ai-courses-nav")?.addEventListener("click", () => {
      initData();
    });
  }

  let dataLoaded = false;
  async function initData() {
    if (!dataLoaded) {
      dataLoaded = true;
      await loadCatalog().catch(() => {});
    }
    await Promise.all([loadVoices(), loadVideoModels(), loadCourseHistory()]);
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindEvents();
  });
  if (document.readyState !== "loading") {
    bindEvents();
  }
})();
