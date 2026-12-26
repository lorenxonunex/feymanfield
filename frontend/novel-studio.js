(() => {
  if (window.__feymanfieldNovelStudioInit) return;
  window.__feymanfieldNovelStudioInit = true;

  const $ = (sel) => document.querySelector(sel);
  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let catalog = null;
  let novelsList = [];
  let currentNovel = null;
  let activeTab = "bible";
  let activeEpId = "";
  let voices = [];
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
    clearTimeout(window.__novToastTimer);
    window.__novToastTimer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  function badgeHtml(status) {
    const st = String(status || "PROPUESTA").toUpperCase();
    const cls = st === "CANON" ? "canon" : st === "RESERVADO" ? "reservado" : st === "PROPUESTA" ? "propuesta" : "borrador";
    return `<span class="nov-badge ${cls}">${esc(st)}</span>`;
  }

  async function loadCatalog() {
    if (!catalog) catalog = await apiJson("/api/novels/catalog");
    const mSel = $("#nov-model-select");
    if (mSel && catalog.models) {
      mSel.innerHTML = catalog.models
        .map((m) => `<option value="${esc(m.id)}">${esc(m.label)}</option>`)
        .join("");
    }
  }

  async function loadVoices() {
    try {
      const data = await apiJson("/api/audio/profiles");
      voices = Array.isArray(data.profiles) ? data.profiles : [];
    } catch {
      voices = [];
    }
  }

  async function loadNovels(selectId = "") {
    const data = await apiJson("/api/novels");
    novelsList = Array.isArray(data.novels) ? data.novels : [];
    const sel = $("#nov-select");
    if (sel) {
      sel.innerHTML = novelsList
        .map((n) => `<option value="${esc(n.id)}">${esc(n.title)} (${n.episodes_canon}/${n.episodes_total} CANON)</option>`)
        .join("");
    }
    const targetId = selectId || (currentNovel && currentNovel.id) || (novelsList[0] && novelsList[0].id) || "";
    if (targetId) {
      if (sel) sel.value = targetId;
      await openNovel(targetId);
    }
  }

  async function openNovel(novelId) {
    currentNovel = await apiJson(`/api/novels/${encodeURIComponent(novelId)}`);
    if ($("#nov-model-select")) $("#nov-model-select").value = currentNovel.llm_model || "gpt-4.1";
    if ($("#nov-target-words")) $("#nov-target-words").value = currentNovel.target_words || 3500;
    const eps = currentNovel.episodes || [];
    if (!activeEpId || !eps.some((e) => e.id === activeEpId)) {
      activeEpId = eps.length ? eps[eps.length - 1].id : "";
    }
    renderActiveTab();
    checkPolling();
  }

  function checkPolling() {
    clearInterval(pollTimer);
    if (!currentNovel) return;
    const anyRunning = (currentNovel.episodes || []).some((e) => e.job && e.job.status === "running");
    if (anyRunning) {
      pollTimer = setInterval(async () => {
        if (!currentNovel) return;
        try {
          currentNovel = await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}`);
          renderActiveTab();
          const stillRunning = (currentNovel.episodes || []).some((e) => e.job && e.job.status === "running");
          if (!stillRunning) {
            clearInterval(pollTimer);
            showToast("Redacción y auditoría del episodio finalizadas");
          }
        } catch {
          clearInterval(pollTimer);
        }
      }, 3000);
    }
  }

  function renderActiveTab() {
    document.querySelectorAll(".nov-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === activeTab));
    const root = $("#nov-content");
    if (!root || !currentNovel) return;
    if (activeTab === "bible") renderBibleTab(root);
    else if (activeTab === "vault") renderVaultTab(root);
    else if (activeTab === "episodes") renderEpisodesTab(root);
    else if (activeTab === "export") renderExportTab(root);
  }

  // ---------- Tab 1: Biblia & Continuidad ----------

  function renderBibleTab(root) {
    const b = currentNovel.bible || {};
    root.innerHTML = `
      <div class="nov-panel">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px">
          <div>
            <h3 style="margin:0">${esc(currentNovel.title)} — Biblia Creativa v${esc(b.version || "1.1")}</h3>
            <small class="muted">${esc(currentNovel.subtitle || "")}</small>
          </div>
          <div style="display:flex;gap:8px">${badgeHtml("CANON")} ${badgeHtml("PROPUESTA")} ${badgeHtml("RESERVADO")}</div>
        </div>
        <div class="nov-grid-2">
          <div class="nov-field">
            <label>Visión, Tono y Decálogo Irrenunciable ${badgeHtml("CANON")}</label>
            <textarea id="nov-b-vision" rows="10">${esc(b.vision_canon || "")}</textarea>
          </div>
          <div class="nov-field">
            <label>Ciencia (Niveles A/B/C) y Punto 14: Viajes Temporales ${badgeHtml("CANON")}</label>
            <textarea id="nov-b-science" rows="10">${esc(b.science_and_time_rules || "")}</textarea>
          </div>
          <div class="nov-field">
            <label>Premisa y Punto de Partida ${badgeHtml("PROPUESTA")}</label>
            <textarea id="nov-b-premise" rows="6">${esc(b.premise_propuesta || "")}</textarea>
          </div>
          <div class="nov-field">
            <label>Verdad Central y Plan de Finales (Oculto al lector) ${badgeHtml("RESERVADO")}</label>
            <textarea id="nov-b-reserved" rows="6">${esc(b.reserved_truth || "")}</textarea>
          </div>
        </div>
        <div class="nov-actions">
          <button type="button" class="primary" id="nov-save-bible-btn">💾 Guardar Biblia y Configuración</button>
          <span id="nov-bible-status" class="muted"></span>
        </div>
      </div>

      <div class="nov-panel">
        <h3>🗓️ Mapa de Temporadas (Revisable)</h3>
        <div class="nov-grid-3">
          ${(currentNovel.seasons || [])
            .map(
              (s) => `
              <div class="nov-card">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
                  <strong>Temporada ${s.number}: ${esc(s.title)}</strong>
                  ${badgeHtml(s.status)}
                </div>
                <p class="muted" style="margin:0;font-size:.84rem">${esc(s.direction)}</p>
              </div>`
            )
            .join("")}
        </div>
      </div>
    `;

    $("#nov-save-bible-btn")?.addEventListener("click", async () => {
      const st = $("#nov-bible-status");
      if (st) st.textContent = "Guardando…";
      try {
        currentNovel = await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/update`, {
          method: "POST",
          body: JSON.stringify({
            llm_model: $("#nov-model-select")?.value || currentNovel.llm_model,
            target_words: Number($("#nov-target-words")?.value || 3500),
            bible: {
              vision_canon: $("#nov-b-vision")?.value || "",
              science_and_time_rules: $("#nov-b-science")?.value || "",
              premise_propuesta: $("#nov-b-premise")?.value || "",
              reserved_truth: $("#nov-b-reserved")?.value || "",
            },
          }),
        });
        if (st) st.textContent = "✓ Biblia guardada.";
        showToast("Biblia Creativa guardada");
      } catch (err) {
        if (st) st.textContent = `Error: ${err.message}`;
      }
    });
  }

  // ---------- Tab 2: Personajes, Semillas & Cronología ----------

  function renderVaultTab(root) {
    const chars = currentNovel.characters || [];
    const seeds = currentNovel.seeds || [];
    const timeline = currentNovel.timeline || [];

    root.innerHTML = `
      <div class="nov-panel">
        <h3>👥 Fichas de Personajes (y Conocimiento Limitado)</h3>
        <div class="nov-grid-2">
          ${chars
            .map(
              (c, idx) => `
              <div class="nov-card">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
                  <strong>${esc(c.name)} (${esc(c.age || "?")})</strong>
                  <div style="display:flex;gap:6px;align-items:center">
                    ${badgeHtml(c.status)}
                    <button type="button" class="secondary nov-del-char" data-idx="${idx}" style="padding:3px 8px;font-size:.75rem">×</button>
                  </div>
                </div>
                <div style="font-size:.82rem;color:#7dd3fc;margin-bottom:4px">${esc(c.role)}</div>
                <p style="font-size:.84rem;margin:0 0 6px">${esc(c.profile)}</p>
                <div style="font-size:.8rem;color:#cbd5e1"><strong>Lo que sabe:</strong> ${esc(c.known_facts || "")}</div>
              </div>`
            )
            .join("")}
        </div>
        <div class="nov-grid-3" style="margin-top:14px;padding-top:12px;border-top:1px solid rgba(255,255,255,.08)">
          <div class="nov-field"><label>Nuevo personaje</label><input id="nov-nc-name" placeholder="Nombre (ej. Elena)"></div>
          <div class="nov-field"><label>Edad / Rol</label><input id="nov-nc-role" placeholder="Ej. 44 · Esposa de Gabriel / Arquitecta"></div>
          <div class="nov-field"><label>Perfil y qué sabe</label><input id="nov-nc-profile" placeholder="Conflicto y conocimiento actual"></div>
        </div>
        <button type="button" class="secondary" id="nov-add-char-btn">+ Agregar Personaje</button>
      </div>

      <div class="nov-panel">
        <h3>🌱 Matriz de Semillas y Símbolos (Pistas para 2.ª Lectura)</h3>
        ${seeds
          .map(
            (s, idx) => `
            <div class="nov-list-row">
              <div>
                <strong>${esc(s.id)}</strong> · <span class="muted">${esc(s.location)}</span> · ${badgeHtml(s.status)}
                <div style="font-size:.86rem;margin-top:4px">"${esc(s.quote)}"</div>
                <div style="font-size:.8rem;color:#94a3b8;margin-top:3px"><strong>Aparente:</strong> ${esc(s.apparent_meaning)} | <strong>Reservado:</strong> ${esc(s.reserved_meaning)}</div>
              </div>
              <button type="button" class="secondary nov-del-seed" data-idx="${idx}" style="padding:4px 9px">×</button>
            </div>`
          )
          .join("")}
        <div class="nov-grid-3" style="margin-top:12px">
          <div class="nov-field"><label>Ubicación</label><input id="nov-ns-loc" placeholder="Ej. T1E01"></div>
          <div class="nov-field"><label>Cita o detalle sembrado</label><input id="nov-ns-quote" placeholder="Frase, objeto, cifra o broma"></div>
          <div class="nov-field"><label>Sentido reservado</label><input id="nov-ns-res" placeholder="Qué significará al releer"></div>
        </div>
        <button type="button" class="secondary" id="nov-add-seed-btn">+ Plantar Semilla</button>
      </div>

      <div class="nov-panel">
        <h3>⏳ Cronología Viva</h3>
        ${timeline
          .map(
            (t) => `
            <div class="nov-list-row">
              <div>
                <strong>${esc(t.date_label)}</strong> <span class="muted">(${esc(t.episode_ref)})</span> ${badgeHtml(t.status)}
                <div style="font-size:.85rem;margin-top:3px">${esc(t.event)}</div>
              </div>
            </div>`
          )
          .join("")}
      </div>
    `;

    $("#nov-add-char-btn")?.addEventListener("click", async () => {
      const name = ($("#nov-nc-name")?.value || "").trim();
      if (!name) return;
      const nextChars = [
        ...(currentNovel.characters || []),
        {
          id: `char_${Date.now()}`,
          name,
          age: "",
          status: "PROPUESTA",
          role: ($("#nov-nc-role")?.value || "").trim(),
          profile: ($("#nov-nc-profile")?.value || "").trim(),
          known_facts: "Conocimiento inicial por definir.",
          emotional_state: "",
        },
      ];
      currentNovel = await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/update`, {
        method: "POST",
        body: JSON.stringify({ characters: nextChars }),
      });
      showToast(`Personaje "${name}" agregado`);
      renderVaultTab(root);
    });

    root.querySelectorAll(".nov-del-char").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const idx = Number(btn.dataset.idx);
        const nextChars = (currentNovel.characters || []).filter((_, i) => i !== idx);
        currentNovel = await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/update`, {
          method: "POST",
          body: JSON.stringify({ characters: nextChars }),
        });
        renderVaultTab(root);
      })
    );

    $("#nov-add-seed-btn")?.addEventListener("click", async () => {
      const quote = ($("#nov-ns-quote")?.value || "").trim();
      if (!quote) return;
      const seedsNow = currentNovel.seeds || [];
      const nextSeeds = [
        ...seedsNow,
        {
          id: `SEM-${String(seedsNow.length + 1).padStart(3, "0")}`,
          location: ($("#nov-ns-loc")?.value || "T1E01").trim(),
          quote,
          apparent_meaning: "Detalle cotidiano o aparente",
          reserved_meaning: ($("#nov-ns-res")?.value || "").trim(),
          target_episodes: "",
          status: "abierta",
        },
      ];
      currentNovel = await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/update`, {
        method: "POST",
        body: JSON.stringify({ seeds: nextSeeds }),
      });
      showToast("Semilla registrada en la Matriz");
      renderVaultTab(root);
    });

    root.querySelectorAll(".nov-del-seed").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const idx = Number(btn.dataset.idx);
        const nextSeeds = (currentNovel.seeds || []).filter((_, i) => i !== idx);
        currentNovel = await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/update`, {
          method: "POST",
          body: JSON.stringify({ seeds: nextSeeds }),
        });
        renderVaultTab(root);
      })
    );
  }

  // ---------- Tab 3: Episodios, Ficha 18 Elementos, Redacción & Auditoría ----------

  function renderEpisodesTab(root) {
    const eps = currentNovel.episodes || [];
    const ep = eps.find((e) => e.id === activeEpId) || null;
    const fields = (catalog && catalog.sheet_fields) || [];

    root.innerHTML = `
      <div class="nov-panel">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px">
          <h3 style="margin:0">🎬 Episodios de ${esc(currentNovel.title)}</h3>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
            <input id="nov-new-idea" type="text" placeholder="Idea breve para el nuevo episodio (opcional)" style="min-width:260px;background:#0a101c;border:1px solid rgba(148,163,184,.25);color:#f1f5f9;border-radius:10px;padding:8px 12px;font-size:.86rem">
            <button type="button" class="primary" id="nov-propose-new-ep-btn">✦ Crear y Proponer Ficha 18 Elementos</button>
          </div>
        </div>
        <div class="nov-ep-list">
          ${
            eps.length
              ? eps
                  .map(
                    (item) => `
                  <button type="button" class="nov-ep-pill${item.id === activeEpId ? " active" : ""}" data-ep-id="${esc(item.id)}">
                    <span>T${item.season}E${String(item.episode_number).padStart(2, "0")}: ${esc(item.title)}</span>
                    ${badgeHtml(item.status)}
                    <small class="muted">${item.word_count || 0} pal.</small>
                  </button>`
                  )
                  .join("")
              : `<p class="muted" style="margin:4px 0">Aún no has creado el Episodio 1. Pulsa <strong>"✦ Crear y Proponer Ficha 18 Elementos"</strong> para diseñarlo respetando tu Biblia v1.1.</p>`
          }
        </div>
        <div id="nov-ep-global-status" class="muted" style="font-size:.84rem"></div>
      </div>

      ${ep ? renderSingleEpisodeWorkspace(ep, fields) : ""}
    `;

    root.querySelectorAll(".nov-ep-pill").forEach((btn) =>
      btn.addEventListener("click", () => {
        activeEpId = btn.dataset.epId;
        renderEpisodesTab(root);
      })
    );

    $("#nov-propose-new-ep-btn")?.addEventListener("click", async () => {
      const btn = $("#nov-propose-new-ep-btn");
      const st = $("#nov-ep-global-status");
      btn.disabled = true;
      const nextNum = eps.length + 1;
      if (st) st.textContent = `Diseñando Ficha Maestra de 18 elementos para T1E${String(nextNum).padStart(2, "0")} con ${$("#nov-model-select")?.value || "gpt-4.1"}…`;
      try {
        const created = await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/propose-sheet`, {
          method: "POST",
          body: JSON.stringify({
            season: 1,
            episode_number: nextNum,
            idea_hint: ($("#nov-new-idea")?.value || "").trim(),
            llm_model: $("#nov-model-select")?.value || currentNovel.llm_model,
          }),
        });
        activeEpId = created.id;
        await openNovel(currentNovel.id);
        showToast(`Ficha Maestra de T1E${String(nextNum).padStart(2, "0")} lista`);
      } catch (err) {
        if (st) st.textContent = `Error: ${err.message}`;
      } finally {
        btn.disabled = false;
      }
    });

    if (ep) bindEpisodeEvents(ep, fields);
  }

  function renderSingleEpisodeWorkspace(ep, fields) {
    const job = ep.job && ep.job.status === "running" ? ep.job : null;
    const audit = ep.audit_report || null;
    return `
      <div class="nov-panel">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px">
          <div>
            <h3 style="margin:0">📋 Ficha Maestra Obligatoria (18 Elementos) — T${ep.season}E${String(ep.episode_number).padStart(2, "0")}</h3>
            <small class="muted">Regla permanente: ningún episodio se redacta sin completar y revisar esta ficha.</small>
          </div>
          ${badgeHtml(ep.status)}
        </div>

        <div class="nov-grid-2">
          <div class="nov-field">
            <label>Título del Episodio</label>
            <input id="nov-ep-title" value="${esc(ep.title || "")}">
          </div>
          <div class="nov-field">
            <label>La Pregunta Invisible del Episodio (fondo humano)</label>
            <input id="nov-ep-question" value="${esc(ep.pregunta_invisible || "")}">
          </div>
        </div>

        <div class="nov-sheet-grid">
          ${fields
            .map(
              (f) => `
              <div class="nov-field">
                <label>${f.num}. ${esc(f.label)}</label>
                <textarea class="nov-sheet-input" data-key="${esc(f.key)}" rows="2" placeholder="${esc(f.hint)}">${esc((ep.sheet || {})[f.key] || "")}</textarea>
              </div>`
            )
            .join("")}
        </div>

        <div class="nov-actions">
          <button type="button" class="secondary" id="nov-save-sheet-btn">💾 Guardar Ficha</button>
          <button type="button" class="secondary" id="nov-repropose-sheet-btn">↻ Regenerar Ficha con IA</button>
          <button type="button" class="primary" id="nov-write-ep-btn" ${job ? "disabled" : ""}>🖋️ Redactar Episodio Completo (Protocolo 1–8 · ~${currentNovel.target_words || 3500} palabras)</button>
          <span id="nov-ep-status" class="muted">${job ? esc(job.message) : ""}</span>
        </div>

        ${
          job
            ? `<div class="nov-progress"><div style="width:${job.progress || 10}%"></div></div>`
            : ""
        }
      </div>

      <div class="nov-panel">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:10px">
          <div>
            <h3 style="margin:0">📖 Manuscrito del Episodio (${(ep.word_count || 0).toLocaleString()} palabras)</h3>
            <small class="muted">Capítulos CANON releídos: ${(ep.canon_reviewed || []).length ? esc(ep.canon_reviewed.join(" · ")) : "Primer episodio (Biblia v1.1 completa)"}</small>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <button type="button" class="secondary" id="nov-save-ms-btn">💾 Guardar Manuscrito</button>
            <button type="button" class="secondary" id="nov-audit-ep-btn">🔍 Auditar Continuidad (Paso 8)</button>
            <button type="button" class="primary" id="nov-approve-canon-btn">✓ Aprobar como CANON (Paso 9)</button>
          </div>
        </div>
        <textarea id="nov-manuscript-text" class="nov-manuscript" placeholder="Aquí aparecerá el manuscrito literario completo del episodio…">${esc(ep.manuscript || "")}</textarea>

        ${
          audit
            ? `
            <div class="nov-audit-box">
              <h4>🛡️ Reporte de Auditoría de Continuidad (Paso 8) — Puntaje: ${esc(audit.score_continuidad || "—")}</h4>
              <p style="margin:0 0 8px;font-size:.9rem">${esc(audit.resumen_editorial || "")}</p>
              <p style="margin:0 0 8px;font-size:.85rem"><strong>Ciencia / Historia:</strong> ${esc(audit.ciencia_historia_ok || "Sin observaciones")}</p>
              <p style="margin:0 0 8px;font-size:.85rem"><strong>Qué cambia para el lector:</strong> ${esc(audit.que_cambia_para_lector || "—")}</p>
              <div style="font-size:.85rem">
                <strong>Contradicciones detectadas:</strong>
                ${
                  (audit.contradicciones || []).length
                    ? `<ul style="margin:4px 0 8px">${audit.contradicciones.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>`
                    : ` <span style="color:#6ee7b7">✓ Ninguna contradicción detectada.</span>`
                }
              </div>
              <small class="muted">Al pulsar "✓ Aprobar como CANON", las semillas y eventos de cronología sugeridos se registran automáticamente en tu Bóveda (Paso 9).</small>
            </div>`
            : ""
        }
      </div>
    `;
  }

  function collectSheet(fields) {
    const out = {};
    fields.forEach((f) => {
      const el = document.querySelector(`.nov-sheet-input[data-key="${f.key}"]`);
      out[f.key] = el ? el.value : "";
    });
    return out;
  }

  function bindEpisodeEvents(ep, fields) {
    $("#nov-save-sheet-btn")?.addEventListener("click", async () => {
      await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/episodes`, {
        method: "POST",
        body: JSON.stringify({
          id: ep.id,
          title: $("#nov-ep-title")?.value || ep.title,
          pregunta_invisible: $("#nov-ep-question")?.value || "",
          sheet: collectSheet(fields),
        }),
      });
      showToast("Ficha Maestra guardada");
      await openNovel(currentNovel.id);
    });

    $("#nov-repropose-sheet-btn")?.addEventListener("click", async () => {
      const st = $("#nov-ep-status");
      if (st) st.textContent = "Regenerando Ficha Maestra con IA…";
      try {
        await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/propose-sheet`, {
          method: "POST",
          body: JSON.stringify({
            episode_id: ep.id,
            season: ep.season,
            episode_number: ep.episode_number,
            llm_model: $("#nov-model-select")?.value || currentNovel.llm_model,
          }),
        });
        showToast("Ficha Maestra actualizada");
        await openNovel(currentNovel.id);
      } catch (err) {
        if (st) st.textContent = `Error: ${err.message}`;
      }
    });

    $("#nov-write-ep-btn")?.addEventListener("click", async () => {
      const st = $("#nov-ep-status");
      // Save sheet edits first
      await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/episodes`, {
        method: "POST",
        body: JSON.stringify({
          id: ep.id,
          title: $("#nov-ep-title")?.value || ep.title,
          pregunta_invisible: $("#nov-ep-question")?.value || "",
          sheet: collectSheet(fields),
        }),
      });
      try {
        await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/episodes/${encodeURIComponent(ep.id)}/write`, {
          method: "POST",
          body: JSON.stringify({
            llm_model: $("#nov-model-select")?.value || currentNovel.llm_model,
            target_words: Number($("#nov-target-words")?.value || currentNovel.target_words || 3500),
          }),
        });
        showToast("Redacción iniciada (Protocolo de los Puntos Conectados)");
        await openNovel(currentNovel.id);
      } catch (err) {
        if (st) st.textContent = `Error: ${err.message}`;
      }
    });

    $("#nov-save-ms-btn")?.addEventListener("click", async () => {
      await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/episodes`, {
        method: "POST",
        body: JSON.stringify({
          id: ep.id,
          manuscript: $("#nov-manuscript-text")?.value || "",
        }),
      });
      showToast("Manuscrito guardado");
      await openNovel(currentNovel.id);
    });

    $("#nov-audit-ep-btn")?.addEventListener("click", async () => {
      const st = $("#nov-ep-status");
      if (st) st.textContent = "Ejecutando Auditoría de Continuidad (Paso 8)…";
      try {
        await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/episodes/${encodeURIComponent(ep.id)}/audit`, {
          method: "POST",
          body: JSON.stringify({ llm_model: $("#nov-model-select")?.value || currentNovel.llm_model }),
        });
        showToast("Auditoría completada");
        await openNovel(currentNovel.id);
      } catch (err) {
        if (st) st.textContent = `Error: ${err.message}`;
      }
    });

    $("#nov-approve-canon-btn")?.addEventListener("click", async () => {
      if (!confirm("¿Aprobar este episodio como CANON oficial y registrar sus semillas y cronología en la Bóveda?")) return;
      await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/episodes/${encodeURIComponent(ep.id)}/approve`, {
        method: "POST",
        body: JSON.stringify({ apply_suggestions: true }),
      });
      showToast("✓ Episodio aprobado como CANON oficial");
      await loadNovels(currentNovel.id);
    });
  }

  // ---------- Tab 4: Exportar Libro KDP 6x9 & Audiolibro (Regla 31) ----------

  function renderExportTab(root) {
    const eps = (currentNovel.episodes || []).filter((e) => (e.word_count || 0) > 0);
    root.innerHTML = `
      <div class="nov-panel">
        <h3>📚 Libro Primero — Exportar Novela Editorial KDP (6×9" · 300 DPI) + Markdown</h3>
        <p class="muted" style="margin-top:0">Exporta todos los episodios redactados o elige uno en específico en formato clásico de novela impresa/digital Amazon KDP (6×9 pulgadas, tipografía serif editorial).</p>
        <div class="nov-actions">
          <button type="button" class="primary" id="nov-export-all-btn">📘 Exportar Novela Completa (PDF KDP 6×9" + .MD)</button>
          <span id="nov-export-status" class="muted"></span>
        </div>
        <div id="nov-export-links" class="nov-actions"></div>
      </div>

      <div class="nov-panel">
        <h3>🎧 Audio Después (Regla 31) — Audiolibro por Episodio con OmniVoice (speed = 1.0)</h3>
        <p class="muted" style="margin-top:0">Narra el manuscrito íntegro sin alterar palabras usando tu Biblioteca de Voces de FeymanField.</p>
        <div class="nov-grid-2">
          <div class="nov-field">
            <label>Episodio a narrar</label>
            <select id="nov-audio-ep">
              ${eps.length ? eps.map((e) => `<option value="${esc(e.id)}">T${e.season}E${String(e.episode_number).padStart(2, "0")}: ${esc(e.title)} (${e.word_count} pal.)</option>`).join("") : `<option value="">(Redacta primero al menos un episodio)</option>`}
            </select>
          </div>
          <div class="nov-field">
            <label>Voz del Narrador (Biblioteca de Voces)</label>
            <select id="nov-audio-voice">
              ${voices.length ? voices.map((v) => `<option value="${esc(v.id)}">${esc(v.name)} (${esc(v.language || "ES")})</option>`).join("") : `<option value="">Sin voces en biblioteca</option>`}
            </select>
          </div>
        </div>
        <div class="nov-actions">
          <button type="button" class="secondary" id="nov-gen-audio-btn">🎙️ Generar WAV rápido (1 episodio)</button>
          <button type="button" class="primary" id="nov-send-audiolibro-btn">🎧 Abrir Novela en AudioLibro Pro (Motor VoiceStudio M4B/MP3)</button>
          <span id="nov-audio-status" class="muted"></span>
        </div>
        ${eps
          .filter((e) => e.audio_file)
          .map(
            (e) => `
            <div class="nov-list-row" style="margin-top:12px">
              <div>
                <strong>T${e.season}E${String(e.episode_number).padStart(2, "0")}: ${esc(e.title)}</strong>
                <audio controls src="/api/novels/${encodeURIComponent(currentNovel.id)}/file/${encodeURIComponent(e.audio_file)}" style="display:block;margin-top:6px;width:320px"></audio>
              </div>
              <a class="secondary" href="/api/novels/${encodeURIComponent(currentNovel.id)}/file/${encodeURIComponent(e.audio_file)}" download style="padding:8px 12px;border-radius:10px;text-decoration:none">⬇ Descargar WAV</a>
            </div>`
          )
          .join("")}
      </div>
    `;

    $("#nov-export-all-btn")?.addEventListener("click", async () => {
      const st = $("#nov-export-status");
      const links = $("#nov-export-links");
      if (st) st.textContent = "Maquetando PDF editorial 6×9\" (300 DPI)…";
      try {
        const res = await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/export`, {
          method: "POST",
          body: JSON.stringify({}),
        });
        if (st) st.textContent = `✓ Exportado (${res.episodes_exported} cap. · ${res.pages} páginas).`;
        if (links) {
          links.innerHTML = `
            <a class="primary" href="/api/novels/${encodeURIComponent(currentNovel.id)}/file/${encodeURIComponent(res.pdf_file)}" download style="padding:9px 14px;border-radius:10px;text-decoration:none">⬇ Descargar PDF KDP 6×9"</a>
            <a class="secondary" href="/api/novels/${encodeURIComponent(currentNovel.id)}/file/${encodeURIComponent(res.md_file)}" download style="padding:9px 14px;border-radius:10px;text-decoration:none">⬇ Descargar Manuscrito .MD</a>
          `;
        }
      } catch (err) {
        if (st) st.textContent = `Error: ${err.message}`;
      }
    });

    $("#nov-send-audiolibro-btn")?.addEventListener("click", () => {
      if (!eps.length) {
        showToast("Redacta primero al menos un episodio.");
        return;
      }
      const script = eps
        .map((e) => `# Temporada ${e.season} · Episodio ${String(e.episode_number).padStart(2, "0")}: ${e.title}\n\n${e.manuscript}`)
        .join("\n\n");
      if (typeof window.openAudioLibroWithScript === "function") {
        window.openAudioLibroWithScript({
          title: currentNovel.title || "Audiolibro",
          author: currentNovel.author || "Autor",
          text: script,
        });
      }
    });

    $("#nov-gen-audio-btn")?.addEventListener("click", async () => {
      const epId = $("#nov-audio-ep")?.value || "";
      const voiceId = $("#nov-audio-voice")?.value || "";
      const st = $("#nov-audio-status");
      if (!epId) {
        if (st) st.textContent = "Redacta primero un episodio.";
        return;
      }
      if (st) st.textContent = "Lanzando narración en OmniVoice (speed=1.0)…";
      try {
        await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/episodes/${encodeURIComponent(epId)}/audio`, {
          method: "POST",
          body: JSON.stringify({ voice_profile_id: voiceId }),
        });
        if (st) st.textContent = "✓ Audiolibro generándose en segundo plano. Recarga en unos minutos para escucharlo.";
        showToast("Audiolibro iniciado en OmniVoice");
      } catch (err) {
        if (st) st.textContent = `Error: ${err.message}`;
      }
    });
  }

  // ---------- Global Events ----------

  function bindEvents() {
    $("#nov-select")?.addEventListener("change", (e) => {
      if (e.target.value) openNovel(e.target.value);
    });
    $("#nov-model-select")?.addEventListener("change", async (e) => {
      if (!currentNovel) return;
      await apiJson(`/api/novels/${encodeURIComponent(currentNovel.id)}/update`, {
        method: "POST",
        body: JSON.stringify({ llm_model: e.target.value }),
      });
      currentNovel.llm_model = e.target.value;
      showToast(`Modelo activo: ${e.target.value}`);
    });
    $("#nov-new-novel-btn")?.addEventListener("click", async () => {
      const title = prompt("Título de tu nueva novela:");
      if (!title || !title.trim()) return;
      const created = await apiJson("/api/novels", {
        method: "POST",
        body: JSON.stringify({ title: title.trim(), llm_model: $("#nov-model-select")?.value || "gpt-4.1" }),
      });
      await loadNovels(created.id);
      showToast(`Novela "${created.title}" creada`);
    });
    document.querySelectorAll(".nov-tab").forEach((btn) =>
      btn.addEventListener("click", () => {
        activeTab = btn.dataset.tab;
        renderActiveTab();
      })
    );
    $("#novel-studio-nav")?.addEventListener("click", () => initData());
  }

  let initialized = false;
  async function initData() {
    if (!initialized) {
      initialized = true;
      await loadCatalog().catch(() => {});
    }
    await Promise.all([loadVoices(), loadNovels()]);
  }

  document.addEventListener("DOMContentLoaded", bindEvents);
  if (document.readyState !== "loading") bindEvents();
})();
