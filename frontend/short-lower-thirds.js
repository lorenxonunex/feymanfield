/* FeymanField — Animated Lower Thirds UI & API Bridge (Shorts4YouTube + MultiShorts4YouTube) */
(() => {
  const STORAGE_KEY = "feymanfield-lower-third-config-v1";
  const LOCAL_PROFILES_KEY = "feymanfield-lower-third-profiles-v1";

  const STYLES = [
    { id: "documental", name: "Documental / Cine", desc: "Barra vertical + glass oscuro" },
    { id: "minimal_neon", name: "Minimalista Neón", desc: "Línea brillante sin recuadro" },
    { id: "canal_cta", name: "Canal + Suscríbete", desc: "Avatar + botón SUSCRÍBETE" },
    { id: "etiqueta_viral", name: "Etiqueta Viral", desc: "Cinta superior + titular" },
  ];

  const SWATCHES = ["#d8ff57", "#38bdf8", "#ff2e4c", "#f5b82e", "#a855f7", "#22c55e"];

  const defaultConfig = () => ({
    enabled: false,
    profile_id: "",
    style: "documental",
    position: "bottom_safe",
    timing: "intro_outro",
    start_sec: 1.5,
    duration_sec: 6.0,
    title: "",
    channel_name: "",
    channel_handle: "",
    subtitle: "",
    badge_text: "HISTORIA REAL",
    cta_text: "SUSCRÍBETE",
    accent_color: "#d8ff57",
    logo_filename: "",
    logo_preview_url: "",
    show_subscribe_pill: true,
  });

  function loadConfig() {
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
      return { ...defaultConfig(), ...(saved && typeof saved === "object" ? saved : {}) };
    } catch {
      return defaultConfig();
    }
  }

  let cfg = loadConfig();
  let profiles = [];
  let collapsed = !cfg.enabled;

  function saveConfig() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(cfg));
    } catch {}
    updateLivePreview();
    updateMultiBanner();
  }

  function autoTitleFromPage() {
    const idea = (document.getElementById("short-idea")?.value || "").trim();
    const dev = (document.getElementById("short-developed")?.value || "").trim();
    const raw = idea || dev;
    if (!raw) return "";
    const firstLine = raw.split(/\r?\n/)[0].replace(/^#+\s*/, "").trim();
    return firstLine.length > 72 ? firstLine.slice(0, 69).trim() + "…" : firstLine;
  }

  function buildPayload(fallbackTitle = "") {
    const title = (cfg.title || "").trim() || fallbackTitle || autoTitleFromPage();
    return {
      enabled: Boolean(cfg.enabled),
      profile_id: cfg.profile_id || "",
      style: cfg.style || "documental",
      position: cfg.position || "bottom_safe",
      timing: cfg.timing || "intro_outro",
      start_sec: Number(cfg.start_sec) || 1.5,
      duration_sec: Number(cfg.duration_sec) || 6.0,
      title,
      channel_name: (cfg.channel_name || "").trim(),
      channel_handle: (cfg.channel_handle || "").trim(),
      subtitle: (cfg.subtitle || "").trim(),
      badge_text: (cfg.badge_text || "").trim(),
      cta_text: (cfg.cta_text || "SUSCRÍBETE").trim(),
      accent_color: cfg.accent_color || "#d8ff57",
      logo_filename: cfg.logo_filename || "",
      show_subscribe_pill: Boolean(cfg.show_subscribe_pill),
    };
  }

  window.feymanLowerThirdConfig = buildPayload;

  // Intercept /api/youtube/shorts/video and /assemble POST calls cleanly so both Shorts4YouTube & MultiShorts receive lower_third!
  const originalFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    try {
      const url = typeof input === "string" ? input : (input && input.url) || "";
      const method = (init && init.method ? String(init.method) : "GET").toUpperCase();
      if (
        method === "POST" &&
        init &&
        typeof init.body === "string" &&
        (url === "/api/youtube/shorts/video" ||
          url.endsWith("/api/youtube/shorts/video") ||
          /\/api\/youtube\/shorts\/video\/[^/]+\/assemble$/.test(url))
      ) {
        const parsed = JSON.parse(init.body);
        if (parsed && typeof parsed === "object" && !parsed.lower_third) {
          parsed.lower_third = buildPayload();
          init = { ...init, body: JSON.stringify(parsed) };
        }
      }
    } catch {}
    return originalFetch(input, init);
  };

  async function apiJson(url, opts = {}) {
    const resp = await originalFetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const text = await resp.text();
    let data = {};
    try {
      data = JSON.parse(text);
    } catch {}
    if (!resp.ok) {
      throw new Error(data.detail || `Error HTTP ${resp.status}`);
    }
    return data;
  }

  async function loadProfilesFromServer() {
    try {
      const res = await apiJson("/api/youtube/shorts/lower-thirds/profiles");
      profiles = Array.isArray(res.profiles) ? res.profiles : [];
      localStorage.setItem(LOCAL_PROFILES_KEY, JSON.stringify(profiles));
    } catch {
      try {
        profiles = JSON.parse(localStorage.getItem(LOCAL_PROFILES_KEY) || "[]");
      } catch {
        profiles = [];
      }
    }
    renderProfileSelect();
  }

  function renderProfileSelect() {
    const sel = document.getElementById("lt-profile-select");
    if (!sel) return;
    sel.innerHTML = `<option value="">— Perfil de canal (opcional) —</option>`;
    for (const p of profiles) {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = `${p.name || p.channel_name || "Canal"}${p.channel_handle ? ` (${p.channel_handle})` : ""}`;
      if (p.id === cfg.profile_id) opt.selected = true;
      sel.appendChild(opt);
    }
  }

  function setStatus(msg, isError = false) {
    const el = document.getElementById("lt-status-msg");
    if (!el) return;
    el.textContent = msg;
    el.style.color = isError ? "#f87171" : "#a3e635";
  }

  function updateLogoPreview() {
    const thumb = document.getElementById("lt-logo-thumb");
    if (!thumb) return;
    const src =
      cfg.logo_preview_url ||
      (cfg.logo_filename ? `/api/youtube/shorts/lower-thirds/logos/${encodeURIComponent(cfg.logo_filename)}` : "");
    if (src) {
      thumb.innerHTML = `<img src="${src}" alt="Logo del canal">`;
    } else {
      thumb.textContent = "📺";
    }
  }

  function updateLivePreview(replayAnim = false) {
    const stage = document.getElementById("lt-live-stage");
    if (!stage) return;
    stage.className = `lt-live-stage pos-${cfg.position || "bottom_safe"}`;
    stage.style.setProperty("--lt-accent", cfg.accent_color || "#d8ff57");

    if (!cfg.enabled) {
      stage.innerHTML = `<div style="text-align:center;font-size:10px;color:rgba(255,255,255,.45);padding:10px;border:1px dashed rgba(255,255,255,.18);border-radius:10px;">Lower Third desactivado</div>`;
      return;
    }

    const title = (cfg.title || "").trim() || autoTitleFromPage() || "Título del Short aquí";
    const ch = (cfg.channel_name || "").trim() || "Tu Canal";
    const handle = (cfg.channel_handle || "").trim();
    const sub = (cfg.subtitle || "").trim();
    const meta = [ch.toLowerCase() !== title.toLowerCase() ? ch : "", handle, sub].filter(Boolean).join(" · ") || "@TuCanal · Suscríbete";
    const logoSrc =
      cfg.logo_preview_url ||
      (cfg.logo_filename ? `/api/youtube/shorts/lower-thirds/logos/${encodeURIComponent(cfg.logo_filename)}` : "");
    const logoHtml = logoSrc ? `<img class="lt-live-logo" src="${logoSrc}" alt="">` : "";
    const animCls = replayAnim ? " lt-anim" : "";

    let inner = "";
    if (cfg.style === "canal_cta") {
      const ctaPill = cfg.show_subscribe_pill
        ? `<span class="lt-live-cta-pill">${escapeHtml((cfg.cta_text || "SUSCRÍBETE").toUpperCase())}</span>`
        : "";
      inner = `<div class="lt-live-card style-canal_cta${animCls}">
        ${logoHtml}
        <div class="lt-live-texts">
          <div class="lt-live-t">${escapeHtml(ch)}</div>
          <div class="lt-live-s">${escapeHtml(title)}</div>
        </div>
        ${ctaPill}
      </div>`;
    } else if (cfg.style === "etiqueta_viral") {
      inner = `<div class="lt-live-card style-etiqueta_viral${animCls}">
        <span class="lt-live-badge-top">${escapeHtml((cfg.badge_text || "HISTORIA REAL").toUpperCase())}</span>
        ${logoHtml}
        <div class="lt-live-texts">
          <div class="lt-live-t">${escapeHtml(title)}</div>
          <div class="lt-live-s">${escapeHtml(meta)}</div>
        </div>
      </div>`;
    } else {
      inner = `<div class="lt-live-card style-${escapeHtml(cfg.style || "documental")}${animCls}">
        ${logoHtml}
        <div class="lt-live-texts">
          <div class="lt-live-t">${escapeHtml(title)}</div>
          <div class="lt-live-s">${escapeHtml(meta)}</div>
        </div>
      </div>`;
    }
    stage.innerHTML = inner;
  }

  function escapeHtml(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function syncInputsFromConfig() {
    const map = {
      "lt-enabled": ["checked", cfg.enabled],
      "lt-title": ["value", cfg.title],
      "lt-channel-name": ["value", cfg.channel_name],
      "lt-channel-handle": ["value", cfg.channel_handle],
      "lt-subtitle": ["value", cfg.subtitle],
      "lt-badge-text": ["value", cfg.badge_text],
      "lt-cta-text": ["value", cfg.cta_text],
      "lt-accent-color": ["value", cfg.accent_color],
      "lt-position": ["value", cfg.position],
      "lt-timing": ["value", cfg.timing],
      "lt-start-sec": ["value", cfg.start_sec],
      "lt-duration-sec": ["value", cfg.duration_sec],
      "lt-show-cta": ["checked", cfg.show_subscribe_pill],
    };
    for (const [id, [prop, val]] of Object.entries(map)) {
      const el = document.getElementById(id);
      if (el) el[prop] = val;
    }
    document.querySelectorAll(".lt-style-card").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.style === cfg.style);
    });
    const customRow = document.getElementById("lt-custom-timing-row");
    if (customRow) customRow.style.display = cfg.timing === "custom" ? "grid" : "none";
    updateLogoPreview();
    updateLivePreview(true);
    updateMultiBanner();
  }

  function updateMultiBanner() {
    const banner = document.getElementById("lt-multi-banner");
    if (!banner) return;
    const styleName = (STYLES.find((s) => s.id === cfg.style) || STYLES[0]).name;
    const label = cfg.enabled
      ? `✅ Lower Third ACTIVO para todos los MultiShorts: <strong>${escapeHtml(styleName)}</strong> · Canal: <strong>${escapeHtml(cfg.channel_name || "Automático")}</strong>`
      : `📺 Lower Third desactivado (actívalo para estampar el logo y datos de tu canal en cada Short).`;
    const span = banner.querySelector(".lt-multi-text");
    if (span) span.innerHTML = label;
    const cb = banner.querySelector("#lt-multi-enabled");
    if (cb) cb.checked = Boolean(cfg.enabled);
  }

  function buildPanelDom() {
    const shortView = document.getElementById("view-short-youtube");
    if (!shortView || document.getElementById("lt-studio-panel")) return;

    const panel = document.createElement("div");
    panel.id = "lt-studio-panel";
    panel.className = "lt-panel";
    panel.innerHTML = `
      <div class="lt-head" id="lt-head">
        <div class="lt-head-left">
          <span class="lt-badge-step">LOWER THIRD · CPU</span>
          <div class="lt-title-wrap">
            <h3>Pleca Animada del Canal (Lower Third)</h3>
            <p>Logo, título del video y canal en zona segura de YouTube Shorts · 0% GPU · 0 Fotons.</p>
          </div>
        </div>
        <div class="lt-head-right">
          <label class="lt-switch" onclick="event.stopPropagation()">
            <input type="checkbox" id="lt-enabled">
            <span>Activar</span>
          </label>
          <button type="button" class="lt-toggle-btn" id="lt-collapse-btn">${collapsed ? "Configurar ▾" : "Ocultar ▴"}</button>
        </div>
      </div>

      <div class="lt-body ${collapsed ? "lt-collapsed" : ""}" id="lt-body">
        <div class="lt-controls-col">
          <div class="lt-profiles-bar">
            <label for="lt-profile-select">Canal guardado:</label>
            <select id="lt-profile-select"><option value="">— Perfil de canal (opcional) —</option></select>
            <button type="button" class="lt-btn-sm" id="lt-save-profile">💾 Guardar perfil</button>
            <button type="button" class="lt-btn-sm lt-btn-danger" id="lt-del-profile" title="Eliminar perfil seleccionado">🗑</button>
          </div>

          <div class="lt-style-grid" id="lt-style-grid">
            ${STYLES.map(
              (s) => `<button type="button" class="lt-style-card" data-style="${s.id}"><strong>${s.name}</strong><span>${s.desc}</span></button>`
            ).join("")}
          </div>

          <div class="lt-form-grid">
            <div class="lt-field lt-full">
              <label for="lt-title">
                <span>Título del video (si queda vacío usa tu idea)</span>
                <button type="button" class="lt-btn-sm" id="lt-fill-title" style="padding:2px 8px;font-size:11px;">↺ Tomar de la idea</button>
              </label>
              <input type="text" id="lt-title" placeholder="Ej: El secreto detrás de la cámara más famosa de la historia">
            </div>

            <div class="lt-field">
              <label for="lt-channel-name">Nombre del canal</label>
              <input type="text" id="lt-channel-name" placeholder="Ej: Mente Curiosa">
            </div>
            <div class="lt-field">
              <label for="lt-channel-handle">@Handle del canal</label>
              <input type="text" id="lt-channel-handle" placeholder="Ej: @MenteCuriosaOficial">
            </div>

            <div class="lt-field">
              <label for="lt-subtitle">Info extra / Subtítulo (opcional)</label>
              <input type="text" id="lt-subtitle" placeholder="Ej: Historias reales cada día">
            </div>
            <div class="lt-field">
              <label for="lt-badge-text">Etiqueta superior (Estilo Viral)</label>
              <input type="text" id="lt-badge-text" placeholder="Ej: HISTORIA REAL / DATO CLAVE">
            </div>

            <div class="lt-field">
              <label>Logo del canal (PNG / JPG)</label>
              <div class="lt-logo-row">
                <div class="lt-logo-thumb" id="lt-logo-thumb">📺</div>
                <input type="file" id="lt-logo-file" accept="image/png,image/jpeg,image/webp" style="display:none;">
                <button type="button" class="lt-btn-sm" id="lt-logo-upload-btn">📤 Subir logo</button>
                <button type="button" class="lt-btn-sm lt-btn-danger" id="lt-logo-clear-btn">Quitar</button>
              </div>
            </div>

            <div class="lt-field">
              <label for="lt-accent-color">Color de acento</label>
              <div class="lt-inline-row">
                <input type="color" id="lt-accent-color" value="#d8ff57" style="width:36px;height:30px;border:none;background:none;cursor:pointer;">
                ${SWATCHES.map((c) => `<button type="button" class="lt-swatch" data-color="${c}" style="background:${c};" title="${c}"></button>`).join("")}
              </div>
            </div>

            <div class="lt-field">
              <label for="lt-position">Posición en YouTube Shorts</label>
              <select id="lt-position">
                <option value="bottom_safe">Inferior seguro (arriba de barra YouTube)</option>
                <option value="bottom_low">Muy abajo (justo arriba de la barra roja)</option>
                <option value="bottom_edge">Al ras inferior (borde de pantalla)</option>
                <option value="lower_mid">Medio-bajo (extra visible)</option>
                <option value="top_safe">Superior elegante</option>
              </select>
            </div>

            <div class="lt-field">
              <label for="lt-timing">Cuándo aparece</label>
              <select id="lt-timing">
                <option value="intro_outro">Inicio + Cierre (recomendado)</option>
                <option value="intro">Solo al inicio (1.5s → 7.5s)</option>
                <option value="always">Todo el video (fijo)</option>
                <option value="custom">Personalizado (segundos)</option>
              </select>
            </div>

            <div class="lt-form-grid lt-full" id="lt-custom-timing-row" style="display:none;">
              <div class="lt-field">
                <label for="lt-start-sec">Aparece en segundo</label>
                <input type="number" id="lt-start-sec" min="0" max="600" step="0.5" value="1.5">
              </div>
              <div class="lt-field">
                <label for="lt-duration-sec">Duración visible (s)</label>
                <input type="number" id="lt-duration-sec" min="1.5" max="600" step="0.5" value="6">
              </div>
            </div>

            <div class="lt-field">
              <label for="lt-cta-text">Botón CTA (Estilo Canal)</label>
              <input type="text" id="lt-cta-text" placeholder="SUSCRÍBETE">
            </div>
            <div class="lt-field" style="justify-content:flex-end;">
              <label class="lt-switch" style="margin-top:16px;">
                <input type="checkbox" id="lt-show-cta" checked>
                <span>Mostrar píldora SUSCRÍBETE</span>
              </label>
            </div>
          </div>

          <div class="lt-actions-bar">
            <button type="button" class="lt-btn-accent" id="lt-apply-current">✨ Aplicar Lower Third al Short actual (3s · CPU)</button>
            <button type="button" class="lt-btn-sm" id="lt-replay-anim">▶ Probar animación</button>
            <span class="lt-status-msg" id="lt-status-msg"></span>
          </div>
        </div>

        <div class="lt-preview-col">
          <div class="lt-phone">
            <span class="lt-phone-safe-tag">Vista previa 9:16</span>
            <div class="lt-live-stage pos-bottom_safe" id="lt-live-stage"></div>
            <div class="lt-phone-yt-icons">
              <div class="lt-phone-yt-dot">♥</div>
              <div class="lt-phone-yt-dot">💬</div>
              <div class="lt-phone-yt-dot">↗</div>
              <div class="lt-phone-yt-dot">⟳</div>
            </div>
            <div class="lt-phone-yt-bar"></div>
          </div>
          <span style="font-size:11px;color:#8c9bb3;text-align:center;">Respeta los botones derechos y la barra roja de YouTube Shorts.</span>
        </div>
      </div>
    `;

    // Insert cleanly right after the first .youtube-plan-grid in Shorts4YouTube
    const planGrid = shortView.querySelector(".youtube-plan-grid");
    if (planGrid && planGrid.parentNode) {
      planGrid.parentNode.insertBefore(panel, planGrid.nextSibling);
    } else {
      shortView.appendChild(panel);
    }

    // Also add compact mirror banner in MultiShorts4YouTube!
    const multiView = document.getElementById("view-multi-shorts");
    if (multiView && !document.getElementById("lt-multi-banner")) {
      const banner = document.createElement("div");
      banner.id = "lt-multi-banner";
      banner.className = "lt-multi-banner";
      banner.innerHTML = `
        <span class="lt-multi-text"></span>
        <div class="lt-inline-row">
          <label class="lt-switch"><input type="checkbox" id="lt-multi-enabled"><span>Activar Lower Third</span></label>
          <button type="button" class="lt-btn-sm" id="lt-goto-config">Configurar estilo ↗</button>
        </div>
      `;
      const head = multiView.querySelector(".section-head");
      if (head && head.parentNode) head.parentNode.insertBefore(banner, head.nextSibling);
      banner.querySelector("#lt-multi-enabled").addEventListener("change", (e) => {
        cfg.enabled = e.target.checked;
        syncInputsFromConfig();
        saveConfig();
      });
      banner.querySelector("#lt-goto-config").addEventListener("click", () => {
        document.querySelector('[data-view="short-youtube"]')?.click();
        collapsed = false;
        document.getElementById("lt-body")?.classList.remove("lt-collapsed");
        document.getElementById("lt-studio-panel")?.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    }

    // Bind events
    const bodyEl = panel.querySelector("#lt-body");
    const colBtn = panel.querySelector("#lt-collapse-btn");
    const toggleCollapse = () => {
      collapsed = !collapsed;
      bodyEl.classList.toggle("lt-collapsed", collapsed);
      colBtn.textContent = collapsed ? "Configurar ▾" : "Ocultar ▴";
    };
    panel.querySelector("#lt-head").addEventListener("click", toggleCollapse);
    colBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      toggleCollapse();
    });

    panel.querySelector("#lt-enabled").addEventListener("change", (e) => {
      cfg.enabled = e.target.checked;
      if (cfg.enabled && collapsed) toggleCollapse();
      saveConfig();
      updateLivePreview(true);
    });

    panel.querySelectorAll(".lt-style-card").forEach((btn) => {
      btn.addEventListener("click", () => {
        cfg.style = btn.dataset.style;
        syncInputsFromConfig();
        saveConfig();
      });
    });

    const bindVal = (id, key, isNum = false) => {
      const el = panel.querySelector(`#${id}`);
      if (!el) return;
      el.addEventListener("input", () => {
        cfg[key] = isNum ? Number(el.value) || 0 : el.value;
        saveConfig();
      });
      el.addEventListener("change", () => {
        cfg[key] = isNum ? Number(el.value) || 0 : el.value;
        if (key === "timing") {
          const cr = document.getElementById("lt-custom-timing-row");
          if (cr) cr.style.display = cfg.timing === "custom" ? "grid" : "none";
        }
        saveConfig();
      });
    };
    bindVal("lt-title", "title");
    bindVal("lt-channel-name", "channel_name");
    bindVal("lt-channel-handle", "channel_handle");
    bindVal("lt-subtitle", "subtitle");
    bindVal("lt-badge-text", "badge_text");
    bindVal("lt-cta-text", "cta_text");
    bindVal("lt-accent-color", "accent_color");
    bindVal("lt-position", "position");
    bindVal("lt-timing", "timing");
    bindVal("lt-start-sec", "start_sec", true);
    bindVal("lt-duration-sec", "duration_sec", true);

    panel.querySelector("#lt-show-cta").addEventListener("change", (e) => {
      cfg.show_subscribe_pill = e.target.checked;
      saveConfig();
    });

    panel.querySelectorAll(".lt-swatch").forEach((sw) => {
      sw.addEventListener("click", () => {
        cfg.accent_color = sw.dataset.color;
        syncInputsFromConfig();
        saveConfig();
      });
    });

    panel.querySelector("#lt-fill-title").addEventListener("click", () => {
      const auto = autoTitleFromPage();
      if (auto) {
        cfg.title = auto;
        syncInputsFromConfig();
        saveConfig();
      } else {
        setStatus("Escribe primero una idea del Short arriba.", true);
      }
    });

    panel.querySelector("#lt-replay-anim").addEventListener("click", () => updateLivePreview(true));

    // Logo upload
    const fileInput = panel.querySelector("#lt-logo-file");
    panel.querySelector("#lt-logo-upload-btn").addEventListener("click", () => fileInput.click());
    panel.querySelector("#lt-logo-clear-btn").addEventListener("click", () => {
      cfg.logo_filename = "";
      cfg.logo_preview_url = "";
      updateLogoPreview();
      saveConfig();
    });
    fileInput.addEventListener("change", () => {
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = async () => {
        const dataUrl = String(reader.result || "");
        cfg.logo_preview_url = dataUrl;
        updateLogoPreview();
        saveConfig();
        try {
          setStatus("Subiendo logo…");
          const res = await apiJson("/api/youtube/shorts/lower-thirds/logo", {
            method: "POST",
            body: JSON.stringify({ data_url: dataUrl, filename: file.name }),
          });
          cfg.logo_filename = res.logo_filename || "";
          cfg.logo_preview_url = res.logo_url || dataUrl;
          saveConfig();
          setStatus("Logo guardado en el servidor.");
        } catch (err) {
          setStatus("Logo en vista previa local (reinicia FeymanField al terminar tu render para guardarlo en backend).", true);
        }
      };
      reader.readAsDataURL(file);
    });

    // Save / select / delete profile
    panel.querySelector("#lt-profile-select").addEventListener("change", (e) => {
      const pid = e.target.value;
      const found = profiles.find((p) => p.id === pid);
      if (!found) {
        cfg.profile_id = "";
        saveConfig();
        return;
      }
      cfg = {
        ...cfg,
        profile_id: found.id,
        channel_name: found.channel_name || "",
        channel_handle: found.channel_handle || "",
        subtitle: found.subtitle || "",
        badge_text: found.badge_text || cfg.badge_text,
        cta_text: found.cta_text || "SUSCRÍBETE",
        accent_color: found.accent_color || "#d8ff57",
        style: found.style || "documental",
        position: found.position || "bottom_safe",
        timing: found.timing || "intro_outro",
        start_sec: found.start_sec ?? 1.5,
        duration_sec: found.duration_sec ?? 6.0,
        logo_filename: found.logo_filename || "",
        logo_preview_url: found.logo_filename ? `/api/youtube/shorts/lower-thirds/logos/${encodeURIComponent(found.logo_filename)}` : "",
        show_subscribe_pill: found.show_subscribe_pill !== false,
      };
      syncInputsFromConfig();
      saveConfig();
      setStatus(`Perfil "${found.name}" cargado.`);
    });

    panel.querySelector("#lt-save-profile").addEventListener("click", async () => {
      const defaultName = cfg.channel_name || "Mi Canal";
      const name = window.prompt("Nombre para guardar este perfil de canal:", defaultName);
      if (!name || !name.trim()) return;
      const payload = { ...buildPayload(), id: cfg.profile_id || "", name: name.trim() };
      try {
        setStatus("Guardando perfil…");
        const res = await apiJson("/api/youtube/shorts/lower-thirds/profiles", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        profiles = res.profiles || profiles;
        cfg.profile_id = res.profile?.id || cfg.profile_id;
        localStorage.setItem(LOCAL_PROFILES_KEY, JSON.stringify(profiles));
        renderProfileSelect();
        saveConfig();
        setStatus(`Perfil "${name.trim()}" guardado.`);
      } catch {
        // Local fallback until backend restarts
        const localId = cfg.profile_id || "local_" + Date.now();
        const entry = { ...payload, id: localId };
        profiles = [entry, ...profiles.filter((p) => p.id !== localId)];
        cfg.profile_id = localId;
        localStorage.setItem(LOCAL_PROFILES_KEY, JSON.stringify(profiles));
        renderProfileSelect();
        saveConfig();
        setStatus("Guardado en navegador (se sincronizará al reiniciar FeymanField).", false);
      }
    });

    panel.querySelector("#lt-del-profile").addEventListener("click", async () => {
      const sel = document.getElementById("lt-profile-select");
      const pid = sel?.value;
      if (!pid) return;
      if (!window.confirm("¿Eliminar este perfil de canal guardado?")) return;
      try {
        const res = await apiJson(`/api/youtube/shorts/lower-thirds/profiles/${encodeURIComponent(pid)}/delete`, {
          method: "POST",
          body: "{}",
        });
        profiles = res.profiles || profiles.filter((p) => p.id !== pid);
      } catch {
        profiles = profiles.filter((p) => p.id !== pid);
      }
      cfg.profile_id = "";
      localStorage.setItem(LOCAL_PROFILES_KEY, JSON.stringify(profiles));
      renderProfileSelect();
      saveConfig();
      setStatus("Perfil eliminado.");
    });

    // Apply Lower Third to already-completed current Short (CPU only!)
    const applyBtn = panel.querySelector("#lt-apply-current");
    applyBtn.addEventListener("click", async () => {
      if (!cfg.enabled) {
        cfg.enabled = true;
        syncInputsFromConfig();
        saveConfig();
      }
      applyBtn.disabled = true;
      setStatus("Renderizando Lower Third animado en CPU (0% GPU)…");
      try {
        let opId = localStorage.getItem("feymanfield-short-video-operation") || "";
        if (!opId) {
          const active = await apiJson("/api/youtube/shorts/video/active");
          opId = active?.id || "";
        }
        if (!opId) {
          throw new Error("No hay ningún Short terminado activo todavía.");
        }
        const res = await apiJson(`/api/youtube/shorts/video/${encodeURIComponent(opId)}/apply-lower-third`, {
          method: "POST",
          body: JSON.stringify({ lower_third: buildPayload() }),
        });
        if (res.output_url) {
          const vid = document.getElementById("short-final-video");
          if (vid) {
            vid.src = res.output_url;
            vid.load();
          }
          const dl = document.getElementById("short-final-download");
          if (dl) dl.href = res.output_url;
        }
        setStatus("✅ ¡Lower Third aplicado al Short final! Recarga o reproduce abajo.");
      } catch (err) {
        setStatus(err.message || "No se pudo aplicar (requiere reiniciar FeymanField cuando termine el render).", true);
      } finally {
        applyBtn.disabled = false;
      }
    });

    syncInputsFromConfig();
    loadProfilesFromServer();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", buildPanelDom);
  } else {
    buildPanelDom();
  }
})();
