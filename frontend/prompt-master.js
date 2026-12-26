(() => {
  const root = document.querySelector("#view-prompt-master");
  if (!root || root.dataset.pmInit === "1") return;
  root.dataset.pmInit = "1";

  const HISTORY_KEY = "feymanfield_prompt_master_history_v1";
  const FAV_KEY = "feymanfield_prompt_master_favs_v1";
  const AGE_KEY = "feymanfield_producer_age18_confirmed";

  const TRIGGER_CHIPS = [
    { label: "inline-skin-lora, detailed skin texture", isNew: true },
    { label: "visible skin pores, fine vellus hair, natural subsurface scattering" },
    { label: "candid smartphone snapshot, authentic unretouched photography" },
    { label: "shot on 35mm Kodak Portra 400, subtle organic film grain" },
    { label: "motivated soft window daylight, shallow depth of field, creamy bokeh" },
    { label: "dramatic chiaroscuro lighting, rich shadow detail" },
    { label: "smooth slow dolly-in camera motion, natural breathing and micro-expressions" },
  ];

  root.innerHTML = `
    <div class="pm-header">
      <div>
        <p class="eyebrow">FEYMANFIELD · ESTUDIO DE PROMPTS</p>
        <h2>🎬 Prompt Master</h2>
        <p class="muted">Laboratorio cinematográfico para redactar, potenciar, comparar (A/B) y copiar prompts de Imagen y Video sin consumir VRAM de GPU.</p>
      </div>
      <span class="pm-engine-pill">● Dolphin 3.0 8B · CPU (0 VRAM)</span>
    </div>

    <div class="pm-grid">
      <section class="pm-card" id="pm-editor-card">
        <div class="pm-bar-row">
          <div class="pm-seg-group" role="group" aria-label="Formato de generación">
            <button type="button" class="pm-seg-btn active" data-pm-kind="image">🖼️ Imagen</button>
            <button type="button" class="pm-seg-btn" data-pm-kind="video">🎥 Video</button>
          </div>
          <div class="pm-seg-group" role="group" aria-label="Nivel de contenido">
            <button type="button" class="pm-seg-btn active" data-pm-safety="sfw">🎬 SFW</button>
            <button type="button" class="pm-seg-btn nsfw" data-pm-safety="nsfw">🔞 NSFW (+18)</button>
          </div>
        </div>

        <div class="pm-age-banner hidden" id="pm-age-warning" role="alert">
          <span>⚠️</span>
          <div>
            <b>Advertencia de mayoría de edad (+18):</b> El modo NSFW está destinado exclusivamente a adultos mayores de 18 años con escenas adultas y consensuadas.
            <br>
            <label class="pm-age-check">
              <input type="checkbox" id="pm-age-confirm">
              <span>Confirmo que soy mayor de 18 años (+18)</span>
            </label>
          </div>
        </div>

        <div>
          <div class="pm-label-row">
            <span>Tu idea o prompt base</span>
            <span id="pm-in-count">0 palabras · 0 caracteres</span>
          </div>
          <textarea id="pm-input" class="pm-textarea" placeholder="Escribe una idea breve o pega un prompt para potenciarlo al estilo de un productor cinematográfico..."></textarea>
        </div>

        <div class="pm-controls-grid">
          <label class="pm-field">
            <span>Modelo objetivo</span>
            <select id="pm-target">
              <option value="Universal" selected>Universal (Imagen / Video)</option>
              <option value="Krea 2 (lenguaje natural descriptivo, sin lista de tags)">Krea 2 (lenguaje natural)</option>
              <option value="MOSS Image (fotorealismo y composición limpia)">MOSS Image</option>
              <option value="Flux / Qwen Image (alta fidelidad visual)">Flux / Qwen Image</option>
              <option value="LTX-2.3 / LTX-2.5 Video (continuidad temporal y acción)">LTX-2.3 / 2.5 Video</option>
              <option value="MiniMax H3 Video (cinematografía fluida)">MiniMax H3 Video</option>
            </select>
          </label>
          <label class="pm-field">
            <span>Estilo cinematográfico</span>
            <select id="pm-style">
              <option value="Auto" selected>Automático (Productor Cinematográfico)</option>
              <option value="Cine 35mm estilo A24, naturalista y atmosférico">Cine 35mm A24</option>
              <option value="Fotografía editorial cruda sin retoque, textura real de piel">Fotografía Editorial Raw</option>
              <option value="Smartphone candid snapshot, luz ambiental real y espontánea">Smartphone Candid / Snapshot</option>
              <option value="Cine noir, claroscuro dramático y contraste elegante">Noir / Claroscuro</option>
              <option value="Campaña comercial de lujo, óptica limpia y colorimetría premium">Comercial de Lujo</option>
              <option value="Documental realista con cámara orgánica">Documental Natural</option>
              <option value="Sci-Fi cinematográfico, atmósfera neón y lluvia">Sci-Fi / Cyberpunk</option>
            </select>
          </label>
          <label class="pm-field">
            <span>Plano y óptica</span>
            <select id="pm-lens">
              <option value="Auto" selected>Automático</option>
              <option value="Primer plano íntimo con lente 85mm f/1.4 y bokeh suave">Primer plano (85mm f/1.4)</option>
              <option value="Plano medio con lente 50mm f/1.8, perspectiva natural">Plano medio (50mm f/1.8)</option>
              <option value="Plano americano / gran angular cinematográfico 35mm">Gran angular (35mm)</option>
              <option value="Macro ultra detallado destacando poros, pestañas y textura real">Macro textura piel</option>
              <option value="Plano general amplio con profundidad atmosférica 24mm">Plano general (24mm)</option>
            </select>
          </label>
          <label class="pm-field">
            <span>Iluminación</span>
            <select id="pm-light">
              <option value="Auto" selected>Automática motivada</option>
              <option value="Hora dorada cálida y rasante al atardecer">Hora dorada natural</option>
              <option value="Luz lateral suave entrando por ventana">Luz de ventana suave</option>
              <option value="Luces de neón urbano nocturno con reflejos húmedos">Neón urbano nocturno</option>
              <option value="Iluminación de estudio Rembrandt con sombras suaves">Estudio Rembrandt</option>
              <option value="Flash directo editorial estilo revista analógica">Flash directo editorial</option>
            </select>
          </label>
          <label class="pm-field hidden" id="pm-camera-wrap">
            <span>Movimiento de cámara (Video)</span>
            <select id="pm-camera">
              <option value="Auto" selected>Automático</option>
              <option value="Dolly-in lento y continuo acercándose al sujeto">Dolly-in lento</option>
              <option value="Travelling lateral suave siguiendo el movimiento">Travelling lateral suave</option>
              <option value="Cámara en mano orgánica y sutil con sensación realista">Cámara en mano orgánica</option>
              <option value="Paneo lento revelando el escenario y la acción">Paneo lento</option>
              <option value="Plano secuencia estable con cambio de foco (rack focus)">Plano secuencia + rack focus</option>
            </select>
          </label>
          <label class="pm-field">
            <span>Idioma de salida</span>
            <select id="pm-lang">
              <option value="auto" selected>Mismo idioma de mi idea</option>
              <option value="en">Inglés (ideal para Krea 2 / Flux / LTX)</option>
              <option value="es">Español</option>
            </select>
          </label>
          <label class="pm-field">
            <span>Extensión / Detalle</span>
            <select id="pm-length">
              <option value="short">Corto y directo (~55 pal.)</option>
              <option value="medium" selected>Equilibrado (~110 pal.)</option>
              <option value="long">Cinematográfico Profundo (~190 pal.)</option>
            </select>
          </label>
        </div>

        <div class="pm-chips-wrap">
          <div class="pm-label-row"><span>Potenciadores rápidos y triggers LoRA (clic para añadir)</span></div>
          <div class="pm-chips" id="pm-chips">
            ${TRIGGER_CHIPS.map(
              (c) => `<button type="button" class="pm-chip" data-pm-chip="${c.label.replace(/"/g, "&quot;")}">${c.isNew ? '<span class="lora-new-badge">NEW</span>' : ""}+ ${c.label}</button>`
            ).join("")}
          </div>
        </div>

        <div class="pm-actions-row">
          <button type="button" class="pm-btn-primary" id="pm-enhance-btn">✨ Mejorar Prompt (Productor Cinematográfico)</button>
          <button type="button" class="pm-btn" id="pm-variation-btn">🎲 Variación A/B</button>
          <button type="button" class="pm-btn" id="pm-clear-btn">🧹 Limpiar</button>
        </div>
        <div class="pm-status" id="pm-status">Listo en CPU con Dolphin 3.0 8B (0 VRAM).</div>
      </section>

      <section class="pm-card">
        <div class="pm-label-row">
          <span>Prompt mejorado listo para usar</span>
          <span id="pm-out-count">0 palabras · 0 caracteres</span>
        </div>
        <textarea id="pm-output" class="pm-textarea pm-output" placeholder="Aquí aparecerá tu prompt mejorado. Puedes editarlo manualmente, copiarlo, guardarlo en favoritos o enviarlo directo a Crear..."></textarea>

        <div class="pm-actions-row">
          <button type="button" class="pm-btn-primary" id="pm-copy-btn">📋 Copiar Prompt</button>
          <button type="button" class="pm-btn pm-btn-accent" id="pm-send-create-btn">🚀 Enviar a Crear</button>
          <button type="button" class="pm-btn" id="pm-refine-btn">🔄 Usar como base</button>
          <button type="button" class="pm-btn" id="pm-fav-btn">⭐ Guardar favorito</button>
        </div>

        <div class="pm-label-row" style="margin-top:4px;">
          <span>Consejo de uso</span>
        </div>
        <small class="muted" style="line-height:1.5;">
          • Para <b>Krea 2</b> y <b>MOSS Image</b>, usa <b>Idioma: Inglés</b> y lenguaje descriptivo natural (evita listas de tags sueltos).<br>
          • Usa <b>🎲 Variación A/B</b> para generar distintas interpretaciones cinematográficas de la misma idea y compararlas abajo en el historial.
        </small>
      </section>
    </div>

    <section class="pm-history-card">
      <div class="pm-bar-row">
        <div class="pm-seg-group" role="tablist">
          <button type="button" class="pm-seg-btn active" data-pm-tab="history">🧪 Pruebas recientes (<span id="pm-hist-count">0</span>)</button>
          <button type="button" class="pm-seg-btn" data-pm-tab="favs">⭐ Favoritos (<span id="pm-fav-count">0</span>)</button>
        </div>
        <button type="button" class="pm-btn" id="pm-clear-hist-btn">Limpiar historial</button>
      </div>
      <div class="pm-history-list" id="pm-history-list"></div>
    </section>
  `;

  let selectedKind = "image";
  let selectedSafety = "sfw";
  let activeTab = "history";

  const editorCard = root.querySelector("#pm-editor-card");
  const inputEl = root.querySelector("#pm-input");
  const outputEl = root.querySelector("#pm-output");
  const inCount = root.querySelector("#pm-in-count");
  const outCount = root.querySelector("#pm-out-count");
  const statusEl = root.querySelector("#pm-status");
  const warningEl = root.querySelector("#pm-age-warning");
  const ageConfirmEl = root.querySelector("#pm-age-confirm");
  const cameraWrap = root.querySelector("#pm-camera-wrap");
  const enhanceBtn = root.querySelector("#pm-enhance-btn");
  const variationBtn = root.querySelector("#pm-variation-btn");
  const historyList = root.querySelector("#pm-history-list");

  const countStats = (txt) => {
    const s = String(txt || "").trim();
    const words = s ? s.split(/\s+/).length : 0;
    return `${words} palabras · ${s.length} caracteres`;
  };
  const refreshCounts = () => {
    inCount.textContent = countStats(inputEl.value);
    outCount.textContent = countStats(outputEl.value);
  };
  inputEl.addEventListener("input", refreshCounts);
  outputEl.addEventListener("input", refreshCounts);

  if (sessionStorage.getItem(AGE_KEY) === "1") ageConfirmEl.checked = true;
  ageConfirmEl.addEventListener("change", () => {
    sessionStorage.setItem(AGE_KEY, ageConfirmEl.checked ? "1" : "0");
  });

  const syncModeUI = () => {
    root.querySelectorAll("[data-pm-kind]").forEach((b) => b.classList.toggle("active", b.dataset.pmKind === selectedKind));
    root.querySelectorAll("[data-pm-safety]").forEach((b) => b.classList.toggle("active", b.dataset.pmSafety === selectedSafety));
    cameraWrap.classList.toggle("hidden", selectedKind !== "video");
    warningEl.classList.toggle("hidden", selectedSafety !== "nsfw");
    editorCard.classList.toggle("is-nsfw", selectedSafety === "nsfw");
  };

  root.querySelectorAll("[data-pm-kind]").forEach((btn) =>
    btn.addEventListener("click", () => {
      selectedKind = btn.dataset.pmKind === "video" ? "video" : "image";
      syncModeUI();
    })
  );
  root.querySelectorAll("[data-pm-safety]").forEach((btn) =>
    btn.addEventListener("click", () => {
      selectedSafety = btn.dataset.pmSafety === "nsfw" ? "nsfw" : "sfw";
      syncModeUI();
    })
  );
  root.querySelectorAll("[data-pm-chip]").forEach((chip) =>
    chip.addEventListener("click", () => {
      const text = (chip.dataset.pmChip || "").trim();
      const cur = inputEl.value.trim();
      if (text && cur.toLowerCase().includes(text.toLowerCase())) {
        window.toast?.("Ese potenciador ya está incluido en tu prompt.");
        inputEl.focus();
        return;
      }
      inputEl.value = cur ? `${cur}, ${text}` : text;
      refreshCounts();
      inputEl.focus();
    })
  );

  const loadList = (key) => {
    try {
      const arr = JSON.parse(localStorage.getItem(key) || "[]");
      return Array.isArray(arr) ? arr : [];
    } catch {
      return [];
    }
  };
  const saveList = (key, arr) => localStorage.setItem(key, JSON.stringify(arr.slice(0, 40)));

  const copyText = async (txt) => {
    if (!txt.trim()) {
      window.toast?.("No hay prompt para copiar.");
      return;
    }
    try {
      await navigator.clipboard.writeText(txt);
      window.toast?.("Prompt copiado al portapapeles ✅");
    } catch {
      const tmp = document.createElement("textarea");
      tmp.value = txt;
      document.body.appendChild(tmp);
      tmp.select();
      document.execCommand("copy");
      tmp.remove();
      window.toast?.("Prompt copiado al portapapeles ✅");
    }
  };

  const sendToCreate = (txt, kind) => {
    const clean = String(txt || "").trim();
    if (!clean) {
      window.toast?.("Primero genera o escribe un prompt.");
      return;
    }
    const createNav = document.querySelector('.sidebar nav button[data-view="create"]');
    createNav?.click();
    setTimeout(() => {
      const tab = document.querySelector(`.mode-tab[data-mode-category="${kind === "video" ? "video" : "image"}"]`);
      tab?.click();
      const mainPrompt = document.querySelector("#prompt");
      if (mainPrompt) {
        mainPrompt.value = clean;
        mainPrompt.dispatchEvent(new Event("input", { bubbles: true }));
        mainPrompt.focus();
      }
      window.toast?.(`Prompt enviado a Crear (${kind === "video" ? "Video" : "Imagen"}) 🚀`);
    }, 60);
  };

  const esc = (s) =>
    String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  const renderHistory = () => {
    const hist = loadList(HISTORY_KEY);
    const favs = loadList(FAV_KEY);
    root.querySelector("#pm-hist-count").textContent = String(hist.length);
    root.querySelector("#pm-fav-count").textContent = String(favs.length);
    root.querySelectorAll("[data-pm-tab]").forEach((b) => b.classList.toggle("active", b.dataset.pmTab === activeTab));
    const items = activeTab === "favs" ? favs : hist;
    if (!items.length) {
      historyList.innerHTML = `<small class="muted">${activeTab === "favs" ? "Todavía no tienes prompts guardados en favoritos." : "Aquí aparecerán tus pruebas y variaciones A/B para comparar y copiar."}</small>`;
      return;
    }
    historyList.innerHTML = items
      .map(
        (it, idx) => `
        <article class="pm-history-item">
          <div class="pm-history-meta">
            <div>
              <span class="pm-tag ${it.kind === "video" ? "video" : ""}">${it.kind === "video" ? "VIDEO" : "IMAGEN"}</span>
              <span class="pm-tag ${it.safety === "nsfw" ? "nsfw" : ""}">${it.safety === "nsfw" ? "NSFW +18" : "SFW"}</span>
              ${it.variation ? '<span class="pm-tag">A/B</span>' : ""}
            </div>
            <span>${esc(it.at || "")}</span>
          </div>
          <div class="pm-history-text">${esc(it.prompt)}</div>
          <div class="pm-history-actions">
            <button type="button" data-pm-act="copy" data-idx="${idx}">📋 Copiar</button>
            <button type="button" data-pm-act="load" data-idx="${idx}">↩ Cargar</button>
            <button type="button" data-pm-act="send" data-idx="${idx}">🚀 Crear</button>
            ${activeTab === "history" ? `<button type="button" data-pm-act="fav" data-idx="${idx}">⭐</button>` : ""}
            <button type="button" data-pm-act="del" data-idx="${idx}">🗑️</button>
          </div>
        </article>`
      )
      .join("");

    historyList.querySelectorAll("[data-pm-act]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.idx);
        const key = activeTab === "favs" ? FAV_KEY : HISTORY_KEY;
        const arr = loadList(key);
        const it = arr[idx];
        if (!it) return;
        const act = btn.dataset.pmAct;
        if (act === "copy") copyText(it.prompt);
        else if (act === "load") {
          outputEl.value = it.prompt;
          if (it.source) inputEl.value = it.source;
          selectedKind = it.kind || "image";
          selectedSafety = it.safety || "sfw";
          syncModeUI();
          refreshCounts();
          window.toast?.("Prompt cargado en el editor.");
        } else if (act === "send") {
          sendToCreate(it.prompt, it.kind || "image");
        } else if (act === "fav") {
          const f = loadList(FAV_KEY);
          if (!f.some((x) => x.prompt === it.prompt)) {
            f.unshift(it);
            saveList(FAV_KEY, f);
            renderHistory();
            window.toast?.("Guardado en Favoritos ⭐");
          }
        } else if (act === "del") {
          arr.splice(idx, 1);
          saveList(key, arr);
          renderHistory();
        }
      })
    );
  };

  root.querySelectorAll("[data-pm-tab]").forEach((btn) =>
    btn.addEventListener("click", () => {
      activeTab = btn.dataset.pmTab === "favs" ? "favs" : "history";
      renderHistory();
    })
  );
  root.querySelector("#pm-clear-hist-btn").addEventListener("click", () => {
    const key = activeTab === "favs" ? FAV_KEY : HISTORY_KEY;
    saveList(key, []);
    renderHistory();
  });

  const runEnhance = async (isVariation) => {
    const source = inputEl.value.trim();
    if (!source) {
      window.toast?.("Escribe primero tu idea o prompt base.");
      inputEl.focus();
      return;
    }
    if (selectedSafety === "nsfw" && !ageConfirmEl.checked) {
      statusEl.textContent = "Confirma primero la casilla de mayoría de edad (+18) para usar el modo NSFW.";
      window.toast?.("Debes confirmar que eres mayor de 18 años (+18) para usar el modo NSFW.");
      ageConfirmEl.focus();
      return;
    }
    const opts = {
      target: root.querySelector("#pm-target").value,
      style: root.querySelector("#pm-style").value,
      lens: root.querySelector("#pm-lens").value,
      light: root.querySelector("#pm-light").value,
      camera: root.querySelector("#pm-camera").value,
      lang: root.querySelector("#pm-lang").value,
      length: root.querySelector("#pm-length").value,
      variation: Boolean(isVariation),
    };
    enhanceBtn.disabled = true;
    variationBtn.disabled = true;
    statusEl.textContent = `Productor Cinematográfico (${selectedKind === "video" ? "Video" : "Imagen"} · ${selectedSafety === "nsfw" ? "NSFW +18" : "SFW"}${isVariation ? " · Variación A/B" : ""}) trabajando en CPU…`;
    try {
      const tagged = `[[FEYMAN_PRODUCER:${selectedKind}:${selectedSafety}|${JSON.stringify(opts)}]]\n${source}`;
      const res = await window.api("/api/prompt-enhance-xxx", {
        method: "POST",
        body: JSON.stringify({ prompt: tagged }),
      });
      const result = String(res.prompt || "").trim();
      outputEl.value = result;
      refreshCounts();
      statusEl.textContent = `Listo con ${res.model || "Dolphin 3.0 8B · CPU"} (${countStats(result)}).`;
      const hist = loadList(HISTORY_KEY);
      hist.unshift({
        source,
        prompt: result,
        kind: selectedKind,
        safety: selectedSafety,
        variation: Boolean(isVariation),
        at: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      });
      saveList(HISTORY_KEY, hist);
      activeTab = "history";
      renderHistory();
    } catch (err) {
      statusEl.textContent = err.message || "No se pudo mejorar el prompt.";
      window.toast?.(statusEl.textContent);
    } finally {
      enhanceBtn.disabled = false;
      variationBtn.disabled = false;
    }
  };

  enhanceBtn.addEventListener("click", () => runEnhance(false));
  variationBtn.addEventListener("click", () => runEnhance(true));
  root.querySelector("#pm-clear-btn").addEventListener("click", () => {
    inputEl.value = "";
    outputEl.value = "";
    refreshCounts();
    statusEl.textContent = "Listo en CPU con Qwen3.5 0.8B Heretic.";
  });
  root.querySelector("#pm-copy-btn").addEventListener("click", () => copyText(outputEl.value));
  root.querySelector("#pm-send-create-btn").addEventListener("click", () => sendToCreate(outputEl.value, selectedKind));
  root.querySelector("#pm-refine-btn").addEventListener("click", () => {
    if (!outputEl.value.trim()) return;
    inputEl.value = outputEl.value.trim();
    refreshCounts();
    window.toast?.("Resultado movido a tu idea base para seguir puliéndolo 🔄");
  });
  root.querySelector("#pm-fav-btn").addEventListener("click", () => {
    const txt = outputEl.value.trim();
    if (!txt) {
      window.toast?.("Primero genera un prompt para guardarlo.");
      return;
    }
    const favs = loadList(FAV_KEY);
    if (!favs.some((x) => x.prompt === txt)) {
      favs.unshift({
        source: inputEl.value.trim(),
        prompt: txt,
        kind: selectedKind,
        safety: selectedSafety,
        variation: false,
        at: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      });
      saveList(FAV_KEY, favs);
      renderHistory();
      window.toast?.("Prompt guardado en Favoritos ⭐");
    } else {
      window.toast?.("Ese prompt ya está en Favoritos.");
    }
  });

  syncModeUI();
  refreshCounts();
  renderHistory();
})();
