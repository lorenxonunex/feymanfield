(() => {
  const root = document.querySelector("#view-sfx-studio");
  if (!root || root.dataset.sfxInit === "1") return;
  root.dataset.sfxInit = "1";

  let presets = [];
  let library = [];
  let layers = [];
  let mediaTargets = [];
  let lastGenerated = null;
  let uploadedTarget = null;
  let sfxJobPoll = null;
  let guideVideoPath = "";

  const esc = (s) =>
    String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  root.innerHTML = `
    <div class="sfx-st-header">
      <div>
        <p class="eyebrow">FEYMANFIELD · FOLEY, AMBIENTES Y DISEÑO SONORO</p>
        <h2>🔊 SFX Studio</h2>
        <p class="muted">Genera efectos especiales realistas (pasos, gallos, lluvia, puertas, estudio), guárdalos en tu biblioteca y mézclalos en tus Podcasts y Videos con Auto-Ducking profesional.</p>
      </div>
      <span class="sfx-st-pill" id="sfx-st-model-pill">● Comprobando MMAudio v2…</span>
    </div>

    <div class="sfx-st-grid">
      <section class="sfx-st-card">
        <div class="sfx-st-title">
          <span>1. Generar Efecto Especial / Foley (MMAudio 44 kHz)</span>
          <button type="button" class="sfx-st-btn sfx-st-hidden" id="sfx-st-prep-btn">⬇️ Preparar MMAudio</button>
        </div>

        <div class="sfx-st-field">
          <span>Presets cinematográficos rápidos (1 clic)</span>
          <div class="sfx-st-presets" id="sfx-st-presets"></div>
        </div>

        <label class="sfx-st-field">
          <span>Describe el efecto o ambiente (en inglés da resultados aún más precisos)</span>
          <textarea id="sfx-st-prompt" rows="3" placeholder="Ej. Clear rooster crowing at dawn in a quiet countryside morning, soft breeze, no music, no voice"></textarea>
        </label>

        <div class="sfx-st-two">
          <label class="sfx-st-field">
            <span>Duración</span>
            <select id="sfx-st-dur">
              <option value="3">3 segundos (puntual)</option>
              <option value="5" selected>5 segundos (Foley / animal)</option>
              <option value="10">10 segundos</option>
              <option value="15">15 segundos (ambiente)</option>
              <option value="20">20 segundos (ambiente largo)</option>
            </select>
          </label>
          <label class="sfx-st-field">
            <span>Evitar (negativo)</span>
            <input type="text" id="sfx-st-neg" value="music, voice, speech, distortion">
          </label>
        </div>

        <label class="sfx-st-field">
          <span>Video guía opcional (sincroniza pasos y golpes al frame exacto)</span>
          <input type="file" id="sfx-st-guide-vid" accept="video/mp4,video/quicktime,video/webm">
        </label>

        <div class="sfx-st-btn-row">
          <button type="button" class="sfx-st-btn sfx-st-btn-primary" id="sfx-st-gen-btn">♫ Generar Efecto Especial</button>
          <small class="muted" id="sfx-st-gen-status"></small>
        </div>

        <div id="sfx-st-gen-result" class="sfx-st-hidden" style="display:flex;flex-direction:column;gap:8px;border-top:1px solid rgba(255,255,255,0.08);padding-top:10px;">
          <audio id="sfx-st-gen-audio" controls style="width:100%;"></audio>
          <div class="sfx-st-two">
            <input type="text" id="sfx-st-save-name" placeholder="Nombre para guardar (ej. Canto de gallo)" style="background:#10141c;color:#fff;border:1px solid rgba(255,255,255,0.12);border-radius:8px;padding:7px 9px;">
            <select id="sfx-st-save-role" style="background:#10141c;color:#fff;border:1px solid rgba(255,255,255,0.12);border-radius:8px;padding:7px 9px;">
              <option value="cue">Puntual (Cue en segundo exacto)</option>
              <option value="ambient">Ambiente (Bucle suave de fondo)</option>
            </select>
          </div>
          <div class="sfx-st-btn-row">
            <button type="button" class="sfx-st-btn sfx-st-btn-success" id="sfx-st-save-lib-btn">💾 Guardar en mi Biblioteca SFX</button>
            <a class="sfx-st-btn" id="sfx-st-dl-wav" download>⬇️ Descargar WAV</a>
          </div>
        </div>
      </section>

      <section class="sfx-st-card">
        <div class="sfx-st-title">
          <span>2. Mi Biblioteca SFX Reutilizable (<span id="sfx-st-lib-count">0</span>)</span>
          <label class="sfx-st-btn" style="cursor:pointer;">📤 Subir WAV/MP3<input type="file" id="sfx-st-upload-own" accept="audio/*" style="display:none;"></label>
        </div>
        <div class="sfx-st-lib-list" id="sfx-st-lib-list"></div>
      </section>
    </div>

    <section class="sfx-st-card">
      <div class="sfx-st-title">
        <span>3. Mezclador Cinematográfico para Podcasts y Videos (con Auto-Ducking)</span>
        <button type="button" class="sfx-st-btn" id="sfx-st-refresh-targets">↻ Actualizar videos/podcasts</button>
      </div>
      <div class="sfx-st-two">
        <label class="sfx-st-field">
          <span>Elegir Podcast o Video existente en FeymanField</span>
          <select id="sfx-st-target-select"><option value="">— Selecciona un video o podcast —</option></select>
        </label>
        <label class="sfx-st-field">
          <span>O subir cualquier archivo MP4 / MP3 local</span>
          <input type="file" id="sfx-st-target-file" accept="video/mp4,audio/mpeg,audio/wav,.mp4,.mp3,.wav">
        </label>
      </div>

      <label style="display:flex;align-items:center;gap:8px;font-size:0.84rem;color:#e5ecf7;cursor:pointer;">
        <input type="checkbox" id="sfx-st-duck" checked>
        <span><b>🎚️ Auto-Ducking profesional (Recomendado):</b> baja automáticamente los ambientes/efectos cuando la voz habla y los sube en las pausas.</span>
      </label>

      <div class="sfx-st-title" style="font-size:0.88rem;">
        <span>Capas de efectos activas (<span id="sfx-st-layers-count">0</span>)</span>
        <small class="muted">Haz clic en "➕ Mezclar" en cualquier efecto de tu Biblioteca arriba para añadirlo aquí.</small>
      </div>
      <div class="sfx-st-layers" id="sfx-st-layers"></div>

      <div class="sfx-st-btn-row">
        <button type="button" class="sfx-st-btn sfx-st-btn-success" id="sfx-st-mix-btn">🎬 Aplicar Efectos y Exportar</button>
        <small class="muted" id="sfx-st-mix-status"></small>
      </div>

      <div id="sfx-st-mix-result" class="sfx-st-hidden" style="display:flex;flex-direction:column;gap:8px;margin-top:6px;">
        <video id="sfx-st-mix-video" controls class="sfx-st-hidden" style="width:100%;max-height:380px;border-radius:12px;background:#000;"></video>
        <audio id="sfx-st-mix-audio" controls class="sfx-st-hidden" style="width:100%;"></audio>
        <div class="sfx-st-btn-row">
          <a class="sfx-st-btn sfx-st-btn-primary" id="sfx-st-mix-dl" download>⬇️ Descargar resultado mezclado</a>
        </div>
      </div>
    </section>
  `;

  const modelPill = root.querySelector("#sfx-st-model-pill");
  const prepBtn = root.querySelector("#sfx-st-prep-btn");
  const presetsEl = root.querySelector("#sfx-st-presets");
  const promptEl = root.querySelector("#sfx-st-prompt");
  const durEl = root.querySelector("#sfx-st-dur");
  const negEl = root.querySelector("#sfx-st-neg");
  const genBtn = root.querySelector("#sfx-st-gen-btn");
  const genStatus = root.querySelector("#sfx-st-gen-status");
  const genResult = root.querySelector("#sfx-st-gen-result");
  const genAudio = root.querySelector("#sfx-st-gen-audio");
  const saveNameEl = root.querySelector("#sfx-st-save-name");
  const saveRoleEl = root.querySelector("#sfx-st-save-role");
  const libListEl = root.querySelector("#sfx-st-lib-list");
  const libCountEl = root.querySelector("#sfx-st-lib-count");
  const targetSel = root.querySelector("#sfx-st-target-select");
  const layersEl = root.querySelector("#sfx-st-layers");
  const layersCountEl = root.querySelector("#sfx-st-layers-count");
  const mixStatus = root.querySelector("#sfx-st-mix-status");

  const renderPresets = () => {
    presetsEl.innerHTML = presets
      .map((p) => `<button type="button" class="sfx-st-chip" data-preset-id="${esc(p.id)}">${esc(p.label)}</button>`)
      .join("");
    presetsEl.querySelectorAll("[data-preset-id]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const p = presets.find((x) => x.id === btn.dataset.presetId);
        if (!p) return;
        promptEl.value = p.prompt;
        durEl.value = String(p.duration || 5);
        saveNameEl.value = p.label.replace(/^[^\wÁÉÍÓÚÑáéíóúñ]+/, "").trim();
        saveRoleEl.value = p.role || "cue";
      })
    );
  };

  const renderLibrary = () => {
    libCountEl.textContent = String(library.length);
    if (!library.length) {
      libListEl.innerHTML = `<small class="muted">Tu biblioteca SFX está vacía. Genera tu primer efecto a la izquierda (o sube un .wav/.mp3) y guárdalo aquí para reutilizarlo en todos tus podcasts y películas.</small>`;
      return;
    }
    libListEl.innerHTML = library
      .map(
        (it) => `
      <div class="sfx-st-row">
        <div class="sfx-st-row-head">
          <span><b>${esc(it.name)}</b> <span class="sfx-st-tag ${it.role === "ambient" ? "ambient" : ""}">${it.role === "ambient" ? "Ambiente" : "Puntual"}</span> <small class="muted">${it.duration || 0}s</small></span>
          <div style="display:flex;gap:5px;">
            <button type="button" class="sfx-st-btn" data-add-layer="${esc(it.id)}" style="padding:4px 8px;font-size:0.76rem;">➕ Mezclar</button>
            <button type="button" class="sfx-st-btn" data-del-lib="${esc(it.id)}" style="padding:4px 8px;font-size:0.76rem;">🗑️</button>
          </div>
        </div>
        <audio controls src="${esc(it.audio_url)}" style="width:100%;height:28px;"></audio>
      </div>`
      )
      .join("");

    libListEl.querySelectorAll("[data-add-layer]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const it = library.find((x) => x.id === btn.dataset.addLayer);
        if (!it) return;
        layers.push({
          sfx_id: it.id,
          name: it.name,
          role: it.role || "cue",
          at_sec: it.role === "ambient" ? 0 : 2.0,
          volume_db: it.role === "ambient" ? -24 : -12,
        });
        renderLayers();
        window.toast?.(`"${it.name}" añadido a la mezcla 🔊`);
      })
    );
    libListEl.querySelectorAll("[data-del-lib]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        await window.api(`/api/sfx-studio/library/${encodeURIComponent(btn.dataset.delLib)}/delete`, { method: "POST", body: "{}" });
        await loadLibrary();
      })
    );
  };

  const renderLayers = () => {
    layersCountEl.textContent = String(layers.length);
    if (!layers.length) {
      layersEl.innerHTML = `<small class="muted">Sin capas todavía. Agrega un ambiente (-24 dB) y/o efectos puntuales (-12 dB) desde tu biblioteca.</small>`;
      return;
    }
    layersEl.innerHTML = layers
      .map(
        (l, idx) => `
      <div class="sfx-st-row">
        <div class="sfx-st-row-head">
          <b>${esc(l.name)}</b>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <select data-l-role="${idx}" style="background:#0b0e14;color:#fff;border:1px solid rgba(255,255,255,0.12);border-radius:6px;padding:3px 6px;font-size:0.76rem;">
              <option value="cue" ${l.role === "cue" ? "selected" : ""}>Puntual (en segundo exacto)</option>
              <option value="ambient" ${l.role === "ambient" ? "selected" : ""}>Ambiente (bucle continuo)</option>
            </select>
            ${l.role === "cue" ? `<label style="font-size:0.76rem;">Segundo: <input type="number" step="0.5" min="0" value="${l.at_sec}" data-l-sec="${idx}" style="width:62px;background:#0b0e14;color:#fff;border:1px solid rgba(255,255,255,0.12);border-radius:6px;padding:2px 5px;"></label>` : ""}
            <label style="font-size:0.76rem;">Volumen (dB): <input type="number" step="1" min="-40" max="6" value="${l.volume_db}" data-l-vol="${idx}" style="width:58px;background:#0b0e14;color:#fff;border:1px solid rgba(255,255,255,0.12);border-radius:6px;padding:2px 5px;"></label>
            <button type="button" class="sfx-st-btn" data-l-del="${idx}" style="padding:3px 7px;">✕</button>
          </div>
        </div>
      </div>`
      )
      .join("");

    layersEl.querySelectorAll("[data-l-role]").forEach((s) =>
      s.addEventListener("change", () => {
        const i = Number(s.dataset.lRole);
        layers[i].role = s.value;
        layers[i].volume_db = s.value === "ambient" ? -24 : -12;
        renderLayers();
      })
    );
    layersEl.querySelectorAll("[data-l-sec]").forEach((inp) =>
      inp.addEventListener("input", () => {
        layers[Number(inp.dataset.lSec)].at_sec = Number(inp.value || 0);
      })
    );
    layersEl.querySelectorAll("[data-l-vol]").forEach((inp) =>
      inp.addEventListener("input", () => {
        layers[Number(inp.dataset.lVol)].volume_db = Number(inp.value || -14);
      })
    );
    layersEl.querySelectorAll("[data-l-del]").forEach((b) =>
      b.addEventListener("click", () => {
        layers.splice(Number(b.dataset.lDel), 1);
        renderLayers();
      })
    );
  };

  const checkModel = async () => {
    try {
      const m = await window.api("/api/audio/sfx/model");
      if (m.status === "ready") {
        modelPill.textContent = `● ${m.name || "MMAudio v2 · 44 kHz"} listo`;
        prepBtn.classList.add("sfx-st-hidden");
      } else {
        modelPill.textContent = `● MMAudio: ${m.status || "pendiente de preparar"}`;
        prepBtn.classList.remove("sfx-st-hidden");
      }
    } catch {
      modelPill.textContent = "● SFX Studio listo (verifica Feyman Engine)";
    }
  };

  const loadLibrary = async () => {
    try {
      const res = await window.api("/api/sfx-studio/library");
      library = res.items || [];
      renderLibrary();
    } catch {
      // backend activates on restart
    }
  };

  const loadMediaTargets = async () => {
    mediaTargets = [];
    try {
      const [podRes, genRes] = await Promise.all([
        window.api("/api/podcast/projects").catch(() => ({ projects: [] })),
        window.api("/api/generations").catch(() => ({ generations: [] })),
      ]);
      for (const p of podRes.projects || []) {
        if (p.outputs && p.outputs.video_url) {
          mediaTargets.push({ label: `🎙️ Podcast: ${p.episode_title || p.topic}`, url: p.outputs.video_url });
        }
      }
      for (const g of (genRes.generations || []).filter((x) => x.kind === "video" && x.status === "completed").slice(0, 15)) {
        const out = (g.output_files && g.output_files[g.output_files.length - 1]) || "";
        if (out) {
          mediaTargets.push({
            label: `🎬 Video: ${(g.prompt || g.model_name || g.id).slice(0, 48)}`,
            url: `/api/maestro-output/${encodeURIComponent(out.split("/").pop())}`,
          });
        }
      }
    } catch {}
    targetSel.innerHTML =
      `<option value="">— Selecciona un video o podcast (${mediaTargets.length}) —</option>` +
      mediaTargets.map((t) => `<option value="${esc(t.url)}">${esc(t.label)}</option>`).join("");
  };

  prepBtn.addEventListener("click", async () => {
    prepBtn.disabled = true;
    try {
      await window.api("/api/audio/sfx/models/download", { method: "POST", body: "{}" });
      window.toast?.("Preparando modelo MMAudio v2…");
      setTimeout(checkModel, 4000);
    } catch (e) {
      window.toast?.(e.message || "Error preparando MMAudio.");
    } finally {
      prepBtn.disabled = false;
    }
  });

  root.querySelector("#sfx-st-guide-vid").addEventListener("change", async (ev) => {
    const f = ev.target.files && ev.target.files[0];
    if (!f) {
      guideVideoPath = "";
      return;
    }
    const form = new FormData();
    form.append("file", f);
    const resp = await fetch("/api/uploads", { method: "POST", body: form });
    const d = await resp.json().catch(() => ({}));
    if (resp.ok && d.path) {
      guideVideoPath = d.path;
      window.toast?.(`Video guía cargado: ${f.name}`);
    }
  });

  genBtn.addEventListener("click", async () => {
    const prompt = promptEl.value.trim();
    if (!prompt) {
      window.toast?.("Describe el efecto de sonido o elige un preset.");
      return;
    }
    genBtn.disabled = true;
    genStatus.textContent = "Enviando a MMAudio v2…";
    try {
      const res = await window.api("/api/audio/sfx/generate", {
        method: "POST",
        body: JSON.stringify({
          prompt,
          negative_prompt: negEl.value.trim(),
          duration: Number(durEl.value || 5),
          seed: 0,
          ...(guideVideoPath ? { video_guide: guideVideoPath } : {}),
        }),
      });
      const jid = res.id;
      if (sfxJobPoll) clearInterval(sfxJobPoll);
      sfxJobPoll = setInterval(async () => {
        try {
          const st = await window.api(`/api/audio/sfx/jobs/${encodeURIComponent(jid)}`);
          genStatus.textContent = `${st.message || st.status} (${Math.round(st.progress || 0)}%)`;
          if (st.status === "completed" && st.output_url) {
            clearInterval(sfxJobPoll);
            genBtn.disabled = false;
            lastGenerated = { url: st.output_url, prompt };
            genAudio.src = st.output_url;
            root.querySelector("#sfx-st-dl-wav").href = st.output_url;
            genResult.classList.remove("sfx-st-hidden");
            window.toast?.("Efecto generado ✅");
          } else if (st.status === "failed") {
            clearInterval(sfxJobPoll);
            genBtn.disabled = false;
            genStatus.textContent = st.error || "Error al generar efecto.";
          }
        } catch {}
      }, 2000);
    } catch (err) {
      genBtn.disabled = false;
      genStatus.textContent = err.message || "Error iniciando MMAudio.";
      window.toast?.(genStatus.textContent);
    }
  });

  root.querySelector("#sfx-st-save-lib-btn").addEventListener("click", async () => {
    if (!lastGenerated) return;
    try {
      await window.api("/api/sfx-studio/library", {
        method: "POST",
        body: JSON.stringify({
          name: saveNameEl.value.trim() || "Efecto SFX",
          role: saveRoleEl.value,
          prompt: lastGenerated.prompt,
          source_url: lastGenerated.url,
        }),
      });
      await loadLibrary();
      window.toast?.("Efecto guardado en tu Biblioteca SFX 💾");
    } catch (err) {
      window.toast?.(err.message || "Error guardando efecto.");
    }
  });

  root.querySelector("#sfx-st-upload-own").addEventListener("change", async (ev) => {
    const f = ev.target.files && ev.target.files[0];
    if (!f) return;
    const dataUrl = await new Promise((resolve) => {
      const r = new FileReader();
      r.onload = () => resolve(String(r.result || ""));
      r.readAsDataURL(f);
    });
    try {
      await window.api("/api/sfx-studio/library", {
        method: "POST",
        body: JSON.stringify({
          name: f.name.replace(/\.[^.]+$/, ""),
          filename: f.name,
          role: "cue",
          audio_data: dataUrl,
        }),
      });
      await loadLibrary();
      window.toast?.(`"${f.name}" agregado a tu Biblioteca SFX ✅`);
    } catch (err) {
      window.toast?.(err.message || "Error subiendo audio.");
    } finally {
      ev.target.value = "";
    }
  });

  root.querySelector("#sfx-st-target-file").addEventListener("change", async (ev) => {
    const f = ev.target.files && ev.target.files[0];
    if (!f) {
      uploadedTarget = null;
      return;
    }
    const dataUrl = await new Promise((resolve) => {
      const r = new FileReader();
      r.onload = () => resolve(String(r.result || ""));
      r.readAsDataURL(f);
    });
    uploadedTarget = { filename: f.name, data: dataUrl };
    window.toast?.(`Archivo listo para mezclar: ${f.name}`);
  });

  root.querySelector("#sfx-st-mix-btn").addEventListener("click", async () => {
    if (!layers.length) {
      window.toast?.("Agrega al menos 1 efecto de tu biblioteca a la mezcla.");
      return;
    }
    const targetUrl = targetSel.value;
    if (!targetUrl && !uploadedTarget) {
      window.toast?.("Elige un podcast/video o sube un MP4/MP3 para mezclar.");
      return;
    }
    const btn = root.querySelector("#sfx-st-mix-btn");
    btn.disabled = true;
    mixStatus.textContent = "Mezclando capas de audio con Auto-Ducking en FFmpeg…";
    try {
      const res = await window.api("/api/sfx-studio/apply", {
        method: "POST",
        body: JSON.stringify({
          target_url: targetUrl,
          target_data: uploadedTarget ? uploadedTarget.data : "",
          target_filename: uploadedTarget ? uploadedTarget.filename : "",
          auto_duck: root.querySelector("#sfx-st-duck").checked,
          layers,
        }),
      });
      mixStatus.textContent = `Mezcla lista (${res.duration}s) ✅`;
      const box = root.querySelector("#sfx-st-mix-result");
      const vEl = root.querySelector("#sfx-st-mix-video");
      const aEl = root.querySelector("#sfx-st-mix-audio");
      box.classList.remove("sfx-st-hidden");
      if (res.is_audio) {
        vEl.classList.add("sfx-st-hidden");
        aEl.classList.remove("sfx-st-hidden");
        aEl.src = res.output_url;
      } else {
        aEl.classList.add("sfx-st-hidden");
        vEl.classList.remove("sfx-st-hidden");
        vEl.src = res.output_url;
      }
      root.querySelector("#sfx-st-mix-dl").href = res.output_url;
      window.toast?.("Mezcla con efectos completada 🔊✅");
    } catch (err) {
      mixStatus.textContent = err.message || "Error al mezclar.";
      window.toast?.(mixStatus.textContent);
    } finally {
      btn.disabled = false;
    }
  });

  root.querySelector("#sfx-st-refresh-targets").addEventListener("click", loadMediaTargets);

  const init = async () => {
    try {
      const cat = await window.api("/api/sfx-studio/catalog").catch(() => ({ presets: [] }));
      presets = cat.presets || [];
      renderPresets();
    } catch {}
    await Promise.all([checkModel(), loadLibrary(), loadMediaTargets()]);
    renderLayers();
  };

  const navBtn = document.querySelector('.sidebar nav button[data-view="sfx-studio"]');
  if (navBtn) navBtn.addEventListener("click", init);
  init();
})();
