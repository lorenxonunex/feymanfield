(() => {
  const sbView = document.querySelector("#view-video-storyboard");
  if (!sbView || sbView.dataset.fspInit === "1") return;
  sbView.dataset.fspInit = "1";

  let currentProjectId = "";
  let savedProjects = [];
  let voices = [];
  let catalog = { video_models: [], steps_options: [4, 6, 8, 10, 12, 16, 20] };
  let timelineClips = [];
  let musicState = { file: "", url: "", volume: 0.18 };

  const esc = (s) =>
    String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  // 1. Saved Projects Bar at top of Video StoryBoard
  const bar = document.createElement("div");
  bar.className = "fsp-project-bar";
  bar.innerHTML = `
    <div class="fsp-project-bar-left">
      <span class="fsp-badge">🎬 FILM STUDIO PRO</span>
      <select class="fsp-select" id="fsp-proj-select" style="min-width:210px;">
        <option value="">— Películas guardadas —</option>
      </select>
      <button type="button" class="fsp-btn" id="fsp-load-btn">📂 Abrir</button>
      <button type="button" class="fsp-btn fsp-btn-primary" id="fsp-save-btn">💾 Guardar película</button>
      <button type="button" class="fsp-btn" id="fsp-new-btn">➕ Nueva</button>
    </div>
    <div class="fsp-project-bar-right">
      <small id="fsp-bar-status" class="muted">Guarda proyectos, asigna voces OmniVoice y ensambla con música y Upscale 1080p.</small>
    </div>
  `;
  sbView.insertBefore(bar, sbView.firstChild);

  // 2. Add 4th tab "4. Audio, Timeline & Finish" inside storyboard workspace
  const stepTabs = sbView.querySelector(".storyboard-step-tabs");
  const workspace = sbView.querySelector("#storyboard-workspace");
  let finishPane = null;

  if (stepTabs && workspace) {
    const tab4 = document.createElement("button");
    tab4.type = "button";
    tab4.dataset.storyboardTab = "finish-pro";
    tab4.textContent = "4. Audio, Timeline & Finish";
    stepTabs.appendChild(tab4);

    finishPane = document.createElement("section");
    finishPane.id = "storyboard-finish-pro-pane";
    finishPane.className = "fsp-finish-pane hidden";
    finishPane.innerHTML = `
      <div class="fsp-grid">
        <article class="fsp-card">
          <h3>🎥 Motor de Video, Pasos y LoRA</h3>
          <label class="fsp-field">
            <span>Modelo de Video (LTX 10s / H3 5s)</span>
            <select class="fsp-select" id="fsp-vid-model"></select>
          </label>
          <div class="fsp-two-col">
            <label class="fsp-field">
              <span>⚡ Pasos (Steps)</span>
              <select class="fsp-select" id="fsp-vid-steps">
                <option value="" selected>Auto (modelo)</option>
                <option value="4">4 pasos · Turbo</option>
                <option value="6">6 pasos</option>
                <option value="8">8 pasos · Rápido</option>
                <option value="10">10 pasos</option>
                <option value="12">12 pasos · Balance</option>
                <option value="16">16 pasos</option>
                <option value="20">20 pasos · Alta</option>
              </select>
            </label>
            <label class="fsp-field">
              <span>Formato / Ratio</span>
              <select class="fsp-select" id="fsp-ratio">
                <option value="16:9" selected>16:9 · Cine / YouTube</option>
                <option value="9:16">9:16 · Vertical</option>
                <option value="1:1">1:1 · Cuadrado</option>
              </select>
            </label>
          </div>
          <div class="fsp-two-col">
            <label class="fsp-field">
              <span>LoRA compatible</span>
              <select class="fsp-select" id="fsp-lora"><option value="">Sin LoRA</option></select>
            </label>
            <label class="fsp-field">
              <span>Peso LoRA</span>
              <input class="fsp-input" type="number" id="fsp-lora-strength" min="0" max="2" step="0.05" value="0.75">
            </label>
          </div>
          <small class="muted">Estos parámetros se guardan con tu película y también se aplican al generar clips desde Crear/Storyboard.</small>
        </article>

        <article class="fsp-card">
          <h3>🎵 Música de Fondo y Acabado (Finish)</h3>
          <label class="fsp-field">
            <span>Subir pista de música (.mp3 / .wav)</span>
            <input class="fsp-input" type="file" id="fsp-music-file" accept="audio/*,.mp3,.wav,.m4a,.ogg,.flac">
          </label>
          <audio id="fsp-music-preview" controls class="hidden" style="width:100%;height:34px;"></audio>
          <label class="fsp-field">
            <span>Volumen de música en la mezcla: <b id="fsp-music-vol-label">18%</b></span>
            <input type="range" id="fsp-music-vol" min="0" max="0.6" step="0.02" value="0.18">
          </label>
          <label style="display:flex;align-items:center;gap:8px;font-size:0.84rem;color:#e5ecf7;cursor:pointer;">
            <input type="checkbox" id="fsp-upscale-1080p" checked>
            <span><b>✨ Upscale final a 1080p HD</b> (Lanczos + nitidez cinematográfica)</span>
          </label>
        </article>
      </div>

      <article class="fsp-card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
          <div>
            <h3>✂️ Timeline de Planos + Voces por Escena (OmniVoice speed 1.0)</h3>
            <small class="muted">Importa tus videos generados, reordénalos (↑/↓), agrega diálogo con voz clonada por plano y ensambla la película final.</small>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="fsp-btn" id="fsp-import-clips-btn">📥 Importar clips de video recientes</button>
            <button type="button" class="fsp-btn fsp-btn-success" id="fsp-assemble-pro-btn">🎬 Ensamblar Película Final (Pro)</button>
          </div>
        </div>

        <div class="fsp-timeline-list" id="fsp-timeline-list"></div>
        <small id="fsp-assemble-status" class="muted"></small>

        <div id="fsp-final-wrap" class="hidden" style="display:flex;flex-direction:column;gap:10px;margin-top:8px;">
          <video id="fsp-final-video" class="fsp-final-video" controls playsinline></video>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <a class="fsp-btn fsp-btn-primary" id="fsp-dl-mp4" download>⬇️ Descargar Película MP4</a>
            <a class="fsp-btn hidden" id="fsp-dl-srt" download>📝 Descargar Subtítulos SRT</a>
          </div>
        </div>
      </article>
    `;
    workspace.appendChild(finishPane);

    // Tab switching hook
    stepTabs.addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-storyboard-tab]");
      if (!btn) return;
      const isPro = btn.dataset.storyboardTab === "finish-pro";
      if (isPro) {
        stepTabs.querySelectorAll("button[data-storyboard-tab]").forEach((b) => b.classList.toggle("selected", b === btn));
        sbView.querySelector("#storyboard-script-pane")?.classList.add("hidden");
        sbView.querySelector("#storyboard-assets-pane")?.classList.add("hidden");
        sbView.querySelector("#storyboard-storyboard-pane")?.classList.add("hidden");
        finishPane.classList.remove("hidden");
      } else {
        tab4.classList.remove("selected");
        finishPane.classList.add("hidden");
      }
    });
  }

  const projSel = bar.querySelector("#fsp-proj-select");
  const barStatus = bar.querySelector("#fsp-bar-status");

  const renderProjectList = () => {
    projSel.innerHTML =
      `<option value="">— Películas guardadas (${savedProjects.length}) —</option>` +
      savedProjects
        .map(
          (p) =>
            `<option value="${esc(p.id)}" ${p.id === currentProjectId ? "selected" : ""}>${esc(p.title)} (${p.scene_count || 0} planos)</option>`
        )
        .join("");
  };

  const renderTimeline = () => {
    if (!finishPane) return;
    const host = finishPane.querySelector("#fsp-timeline-list");
    if (!timelineClips.length) {
      host.innerHTML = `<small class="muted">No hay planos en el Timeline todavía. Haz clic en <b>📥 Importar clips de video recientes</b> para añadir tus videos generados.</small>`;
      return;
    }
    const voiceOpts = (selected) =>
      `<option value="">(Sin voz / conservar audio del clip)</option>` +
      voices
        .map((v) => `<option value="${esc(v.id)}" ${v.id === selected ? "selected" : ""}>${esc(v.name || v.id)}</option>`)
        .join("");

    host.innerHTML = timelineClips
      .map(
        (c, idx) => `
      <div class="fsp-clip-row" data-clip-idx="${idx}">
        <div class="fsp-clip-head">
          <span><b>Plano #${idx + 1}</b> · ${esc(c.label || c.job_id || "Clip")}</span>
          <div style="display:flex;gap:5px;">
            <button type="button" class="fsp-btn" data-act="up" data-idx="${idx}" ${idx === 0 ? "disabled" : ""}>↑</button>
            <button type="button" class="fsp-btn" data-act="down" data-idx="${idx}" ${idx === timelineClips.length - 1 ? "disabled" : ""}>↓</button>
            ${c.video_url ? `<a class="fsp-btn" href="${esc(c.video_url)}" target="_blank">▶ Ver</a>` : ""}
            <button type="button" class="fsp-btn" data-act="del" data-idx="${idx}">✕</button>
          </div>
        </div>
        <div class="fsp-clip-controls">
          <input class="fsp-input" type="text" data-clip-text="${idx}" value="${esc(c.text || "")}" placeholder="Diálogo o narración de este plano (opcional, también genera subtítulo SRT)...">
          <select class="fsp-select" data-clip-voice="${idx}">${voiceOpts(c.voice_profile_id || "")}</select>
          <button type="button" class="fsp-btn" data-act="synth" data-idx="${idx}">🎙️ Generar voz</button>
        </div>
        ${c.audio_url ? `<audio controls src="${esc(c.audio_url)}" style="width:100%;height:30px;"></audio>` : ""}
      </div>`
      )
      .join("");

    host.querySelectorAll("[data-clip-text]").forEach((inp) =>
      inp.addEventListener("input", () => {
        timelineClips[Number(inp.dataset.clipText)].text = inp.value;
      })
    );
    host.querySelectorAll("[data-clip-voice]").forEach((sel) =>
      sel.addEventListener("change", () => {
        timelineClips[Number(sel.dataset.clipVoice)].voice_profile_id = sel.value;
      })
    );
    host.querySelectorAll("[data-act]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const i = Number(btn.dataset.idx);
        const act = btn.dataset.act;
        if (act === "up" && i > 0) {
          [timelineClips[i - 1], timelineClips[i]] = [timelineClips[i], timelineClips[i - 1]];
          renderTimeline();
        } else if (act === "down" && i < timelineClips.length - 1) {
          [timelineClips[i + 1], timelineClips[i]] = [timelineClips[i], timelineClips[i + 1]];
          renderTimeline();
        } else if (act === "del") {
          timelineClips.splice(i, 1);
          renderTimeline();
        } else if (act === "synth") {
          const clip = timelineClips[i];
          if (!clip.text || !clip.text.trim()) {
            window.toast?.("Escribe primero el diálogo o narración de ese plano.");
            return;
          }
          if (!currentProjectId) {
            await saveCurrentProject(true);
          }
          btn.disabled = true;
          btn.textContent = "⏳ Voz...";
          try {
            const res = await window.api("/api/video-storyboard/pro/voice-line", {
              method: "POST",
              body: JSON.stringify({
                project_id: currentProjectId,
                scene_index: i + 1,
                voice_profile_id: clip.voice_profile_id || (voices[0] && voices[0].id) || "",
                text: clip.text.trim(),
              }),
            });
            clip.audio_file = res.audio_file;
            clip.audio_url = res.audio_url;
            clip.audio_duration = res.duration;
            renderTimeline();
            window.toast?.(`Voz generada (${res.duration}s · OmniVoice speed=1.0) 🎙️`);
          } catch (err) {
            window.toast?.(err.message || "Error sintetizando voz.");
          } finally {
            btn.disabled = false;
            btn.textContent = "🎙️ Generar voz";
          }
        }
      })
    );
  };

  const loadLorasForModel = async () => {
    if (!finishPane) return;
    const mSel = finishPane.querySelector("#fsp-vid-model");
    const lSel = finishPane.querySelector("#fsp-lora");
    const mInfo = (catalog.video_models || []).find((m) => m.id === mSel.value);
    if (!mInfo) return;
    try {
      const res = await window.api(`/api/loras/${encodeURIComponent(mInfo.maestro_type)}`);
      const loras = res.loras || [];
      lSel.innerHTML = `<option value="">Sin LoRA</option>` + loras.map((n) => `<option value="${esc(n)}">${esc(n)}</option>`).join("");
    } catch {
      lSel.innerHTML = `<option value="">Sin LoRA</option>`;
    }
  };

  const saveCurrentProject = async (silent = false) => {
    const titleEl = sbView.querySelector("#storyboard-story-title");
    const ideaEl = sbView.querySelector("#storyboard-idea");
    const styleEl = sbView.querySelector("#storyboard-workspace-style");
    const durEl = sbView.querySelector("#storyboard-duration");
    const payload = {
      id: currentProjectId || undefined,
      title: (titleEl && titleEl.value.trim()) || "Mi Película",
      script_html: ideaEl ? ideaEl.innerHTML : "",
      script_text: ideaEl ? ideaEl.innerText : "",
      visual_style: styleEl ? styleEl.value : "realistic",
      duration: durEl ? Number(durEl.value || 60) : 60,
      video_model: finishPane?.querySelector("#fsp-vid-model")?.value || "",
      steps: finishPane?.querySelector("#fsp-vid-steps")?.value ? Number(finishPane.querySelector("#fsp-vid-steps").value) : null,
      ratio: finishPane?.querySelector("#fsp-ratio")?.value || "16:9",
      lora_name: finishPane?.querySelector("#fsp-lora")?.value || "",
      lora_strength: Number(finishPane?.querySelector("#fsp-lora-strength")?.value || 0.75),
      upscale_1080p: Boolean(finishPane?.querySelector("#fsp-upscale-1080p")?.checked),
      music_volume: Number(finishPane?.querySelector("#fsp-music-vol")?.value || 0.18),
      scenes: timelineClips,
    };
    const saved = await window.api("/api/video-storyboard/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    currentProjectId = saved.id;
    const listRes = await window.api("/api/video-storyboard/projects");
    savedProjects = listRes.projects || [];
    renderProjectList();
    barStatus.textContent = `Guardado: ${saved.title}`;
    if (!silent) window.toast?.("Película guardada ✅");
    return saved;
  };

  const loadSelectedProject = async () => {
    const pid = projSel.value;
    if (!pid) {
      window.toast?.("Elige una película guardada primero.");
      return;
    }
    const p = await window.api(`/api/video-storyboard/projects/${encodeURIComponent(pid)}`);
    currentProjectId = p.id;
    const titleEl = sbView.querySelector("#storyboard-story-title");
    const ideaEl = sbView.querySelector("#storyboard-idea");
    if (titleEl) titleEl.value = p.title || "Mi Película";
    if (ideaEl && p.script_html) ideaEl.innerHTML = p.script_html;
    sbView.querySelector("#storyboard-intro")?.classList.add("hidden");
    sbView.querySelector("#storyboard-intake")?.classList.add("hidden");
    workspace?.classList.remove("hidden");

    timelineClips = Array.isArray(p.scenes) ? p.scenes : [];
    if (finishPane) {
      if (p.video_model) finishPane.querySelector("#fsp-vid-model").value = p.video_model;
      finishPane.querySelector("#fsp-vid-steps").value = p.steps ? String(p.steps) : "";
      if (p.ratio) finishPane.querySelector("#fsp-ratio").value = p.ratio;
      finishPane.querySelector("#fsp-upscale-1080p").checked = p.upscale_1080p !== false;
      if (p.music_url) {
        musicState = { file: p.music_file || "", url: p.music_url, volume: p.music_volume ?? 0.18 };
        const mp = finishPane.querySelector("#fsp-music-preview");
        mp.src = p.music_url;
        mp.classList.remove("hidden");
      }
      if (p.final_video_url) {
        const fw = finishPane.querySelector("#fsp-final-wrap");
        fw.classList.remove("hidden");
        finishPane.querySelector("#fsp-final-video").src = p.final_video_url;
        finishPane.querySelector("#fsp-dl-mp4").href = p.final_video_url;
      }
    }
    renderTimeline();
    barStatus.textContent = `Película abierta: ${p.title}`;
    window.toast?.(`Película "${p.title}" cargada 📂`);
  };

  bar.querySelector("#fsp-save-btn").addEventListener("click", () => saveCurrentProject(false).catch((e) => window.toast?.(e.message)));
  bar.querySelector("#fsp-load-btn").addEventListener("click", () => loadSelectedProject().catch((e) => window.toast?.(e.message)));
  bar.querySelector("#fsp-new-btn").addEventListener("click", () => {
    currentProjectId = "";
    timelineClips = [];
    renderTimeline();
    renderProjectList();
    barStatus.textContent = "Nueva película lista para configurar.";
  });

  if (finishPane) {
    finishPane.querySelector("#fsp-vid-model").addEventListener("change", loadLorasForModel);
    const volRange = finishPane.querySelector("#fsp-music-vol");
    const volLbl = finishPane.querySelector("#fsp-music-vol-label");
    volRange.addEventListener("input", () => {
      volLbl.textContent = `${Math.round(Number(volRange.value) * 100)}%`;
    });

    finishPane.querySelector("#fsp-music-file").addEventListener("change", async (ev) => {
      const f = ev.target.files && ev.target.files[0];
      if (!f) return;
      if (!currentProjectId) await saveCurrentProject(true);
      const dataUrl = await new Promise((resolve) => {
        const r = new FileReader();
        r.onload = () => resolve(String(r.result || ""));
        r.readAsDataURL(f);
      });
      try {
        const res = await window.api(`/api/video-storyboard/projects/${encodeURIComponent(currentProjectId)}/music`, {
          method: "POST",
          body: JSON.stringify({ audio_data: dataUrl, filename: f.name }),
        });
        musicState = { file: res.music_file, url: res.music_url, volume: Number(volRange.value) };
        const mp = finishPane.querySelector("#fsp-music-preview");
        mp.src = res.music_url;
        mp.classList.remove("hidden");
        window.toast?.(`Música cargada (${res.duration}s) 🎵`);
      } catch (err) {
        window.toast?.(err.message || "Error subiendo música.");
      }
    });

    finishPane.querySelector("#fsp-import-clips-btn").addEventListener("click", async () => {
      try {
        const res = await window.api("/api/generations");
        const gens = (res.generations || []).filter((g) => g.kind === "video" && g.status === "completed");
        if (!gens.length) {
          window.toast?.("No hay clips de video completados todavía en tu historial.");
          return;
        }
        const existingIds = new Set(timelineClips.map((c) => c.job_id));
        let added = 0;
        for (const g of gens.slice(0, 12).reverse()) {
          if (existingIds.has(g.id)) continue;
          const outFile = (g.output_files && g.output_files[g.output_files.length - 1]) || "";
          timelineClips.push({
            job_id: g.id,
            label: (g.prompt || g.model_name || "Clip").slice(0, 46),
            video_url: outFile ? `/api/maestro-output/${encodeURIComponent(outFile.split("/").pop())}` : "",
            text: "",
            voice_profile_id: (voices[0] && voices[0].id) || "",
            audio_file: "",
            audio_url: "",
          });
          added++;
        }
        renderTimeline();
        window.toast?.(added ? `${added} clips añadidos al Timeline 🎬` : "Esos clips ya están en el Timeline.");
      } catch (err) {
        window.toast?.(err.message || "Error cargando clips.");
      }
    });

    finishPane.querySelector("#fsp-assemble-pro-btn").addEventListener("click", async () => {
      if (!timelineClips.length) {
        window.toast?.("Importa al menos 1 clip al Timeline primero.");
        return;
      }
      if (!currentProjectId) await saveCurrentProject(true);
      else await saveCurrentProject(true);
      const btn = finishPane.querySelector("#fsp-assemble-pro-btn");
      const st = finishPane.querySelector("#fsp-assemble-status");
      btn.disabled = true;
      st.textContent = "Ensamblando película final (mezcla de voces, música y Upscale 1080p)...";
      try {
        const res = await window.api("/api/video-storyboard/pro/assemble", {
          method: "POST",
          body: JSON.stringify({
            project_id: currentProjectId,
            clips: timelineClips,
            ratio: finishPane.querySelector("#fsp-ratio").value,
            upscale_1080p: finishPane.querySelector("#fsp-upscale-1080p").checked,
            music_volume: Number(volRange.value || 0.18),
          }),
        });
        st.textContent = `Película lista (${res.duration}s · ${res.resolution}) ✅`;
        const fw = finishPane.querySelector("#fsp-final-wrap");
        fw.classList.remove("hidden");
        finishPane.querySelector("#fsp-final-video").src = res.output_url;
        finishPane.querySelector("#fsp-dl-mp4").href = res.output_url;
        const srtA = finishPane.querySelector("#fsp-dl-srt");
        if (res.srt_url) {
          srtA.href = res.srt_url;
          srtA.classList.remove("hidden");
        } else {
          srtA.classList.add("hidden");
        }
        window.toast?.("Película final ensamblada 🎬✅");
      } catch (err) {
        st.textContent = err.message || "Error al ensamblar la película.";
        window.toast?.(st.textContent);
      } finally {
        btn.disabled = false;
      }
    });
  }

  const initData = async () => {
    try {
      const [cat, pRes, vRes] = await Promise.all([
        window.api("/api/video-storyboard/pro/catalog").catch(() => catalog),
        window.api("/api/video-storyboard/projects").catch(() => ({ projects: [] })),
        window.api("/api/audio/profiles").catch(() => ({ profiles: [] })),
      ]);
      catalog = cat || catalog;
      savedProjects = pRes.projects || [];
      voices = vRes.profiles || [];
      renderProjectList();
      if (finishPane && catalog.video_models.length) {
        const mSel = finishPane.querySelector("#fsp-vid-model");
        mSel.innerHTML = catalog.video_models.map((m) => `<option value="${esc(m.id)}">${esc(m.name)}</option>`).join("");
        await loadLorasForModel();
      }
      renderTimeline();
    } catch {
      // Backend endpoints will activate once feymanfield.service is restarted
    }
  };

  const navBtn = document.querySelector('.sidebar nav button[data-view="video-storyboard"]');
  if (navBtn) navBtn.addEventListener("click", initData);
  initData();
})();
