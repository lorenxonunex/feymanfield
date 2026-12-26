(() => {
  const root = document.getElementById("view-docu-studio");
  if (!root) return;

  const state = {
    projects: [],
    current: null,
    selectedSceneId: null,
    config: { has_pexels: false, has_pixabay: false, has_ytdlp: false },
    voices: [],
    pollTimer: null,
    busyAction: false,
    busyScenes: {},
  };

  function setSceneBusy(sceneId, label) {
    if (!sceneId) return;
    if (label) state.busyScenes[sceneId] = label;
    else delete state.busyScenes[sceneId];
    const thumb = root.querySelector(`[data-scene-id="${CSS.escape(sceneId)}"] .docu-tl-thumb`);
    if (thumb) {
      const old = thumb.querySelector(".docu-tl-busy");
      if (old) old.remove();
      if (label) {
        const div = document.createElement("div");
        div.className = "docu-tl-busy";
        div.innerHTML = `<span class="docu-spin"></span><span class="docu-pulse">${esc(label)}</span>`;
        thumb.appendChild(div);
      }
    }
  }

  const esc = (v) => String(v || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c]));
  const req = async (url, opts = {}) => {
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Error HTTP ${res.status}`);
    return data;
  };
  const notify = (msg) => {
    if (typeof window.toast === "function") window.toast(msg);
  };
  const fmtTime = (sec) => {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    const m = Math.floor(s / 60);
    return `${m}:${String(s % 60).padStart(2, "0")}`;
  };

  root.innerHTML = `
    <div class="docu-grid-2">
      <section class="docu-card">
        <div class="docu-timeline-head">
          <div>
            <p class="eyebrow">DOCUSTUDIO · 16:9 AUTOMÁTICO</p>
            <h3>Crear Documental Largo (Clips de Internet + Imágenes IA)</h3>
          </div>
        </div>
        <div class="docu-field">
          <span>Tema o título del documental</span>
          <textarea id="docu-topic" placeholder="Ej. Historia secreta del rifle de asalto moderno: del StG 44 al HK416 y FX-05"></textarea>
        </div>
        <div class="docu-form-grid">
          <label class="docu-field">
            <span>Duración objetivo</span>
            <select id="docu-minutes">
              <option value="5">5 minutos</option>
              <option value="10">10 minutos</option>
              <option value="15" selected>15 minutos</option>
              <option value="20">20 minutos</option>
              <option value="30">30 minutos</option>
              <option value="45">45 minutos</option>
              <option value="60">60 minutos</option>
            </select>
          </label>
          <label class="docu-field">
            <span>Voz OmniVoice (speed = 1.0)</span>
            <select id="docu-voice"></select>
          </label>
          <label class="docu-field">
            <span>Estilo narrativo</span>
            <input id="docu-style" type="text" value="Documental cinematográfico de investigación histórica y técnica">
          </label>
          <label class="docu-field">
            <span>Resolución final / Idioma</span>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
              <select id="docu-resolution">
                <option value="1080p" selected>1080p HD</option>
                <option value="720p">720p</option>
              </select>
              <select id="docu-language">
                <option value="es" selected>Español</option>
                <option value="en">Inglés</option>
              </select>
            </div>
          </label>
        </div>
        <label class="docu-field">
          <span>Proporción: <b id="docu-ratio-label" style="color:var(--accent)">70% Videos de Internet · 30% Imágenes IA</b></span>
          <input id="docu-video-percent" type="range" min="0" max="100" step="10" value="70">
        </label>
        <div class="docu-field">
          <span>Fuentes automáticas de video</span>
          <div class="docu-sources" id="docu-sources">
            <label class="docu-chip"><input type="checkbox" value="pexels" checked> Pexels</label>
            <label class="docu-chip"><input type="checkbox" value="pixabay" checked> Pixabay</label>
            <label class="docu-chip"><input type="checkbox" value="archive" checked> Internet Archive</label>
            <label class="docu-chip"><input type="checkbox" value="wikimedia" checked> Wikimedia</label>
            <label class="docu-chip"><input type="checkbox" value="ytdlp" checked> YouTube (yt-dlp recorte)</label>
          </div>
        </div>
        <details>
          <summary style="cursor:pointer;font-size:12px;color:var(--muted);">⚙ API Keys gratuitas de Stock (Pexels / Pixabay) <span id="docu-keys-badge"></span></summary>
          <div class="docu-form-grid" style="margin-top:10px;">
            <label class="docu-field"><span>Pexels API Key</span><input id="docu-pexels-key" type="password" placeholder="Opcional"></label>
            <label class="docu-field"><span>Pixabay API Key</span><input id="docu-pixabay-key" type="password" placeholder="Opcional"></label>
          </div>
          <button id="docu-save-keys" type="button" class="docu-btn-sec" style="margin-top:8px;">Guardar claves</button>
        </details>
        <div class="docu-btn-row">
          <button id="docu-prepare-btn" type="button" class="primary">⚡ Preparar Documental Automáticamente</button>
          <button id="docu-cancel-btn" type="button" class="docu-btn-sec hidden">Detener proceso</button>
        </div>
        <div id="docu-progress-box" class="docu-progress-box hidden">
          <div class="docu-timeline-head">
            <b id="docu-progress-title" style="font-size:13px;">Preparando…</b>
            <span id="docu-progress-pct" style="color:var(--accent);font-weight:800;">0%</span>
          </div>
          <div class="docu-progress-bar"><i id="docu-progress-fill"></i></div>
          <small id="docu-progress-msg" class="muted"></small>
        </div>
      </section>

      <section class="docu-card">
        <div class="docu-timeline-head">
          <div>
            <p class="eyebrow">PROYECTOS</p>
            <h3>Documentales guardados</h3>
          </div>
          <button id="docu-refresh-list" type="button" class="docu-btn-sec">↻</button>
        </div>
        <div id="docu-projects-list" class="docu-projects-list">
          <p class="muted">Cargando proyectos…</p>
        </div>
      </section>
    </div>

    <section id="docu-workspace" class="docu-timeline-wrap hidden">
      <div class="docu-timeline-head">
        <div style="display:grid;gap:4px;">
          <p class="eyebrow">TIMELINE INTERACTIVO · SUPERVISIÓN ANTES DE ENSAMBLAR</p>
          <input id="docu-proj-title" type="text" style="background:transparent;border:0;border-bottom:1px solid var(--line);color:var(--text);font-size:20px;font-weight:700;padding:4px 0;min-width:340px;">
          <small id="docu-proj-summary" class="muted"></small>
        </div>
        <div class="docu-btn-row">
          <button id="docu-save-proj" type="button" class="docu-btn-sec">💾 Guardar cambios</button>
          <button id="docu-assemble-btn" type="button" class="primary">🎬 Ensamblar Documental Final</button>
        </div>
      </div>

      <div class="docu-timeline-scroll">
        <div id="docu-timeline-track" class="docu-timeline-track"></div>
      </div>

      <div id="docu-inspector" class="docu-inspector hidden"></div>

      <div id="docu-final-box" class="docu-card hidden">
        <div class="docu-timeline-head">
          <div>
            <p class="eyebrow">DOCUMENTAL TERMINADO</p>
            <h3>Resultado Final</h3>
          </div>
          <div class="docu-btn-row">
            <a id="docu-download-mp4" class="primary" href="#" download>Descargar MP4 ↗</a>
            <a id="docu-download-srt" class="docu-btn-sec" href="#" download>Descargar Subtítulos .SRT</a>
          </div>
        </div>
        <video id="docu-final-video" controls playsinline style="width:100%;max-height:480px;border-radius:12px;background:#000;"></video>
      </div>
    </section>

    <div id="docu-regen-modal" class="docu-modal-backdrop hidden" role="dialog" aria-modal="true">
      <div class="docu-modal-card">
        <div class="docu-modal-head">
          <b id="docu-modal-title">Regenerar Escena</b>
          <button type="button" class="docu-btn-sec" id="docu-modal-close">✕ Cerrar</button>
        </div>
        <label class="docu-field">
          <span>Imagen de Referencia (opcional, ej. foto del StG 44 → usa Krea2 Image 1)</span>
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <input id="docu-modal-ref-file" type="file" accept="image/*" style="flex:1;min-width:200px;font-size:12px;" />
            <img id="docu-modal-ref-preview" class="hidden" alt="Ref" style="width:56px;height:56px;object-fit:cover;border-radius:6px;border:1px solid #364156;" />
            <button type="button" class="docu-btn-sec hidden" id="docu-modal-ref-clear" style="padding:4px 8px;font-size:11px;">✕ Quitar ref</button>
          </div>
        </label>
        <label class="docu-field">
          <span>Prompt de Imagen IA (editable)</span>
          <textarea id="docu-modal-img-prompt" placeholder="Prompt en inglés para Qwen Image o Krea2 (Image 1)..."></textarea>
        </label>
        <label class="docu-field">
          <span>Búsqueda de Video Stock (editable, en inglés)</span>
          <input id="docu-modal-query" type="text" placeholder="ej. world war ii factory rifle" />
        </label>
        <label class="docu-field">
          <span>Narración (OmniVoice speed = 1.0)</span>
          <textarea id="docu-modal-narration"></textarea>
        </label>
        <div class="docu-btn-row" style="justify-content:flex-end;">
          <button type="button" class="docu-btn-sec" id="docu-modal-btn-audio">🎙️ Regenerar Voz</button>
          <button type="button" class="docu-btn-sec" id="docu-modal-btn-vid">🎬 Buscar & Cambiar Clip</button>
          <button type="button" class="primary" id="docu-modal-btn-img">✨ Regenerar Imagen IA</button>
        </div>
      </div>
    </div>
  `;

  const $ = (sel) => root.querySelector(sel);
  const ratioInput = $("#docu-video-percent");
  ratioInput.oninput = () => {
    const v = Number(ratioInput.value);
    $("#docu-ratio-label").textContent = `${v}% Videos de Internet · ${100 - v}% Imágenes IA`;
  };

  async function loadConfigAndVoices() {
    try {
      const [cfg, voicesResp] = await Promise.all([
        req("/api/documentaries/config"),
        req("/api/audio/voices").catch(() => ({ profiles: [] })),
      ]);
      state.config = cfg;
      $("#docu-keys-badge").textContent = `· Pexels: ${cfg.has_pexels ? "OK" : "no"} · Pixabay: ${cfg.has_pixabay ? "OK" : "no"} · yt-dlp: ${cfg.has_ytdlp ? "OK" : "no"}`;
      const profiles = voicesResp.profiles || voicesResp.voices || [];
      state.voices = profiles;
      const sel = $("#docu-voice");
      sel.innerHTML = profiles.length
        ? profiles.map((v) => `<option value="${esc(v.id)}">${esc(v.name || v.id)}</option>`).join("")
        : `<option value="">Voz por defecto</option>`;
    } catch (_) {}
  }

  async function loadProjects() {
    try {
      const data = await req("/api/documentaries");
      state.projects = data.projects || [];
      const list = $("#docu-projects-list");
      if (!state.projects.length) {
        list.innerHTML = `<p class="muted">Todavía no has creado documentales.</p>`;
        return;
      }
      list.innerHTML = state.projects.map((p) => `
        <div class="docu-proj-item ${state.current?.id === p.id ? "active" : ""}" data-doc-id="${esc(p.id)}">
          <div>
            <b>${esc(p.title || p.topic)}</b>
            <small>${esc(p.status)} · ${p.scene_count} escenas · ${fmtTime(p.total_duration_sec)}</small>
          </div>
          <button type="button" class="docu-btn-sec docu-btn-danger" data-del-doc="${esc(p.id)}" title="Eliminar">✕</button>
        </div>
      `).join("");

      list.querySelectorAll("[data-doc-id]").forEach((el) => {
        el.onclick = (e) => {
          if (e.target.closest("[data-del-doc]")) return;
          openProject(el.dataset.docId);
        };
      });
      list.querySelectorAll("[data-del-doc]").forEach((btn) => {
        btn.onclick = async (e) => {
          e.stopPropagation();
          if (!confirm("¿Eliminar este proyecto documental?")) return;
          await req(`/api/documentaries/${encodeURIComponent(btn.dataset.delDoc)}/delete`, { method: "POST", body: "{}" });
          if (state.current?.id === btn.dataset.delDoc) {
            state.current = null;
            $("#docu-workspace").classList.add("hidden");
          }
          await loadProjects();
        };
      });
    } catch (err) {
      $("#docu-projects-list").innerHTML = `<p class="muted">${esc(err.message)}</p>`;
    }
  }

  async function openProject(docId) {
    const proj = await req(`/api/documentaries/${encodeURIComponent(docId)}`);
    state.current = proj;
    if (!state.selectedSceneId || !(proj.scenes || []).some((s) => s.id === state.selectedSceneId)) {
      state.selectedSceneId = proj.scenes?.[0]?.id || null;
    }
    renderWorkspace();
    loadProjects();
    managePolling();
  }

  function managePolling() {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
    const st = state.current?.status;
    if (["planning", "synthesizing_audio", "collecting_media", "assembling"].includes(st)) {
      $("#docu-progress-box").classList.remove("hidden");
      $("#docu-cancel-btn").classList.remove("hidden");
      state.pollTimer = setInterval(async () => {
        if (!state.current?.id) return;
        try {
          const fresh = await req(`/api/documentaries/${encodeURIComponent(state.current.id)}`);
          state.current = fresh;
          renderWorkspace();
          if (!["planning", "synthesizing_audio", "collecting_media", "assembling"].includes(fresh.status)) {
            clearInterval(state.pollTimer);
            state.pollTimer = null;
            $("#docu-cancel-btn").classList.add("hidden");
            loadProjects();
          }
        } catch (_) {}
      }, 2000);
    } else {
      $("#docu-cancel-btn").classList.add("hidden");
      if (state.current) $("#docu-progress-box").classList.remove("hidden");
    }
  }

  function renderWorkspace() {
    const p = state.current;
    if (!p) return;

    $("#docu-progress-title").textContent = `Estado: ${p.status}`;
    $("#docu-progress-pct").textContent = `${Math.round(p.progress || 0)}%`;
    $("#docu-progress-fill").style.width = `${Math.max(0, Math.min(100, Number(p.progress) || 0))}%`;
    $("#docu-progress-msg").textContent = p.message || "";

    const scenes = p.scenes || [];
    if (!scenes.length) return;
    $("#docu-workspace").classList.remove("hidden");
    $("#docu-proj-title").value = p.title || "";
    const totalSec = scenes.reduce((acc, s) => acc + Number(s.duration_sec || 0), 0);
    $("#docu-proj-summary").textContent = `${scenes.length} escenas · Duración total: ${fmtTime(totalSec)} · Resolución: ${p.resolution || "1080p"}`;

    const track = $("#docu-timeline-track");
    let activeAutoIdx = -1;
    let activeAutoLabel = "";
    if (p.status === "collecting_media") {
      const m = String(p.message || "").match(/escena\s+(\d+)\//i);
      if (m) activeAutoIdx = Number(m[1]) - 1;
    } else if (p.status === "synthesizing_audio") {
      const m = String(p.message || "").match(/OmniVoice\s+(\d+)\//i);
      if (m) { activeAutoIdx = Number(m[1]) - 1; activeAutoLabel = "Generando Voz…"; }
    }

    track.innerHTML = scenes.map((sc, idx) => {
      const widthPx = Math.max(150, Math.min(270, Math.round(Number(sc.duration_sec || 8) * 16)));
      const isImg = sc.visual_type === "image";
      const thumb = sc.media_url
        ? (isImg
          ? `<img src="${esc(sc.media_url)}" alt="">`
          : `<video src="${esc(sc.media_url)}" muted preload="metadata"></video>`)
        : `<span class="muted" style="font-size:11px;">Sin medio</span>`;
      const autoLbl = idx === activeAutoIdx ? (activeAutoLabel || (isImg ? "Generando Imagen…" : "Descargando Video…")) : "";
      const busyLabel = state.busyScenes[sc.id] || autoLbl;
      const busyOverlay = busyLabel
        ? `<div class="docu-tl-busy"><span class="docu-spin"></span><span class="docu-pulse">${esc(busyLabel)}</span></div>`
        : "";
      return `
        <div class="docu-tl-block ${sc.id === state.selectedSceneId ? "selected" : ""}" data-scene-id="${esc(sc.id)}" style="width:${widthPx}px;">
          <div class="docu-tl-meta"><b>#${idx + 1}</b> · ${esc(sc.chapter_title || "Escena")}</div>
          <div class="docu-tl-thumb">
            ${thumb}
            ${busyOverlay}
            <span class="docu-tl-badge">${isImg ? "🖼 IA" : `🎬 ${esc(sc.media_source || "VID")}`}</span>
            <span class="docu-tl-dur">${Number(sc.duration_sec || 0).toFixed(1)}s</span>
          </div>
          <div class="docu-tl-footer">
            <div class="docu-tl-audio-bar" style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">🎙 ${esc(sc.narration || "").slice(0, 26)}…</div>
            <button type="button" class="docu-tl-regen-btn" data-regen-scene="${esc(sc.id)}" title="Editar prompt y regenerar esta escena">🔄 Regenerar</button>
          </div>
        </div>
      `;
    }).join("");

    track.querySelectorAll("[data-scene-id]").forEach((el) => {
      el.onclick = () => {
        state.selectedSceneId = el.dataset.sceneId;
        renderWorkspace();
      };
    });

    track.querySelectorAll("[data-regen-scene]").forEach((btn) => {
      btn.onclick = (ev) => {
        ev.stopPropagation();
        openRegenModal(btn.dataset.regenScene);
      };
    });

    renderInspector();

    const finalBox = $("#docu-final-box");
    if (p.output_url) {
      finalBox.classList.remove("hidden");
      const v = $("#docu-final-video");
      if (v.dataset.src !== p.output_url) {
        v.src = p.output_url;
        v.dataset.src = p.output_url;
      }
      $("#docu-download-mp4").href = p.output_url;
      $("#docu-download-srt").href = p.srt_url || "#";
      $("#docu-download-srt").classList.toggle("hidden", !p.srt_url);
    } else {
      finalBox.classList.add("hidden");
    }
  }

  function renderInspector() {
    const p = state.current;
    const sc = (p?.scenes || []).find((s) => s.id === state.selectedSceneId);
    const box = $("#docu-inspector");
    if (!sc) {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");
    const idx = (p.scenes || []).findIndex((s) => s.id === sc.id);
    const isImg = sc.visual_type === "image";
    const previewHtml = sc.media_url
      ? (isImg
        ? `<img src="${esc(sc.media_url)}" alt="Escena">`
        : `<video src="${esc(sc.media_url)}" controls playsinline muted></video>`)
      : `<span class="muted">Sin vista previa todavía</span>`;

    const cands = sc.candidates || [];
    const candsHtml = cands.length
      ? cands.map((c, ci) => `
        <div class="docu-cand-card">
          ${c.thumb ? `<img src="${esc(c.thumb)}" alt="">` : `<div style="height:90px;display:grid;place-items:center;background:#090a0d;border-radius:6px;" class="muted">${esc(c.source)}</div>`}
          <b style="font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(c.title)}</b>
          <small class="muted">${esc(c.source)} · ${Math.round(Number(c.duration || 0))}s</small>
          ${c.source === "ytdlp" ? `
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;">
              <input type="number" step="1" min="0" value="${Math.round(c.start_sec || 0)}" data-yt-start="${ci}" title="Inicio (s)" style="padding:4px;font-size:11px;background:#0b0c10;border:1px solid var(--line);color:#fff;border-radius:5px;">
              <input type="number" step="1" min="1" value="${Math.round(c.end_sec || 10)}" data-yt-end="${ci}" title="Fin (s)" style="padding:4px;font-size:11px;background:#0b0c10;border:1px solid var(--line);color:#fff;border-radius:5px;">
            </div>
          ` : ""}
          <button type="button" class="docu-btn-sec" data-use-cand="${ci}">Usar este clip</button>
        </div>
      `).join("")
      : `<p class="muted" style="font-size:12px;">Sin candidatos guardados. Usa el buscador arriba.</p>`;

    box.innerHTML = `
      <div style="display:grid;gap:10px;">
        <div class="docu-preview-stage">${previewHtml}</div>
        ${sc.audio_url ? `<audio controls src="${esc(sc.audio_url)}" style="width:100%;height:36px;"></audio>` : `<small class="muted">Sin audio</small>`}
        <div class="docu-btn-row">
          <button type="button" class="docu-btn-sec" id="docu-sc-prev" ${idx <= 0 ? "disabled" : ""}>← Mover antes</button>
          <button type="button" class="docu-btn-sec" id="docu-sc-next" ${idx >= p.scenes.length - 1 ? "disabled" : ""}>Mover después →</button>
          <button type="button" class="docu-btn-sec docu-btn-danger" id="docu-sc-del" ${p.scenes.length <= 1 ? "disabled" : ""}>🗑 Eliminar</button>
        </div>
      </div>

      <div style="display:grid;gap:12px;">
        <div class="docu-timeline-head">
          <b>Escena #${idx + 1} · ${esc(sc.chapter_title)} (${Number(sc.duration_sec || 0).toFixed(1)} s)</b>
          <div class="docu-btn-row">
            <label class="docu-field" style="display:flex;align-items:center;gap:6px;">
              <span>Tipo:</span>
              <select id="docu-sc-vtype" style="width:auto;padding:6px 10px;">
                <option value="video" ${!isImg ? "selected" : ""}>🎬 Video de Internet</option>
                <option value="image" ${isImg ? "selected" : ""}>🖼 Imagen IA (Ken Burns)</option>
              </select>
            </label>
          </div>
        </div>

        <label class="docu-field">
          <span>Narración (OmniVoice speed = 1.0)</span>
          <textarea id="docu-sc-narration">${esc(sc.narration)}</textarea>
        </label>
        <div class="docu-btn-row">
          <button type="button" class="docu-btn-sec" id="docu-sc-regen-audio">🎙️ Regenerar Voz con este texto</button>
        </div>

        <div style="border-top:1px solid var(--line);padding-top:10px;display:grid;gap:10px;">
          <div class="docu-btn-row">
            <input id="docu-sc-query" type="text" value="${esc(sc.search_query || "")}" placeholder="Búsqueda en inglés (ej. assault rifle slow motion)" style="flex:1;min-width:220px;background:var(--panel2);border:1px solid var(--line);color:var(--text);padding:8px 10px;border-radius:8px;">
            <button type="button" class="docu-btn-sec" id="docu-sc-search">🔍 Buscar otros clips</button>
          </div>
          <div class="docu-candidates-grid">${candsHtml}</div>
        </div>

        <div style="border-top:1px solid var(--line);padding-top:10px;display:grid;gap:8px;">
          <label class="docu-field">
            <span>Imagen de Referencia (opcional, ej. foto del sujeto → usa Krea2 Image 1)</span>
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
              <input id="docu-sc-ref-file" type="file" accept="image/*" style="flex:1;min-width:200px;font-size:12px;" />
              <img id="docu-sc-ref-preview" class="${sc.ref_image_rel ? "" : "hidden"}" src="${sc.ref_image_rel ? `/api/documentaries/${encodeURIComponent(p.id)}/media/${esc(sc.ref_image_rel)}` : ""}" alt="Ref" style="width:48px;height:48px;object-fit:cover;border-radius:6px;border:1px solid #364156;" />
              <button type="button" class="docu-btn-sec ${sc.ref_image_rel ? "" : "hidden"}" id="docu-sc-ref-clear" style="padding:4px 8px;font-size:11px;">✕ Quitar ref</button>
            </div>
          </label>
          <div class="docu-form-grid">
            <label class="docu-field">
              <span>Prompt Imagen IA (Qwen Image 16:9)</span>
              <textarea id="docu-sc-imgprompt">${esc(sc.image_prompt || "")}</textarea>
            </label>
            <label class="docu-field">
              <span>Efecto Ken Burns (si es imagen)</span>
              <select id="docu-sc-kb">
                <option value="zoom_in" ${sc.ken_burns === "zoom_in" ? "selected" : ""}>Zoom In suave</option>
                <option value="zoom_out" ${sc.ken_burns === "zoom_out" ? "selected" : ""}>Zoom Out suave</option>
                <option value="pan_left" ${sc.ken_burns === "pan_left" ? "selected" : ""}>Paneo Izquierda</option>
                <option value="pan_right" ${sc.ken_burns === "pan_right" ? "selected" : ""}>Paneo Derecha</option>
                <option value="static" ${sc.ken_burns === "static" ? "selected" : ""}>Estático</option>
              </select>
              <button type="button" class="docu-btn-sec" id="docu-sc-regen-img" style="margin-top:8px;">✨ Generar / Cambiar a Imagen IA</button>
            </label>
          </div>
        </div>
      </div>
    `;

    // Bind inspector events
    $("#docu-sc-vtype").onchange = async (e) => {
      sc.visual_type = e.target.value;
      await saveCurrentProject();
      renderWorkspace();
    };
    $("#docu-sc-kb").onchange = async (e) => {
      sc.ken_burns = e.target.value;
      await saveCurrentProject();
    };
    $("#docu-sc-narration").onchange = (e) => { sc.narration = e.target.value; };
    $("#docu-sc-imgprompt").onchange = (e) => { sc.image_prompt = e.target.value; };

    $("#docu-sc-prev").onclick = async () => {
      if (idx <= 0) return;
      const arr = p.scenes;
      [arr[idx - 1], arr[idx]] = [arr[idx], arr[idx - 1]];
      await saveCurrentProject();
      renderWorkspace();
    };
    $("#docu-sc-next").onclick = async () => {
      if (idx >= p.scenes.length - 1) return;
      const arr = p.scenes;
      [arr[idx], arr[idx + 1]] = [arr[idx + 1], arr[idx]];
      await saveCurrentProject();
      renderWorkspace();
    };
    $("#docu-sc-del").onclick = async () => {
      p.scenes.splice(idx, 1);
      state.selectedSceneId = p.scenes[Math.max(0, idx - 1)]?.id || null;
      await saveCurrentProject();
      renderWorkspace();
    };

    $("#docu-sc-search").onclick = async () => {
      const q = $("#docu-sc-query").value.trim();
      if (!q) return;
      const btn = $("#docu-sc-search");
      btn.disabled = true; btn.textContent = "Buscando…";
      try {
        const res = await req(`/api/documentaries/${encodeURIComponent(p.id)}/scenes/${encodeURIComponent(sc.id)}/search-videos`, {
          method: "POST", body: JSON.stringify({ query: q }),
        });
        sc.search_query = q;
        sc.candidates = res.candidates || [];
        renderInspector();
      } catch (err) { notify(err.message); }
      finally { btn.disabled = false; btn.textContent = "🔍 Buscar otros clips"; }
    };

    box.querySelectorAll("[data-use-cand]").forEach((btn) => {
      btn.onclick = async () => {
        const ci = Number(btn.dataset.useCand);
        const cand = { ...(sc.candidates[ci] || {}) };
        const stEl = box.querySelector(`[data-yt-start="${ci}"]`);
        const enEl = box.querySelector(`[data-yt-end="${ci}"]`);
        if (stEl) cand.start_sec = Number(stEl.value || 0);
        if (enEl) cand.end_sec = Number(enEl.value || 10);
        btn.disabled = true; btn.textContent = "Descargando…";
        setSceneBusy(sc.id, "Descargando Video…");
        try {
          const updated = await req(`/api/documentaries/${encodeURIComponent(p.id)}/scenes/${encodeURIComponent(sc.id)}/select-candidate`, {
            method: "POST", body: JSON.stringify({ candidate: cand }),
          });
          setSceneBusy(sc.id, null);
          state.current = updated;
          renderWorkspace();
          notify("Clip actualizado en la escena.");
        } catch (err) {
          setSceneBusy(sc.id, null);
          notify(err.message);
          btn.disabled = false; btn.textContent = "Usar este clip";
        }
      };
    });

    let scRefDataUrl = null;
    let scClearRef = false;
    $("#docu-sc-ref-file").onchange = (ev) => {
      const file = ev.target.files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        scRefDataUrl = String(reader.result || "");
        scClearRef = false;
        const prev = $("#docu-sc-ref-preview");
        prev.src = scRefDataUrl;
        prev.classList.remove("hidden");
        $("#docu-sc-ref-clear").classList.remove("hidden");
        const pEl = $("#docu-sc-imgprompt");
        const cur = (pEl.value || "").trim();
        if (!cur) {
          pEl.value = "Using the exact subject, shape, proportions and details from Image 1, cinematic documentary shot, dramatic lighting, 16:9";
        } else if (!/\bimage\s*1\b/i.test(cur)) {
          pEl.value = `Using the exact subject, shape, proportions and details from Image 1, ${cur}`;
        }
      };
      reader.readAsDataURL(file);
    };
    $("#docu-sc-ref-clear").onclick = () => {
      scRefDataUrl = null;
      scClearRef = true;
      $("#docu-sc-ref-file").value = "";
      $("#docu-sc-ref-preview").classList.add("hidden");
      $("#docu-sc-ref-clear").classList.add("hidden");
    };

    $("#docu-sc-regen-img").onclick = async () => {
      const btn = $("#docu-sc-regen-img");
      btn.disabled = true; btn.textContent = "Generando imagen…";
      setSceneBusy(sc.id, "Generando Imagen…");
      try {
        const updated = await req(`/api/documentaries/${encodeURIComponent(p.id)}/scenes/${encodeURIComponent(sc.id)}/regen-image`, {
          method: "POST",
          body: JSON.stringify({
            image_prompt: $("#docu-sc-imgprompt").value,
            image_ref_data_url: scRefDataUrl,
            clear_ref: scClearRef,
          }),
        });
        state.current = updated;
        renderWorkspace();
        notify(scRefDataUrl ? "Imagen generada con referencia (Image 1)." : "Imagen generada con Qwen.");
      } catch (err) { notify(err.message); }
      finally { setSceneBusy(sc.id, null); btn.disabled = false; btn.textContent = "✨ Generar / Cambiar a Imagen IA"; }
    };

    $("#docu-sc-regen-audio").onclick = async () => {
      const btn = $("#docu-sc-regen-audio");
      btn.disabled = true; btn.textContent = "Sintetizando voz…";
      setSceneBusy(sc.id, "Generando Voz…");
      try {
        const updated = await req(`/api/documentaries/${encodeURIComponent(p.id)}/scenes/${encodeURIComponent(sc.id)}/regen-audio`, {
          method: "POST", body: JSON.stringify({ narration: $("#docu-sc-narration").value }),
        });
        state.current = updated;
        renderWorkspace();
        notify("Audio de escena actualizado.");
      } catch (err) { notify(err.message); }
      finally { setSceneBusy(sc.id, null); btn.disabled = false; btn.textContent = "🎙️ Regenerar Voz con este texto"; }
    };
  }

  async function saveCurrentProject() {
    if (!state.current) return;
    state.current.title = $("#docu-proj-title").value.trim() || state.current.title;
    const updated = await req(`/api/documentaries/${encodeURIComponent(state.current.id)}/update`, {
      method: "POST",
      body: JSON.stringify({ title: state.current.title, scenes: state.current.scenes }),
    });
    state.current = updated;
  }

  $("#docu-save-keys").onclick = async () => {
    try {
      await req("/api/documentaries/config", {
        method: "POST",
        body: JSON.stringify({
          pexels_api_key: $("#docu-pexels-key").value.trim(),
          pixabay_api_key: $("#docu-pixabay-key").value.trim(),
        }),
      });
      await loadConfigAndVoices();
      notify("Claves guardadas.");
    } catch (err) { notify(err.message); }
  };

  $("#docu-prepare-btn").onclick = async () => {
    const topic = $("#docu-topic").value.trim();
    if (topic.length < 3) { notify("Escribe un tema de al menos 3 caracteres."); return; }
    const sources = Array.from(root.querySelectorAll("#docu-sources input:checked")).map((i) => i.value);
    const btn = $("#docu-prepare-btn");
    btn.disabled = true;
    try {
      const proj = await req("/api/documentaries/prepare", {
        method: "POST",
        body: JSON.stringify({
          topic,
          target_minutes: Number($("#docu-minutes").value),
          style: $("#docu-style").value.trim(),
          language: $("#docu-language").value,
          voice_id: $("#docu-voice").value,
          video_percent: Number($("#docu-video-percent").value),
          resolution: $("#docu-resolution").value,
          sources,
        }),
      });
      state.current = proj;
      renderWorkspace();
      loadProjects();
      managePolling();
      notify("Preparando documental completo…");
    } catch (err) { notify(err.message); }
    finally { btn.disabled = false; }
  };

  $("#docu-cancel-btn").onclick = async () => {
    if (!state.current?.id) return;
    await req(`/api/documentaries/${encodeURIComponent(state.current.id)}/cancel`, { method: "POST", body: "{}" });
    openProject(state.current.id);
  };

  $("#docu-save-proj").onclick = async () => {
    await saveCurrentProject();
    notify("Cambios guardados.");
    loadProjects();
  };

  $("#docu-assemble-btn").onclick = async () => {
    if (!state.current?.id) return;
    await saveCurrentProject();
    const updated = await req(`/api/documentaries/${encodeURIComponent(state.current.id)}/assemble`, { method: "POST", body: "{}" });
    state.current = updated;
    renderWorkspace();
    managePolling();
    notify("Ensamblando documental final en FFmpeg…");
  };

  let modalSceneId = null;
  let modalRefDataUrl = null;
  let modalClearRef = false;

  function applyImage1PrefixIfMissing() {
    const el = $("#docu-modal-img-prompt");
    const cur = (el.value || "").trim();
    if (!cur) {
      el.value = "Using the exact subject, shape, proportions and details from Image 1, cinematic documentary shot, dramatic lighting, 16:9";
    } else if (!/\bimage\s*1\b/i.test(cur)) {
      el.value = `Using the exact subject, shape, proportions and details from Image 1, ${cur}`;
    }
  }

  function openRegenModal(sceneId) {
    const sc = (state.current?.scenes || []).find((s) => s.id === sceneId);
    if (!sc) return;
    modalSceneId = sceneId;
    modalRefDataUrl = null;
    modalClearRef = false;
    state.selectedSceneId = sceneId;
    const idx = (state.current.scenes || []).findIndex((s) => s.id === sceneId);
    $("#docu-modal-title").textContent = `Regenerar Escena #${idx + 1} · ${sc.chapter_title || ""}`;
    $("#docu-modal-img-prompt").value = sc.image_prompt || "";
    $("#docu-modal-query").value = sc.search_query || "";
    $("#docu-modal-narration").value = sc.narration || "";
    $("#docu-modal-ref-file").value = "";

    const prev = $("#docu-modal-ref-preview");
    const clr = $("#docu-modal-ref-clear");
    if (sc.ref_image_rel) {
      prev.src = `/api/documentaries/${encodeURIComponent(state.current.id)}/media/${sc.ref_image_rel}`;
      prev.classList.remove("hidden");
      clr.classList.remove("hidden");
    } else {
      prev.classList.add("hidden");
      clr.classList.add("hidden");
    }
    $("#docu-regen-modal").classList.remove("hidden");
  }

  function closeRegenModal() {
    $("#docu-regen-modal").classList.add("hidden");
    modalSceneId = null;
    modalRefDataUrl = null;
    modalClearRef = false;
  }

  $("#docu-modal-ref-file").onchange = (ev) => {
    const file = ev.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      modalRefDataUrl = String(reader.result || "");
      modalClearRef = false;
      const prev = $("#docu-modal-ref-preview");
      prev.src = modalRefDataUrl;
      prev.classList.remove("hidden");
      $("#docu-modal-ref-clear").classList.remove("hidden");
      applyImage1PrefixIfMissing();
    };
    reader.readAsDataURL(file);
  };

  $("#docu-modal-ref-clear").onclick = () => {
    modalRefDataUrl = null;
    modalClearRef = true;
    $("#docu-modal-ref-file").value = "";
    $("#docu-modal-ref-preview").classList.add("hidden");
    $("#docu-modal-ref-clear").classList.add("hidden");
  };

  $("#docu-modal-close").onclick = closeRegenModal;
  $("#docu-regen-modal").onclick = (ev) => {
    if (ev.target === $("#docu-regen-modal")) closeRegenModal();
  };

  $("#docu-modal-btn-img").onclick = async () => {
    if (!state.current?.id || !modalSceneId) return;
    const sid = modalSceneId;
    const btn = $("#docu-modal-btn-img");
    const image_prompt = $("#docu-modal-img-prompt").value.trim();
    const sc = (state.current.scenes || []).find((s) => s.id === sid);
    if (sc) sc.image_prompt = image_prompt;
    btn.disabled = true;
    btn.textContent = "Generando…";
    setSceneBusy(sid, "Generando Imagen…");
    try {
      const updated = await req(`/api/documentaries/${encodeURIComponent(state.current.id)}/scenes/${encodeURIComponent(sid)}/regen-image`, {
        method: "POST",
        body: JSON.stringify({
          image_prompt,
          image_ref_data_url: modalRefDataUrl,
          clear_ref: modalClearRef,
        }),
      });
      state.current = updated;
      closeRegenModal();
      renderWorkspace();
      notify(modalRefDataUrl ? "Imagen IA regenerada con referencia (Image 1)." : "Imagen IA regenerada.");
    } catch (err) { notify(err.message); }
    finally { setSceneBusy(sid, null); btn.disabled = false; btn.textContent = "✨ Regenerar Imagen IA"; }
  };

  $("#docu-modal-btn-vid").onclick = async () => {
    if (!state.current?.id || !modalSceneId) return;
    const sid = modalSceneId;
    const btn = $("#docu-modal-btn-vid");
    const query = $("#docu-modal-query").value.trim();
    const sc = (state.current.scenes || []).find((s) => s.id === sid);
    if (sc) sc.search_query = query;
    btn.disabled = true;
    btn.textContent = "Buscando…";
    setSceneBusy(sid, "Descargando Video…");
    try {
      const res = await req(`/api/documentaries/${encodeURIComponent(state.current.id)}/scenes/${encodeURIComponent(sid)}/search-videos`, {
        method: "POST",
        body: JSON.stringify({ query }),
      });
      const cands = res.candidates || [];
      if (!cands.length) {
        notify("No se encontraron clips con esa búsqueda. Prueba otras palabras en inglés.");
        return;
      }
      const pick = cands.find((c) => c.id !== sc?.media_meta?.id) || cands[0];
      const updated = await req(`/api/documentaries/${encodeURIComponent(state.current.id)}/scenes/${encodeURIComponent(sid)}/select-candidate`, {
        method: "POST",
        body: JSON.stringify({ candidate: pick }),
      });
      state.current = updated;
      closeRegenModal();
      renderWorkspace();
      notify(`Clip actualizado (${pick.source}).`);
    } catch (err) { notify(err.message); }
    finally { setSceneBusy(sid, null); btn.disabled = false; btn.textContent = "🎬 Buscar & Cambiar Clip"; }
  };

  $("#docu-modal-btn-audio").onclick = async () => {
    if (!state.current?.id || !modalSceneId) return;
    const sid = modalSceneId;
    const btn = $("#docu-modal-btn-audio");
    const narration = $("#docu-modal-narration").value.trim();
    btn.disabled = true;
    btn.textContent = "Sintetizando…";
    setSceneBusy(sid, "Generando Voz…");
    try {
      const updated = await req(`/api/documentaries/${encodeURIComponent(state.current.id)}/scenes/${encodeURIComponent(sid)}/regen-audio`, {
        method: "POST",
        body: JSON.stringify({ narration }),
      });
      state.current = updated;
      closeRegenModal();
      renderWorkspace();
      notify("Voz regenerada con OmniVoice (speed = 1.0).");
    } catch (err) { notify(err.message); }
    finally { setSceneBusy(sid, null); btn.disabled = false; btn.textContent = "🎙️ Regenerar Voz"; }
  };

  $("#docu-refresh-list").onclick = loadProjects;

  loadConfigAndVoices();
  loadProjects();
})();
