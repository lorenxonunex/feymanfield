(() => {
  const host = document.querySelector("#h3-identity-body");
  if (!host) return;

  const PREFS_KEY = "feymanfield_h3_identity_prefs_v1";
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function showToast(msg) {
    if (typeof window.toast === "function") {
      window.toast(msg);
      return;
    }
    const el = document.querySelector("#toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    setTimeout(() => el.classList.remove("show"), 2600);
  }

  function loadPrefs() {
    try {
      const parsed = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}");
      return parsed && typeof parsed === "object" ? parsed : {};
    } catch (_) {
      return {};
    }
  }

  function savePrefs(next) {
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify(next));
    } catch (_) {}
  }

  let state = {
    profiles: [],
    status: null,
    selectedProfileId: "",
    editingProfileId: "",
    prefs: loadPrefs(),
    managedLoras: new Set(),
  };

  function getActiveModelContext() {
    const modelId = document.querySelector("#model")?.value || "";
    const model = (typeof models !== "undefined" && Array.isArray(models))
      ? models.find((m) => m.id === modelId)
      : null;
    const mtype = String(model?.maestro_model_type || "");
    const mode = typeof selectedMode !== "undefined" ? String(selectedMode || "") : "";
    return {
      model,
      modelType: mtype,
      isH3: mtype.startsWith("minimax_h3"),
      supportsOmni: Boolean(model?.omni_reference),
      mode,
    };
  }

  function getLoraPref(key, item) {
    const p = (state.prefs.loras && state.prefs.loras[key]) || {};
    return {
      enabled: Boolean(p.enabled), // off by default
      file: p.file || item.selected_file || item.default_file,
      strength: Number.isFinite(Number(p.strength)) ? Number(p.strength) : item.default_strength,
    };
  }

  function setLoraPref(key, patch) {
    state.prefs.loras = state.prefs.loras || {};
    state.prefs.loras[key] = { ...(state.prefs.loras[key] || {}), ...patch };
    savePrefs(state.prefs);
    syncManagedLoras();
    renderCompatBanner();
  }

  function checkLoraCompat(item, ctx) {
    if (!ctx.isH3) {
      return { ok: false, reason: "Selecciona un modelo MiniMax H3 para activar esta LoRA." };
    }
    if (item.requires_omni && !ctx.supportsOmni) {
      return { ok: false, reason: "Requiere H3 Omni / Singularity References (el checkpoint actual no admite referencias)." };
    }
    if (!item.installed) {
      return { ok: false, reason: "Archivo .safetensors no encontrado en la carpeta de LoRAs H3." };
    }
    return { ok: true, reason: "" };
  }

  function syncManagedLoras() {
    if (typeof selectedLoras === "undefined" || !(selectedLoras instanceof Map)) return;
    // Remove previously injected H3 identity LoRAs so turning them off restores exact baseline
    for (const oldFile of state.managedLoras) {
      selectedLoras.delete(oldFile);
    }
    state.managedLoras.clear();

    const ctx = getActiveModelContext();
    if (!ctx.isH3 || !state.status) return;

    const curated = state.status.curated_loras || [];
    for (const item of curated) {
      const pref = getLoraPref(item.key, item);
      if (!pref.enabled) continue;
      const compat = checkLoraCompat(item, ctx);
      if (!compat.ok || !pref.file) continue;
      selectedLoras.set(pref.file, pref.strength);
      state.managedLoras.add(pref.file);
    }

    // Optional custom adapter from active character profile
    const useCharAdapter = Boolean(state.prefs.useCharAdapter);
    if (useCharAdapter && state.selectedProfileId) {
      const prof = state.profiles.find((p) => p.id === state.selectedProfileId);
      if (prof && prof.adapter_file && prof.adapter_installed) {
        const w = Number.isFinite(Number(state.prefs.charAdapterStrength)) ? Number(state.prefs.charAdapterStrength) : 0.8;
        selectedLoras.set(prof.adapter_file, w);
        state.managedLoras.add(prof.adapter_file);
      }
    }
  }

  function renderCompatBanner() {
    const banner = host.querySelector("#h3-id-compat-banner");
    if (!banner) return;
    const ctx = getActiveModelContext();
    if (!ctx.isH3) {
      banner.className = "h3-id-banner warn";
      banner.textContent = "Modelo actual no es MiniMax H3. Selecciona H3 Fused 4-Step, H3 Singularity o H3 Omni para usar estas herramientas.";
      return;
    }
    if (ctx.supportsOmni) {
      banner.className = "h3-id-banner ok";
      banner.textContent = `Compatible con ${ctx.model?.name || ctx.modelType} (Referencias H3 Omni + todas las LoRAs H3 activables).`;
    } else {
      banner.className = "h3-id-banner info";
      banner.textContent = `${ctx.model?.name || ctx.modelType}: compatible con Realism People LoRA. Para Character Swap / CrossView Warp elige H3 Omni o Singularity References.`;
    }
  }

  function renderUI() {
    const curated = state.status?.curated_loras || [];
    const allInstalled = state.status?.installed_h3_loras || [];
    const ctx = getActiveModelContext();
    const prof = state.profiles.find((p) => p.id === state.selectedProfileId) || null;

    const loraRows = curated.map((item) => {
      const pref = getLoraPref(item.key, item);
      const compat = checkLoraCompat(item, ctx);
      const fileOpts = (allInstalled.length ? allInstalled : [item.default_file])
        .map((f) => `<option value="${esc(f)}" ${f === pref.file ? "selected" : ""}>${esc(f)}</option>`)
        .join("");
      const badge = item.installed
        ? `<span class="h3-id-pill ok">Instalada</span>`
        : `<span class="h3-id-pill err">Falta archivo</span>`;
      return `
        <div class="h3-id-lora-card" data-lora-key="${esc(item.key)}" title="${esc(item.tooltip)}">
          <div class="h3-id-lora-head">
            <label class="h3-id-switch">
              <input type="checkbox" data-h3-lora-toggle="${esc(item.key)}" ${pref.enabled ? "checked" : ""} ${!item.installed ? "disabled" : ""}>
              <b>${esc(item.name)}</b>
            </label>
            ${badge}
          </div>
          <small class="h3-id-tip">${esc(item.tooltip)}</small>
          <div class="h3-id-lora-controls ${pref.enabled ? "" : "hidden"}" data-h3-lora-body="${esc(item.key)}">
            <select data-h3-lora-file="${esc(item.key)}" aria-label="Archivo LoRA">${fileOpts}</select>
            <div class="h3-id-range-row">
              <span>Intensidad</span>
              <input type="range" min="${item.min_strength}" max="${item.max_strength}" step="0.05" value="${pref.strength}" data-h3-lora-strength="${esc(item.key)}">
              <b data-h3-lora-val="${esc(item.key)}">${pref.strength.toFixed(2)}</b>
            </div>
            ${!compat.ok ? `<small class="h3-id-warn">${esc(compat.reason)}</small>` : ""}
          </div>
        </div>
      `;
    }).join("");

    const profileOpts = [
      `<option value="">— Sin personaje seleccionado —</option>`,
      ...state.profiles.map((p) => `<option value="${esc(p.id)}" ${p.id === state.selectedProfileId ? "selected" : ""}>${esc(p.name)}</option>`),
    ].join("");

    const slotMeta = [
      ["main", "Principal"],
      ["front", "Frente"],
      ["profile", "Perfil"],
      ["three_quarter", "3/4"],
      ["expression", "Expresiones"],
    ];

    const profileDetail = prof ? `
      <div class="h3-id-profile-detail">
        <div class="h3-id-profile-top">
          ${prof.thumbnail_url ? `<img class="h3-id-thumb" src="${esc(prof.thumbnail_url)}" alt="${esc(prof.name)}">` : `<div class="h3-id-thumb empty">👤</div>`}
          <div class="h3-id-profile-meta">
            <strong>${esc(prof.name)}</strong>
            <small>${esc(prof.notes || "Sin notas")}</small>
            <div class="h3-id-profile-btns">
              <button type="button" id="h3-id-apply-char" class="h3-id-btn-accent" title="Carga las fotografías de este personaje en las referencias H3">Aplicar al video ↗</button>
              <button type="button" id="h3-id-edit-char" class="h3-id-btn-sec">Editar</button>
              <button type="button" id="h3-id-del-char" class="h3-id-btn-danger">Eliminar</button>
            </div>
          </div>
        </div>
        <div class="h3-id-slots">
          ${slotMeta.map(([slot, label]) => {
            const imgs = (prof.photos && prof.photos[slot]) || [];
            return `
              <div class="h3-id-slot">
                <div class="h3-id-slot-head">
                  <span>${label} (${imgs.length})</span>
                  <label class="h3-id-upload-link">+ Subir<input type="file" accept="image/*" data-h3-slot-upload="${slot}" hidden></label>
                </div>
                <div class="h3-id-slot-thumbs">
                  ${imgs.map((im) => `<img src="${esc(im.url)}" alt="${esc(im.name)}" title="${esc(im.name)}">`).join("") || `<small class="muted">Sin fotos</small>`}
                </div>
              </div>
            `;
          }).join("")}
        </div>
        <div class="h3-id-adapter-row">
          <label class="h3-id-switch" title="Aplica el adaptador .safetensors guardado en este personaje">
            <input type="checkbox" id="h3-id-use-adapter" ${state.prefs.useCharAdapter ? "checked" : ""} ${prof.adapter_installed ? "" : "disabled"}>
            <span>Adaptador personalizado: <b>${esc(prof.adapter_file || "Ninguno")}</b></span>
          </label>
          <label class="h3-id-upload-link">+ .safetensors<input type="file" accept=".safetensors" data-h3-slot-upload="adapter" hidden></label>
        </div>
      </div>
    ` : "";

    host.innerHTML = `
      <div id="h3-id-compat-banner" class="h3-id-banner info">Comprobando compatibilidad…</div>

      <div class="h3-id-subhead">Biblioteca de personajes (H3)</div>
      <div class="h3-id-profile-bar">
        <select id="h3-id-profile-select" aria-label="Personaje guardado">${profileOpts}</select>
        <button type="button" id="h3-id-new-char" class="h3-id-btn-sec">+ Nuevo</button>
      </div>
      <div id="h3-id-editor" class="h3-id-editor hidden">
        <input type="text" id="h3-id-name-input" maxlength="80" placeholder="Nombre del personaje (ej. Sofía)">
        <input type="text" id="h3-id-notes-input" maxlength="300" placeholder="Notas / estilo preferido (opcional)">
        <div class="h3-id-editor-actions">
          <button type="button" id="h3-id-save-char" class="h3-id-btn-accent">Guardar perfil</button>
          <button type="button" id="h3-id-cancel-edit" class="h3-id-btn-sec">Cancelar</button>
        </div>
      </div>
      ${profileDetail}

      <div class="h3-id-subhead">LoRAs de identidad y consistencia (H3)</div>
      <div class="h3-id-lora-list">${loraRows}</div>

      <div class="h3-id-subhead">Nodos exclusivos de ComfyUI (estado)</div>
      <div class="h3-id-comfy-note">
        <small><b>H3RefMods</b> y <b>H3 FaceRefine</b> son nodos exclusivos de ComfyUI y no se ejecutan dentro de Feyman Engine nativo. En FeymanField usa la <b>Biblioteca de personajes + H3 Omni References</b> y las <b>3 LoRAs H3</b> de arriba.</small>
      </div>
    `;

    renderCompatBanner();
    bindEvents();
    syncManagedLoras();
  }

  function bindEvents() {
    host.querySelector("#h3-id-profile-select")?.addEventListener("change", (e) => {
      state.selectedProfileId = e.target.value || "";
      state.prefs.selectedProfileId = state.selectedProfileId;
      savePrefs(state.prefs);
      renderUI();
    });

    host.querySelector("#h3-id-new-char")?.addEventListener("click", () => {
      state.editingProfileId = "";
      const ed = host.querySelector("#h3-id-editor");
      ed?.classList.remove("hidden");
      const n = host.querySelector("#h3-id-name-input");
      const nt = host.querySelector("#h3-id-notes-input");
      if (n) { n.value = ""; n.focus(); }
      if (nt) nt.value = "";
    });

    host.querySelector("#h3-id-edit-char")?.addEventListener("click", () => {
      const prof = state.profiles.find((p) => p.id === state.selectedProfileId);
      if (!prof) return;
      state.editingProfileId = prof.id;
      const ed = host.querySelector("#h3-id-editor");
      ed?.classList.remove("hidden");
      const n = host.querySelector("#h3-id-name-input");
      const nt = host.querySelector("#h3-id-notes-input");
      if (n) { n.value = prof.name || ""; n.focus(); }
      if (nt) nt.value = prof.notes || "";
    });

    host.querySelector("#h3-id-cancel-edit")?.addEventListener("click", () => {
      host.querySelector("#h3-id-editor")?.classList.add("hidden");
    });

    host.querySelector("#h3-id-save-char")?.addEventListener("click", async () => {
      const name = host.querySelector("#h3-id-name-input")?.value.trim() || "";
      const notes = host.querySelector("#h3-id-notes-input")?.value.trim() || "";
      if (!name) { showToast("Escribe un nombre para el personaje."); return; }
      try {
        const res = await fetch("/api/h3/identities", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: state.editingProfileId || "", name, notes }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "No se pudo guardar el perfil.");
        state.selectedProfileId = data.profile.id;
        state.prefs.selectedProfileId = state.selectedProfileId;
        savePrefs(state.prefs);
        await refresh();
        showToast(`Personaje "${data.profile.name}" guardado.`);
      } catch (err) {
        showToast(err.message || "Error al guardar personaje.");
      }
    });

    host.querySelector("#h3-id-del-char")?.addEventListener("click", async () => {
      if (!state.selectedProfileId) return;
      try {
        const res = await fetch(`/api/h3/identities/${encodeURIComponent(state.selectedProfileId)}/delete`, {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: "{}",
        });
        if (!res.ok) throw new Error("No se pudo eliminar el personaje.");
        state.selectedProfileId = "";
        state.prefs.selectedProfileId = "";
        savePrefs(state.prefs);
        await refresh();
        showToast("Personaje eliminado.");
      } catch (err) {
        showToast(err.message);
      }
    });

    host.querySelectorAll("input[data-h3-slot-upload]").forEach((inp) => {
      inp.addEventListener("change", async () => {
        const file = inp.files?.[0];
        if (!file || !state.selectedProfileId) return;
        const slot = inp.dataset.h3SlotUpload;
        const form = new FormData();
        form.append("slot", slot);
        form.append("file", file);
        showToast(`Subiendo ${file.name}…`);
        try {
          const res = await fetch(`/api/h3/identities/${encodeURIComponent(state.selectedProfileId)}/upload?slot=${encodeURIComponent(slot)}`, {
            method: "POST",
            credentials: "same-origin",
            body: form,
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || "No se pudo subir el archivo.");
          await refresh();
          showToast(`${file.name} guardado en el perfil.`);
        } catch (err) {
          showToast(err.message || "Error al subir archivo.");
        }
      });
    });

    host.querySelector("#h3-id-apply-char")?.addEventListener("click", () => {
      const prof = state.profiles.find((p) => p.id === state.selectedProfileId);
      if (!prof) return;
      const allPhotos = [];
      for (const slot of ["main", "front", "three_quarter", "profile", "expression"]) {
        for (const item of (prof.photos?.[slot] || [])) {
          if (item.upload_path) allPhotos.push(item);
        }
      }
      if (!allPhotos.length) {
        showToast("Sube al menos una foto al personaje primero.");
        return;
      }
      const ctx = getActiveModelContext();
      if (ctx.isH3 && ctx.supportsOmni && typeof h3ReferenceItems !== "undefined" && Array.isArray(h3ReferenceItems)) {
        const existingPaths = new Set(h3ReferenceItems.map((x) => x.path));
        let added = 0;
        for (const ph of allPhotos.slice(0, 9)) {
          if (existingPaths.has(ph.upload_path)) continue;
          h3ReferenceItems.push({ type: "image", name: `${prof.name} · ${ph.name}`, path: ph.upload_path, image_intent: "identity" });
          added++;
        }
        if (typeof renderH3References === "function") renderH3References();
        showToast(added > 0 ? `${added} foto(s) de "${prof.name}" añadidas a Referencias H3.` : `Las fotos de "${prof.name}" ya estaban cargadas.`);
      } else {
        showToast(`Personaje "${prof.name}" seleccionado. Cambia a H3 Omni / Singularity References para inyectar sus fotos automáticamente.`);
      }
    });

    host.querySelector("#h3-id-use-adapter")?.addEventListener("change", (e) => {
      state.prefs.useCharAdapter = Boolean(e.target.checked);
      savePrefs(state.prefs);
      syncManagedLoras();
    });

    host.querySelectorAll("input[data-h3-lora-toggle]").forEach((cb) => {
      cb.addEventListener("change", () => {
        const key = cb.dataset.h3LoraToggle;
        setLoraPref(key, { enabled: cb.checked });
        const body = host.querySelector(`[data-h3-lora-body="${key}"]`);
        body?.classList.toggle("hidden", !cb.checked);
      });
    });

    host.querySelectorAll("select[data-h3-lora-file]").forEach((sel) => {
      sel.addEventListener("change", () => {
        setLoraPref(sel.dataset.h3LoraFile, { file: sel.value });
      });
    });

    host.querySelectorAll("input[data-h3-lora-strength]").forEach((rng) => {
      rng.addEventListener("input", () => {
        const key = rng.dataset.h3LoraStrength;
        const val = Number(rng.value);
        const out = host.querySelector(`[data-h3-lora-val="${key}"]`);
        if (out) out.textContent = val.toFixed(2);
        setLoraPref(key, { strength: val });
      });
    });
  }

  async function refresh() {
    try {
      const res = await fetch("/api/h3/identities", { cache: "no-store", credentials: "same-origin" });
      if (!res.ok) return;
      const data = await res.json();
      state.profiles = Array.isArray(data.profiles) ? data.profiles : [];
      state.status = data.status || null;
      if (!state.selectedProfileId && state.prefs.selectedProfileId) {
        if (state.profiles.some((p) => p.id === state.prefs.selectedProfileId)) {
          state.selectedProfileId = state.prefs.selectedProfileId;
        }
      }
      renderUI();
    } catch (_) {}
  }

  document.addEventListener("feymanfield:advanced-open", refresh);
  document.addEventListener("feymanfield:models-loaded", () => {
    renderCompatBanner();
    syncManagedLoras();
  });
  document.querySelector("#model")?.addEventListener("change", () => {
    renderCompatBanner();
    syncManagedLoras();
  });
  refresh();
})();
