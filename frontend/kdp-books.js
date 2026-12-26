(() => {
  if (window.__feymanfieldKdpBooksInit) return;
  window.__feymanfieldKdpBooksInit = true;

  const $ = (sel) => document.querySelector(sel);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let catalog = null;
  let currentBook = null;
  let pollTimer = null;
  let refImagePath = "";

  async function kdpApi(url, opts = {}) {
    const res = await fetch(url, {
      ...opts,
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Error HTTP ${res.status}`);
    return data;
  }

  function computeFrontPages(opts) {
    let front = 0;
    if (opts.include_title_page) front += 1;
    if (opts.include_copyright) front += 1;
    else if (opts.include_title_page) front += 1;
    if (opts.include_belongs_to) front += 2;
    if (opts.include_color_test) front += 2;
    return front;
  }

  function formPayload() {
    const singleSided = Boolean($("#kdp-single-sided")?.checked);
    const incTitle = Boolean($("#kdp-inc-title")?.checked);
    const incBelongs = Boolean($("#kdp-inc-belongs")?.checked);
    const incCopyright = Boolean($("#kdp-inc-copyright")?.checked);
    const incColorTest = Boolean($("#kdp-inc-colortest")?.checked);
    const targetPages = Number($("#kdp-count")?.value || 50);
    const front = computeFrontPages({
      include_title_page: incTitle,
      include_belongs_to: incBelongs,
      include_copyright: incCopyright,
      include_color_test: incColorTest,
    });
    const avail = Math.max(2, targetPages - front);
    const numIllustrations = Math.max(10, Math.min(60, singleSided ? Math.floor(avail / 2) : avail));
    return {
      theme_id: $("#kdp-theme")?.value || "dinosaurs",
      custom_theme: $("#kdp-custom-theme")?.value?.trim() || "",
      age_group: $("#kdp-age")?.value || "4-6",
      style_id: $("#kdp-style")?.value || "bold-easy",
      target_pages: targetPages,
      num_illustrations: numIllustrations,
      trim_size: $("#kdp-trim")?.value || "8.5x11",
      bleed: $("#kdp-bleed")?.value === "true",
      language: $("#kdp-language")?.value || "es",
      planner_backend: $("#kdp-planner")?.value || "openai",
      single_sided: singleSided,
      include_title_page: incTitle,
      include_belongs_to: incBelongs,
      include_copyright: incCopyright,
      include_color_test: incColorTest,
      title: $("#kdp-title")?.value?.trim() || "",
      author: $("#kdp-author")?.value?.trim() || "",
      idea: $("#kdp-idea")?.value?.trim() || "",
      reference_image_path: refImagePath || "",
      reference_mode: $("#kdp-ref-mode")?.value || "character",
    };
  }

  function computeLocalSpec(p) {
    const trims = {
      "8.5x11": { w: 8.5, h: 11.0 },
      "8.5x8.5": { w: 8.5, h: 8.5 },
      "6x9": { w: 6.0, h: 9.0 },
    };
    const tr = trims[p.trim_size] || trims["8.5x11"];
    const front = computeFrontPages(p);
    const drawings = Math.max(10, Math.min(60, p.num_illustrations)) * (p.single_sided ? 2 : 1);
    let total = Math.max(24, front + drawings);
    if (total % 2 !== 0) total += 1;
    const pw = tr.w + (p.bleed ? 0.125 : 0);
    const ph = tr.h + (p.bleed ? 0.25 : 0);
    const spine = Number((total * 0.002252).toFixed(4));
    const cw = Number((0.125 + tr.w + spine + tr.w + 0.125).toFixed(3));
    const ch = Number((0.125 + tr.h + 0.125).toFixed(3));
    return {
      total_pages: total,
      num_illustrations: p.num_illustrations,
      page_w_px: Math.round(pw * 300),
      page_h_px: Math.round(ph * 300),
      spine_in: spine,
      cover_w_in: cw,
      cover_h_in: ch,
      gutter_in: total <= 150 ? 0.625 : 0.75,
      spine_text_allowed: total >= 79,
    };
  }

  function updateSpecBadge() {
    const p = formPayload();
    $("#kdp-custom-theme-wrap")?.classList.toggle("hidden", p.theme_id !== "custom");
    const s = computeLocalSpec(p);
    const box = $("#kdp-spec-live");
    if (!box) return;
    box.innerHTML = `
      <div class="kdp-spec-pill ok">✓ Cumple Amazon KDP (≥ 24 págs)</div>
      <div class="kdp-spec-grid">
        <div><span>Total páginas PDF</span><b>${s.total_pages} páginas (${s.num_illustrations} dibujos)</b></div>
        <div><span>Resolución interior</span><b>300 DPI (${s.page_w_px} × ${s.page_h_px} px)</b></div>
        <div><span>Margen interior (gutter)</span><b>${s.gutter_in}" seguro</b></div>
        <div><span>Lomo calculado</span><b>${s.spine_in}" ${s.spine_text_allowed ? "(con texto)" : "(sin texto, < 79 págs)"}</b></div>
        <div><span>Portada completa</span><b>${s.cover_w_in}" × ${s.cover_h_in}" @ 300 DPI</b></div>
        <div><span>Zona ISBN</span><b>Reservada 2.0" × 1.2"</b></div>
      </div>
    `;
  }

  function stopPolling() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function startPolling(bookId) {
    stopPolling();
    pollTimer = setInterval(async () => {
      try {
        const b = await kdpApi(`/api/kdp-books/${encodeURIComponent(bookId)}`);
        currentBook = b;
        renderWorkspace(b);
        if (!["queued", "running"].includes(b.status)) {
          stopPolling();
          loadRecentBooks();
        }
      } catch (_err) {
        // Keep polling transiently
      }
    }, 2500);
  }

  function statusBadge(st) {
    const map = {
      planned: ["Plan listo", "planned"],
      queued: ["En cola", "running"],
      running: ["Generando…", "running"],
      completed: ["Completado ✓", "done"],
      cancelled: ["Detenido", "warn"],
      paused: ["Pausado", "warn"],
      error: ["Error", "err"],
      pending: ["Pendiente", "planned"],
    };
    const [label, cls] = map[st] || [st || "—", "planned"];
    return `<span class="kdp-badge ${cls}">${esc(label)}</span>`;
  }

  function renderWorkspace(book) {
    const wrap = $("#kdp-workspace");
    if (!wrap || !book) return;
    wrap.classList.remove("hidden");

    const total = (book.pages || []).length;
    const done = (book.pages || []).filter((p) => p.status === "completed").length;
    const pct = total ? Math.round((done / total) * 100) : 0;
    const isBusy = ["queued", "running"].includes(book.status);

    const dl = book.downloads || {};
    const hasExports = Boolean(dl.interior_pdf || dl.cover_pdf);

    wrap.innerHTML = `
      <div class="panel kdp-book-header">
        <div class="kdp-book-head-top">
          <div>
            <p class="eyebrow">LIBRO KDP · ${esc(book.theme_label || "")} · EDADES ${esc(book.age_group || "")}</p>
            <h3>${esc(book.title || "Sin título")}</h3>
            <p class="muted">${esc(book.subtitle || "")}</p>
          </div>
          <div class="kdp-book-head-actions">
            ${statusBadge(book.status)}
            <small class="muted">Planificador: ${esc(book.planner_backend === "openai" ? `OpenAI (${book.planner_model})` : "LLM Local CPU")}</small>
          </div>
        </div>

        <div class="kdp-meta-edit">
          <label>Título del libro<input id="kdp-edit-title" type="text" value="${esc(book.title || "")}" ${isBusy ? "disabled" : ""}></label>
          <label>Subtítulo<input id="kdp-edit-subtitle" type="text" value="${esc(book.subtitle || "")}" ${isBusy ? "disabled" : ""}></label>
          <label>Autor / Editorial<input id="kdp-edit-author" type="text" value="${esc(book.author || "")}" ${isBusy ? "disabled" : ""}></label>
        </div>

        <div class="kdp-progress-row">
          <div class="kdp-progress-meta">
            <span>${esc(book.message || "")}</span>
            <b>${done} / ${total} dibujos (${pct}%)</b>
          </div>
          <div class="kdp-progress-bar"><i style="width:${pct}%"></i></div>
        </div>

        <div class="kdp-action-bar">
          ${isBusy
            ? `<button type="button" class="secondary" id="kdp-cancel-btn">■ Detener generación</button>`
            : `<button type="button" class="primary" id="kdp-start-btn">${done > 0 && done < total ? "▶ Continuar generando faltantes" : "▶ Generar ilustraciones y PDF KDP"} <span>↗</span></button>`
          }
          ${!isBusy && done > 0 ? `<button type="button" class="secondary" id="kdp-reexport-btn">↻ Re-exportar PDFs KDP</button>` : ""}
        </div>
      </div>

      ${hasExports ? `
        <div class="panel kdp-export-panel">
          <div class="kdp-export-head">
            <div>
              <p class="eyebrow">PAQUETE LISTO PARA AMAZON KDP</p>
              <h3>Archivos listos para subir (300 DPI)</h3>
              <p class="muted">${esc(book.spec?.total_pages || 0)} páginas totales · ${esc(book.spec?.trim_w_in || 8.5)} × ${esc(book.spec?.trim_h_in || 11)} in · Lomo ${esc(book.spec?.spine_in || 0)} in · Recuerda marcar "Sí" en contenido generado con IA en KDP.</p>
            </div>
            <div class="kdp-download-buttons">
              ${dl.complete_pdf ? `<a class="primary kdp-dl-btn" href="${esc(dl.complete_pdf)}" download="libro_completo_300dpi.pdf">⬇ Libro Completo PDF (${esc(book.complete_size_mb || "")} MB)</a>` : ""}
              ${dl.interior_pdf ? `<a class="primary kdp-dl-btn" href="${esc(dl.interior_pdf)}" download="interior_kdp_300dpi.pdf">⬇ Interior PDF (${esc(book.interior_size_mb || "")} MB)</a>` : ""}
              ${dl.cover_pdf ? `<a class="primary kdp-dl-btn" href="${esc(dl.cover_pdf)}" download="portada_kdp_300dpi.pdf">⬇ Portada PDF (${esc(book.cover_size_mb || "")} MB)</a>` : ""}
              ${dl.metadata_txt ? `<a class="secondary kdp-dl-btn" href="${esc(dl.metadata_txt)}" download="ficha_amazon_kdp.txt">⬇ Ficha KDP (.txt)</a>` : ""}
            </div>
          </div>
          ${book.cover_preview_url ? `
            <div class="kdp-cover-preview">
              <img src="${esc(book.cover_preview_url)}" alt="Vista previa de portada completa Amazon KDP" data-kdp-zoom="${esc(book.cover_preview_url)}">
            </div>
          ` : ""}
        </div>
      ` : ""}

      <div class="kdp-pages-grid" id="kdp-pages-grid">
        ${(book.pages || []).map((p, idx) => `
          <article class="panel kdp-page-card" data-page-index="${idx}">
            <div class="kdp-page-head">
              <b>Página ${idx + 1} · ${esc(p.title || "")}</b>
              ${statusBadge(p.status)}
            </div>
            <div class="kdp-page-preview">
              ${p.preview_url
                ? `<img src="${esc(p.preview_url)}" alt="Página ${idx + 1}" loading="lazy" data-kdp-zoom="${esc(p.preview_url)}">`
                : `<div class="kdp-page-placeholder">${p.status === "running" ? "Dibujando con Qwen Image 2.1 Turbo…" : (p.error ? `Error: ${esc(p.error)}` : "Pendiente de generar")}</div>`
              }
            </div>
            <label class="kdp-scene-label">Escena (editable en inglés para mayor precisión)
              <textarea class="kdp-scene-input" rows="3" data-scene-idx="${idx}" ${isBusy ? "disabled" : ""}>${esc(p.scene_en || "")}</textarea>
            </label>
            <div class="kdp-page-actions">
              <button type="button" class="secondary kdp-regen-btn" data-regen-idx="${idx}" ${isBusy ? "disabled" : ""}>↻ Regenerar página</button>
            </div>
          </article>
        `).join("")}
      </div>
    `;

    $("#kdp-start-btn")?.addEventListener("click", async () => {
      const scenes = [...document.querySelectorAll(".kdp-scene-input")].map((el) => el.value.trim());
      try {
        const updated = await kdpApi(`/api/kdp-books/${encodeURIComponent(book.id)}/start`, {
          method: "POST",
          body: JSON.stringify({
            title: $("#kdp-edit-title")?.value?.trim(),
            subtitle: $("#kdp-edit-subtitle")?.value?.trim(),
            author: $("#kdp-edit-author")?.value?.trim(),
            scenes,
          }),
        });
        currentBook = updated;
        renderWorkspace(updated);
        startPolling(updated.id);
      } catch (err) {
        alert(err.message);
      }
    });

    $("#kdp-cancel-btn")?.addEventListener("click", async () => {
      try {
        const updated = await kdpApi(`/api/kdp-books/${encodeURIComponent(book.id)}/cancel`, { method: "POST", body: "{}" });
        currentBook = updated;
        renderWorkspace(updated);
      } catch (err) {
        alert(err.message);
      }
    });

    $("#kdp-reexport-btn")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "Exportando 300 DPI…";
      try {
        const updated = await kdpApi(`/api/kdp-books/${encodeURIComponent(book.id)}/export`, { method: "POST", body: "{}" });
        currentBook = updated;
        renderWorkspace(updated);
      } catch (err) {
        alert(err.message);
      } finally {
        btn.disabled = false;
      }
    });

    document.querySelectorAll(".kdp-regen-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const idx = Number(btn.dataset.regenIdx);
        const sceneEl = document.querySelector(`.kdp-scene-input[data-scene-idx="${idx}"]`);
        btn.disabled = true;
        btn.textContent = "Regenerando…";
        try {
          const updated = await kdpApi(`/api/kdp-books/${encodeURIComponent(book.id)}/regenerate-page`, {
            method: "POST",
            body: JSON.stringify({ page_index: idx, scene_en: sceneEl?.value?.trim() || "" }),
          });
          currentBook = updated;
          renderWorkspace(updated);
        } catch (err) {
          alert(err.message);
          btn.disabled = false;
          btn.textContent = "↻ Regenerar página";
        }
      });
    });

    document.querySelectorAll("[data-kdp-zoom]").forEach((img) => {
      img.addEventListener("click", () => {
        const lb = $("#image-lightbox");
        const lbImg = $("#lightbox-image");
        if (lb && lbImg) {
          lbImg.src = img.dataset.kdpZoom;
          lb.classList.add("open");
        }
      });
    });
  }

  async function loadRecentBooks() {
    const sel = $("#kdp-recent-select");
    if (!sel) return;
    try {
      const data = await kdpApi("/api/kdp-books");
      const books = data.books || [];
      sel.innerHTML = `<option value="">— Libros guardados (${books.length}) —</option>` +
        books.map((b) => `<option value="${esc(b.id)}" ${currentBook?.id === b.id ? "selected" : ""}>${esc(b.title)} (${b.completed_pages || 0}/${(b.pages || []).length}) · ${esc(b.status)}</option>`).join("");
    } catch (_err) {
      // ignore if not logged in yet
    }
  }

  async function initKdpView() {
    if (!catalog) {
      try {
        catalog = await kdpApi("/api/kdp-books/catalog");
        const themeSel = $("#kdp-theme");
        if (themeSel && catalog.themes) {
          themeSel.innerHTML = catalog.themes.map((t) => `<option value="${esc(t.id)}">${esc(t.label_es)}</option>`).join("");
        }
        const ageSel = $("#kdp-age");
        if (ageSel && catalog.age_profiles) {
          ageSel.innerHTML = catalog.age_profiles.map((a) => `<option value="${esc(a.id)}" ${a.id === "4-6" ? "selected" : ""}>${esc(a.label_es)}</option>`).join("");
        }
        const styleSel = $("#kdp-style");
        if (styleSel && catalog.styles) {
          styleSel.innerHTML = catalog.styles.map((s) => `<option value="${esc(s.id)}">${esc(s.label_es)}</option>`).join("");
        }
        const trimSel = $("#kdp-trim");
        if (trimSel && catalog.trim_sizes) {
          trimSel.innerHTML = catalog.trim_sizes.map((t) => `<option value="${esc(t.id)}">${esc(t.label)}</option>`).join("");
        }
      } catch (_err) {
        return;
      }
    }
    updateSpecBadge();
    loadRecentBooks();
  }

  function bindEvents() {
    const formIds = [
      "#kdp-theme", "#kdp-age", "#kdp-style", "#kdp-count", "#kdp-trim", "#kdp-bleed",
      "#kdp-language", "#kdp-single-sided", "#kdp-inc-title", "#kdp-inc-belongs",
      "#kdp-inc-copyright", "#kdp-inc-colortest",
    ];
    formIds.forEach((id) => {
      const el = $(id);
      if (el) {
        el.addEventListener("change", updateSpecBadge);
        el.addEventListener("input", updateSpecBadge);
      }
    });

    $("#kdp-plan-btn")?.addEventListener("click", async () => {
      const btn = $("#kdp-plan-btn");
      const statusEl = $("#kdp-plan-status");
      const payload = formPayload();
      if (payload.theme_id === "custom" && !payload.custom_theme) {
        alert("Escribe tu tema personalizado.");
        return;
      }
      btn.disabled = true;
      btn.textContent = "Planificando escenas…";
      if (statusEl) statusEl.textContent = payload.planner_backend === "openai"
        ? "Generando escenas únicas y ficha KDP con OpenAI (gpt-4o-mini)…"
        : "Generando escenas únicas con el LLM local en CPU…";
      try {
        const book = await kdpApi("/api/kdp-books/plan", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        currentBook = book;
        renderWorkspace(book);
        loadRecentBooks();
        if (statusEl) statusEl.textContent = `Plan creado: ${book.pages.length} dibujos únicos listos para revisar o generar.`;
      } catch (err) {
        if (statusEl) statusEl.textContent = `Error: ${err.message}`;
        alert(err.message);
      } finally {
        btn.disabled = false;
        btn.innerHTML = "✦ Planificar libro y escenas <span>↗</span>";
      }
    });

    $("#kdp-recent-select")?.addEventListener("change", async (e) => {
      const id = e.target.value;
      if (!id) return;
      try {
        const book = await kdpApi(`/api/kdp-books/${encodeURIComponent(id)}`);
        currentBook = book;
        renderWorkspace(book);
        if (["queued", "running"].includes(book.status)) startPolling(book.id);
      } catch (err) {
        alert(err.message);
      }
    });

    $("#kdp-ref-file")?.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const status = $("#kdp-ref-status");
      const preview = $("#kdp-ref-preview");
      const label = $("#kdp-ref-label");
      const clearBtn = $("#kdp-ref-clear");
      if (status) status.textContent = "Subiendo imagen de referencia…";
      try {
        const form = new FormData();
        form.append("file", file, file.name);
        const res = await fetch("/api/uploads", { method: "POST", body: form });
        const uploaded = await res.json().catch(() => ({}));
        if (!res.ok || !uploaded.path) throw new Error(uploaded.detail || "No se pudo subir la imagen.");
        refImagePath = uploaded.path;
        if (preview) {
          preview.src = URL.createObjectURL(file);
          preview.classList.remove("hidden");
        }
        label?.classList.add("hidden");
        clearBtn?.classList.remove("hidden");
        if (status) status.textContent = `Referencia lista: ${file.name}`;
      } catch (err) {
        refImagePath = "";
        if (status) status.textContent = `Error: ${err.message}`;
        alert(err.message);
      }
    });

    $("#kdp-ref-clear")?.addEventListener("click", () => {
      refImagePath = "";
      const input = $("#kdp-ref-file");
      if (input) input.value = "";
      $("#kdp-ref-preview")?.classList.add("hidden");
      $("#kdp-ref-label")?.classList.remove("hidden");
      $("#kdp-ref-clear")?.classList.add("hidden");
      const status = $("#kdp-ref-status");
      if (status) status.textContent = "Sin imagen de referencia.";
    });

    document.querySelector('[data-view="kdp-books"]')?.addEventListener("click", () => {
      initKdpView();
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindEvents);
  } else {
    bindEvents();
  }
})();
