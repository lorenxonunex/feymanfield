(() => {
  if (window.__feymanfieldInfluencerStudioInit) return;
  window.__feymanfieldInfluencerStudioInit = true;

  const $ = (sel) => document.querySelector(sel);
  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let catalog = null;
  let profiles = [];
  let imageModels = [];
  let videoModels = [];
  let voices = [];
  let imageLorasState = []; // [{name, enabled, strength}]
  let videoLorasState = []; // [{name, enabled, strength}]
  let ideas = [];
  let selectedIdea = null;
  let currentProject = null;
  let currentAlbum = null;
  let albumFilter = "all";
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
    clearTimeout(window.__infToastTimer);
    window.__infToastTimer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  function fillSelect(sel, items, defaultVal, valKey = "id", labelKey = "label") {
    const el = $(sel);
    if (!el || !Array.isArray(items)) return;
    el.innerHTML = items
      .map((it) => `<option value="${esc(it[valKey])}"${String(it[valKey]) === String(defaultVal) ? " selected" : ""}>${esc(it[labelKey])}</option>`)
      .join("");
  }

  async function loadCatalog() {
    if (!catalog) catalog = await apiJson("/api/influencer/catalog");
    fillSelect("#inf-style", catalog.styles, "travel_cinematic");
    fillSelect("#inf-ratio", catalog.ratios, "9:16");
    fillSelect("#inf-quality", catalog.quality_presets, "ultra_editorial");
    fillSelect("#inf-vid-duration", catalog.video_durations, 90, "seconds", "label");
  }

  async function loadProfiles(selectId = "") {
    try {
      const data = await apiJson("/api/influencer/profiles");
      profiles = Array.isArray(data.profiles) ? data.profiles : [];
    } catch {
      profiles = [];
    }
    const sel = $("#inf-profile");
    if (!sel) return;
    if (!profiles.length) {
      sel.innerHTML = `<option value="">— Sin influencer guardada (pulsa "+ Nueva Influencer") —</option>`;
      updateProfilePreview();
      return;
    }
    const chosen = selectId || sel.value || profiles[0].id;
    sel.innerHTML = profiles
      .map((p) => {
        const pc = Number(p.album_photo_count || 0);
        const vc = Number(p.album_video_count || 0);
        const badge = pc || vc ? ` (${pc} fotos · ${vc} videos)` : "";
        return `<option value="${esc(p.id)}"${p.id === chosen ? " selected" : ""}>${esc(p.name)}${esc(badge)}</option>`;
      })
      .join("");
    updateProfilePreview();
    loadProfileAlbum();
  }

  function openLightbox(url, alt = "") {
    const lb = $("#image-lightbox");
    const img = $("#lightbox-image");
    if (!lb || !img) {
      window.open(url, "_blank");
      return;
    }
    img.src = url;
    img.alt = alt;
    lb.classList.add("open");
  }

  async function loadProfileAlbum() {
    const id = $("#inf-profile")?.value || "";
    const nameEl = $("#inf-album-name");
    const statsEl = $("#inf-album-stats");
    const avatarEl = $("#inf-album-avatar");
    const zipBtn = $("#inf-album-zip-btn");
    const box = $("#inf-album-content");
    if (!box) return;
    if (!id) {
      currentAlbum = null;
      if (nameEl) nameEl.textContent = "la Influencer";
      if (statsEl) statsEl.textContent = "Crea o selecciona una influencer para ver su álbum.";
      avatarEl?.classList.add("hidden");
      zipBtn?.classList.add("hidden");
      box.innerHTML = `<p class="muted">Sin influencer seleccionada.</p>`;
      return;
    }
    box.innerHTML = `<p class="muted">Cargando álbum…</p>`;
    try {
      currentAlbum = await apiJson(`/api/influencer/profiles/${encodeURIComponent(id)}/album`);
      renderProfileAlbum();
    } catch {
      currentAlbum = null;
      box.innerHTML = `<p class="muted">No se pudo cargar el álbum de esta influencer.</p>`;
    }
  }

  function renderProfileAlbum() {
    const nameEl = $("#inf-album-name");
    const statsEl = $("#inf-album-stats");
    const avatarEl = $("#inf-album-avatar");
    const zipBtn = $("#inf-album-zip-btn");
    const box = $("#inf-album-content");
    if (!box || !currentAlbum) return;

    const prof = currentAlbum.profile || {};
    const photos = Array.isArray(currentAlbum.photos) ? currentAlbum.photos : [];
    const videos = Array.isArray(currentAlbum.videos) ? currentAlbum.videos : [];

    if (nameEl) nameEl.textContent = prof.name || "la Influencer";
    if (statsEl) {
      statsEl.textContent = `${photos.length} fotos · ${videos.length} videos · ${currentAlbum.project_count || 0} sesiones`;
    }
    if (avatarEl && prof.face_url) {
      avatarEl.src = prof.face_url;
      avatarEl.classList.remove("hidden");
    }
    if (zipBtn) {
      if (currentAlbum.zip_url) {
        zipBtn.href = currentAlbum.zip_url;
        zipBtn.classList.remove("hidden");
      } else {
        zipBtn.classList.add("hidden");
      }
    }

    const showPhotos = albumFilter === "all" || albumFilter === "photos";
    const showVideos = albumFilter === "all" || albumFilter === "videos";

    if (!photos.length && !videos.length) {
      box.innerHTML = `<p class="muted">Este álbum todavía está vacío. Genera una sesión de fotos o videos para ${esc(prof.name || "esta influencer")} y aparecerán aquí automáticamente.</p>`;
      return;
    }

    let html = "";
    if (showPhotos && photos.length) {
      html += `
        <div>
          <h4 class="inf-album-subhead">📸 Fotos (${photos.length})</h4>
          <div class="inf-photo-grid">
            ${photos
              .map(
                (ph) => `
              <figure class="inf-photo-card">
                <img class="inf-zoomable" src="${esc(ph.url)}" alt="${esc(ph.label)}" loading="lazy" data-full="${esc(ph.url)}">
                <figcaption>
                  <div style="min-width:0;flex:1">
                    <span style="display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="${esc(ph.label)}">${esc(ph.label)}</span>
                    <span class="inf-photo-session" title="${esc(ph.project_title)}">${esc(ph.project_title)}</span>
                  </div>
                  <a href="${esc(ph.url)}" download="${esc(ph.file)}" title="Descargar">⬇</a>
                </figcaption>
              </figure>`
              )
              .join("")}
          </div>
        </div>`;
    }
    if (showVideos && videos.length) {
      html += `
        <div>
          <h4 class="inf-album-subhead">🎬 Videos (${videos.length})</h4>
          <div class="inf-video-grid">
            ${videos
              .map(
                (v) => `
              <div class="inf-video-card">
                <video controls preload="metadata" src="${esc(v.url)}"></video>
                <div class="inf-video-foot">
                  <div style="min-width:0">
                    <strong>${esc(v.title)}${v.duration_seconds ? ` (${fmtDur(v.duration_seconds)})` : ""}</strong>
                    <span class="inf-photo-session">${esc(v.project_title)}</span>
                  </div>
                  <a class="inf-dl-btn" href="${esc(v.url)}" download="${esc(v.file)}">⬇ MP4</a>
                </div>
              </div>`
              )
              .join("")}
          </div>
        </div>`;
    }
    if (!html) {
      html = `<p class="muted">No hay elementos en esta categoría todavía.</p>`;
    }
    box.innerHTML = html;
    box.querySelectorAll("img.inf-zoomable").forEach((img) => {
      img.addEventListener("click", () => openLightbox(img.dataset.full || img.src, img.alt));
    });
  }

  function updateProfilePreview() {
    const id = $("#inf-profile")?.value || "";
    const prof = profiles.find((p) => p.id === id);
    const img = $("#inf-profile-preview");
    const desc = $("#inf-profile-desc");
    if (prof && img) {
      img.src = prof.face_url;
      img.classList.remove("hidden");
      if (desc) desc.textContent = prof.appearance || "";
    } else if (img) {
      img.removeAttribute("src");
      img.classList.add("hidden");
      if (desc) desc.textContent = "Sube el rostro de tu personaje virtual para mantener identidad consistente.";
    }
  }

  async function loadModelsAndVoices() {
    try {
      const data = await apiJson("/api/models");
      const all = Array.isArray(data.models) ? data.models : [];
      imageModels = all.filter(
        (m) =>
          (m.kind === "image" || m.category === "image") &&
          (m.status === "ready" || m.is_downloaded || m.available !== false)
      );
      videoModels = all.filter(
        (m) =>
          (m.kind === "video" || m.category === "video") &&
          (m.status === "ready" || m.is_downloaded || m.available !== false)
      );
    } catch {
      imageModels = [];
      videoModels = [];
    }

    const imgSel = $("#inf-img-model");
    if (imgSel) {
      // Prioritize identity-preserving Image2Image edit models (krea2_turbo_edit first)
      const sortedImg = [...imageModels].sort((a, b) => {
        const ia = String(a.maestro_model_type || a.id || "");
        const ib = String(b.maestro_model_type || b.id || "");
        const score = (x) => (x === "krea2_turbo_edit" ? 0 : x.includes("edit") ? 1 : 2);
        return score(ia) - score(ib);
      });
      imgSel.innerHTML = sortedImg.length
        ? sortedImg
            .map((m) => {
              const id = m.maestro_model_type || m.id || "";
              const tag = id === "krea2_turbo_edit" ? " ⭐ (Recomendado identidad facial)" : "";
              return `<option value="${esc(id)}">${esc(m.name || id)}${tag}</option>`;
            })
            .join("")
        : `<option value="krea2_turbo_edit">Gonza Lomo Krea 2 v4.0 · FP8 (Image2Image) ⭐</option>`;
      await loadLorasFor("image", imgSel.value);
    }

    const vidSel = $("#inf-vid-model");
    if (vidSel) {
      vidSel.innerHTML = videoModels.length
        ? videoModels
            .map((m) => {
              const id = m.maestro_model_type || m.id || "";
              return `<option value="${esc(id)}">${esc(m.name || id)}</option>`;
            })
            .join("")
        : `<option value="">— Sin modelo de video disponible —</option>`;
      await loadLorasFor("video", vidSel.value);
    }

    try {
      const vData = await apiJson("/api/audio/profiles");
      voices = Array.isArray(vData.profiles) ? vData.profiles : [];
    } catch {
      voices = [];
    }
    const vSel = $("#inf-voice");
    if (vSel) {
      vSel.innerHTML =
        `<option value="">Sin narración de voz (solo video visual)</option>` +
        voices.map((v) => `<option value="${esc(v.id)}">${esc(v.name)} (${esc(v.language || "ES")})</option>`).join("");
    }
  }

  async function loadLorasFor(kind, modelType) {
    const container = kind === "image" ? $("#inf-img-loras-box") : $("#inf-vid-loras-box");
    if (!container) return;
    if (!modelType) {
      if (kind === "image") imageLorasState = [];
      else videoLorasState = [];
      container.innerHTML = `<span class="muted">Selecciona un modelo para ver sus LoRAs instaladas.</span>`;
      return;
    }
    container.innerHTML = `<span class="muted">Consultando LoRAs de ${esc(modelType)}…</span>`;
    try {
      const cleanId = String(modelType).replace(/^maestro:/, "");
      const data = await apiJson(`/api/loras/${encodeURIComponent(cleanId)}`);
      const list = Array.isArray(data.loras) ? data.loras : [];
      const state = list.map((name) => ({ name: String(name), enabled: false, strength: 1.0 }));
      if (kind === "image") imageLorasState = state;
      else videoLorasState = state;
      renderLorasBox(kind);
    } catch {
      if (kind === "image") imageLorasState = [];
      else videoLorasState = [];
      container.innerHTML = `<span class="muted">Este modelo no tiene LoRAs adicionales instaladas en Feyman Engine.</span>`;
    }
  }

  const INF_NEW_LORAS = new Set([
    "inline-skin-lora-krea-2-raw.safetensors",
    "realisticsnapshotkrea2v2.safetensors",
    "asian_v2_kroma.safetensors",
  ]);
  const isNewInfLora = (name) => INF_NEW_LORAS.has(String(name || "").toLowerCase());

  function renderLorasBox(kind) {
    const container = kind === "image" ? $("#inf-img-loras-box") : $("#inf-vid-loras-box");
    const state = kind === "image" ? imageLorasState : videoLorasState;
    if (!container) return;
    if (!state.length) {
      container.innerHTML = `<span class="muted">Sin LoRAs instaladas para este modelo.</span>`;
      return;
    }
    const ordered = state
      .map((item, idx) => ({ item, idx }))
      .sort((a, b) => (isNewInfLora(b.item.name) ? 1 : 0) - (isNewInfLora(a.item.name) ? 1 : 0));
    container.innerHTML = ordered
      .map(
        ({ item, idx }) => `
      <div class="inf-lora-row${item.enabled ? " active" : ""}">
        <label class="inf-lora-check">
          <input type="checkbox" data-kind="${kind}" data-idx="${idx}" ${item.enabled ? "checked" : ""}>
          <span title="${esc(item.name)}">${isNewInfLora(item.name) ? '<span class="lora-new-badge">NEW</span>' : ""}${esc(item.name)}</span>
        </label>
        <div class="inf-lora-weight">
          <input type="range" min="0.1" max="1.5" step="0.05" value="${item.strength}" data-kind="${kind}" data-idx="${idx}">
          <span class="inf-lora-val">${Number(item.strength).toFixed(2)}</span>
        </div>
      </div>`
      )
      .join("");

    container.querySelectorAll('input[type="checkbox"]').forEach((cb) => {
      cb.addEventListener("change", () => {
        const arr = cb.dataset.kind === "image" ? imageLorasState : videoLorasState;
        arr[Number(cb.dataset.idx)].enabled = cb.checked;
        cb.closest(".inf-lora-row")?.classList.toggle("active", cb.checked);
      });
    });
    container.querySelectorAll('input[type="range"]').forEach((rng) => {
      rng.addEventListener("input", () => {
        const arr = rng.dataset.kind === "image" ? imageLorasState : videoLorasState;
        const val = Number(rng.value);
        arr[Number(rng.dataset.idx)].strength = val;
        const span = rng.parentElement?.querySelector(".inf-lora-val");
        if (span) span.textContent = val.toFixed(2);
      });
    });
  }

  function selectedLoras(kind) {
    const arr = kind === "image" ? imageLorasState : videoLorasState;
    return arr.filter((l) => l.enabled).map((l) => ({ name: l.name, strength: l.strength }));
  }

  // ---------- Create Influencer Profile ----------

  function fileToDataUrl(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("No se pudo leer la imagen."));
      reader.readAsDataURL(file);
    });
  }

  async function handleCreateProfile() {
    const name = ($("#inf-new-name")?.value || "").trim();
    const appearance = ($("#inf-new-appearance")?.value || "").trim();
    const file = $("#inf-new-face")?.files?.[0];
    const status = $("#inf-new-profile-status");
    const btn = $("#inf-save-profile-btn");
    if (!name) {
      status.textContent = "Escribe un nombre para tu influencer.";
      return;
    }
    if (!file) {
      status.textContent = "Selecciona una foto clara del rostro/retrato.";
      return;
    }
    btn.disabled = true;
    status.textContent = "Guardando perfil de influencer…";
    try {
      const face_image = await fileToDataUrl(file);
      const created = await apiJson("/api/influencer/profiles", {
        method: "POST",
        body: JSON.stringify({ name, appearance, face_image }),
      });
      await loadProfiles(created.id);
      if ($("#inf-new-name")) $("#inf-new-name").value = "";
      if ($("#inf-new-appearance")) $("#inf-new-appearance").value = "";
      if ($("#inf-new-face")) $("#inf-new-face").value = "";
      status.textContent = `✓ Perfil "${created.name}" guardado.`;
      showToast(`Influencer "${created.name}" guardada`);
      setTimeout(() => $("#inf-profile-drawer")?.classList.add("hidden"), 900);
    } catch (err) {
      status.textContent = `Error: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  }

  // ---------- Step 1: Develop Ideas ----------

  async function handleDevelopIdeas() {
    const seed = ($("#inf-theme-seed")?.value || "").trim();
    const status = $("#inf-ideas-status");
    const btn = $("#inf-develop-btn");
    if (!seed) {
      status.textContent = "Escribe un destino o idea (ejemplo: Paseando por Roma).";
      return;
    }
    btn.disabled = true;
    status.textContent = "Desarrollando 6 conceptos editoriales SFW…";
    try {
      const data = await apiJson("/api/influencer/ideas", {
        method: "POST",
        body: JSON.stringify({
          theme_seed: seed,
          style_id: $("#inf-style")?.value || "travel_cinematic",
        }),
      });
      ideas = Array.isArray(data.ideas) ? data.ideas : [];
      selectedIdea = ideas[0] || null;
      if (selectedIdea && $("#inf-project-title")) $("#inf-project-title").value = selectedIdea.title || seed;
      renderIdeas();
      status.textContent = `${ideas.length} conceptos listos. Elige el que más te guste.`;
    } catch (err) {
      status.textContent = `Error: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  }

  function renderIdeas() {
    const grid = $("#inf-ideas-grid");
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
        <article class="inf-idea-card${active ? " selected" : ""}" data-id="${esc(idea.id)}">
          <div class="inf-idea-top">
            <span class="inf-badge">${esc(idea.vibe || "Editorial SFW")}</span>
            ${active ? `<span class="inf-selected-pill">✓ Elegida</span>` : ""}
          </div>
          <h4>${esc(idea.title)}</h4>
          <p class="inf-idea-hook">${esc(idea.hook)}</p>
          <p class="inf-idea-meta"><strong>Estilo / Vestuario:</strong> ${esc(idea.outfit_summary)}</p>
          <p class="inf-idea-meta"><strong>Locaciones:</strong> ${(idea.locations || []).map(esc).join(" · ")}</p>
        </article>`;
      })
      .join("");
    grid.querySelectorAll(".inf-idea-card").forEach((card) => {
      card.addEventListener("click", () => {
        const found = ideas.find((i) => i.id === card.dataset.id);
        if (found) {
          selectedIdea = found;
          if ($("#inf-project-title")) $("#inf-project-title").value = found.title || "";
          renderIdeas();
        }
      });
    });
  }

  // ---------- Step 2 & 3: Plan & Produce ----------

  async function handlePlanSession() {
    const profileId = $("#inf-profile")?.value || "";
    const title = ($("#inf-project-title")?.value || $("#inf-theme-seed")?.value || "").trim();
    const status = $("#inf-plan-status");
    const btn = $("#inf-plan-btn");
    if (!profileId) {
      status.textContent = "Primero selecciona o crea un perfil de influencer con foto de rostro.";
      return;
    }
    if (!title) {
      status.textContent = "Escribe un tema o selecciona una idea desarrollada.";
      return;
    }
    btn.disabled = true;
    status.textContent = "Planificando sesión de fotos HQ y guion de videos por lotes…";
    try {
      const proj = await apiJson("/api/influencer/plan", {
        method: "POST",
        body: JSON.stringify({
          profile_id: profileId,
          title,
          theme_seed: ($("#inf-theme-seed")?.value || title).trim(),
          style_id: $("#inf-style")?.value || "travel_cinematic",
          ratio: $("#inf-ratio")?.value || "9:16",
          quality_id: $("#inf-quality")?.value || "ultra_editorial",
          photo_count: Math.max(4, Math.min(20, Number($("#inf-photo-count")?.value || 8))),
          video_count: Math.max(0, Math.min(8, Number($("#inf-video-count")?.value ?? 4))),
          video_duration_seconds: Number($("#inf-vid-duration")?.value || 90),
          image_model: $("#inf-img-model")?.value || "qwen_image_2512_20B",
          video_model: $("#inf-vid-model")?.value || "",
          video_steps: $("#inf-vid-steps")?.value ? Number($("#inf-vid-steps").value) : null,
          image_loras: selectedLoras("image"),
          video_loras: selectedLoras("video"),
          voice_profile_id: $("#inf-voice")?.value || "",
        }),
      });
      currentProject = proj;
      status.textContent = `✓ Plan listo: ${proj.photo_count} fotos HQ + ${proj.video_count} videos de ${proj.video_duration_seconds}s.`;
      renderWorkspace();
      loadHistory();
      $("#inf-workspace")?.scrollIntoView({ behavior: "smooth" });
    } catch (err) {
      status.textContent = `Error: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  }

  async function startProduction(photosOnly = false) {
    if (!currentProject) return;
    try {
      currentProject = await apiJson(`/api/influencer/projects/${currentProject.id}/start`, {
        method: "POST",
        body: JSON.stringify({
          image_model: $("#inf-img-model")?.value || currentProject.image_model,
          video_model: $("#inf-vid-model")?.value || currentProject.video_model,
          video_steps: $("#inf-vid-steps")?.value ? Number($("#inf-vid-steps").value) : (currentProject.video_steps || null),
          image_loras: selectedLoras("image"),
          video_loras: selectedLoras("video"),
          voice_profile_id: $("#inf-voice")?.value || "",
          photos: currentProject.photos || [],
          videos: currentProject.videos || [],
          photos_only: photosOnly,
        }),
      });
      renderWorkspace();
      startPolling();
    } catch (err) {
      showToast(`Error: ${err.message}`);
    }
  }

  async function cancelProduction() {
    if (!currentProject) return;
    currentProject = await apiJson(`/api/influencer/projects/${currentProject.id}/cancel`, { method: "POST", body: "{}" });
    stopPolling();
    renderWorkspace();
  }

  function startPolling() {
    stopPolling();
    if (!currentProject || currentProject.status !== "running") return;
    pollTimer = setInterval(async () => {
      if (!currentProject) return stopPolling();
      try {
        const fresh = await apiJson(`/api/influencer/projects/${currentProject.id}`);
        currentProject = fresh;
        renderWorkspace();
        if (fresh.status !== "running") {
          stopPolling();
          loadHistory();
          loadProfiles($("#inf-profile")?.value || "");
          if (fresh.status === "completed") showToast("¡Sesión de fotos y videos completada!");
        }
      } catch {
        // retry next tick
      }
    }, 2500);
  }

  function stopPolling() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function fileUrl(projectId, filename) {
    return `/api/influencer/projects/${encodeURIComponent(projectId)}/file/${encodeURIComponent(filename)}`;
  }

  function fmtDur(sec) {
    const s = Number(sec || 0);
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${m}:${String(r).padStart(2, "0")}`;
  }

  function renderWorkspace() {
    const ws = $("#inf-workspace");
    if (!ws) return;
    if (!currentProject) {
      ws.classList.add("hidden");
      ws.innerHTML = "";
      return;
    }
    const p = currentProject;
    const running = p.status === "running";
    const donePhotos = (p.photos || []).filter((x) => x.file);
    const doneVideos = (p.videos || []).filter((x) => x.file);
    ws.classList.remove("hidden");

    ws.innerHTML = `
      <div class="inf-ws-card">
        <div class="inf-ws-head">
          <div>
            <span class="inf-badge">SFW EDITORIAL · ${esc(p.profile_name)}</span>
            <h3>${esc(p.title)}</h3>
            <p class="muted">${esc(p.summary)}</p>
          </div>
          <div class="inf-ws-meta">
            <span>📸 Fotos: <strong>${p.photo_count}</strong> (${esc(p.ratio)} · ${esc(p.image_model)})</span>
            <span>🎬 Videos: <strong>${p.video_count} × ${fmtDur(p.video_duration_seconds)}</strong> (${esc(p.video_model || "—")})</span>
            <span>🧩 LoRAs Img: <strong>${(p.image_loras || []).length}</strong> · LoRAs Vid: <strong>${(p.video_loras || []).length}</strong></span>
          </div>
        </div>

        <div class="inf-actions-bar">
          <button type="button" class="primary" id="inf-start-all-btn"${running ? " disabled" : ""}>▶ Generar Sesión Completa (${p.photo_count} Fotos HQ + ${p.video_count} Videos)</button>
          <button type="button" class="secondary" id="inf-start-photos-btn"${running ? " disabled" : ""}>📸 Solo Sesión de Fotos HQ</button>
          ${p.zip_file ? `<a class="inf-dl-btn primary" href="${fileUrl(p.id, p.zip_file)}" download="${esc(p.zip_file)}">📦 Descargar Sesión Fotos (.ZIP)</a>` : ""}
          ${running ? `<button type="button" class="danger" id="inf-cancel-btn">✕ Cancelar</button>` : ""}
        </div>

        <div class="inf-progress-wrap">
          <div class="inf-progress-bar"><div class="inf-progress-fill" style="width:${Math.max(0, Math.min(100, Number(p.progress || 0)))}%"></div></div>
          <div class="inf-progress-text"><strong>${esc(p.status.toUpperCase())}</strong> · ${esc(p.progress || 0)}% — ${esc(p.message || "")}</div>
          ${p.error ? `<div class="inf-error-box">${esc(p.error)}</div>` : ""}
        </div>

        ${
          donePhotos.length
            ? `
          <div>
            <h4>📸 Galería de Fotos Alta Calidad (${donePhotos.length}/${(p.photos || []).length})</h4>
            <div class="inf-photo-grid">
              ${donePhotos
                .map(
                  (ph) => `
                <figure class="inf-photo-card">
                  <img src="${fileUrl(p.id, ph.file)}" alt="${esc(ph.label)}" loading="lazy">
                  <figcaption>
                    <span>${esc(ph.label)}</span>
                    <a href="${fileUrl(p.id, ph.file)}" download="${esc(ph.file)}">⬇</a>
                  </figcaption>
                </figure>`
                )
                .join("")}
            </div>
          </div>`
            : ""
        }

        ${
          doneVideos.length
            ? `
          <div>
            <h4>🎬 Videos Generados (${doneVideos.length}/${(p.videos || []).length})</h4>
            <div class="inf-video-grid">
              ${doneVideos
                .map(
                  (v) => `
                <div class="inf-video-card">
                  <video controls preload="metadata" src="${fileUrl(p.id, v.file)}"></video>
                  <div class="inf-video-foot">
                    <strong>${esc(v.title)} (${fmtDur(v.duration_seconds)})</strong>
                    <a class="inf-dl-btn" href="${fileUrl(p.id, v.file)}" download="${esc(v.file)}">⬇ MP4</a>
                  </div>
                </div>`
                )
                .join("")}
            </div>
          </div>`
            : ""
        }

        <details class="inf-plan-details" open>
          <summary>Ver y editar prompts planificados (${(p.photos || []).length} fotos · ${(p.videos || []).length} videos)</summary>
          <div class="inf-plan-lists">
            <div>
              <strong>Prompts de Fotos:</strong>
              <div class="inf-prompt-items">
                ${(p.photos || [])
                  .map(
                    (ph) => `
                  <div class="inf-prompt-card" data-kind="photo" data-index="${ph.index}">
                    <div class="inf-prompt-head">
                      <strong>${esc(ph.label)}</strong>
                      <button type="button" class="inf-edit-prompt-btn" data-kind="photo" data-index="${ph.index}">✎ Editar prompt</button>
                    </div>
                    <div class="inf-prompt-text">${esc(ph.prompt_en)}</div>
                  </div>`
                  )
                  .join("")}
              </div>
            </div>
            <div>
              <strong>Prompts de Videos:</strong>
              <div class="inf-prompt-items">
                ${(p.videos || [])
                  .map(
                    (v) => `
                  <div class="inf-prompt-card" data-kind="video" data-index="${v.index}">
                    <div class="inf-prompt-head">
                      <strong>${esc(v.title)} (${fmtDur(v.duration_seconds)})</strong>
                      <button type="button" class="inf-edit-prompt-btn" data-kind="video" data-index="${v.index}">✎ Editar prompt</button>
                    </div>
                    <div class="inf-prompt-text">${esc(v.motion_prompt_en)}</div>
                  </div>`
                  )
                  .join("")}
              </div>
            </div>
          </div>
        </details>
      </div>
    `;

    $("#inf-start-all-btn")?.addEventListener("click", () => startProduction(false));
    $("#inf-start-photos-btn")?.addEventListener("click", () => startProduction(true));
    $("#inf-cancel-btn")?.addEventListener("click", () => cancelProduction());
    bindPromptEditors();
  }

  function bindPromptEditors() {
    document.querySelectorAll(".inf-edit-prompt-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const kind = btn.dataset.kind;
        const index = Number(btn.dataset.index);
        const card = btn.closest(".inf-prompt-card");
        if (!card || !currentProject || card.querySelector("textarea")) return;
        const list = kind === "photo" ? currentProject.photos : currentProject.videos;
        const item = (list || []).find((x) => Number(x.index) === index);
        if (!item) return;
        const field = kind === "photo" ? "prompt_en" : "motion_prompt_en";
        const currentText = String(item[field] || "");
        const textBox = card.querySelector(".inf-prompt-text");
        if (!textBox) return;

        btn.classList.add("hidden");
        textBox.innerHTML = `
          <textarea class="inf-prompt-textarea" rows="4">${esc(currentText)}</textarea>
          <div class="inf-prompt-edit-actions">
            <button type="button" class="inf-save-prompt-btn">✓ Guardar</button>
            <button type="button" class="inf-cancel-prompt-btn">Cancelar</button>
          </div>
        `;
        const ta = textBox.querySelector("textarea");
        ta?.focus();

        textBox.querySelector(".inf-cancel-prompt-btn")?.addEventListener("click", () => {
          textBox.textContent = currentText;
          btn.classList.remove("hidden");
        });

        textBox.querySelector(".inf-save-prompt-btn")?.addEventListener("click", async () => {
          const updatedText = (ta?.value || "").trim();
          if (!updatedText) return;
          item[field] = updatedText;
          try {
            const payload = kind === "photo"
              ? { photos: [{ index, prompt_en: updatedText }] }
              : { videos: [{ index, motion_prompt_en: updatedText }] };
            await apiJson(`/api/influencer/projects/${currentProject.id}/update`, {
              method: "POST",
              body: JSON.stringify(payload),
            });
            showToast("Prompt actualizado");
          } catch {
            showToast("Prompt actualizado en sesión (se aplicará al generar)");
          }
          textBox.textContent = updatedText;
          btn.classList.remove("hidden");
        });
      });
    });
  }

  async function loadHistory() {
    const el = $("#inf-history-list");
    if (!el) return;
    try {
      const data = await apiJson("/api/influencer/projects");
      const list = Array.isArray(data.projects) ? data.projects : [];
      if (!list.length) {
        el.innerHTML = `<p class="muted">Aún no has creado sesiones. Sube el rostro de tu influencer y escribe una idea arriba.</p>`;
        return;
      }
      el.innerHTML = list
        .map(
          (p) => `
        <div class="inf-history-row">
          <div>
            <strong>${esc(p.title)}</strong>
            <small class="muted">${esc(p.profile_name)} · ${esc(p.status)} · ${p.photo_count} fotos · ${p.video_count} videos (${fmtDur(p.video_duration_seconds)})</small>
          </div>
          <div class="inf-history-actions">
            <button type="button" class="secondary inf-open-btn" data-id="${esc(p.id)}">Abrir</button>
            <button type="button" class="danger inf-del-btn" data-id="${esc(p.id)}">Eliminar</button>
          </div>
        </div>`
        )
        .join("");

      el.querySelectorAll(".inf-open-btn").forEach((b) =>
        b.addEventListener("click", async () => {
          currentProject = await apiJson(`/api/influencer/projects/${b.dataset.id}`);
          renderWorkspace();
          if (currentProject.status === "running") startPolling();
          $("#inf-workspace")?.scrollIntoView({ behavior: "smooth" });
        })
      );
      el.querySelectorAll(".inf-del-btn").forEach((b) =>
        b.addEventListener("click", async () => {
          if (!confirm("¿Eliminar este proyecto de la lista?")) return;
          await apiJson(`/api/influencer/projects/${b.dataset.id}/delete`, { method: "POST", body: "{}" });
          if (currentProject && currentProject.id === b.dataset.id) {
            currentProject = null;
            renderWorkspace();
          }
          loadHistory();
          loadProfiles($("#inf-profile")?.value || "");
        })
      );
    } catch {
      el.innerHTML = `<p class="muted">No se pudo cargar el historial.</p>`;
    }
  }

  function bindEvents() {
    $("#inf-profile")?.addEventListener("change", () => {
      updateProfilePreview();
      loadProfileAlbum();
    });
    $("#inf-jump-album-btn")?.addEventListener("click", () => {
      loadProfileAlbum();
      $("#inf-album-panel")?.scrollIntoView({ behavior: "smooth" });
    });
    document.querySelectorAll(".inf-album-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        albumFilter = tab.dataset.filter || "all";
        document.querySelectorAll(".inf-album-tab").forEach((t) => t.classList.toggle("active", t === tab));
        renderProfileAlbum();
      });
    });
    $("#inf-toggle-profile-btn")?.addEventListener("click", () => $("#inf-profile-drawer")?.classList.toggle("hidden"));
    $("#inf-save-profile-btn")?.addEventListener("click", handleCreateProfile);
    $("#inf-img-model")?.addEventListener("change", (e) => loadLorasFor("image", e.target.value));
    $("#inf-vid-model")?.addEventListener("change", (e) => loadLorasFor("video", e.target.value));
    $("#inf-develop-btn")?.addEventListener("click", handleDevelopIdeas);
    $("#inf-plan-btn")?.addEventListener("click", handlePlanSession);
    $("#influencer-studio-nav")?.addEventListener("click", initData);
  }

  let loaded = false;
  async function initData() {
    if (!loaded) {
      loaded = true;
      await loadCatalog().catch(() => {});
    }
    await Promise.all([loadProfiles(), loadModelsAndVoices(), loadHistory()]);
  }

  document.addEventListener("DOMContentLoaded", bindEvents);
  if (document.readyState !== "loading") bindEvents();
})();
