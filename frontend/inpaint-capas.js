/* Editor reutilizable Inpaint Capas: Hover 60fps con id_map, SAM 2 point-select,
 * color instantaneo en cliente (0 GPU) e Inpainting IA Crop & Stitch. */
(() => {
  const esc = (v) =>
    String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  async function api(url, opts = {}) {
    const res = await fetch(url, opts);
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || `Error HTTP ${res.status}`);
    return body;
  }

  class InpaintCapasEditor {
    constructor(container, opts = {}) {
      this.root = container;
      this.onSaved = opts.onSaved || (() => {});
      this.onAnimate = opts.onAnimate || null;
      this.onBack = opts.onBack || null;
      this.state = {
        history: [],
        histIdx: -1,
        layers: [],
        hoverId: 0,
        selectedLayer: null,
        customMaskCanvas: null,
        mode: "hover", // hover | point | brush
        brushSize: 28,
        drawing: false,
        lastPt: null,
        idMapCanvas: document.createElement("canvas"),
        idMapData: null,
        layerMasks: new Map(), // id -> HTMLImageElement
        baseImgEl: null,
        colorFilter: { hue: 0, sat: 100, bright: 100, tint: "#d8ff57", tintAlpha: 0 },
        busy: false,
      };
      this._renderShell();
      this.fluid = window.FeymanFluidOverlay ? new window.FeymanFluidOverlay(this._q("stage")) : null;
      this._bindEvents();
      this._startSystemMonitor();
    }

    _startSystemMonitor() {
      const updateGauge = (key, pct, subText) => {
        const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
        const deg = -90 + (clamped / 100) * 180;
        const arcLen = 125.6;
        const needle = this.root.querySelector(`[data-ic-needle="${key}"]`);
        const arc = this.root.querySelector(`[data-ic-arc="${key}"]`);
        const val = this.root.querySelector(`[data-ic-val="${key}"]`);
        if (needle) needle.style.transform = `rotate(${deg.toFixed(1)}deg)`;
        if (arc) arc.style.strokeDashoffset = (arcLen * (1 - clamped / 100)).toFixed(1);
        if (val) val.textContent = subText || `${Math.round(clamped)}%`;
      };
      const poll = async () => {
        if (!this.root.isConnected) return;
        try {
          const s = await api("/api/system");
          const vramPct = s.vram_total_gb > 0 ? (s.vram_used_gb / s.vram_total_gb) * 100 : 0;
          updateGauge("cpu", s.cpu_percent, `${Math.round(s.cpu_percent || 0)}%`);
          updateGauge("gpu", s.gpu_percent, `${Math.round(s.gpu_percent || 0)}%`);
          updateGauge("ram", s.ram_percent, `${Math.round(s.ram_percent || 0)}%`);
          updateGauge("vram", vramPct, `${Math.round(vramPct)}% (${s.vram_used_gb || 0}G)`);
        } catch {}
      };
      poll();
      this._sysTimer = setInterval(poll, 1500);
    }

    get currentUrl() {
      return this.state.history[this.state.histIdx] || "";
    }

    _renderShell() {
      this.root.innerHTML = `
        <div class="ic-wrap">
          <div class="ic-topbar">
            <div class="ic-top-left">
              ${this.onBack ? '<button type="button" class="ic-btn ic-btn-ghost" data-ic="back">← Volver</button>' : ""}
              <span class="ic-title">Inpaint Capas</span>
              <span class="ic-status" data-ic="status">Carga o selecciona una imagen para detectar objetos.</span>
            </div>
            <div class="ic-top-actions">
              <button type="button" class="ic-btn ic-btn-ghost" data-ic="undo" disabled title="Deshacer">↶ Deshacer</button>
              <button type="button" class="ic-btn ic-btn-ghost" data-ic="redo" disabled title="Rehacer">↷ Rehacer</button>
              <button type="button" class="ic-btn ic-btn-ghost" data-ic="save" disabled>💾 Guardar en galería</button>
              <a class="ic-btn ic-btn-accent" data-ic="download" download="feyman_capas.png" style="pointer-events:none;opacity:.45">⬇ Descargar</a>
            </div>
          </div>

          <div class="ic-body">
            <div class="ic-stage-col">
              <div class="ic-stage" data-ic="stage">
                <div class="ic-canvas-frame" data-ic="canvas-frame">
                  <canvas class="ic-canvas-base" data-ic="base-canvas"></canvas>
                  <canvas class="ic-canvas-overlay" data-ic="overlay-canvas"></canvas>
                </div>
                <div class="ic-tooltip hidden" data-ic="tooltip"></div>
                <div class="ic-empty" data-ic="empty">
                  <p>Sube una imagen o elige una de tu historial</p>
                  <label class="ic-btn ic-btn-accent" style="cursor:pointer">
                    📤 Subir imagen
                    <input type="file" accept="image/*" data-ic="upload-input" style="position:fixed;left:-9999px;opacity:0;width:1px;height:1px">
                  </label>
                </div>
              </div>
              <div class="ic-bottom-bar">
                <button type="button" class="ic-btn ic-btn-accent" data-ic="detect" disabled>✦ Detectar capas</button>
                <button type="button" class="ic-btn" data-ic="detect-text" disabled>🔤 Detectar texto (OCR)</button>
                <button type="button" class="ic-btn" data-ic="mode-hover">🖱 Hover Capas</button>
                <button type="button" class="ic-btn" data-ic="mode-point" disabled>⌖ Selección por clic</button>
                <button type="button" class="ic-btn" data-ic="mode-brush" disabled>🖌 Pincel libre</button>
                <label class="ic-brush-ctrl hidden" data-ic="brush-wrap">
                  Pincel <input type="range" min="6" max="80" value="28" data-ic="brush-size">
                </label>
                ${this.onAnimate ? '<button type="button" class="ic-btn" data-ic="animate" disabled>▶ Animar a Video</button>' : ""}
              </div>
            </div>

            <aside class="ic-side">
              <div class="ic-side-block">
                <div class="ic-side-head">
                  <b>Capas detectadas</b>
                  <span data-ic="layer-count">0</span>
                </div>
                <div class="ic-layers-list" data-ic="layers-list">
                  <div class="ic-muted">Pulsa "Detectar capas" para analizar los objetos de la imagen.</div>
                </div>
              </div>

              <div class="ic-side-block ic-editor-panel hidden" data-ic="editor-panel">
                <div class="ic-side-head">
                  <b data-ic="sel-label">Objeto seleccionado</b>
                  <button type="button" class="ic-mini-btn" data-ic="clear-sel">✕</button>
                </div>

                <button type="button" class="ic-btn ic-full" data-ic="save-asset">📦 Copiar y guardar como Asset</button>

                <div class="ic-tabs" style="grid-template-columns:repeat(2,1fr)">
                  <button type="button" class="ic-tab active" data-ic-tab="ai">✦ Reemplazo IA</button>
                  <button type="button" class="ic-tab" data-ic-tab="asset">🧩 Insertar Asset</button>
                  <button type="button" class="ic-tab" data-ic-tab="color">🎨 Color (0 GPU)</button>
                  <button type="button" class="ic-tab" data-ic-tab="text">🔤 Texto exacto</button>
                </div>

                <div class="ic-tab-pane" data-ic-pane="ai">
                  <label class="ic-field">
                    <span>Modelo de edición</span>
                    <select data-ic="edit-model" style="padding:7px 10px;border-radius:8px;border:1px solid var(--line,#2b2e37);background:var(--panel,#15171c);color:var(--text,#f1f1ef);font:inherit;font-size:12px">
                      <option value="qwen_image_21_7B_turbo">Qwen Image 2.1 Turbo 7B</option>
                      <option value="krea2_turbo_edit">Krea 2 Turbo Edit (Gonza Lomo FP8)</option>
                    </select>
                  </label>
                  <label class="ic-field">
                    <span>¿Qué quieres cambiar o poner aquí?</span>
                    <textarea rows="3" data-ic="prompt" placeholder="Ej. lentes de sol tipo aviador dorados"></textarea>
                  </label>
                  <label class="ic-range">
                    <span>Fuerza (Denoise): <b data-ic="denoise-val">0.88</b></span>
                    <input type="range" min="0.25" max="0.98" step="0.01" value="0.88" data-ic="denoise">
                  </label>
                  <label class="ic-range">
                    <span>Expansión máscara (Dilation): <b data-ic="dilation-val">8 px</b></span>
                    <input type="range" min="0" max="24" step="1" value="8" data-ic="dilation">
                  </label>
                  <label style="display:flex;align-items:center;gap:6px;font-size:12px;color:var(--muted,#9296a3);cursor:pointer">
                    <input type="checkbox" checked data-ic="protect-face" style="accent-color:var(--accent,#d8ff57)">
                    <span>🔒 Proteger rostro original</span>
                  </label>
                  <label style="display:flex;align-items:center;gap:6px;font-size:12px;color:var(--muted,#9296a3);cursor:pointer">
                    <input type="checkbox" data-ic="preclean" style="accent-color:var(--accent,#d8ff57)">
                    <span>🧹 Limpiar objeto previo antes de generar</span>
                  </label>
                  <button type="button" class="ic-btn ic-btn-accent ic-full" data-ic="apply-ai">✦ Aplicar Inpaint IA</button>
                </div>

                <div class="ic-tab-pane hidden" data-ic-pane="color">
                  <label class="ic-range">
                    <span>Tono (Hue): <b data-ic="hue-val">0°</b></span>
                    <input type="range" min="-180" max="180" value="0" data-ic="hue">
                  </label>
                  <label class="ic-range">
                    <span>Saturación: <b data-ic="sat-val">100%</b></span>
                    <input type="range" min="0" max="220" value="100" data-ic="sat">
                  </label>
                  <label class="ic-range">
                    <span>Brillo: <b data-ic="bright-val">100%</b></span>
                    <input type="range" min="40" max="180" value="100" data-ic="bright">
                  </label>
                  <div class="ic-color-row">
                    <label>Tinte: <input type="color" value="#d8ff57" data-ic="tint"></label>
                    <label class="ic-range" style="flex:1">
                      <span>Mezcla: <b data-ic="tint-val">0%</b></span>
                      <input type="range" min="0" max="85" value="0" data-ic="tint-alpha">
                    </label>
                  </div>
                  <div class="ic-btn-row">
                    <button type="button" class="ic-btn" data-ic="reset-color">Restablecer</button>
                    <button type="button" class="ic-btn ic-btn-accent" data-ic="commit-color">✓ Fijar cambio</button>
                  </div>
                </div>

                <div class="ic-tab-pane hidden" data-ic-pane="text">
                  <label class="ic-field">
                    <span>Texto nuevo (o vacío para solo borrar)</span>
                    <input type="text" data-ic="ocr-new-text" placeholder="Ej. STUDIO LIVE" style="padding:8px 10px;border-radius:8px;border:1px solid var(--line,#2b2e37);background:var(--panel,#15171c);color:var(--text,#f1f1ef)">
                  </label>
                  <label style="display:flex;align-items:center;gap:6px;font-size:12px;color:var(--muted,#9296a3);cursor:pointer">
                    <input type="checkbox" checked data-ic="ocr-match-ai" style="accent-color:var(--accent,#d8ff57)">
                    <span>✨ Copiar estilo, color y curvatura original</span>
                  </label>
                  <div class="ic-color-row">
                    <label>Letra: <input type="color" value="#ffffff" data-ic="ocr-color"></label>
                    <label>Brillo: <input type="color" value="#ffaa44" data-ic="ocr-glow"></label>
                    <label style="display:flex;align-items:center;gap:4px"><input type="checkbox" checked data-ic="ocr-use-glow"> Neón</label>
                  </div>
                  <div class="ic-btn-row">
                    <button type="button" class="ic-btn" data-ic="ocr-remove-btn">🧹 Solo borrar</button>
                    <button type="button" class="ic-btn ic-btn-accent" data-ic="ocr-apply-btn">🔤 Aplicar texto</button>
                  </div>
                </div>

                <div class="ic-tab-pane hidden" data-ic-pane="asset">
                  <div class="ic-assets-grid" data-ic="assets-grid">
                    <div class="ic-muted" style="grid-column:1/-1">Sin assets guardados aún.</div>
                  </div>
                  <label style="display:flex;align-items:center;gap:6px;font-size:12px;color:var(--muted,#9296a3);cursor:pointer">
                    <input type="checkbox" checked data-ic="asset-blend-ai" style="accent-color:var(--accent,#d8ff57)">
                    <span>✨ Armonizar luz y sombras con IA</span>
                  </label>
                  <button type="button" class="ic-btn ic-btn-accent ic-full" data-ic="insert-asset-btn" disabled>🧩 Insertar Asset en esta capa</button>
                </div>
              </div>

              <div class="ic-side-block">
                <div class="ic-side-head"><b>Monitor Hardware</b><span class="ic-muted">En vivo</span></div>
                <div class="ic-gauges-grid" data-ic="gauges">
                  ${[
                    ["cpu", "CPU", "#95a5ff"],
                    ["gpu", "GPU", "#d8ff57"],
                    ["ram", "RAM", "#4ce0b3"],
                    ["vram", "VRAM", "#ffb84d"],
                  ]
                    .map(
                      ([k, title, col]) => `
                    <div class="ic-gauge">
                      <svg viewBox="0 0 100 56">
                        <path d="M 10 48 A 40 40 0 0 1 90 48" fill="none" stroke="#2b2e37" stroke-width="7" stroke-linecap="round"/>
                        <path d="M 10 48 A 40 40 0 0 1 90 48" fill="none" stroke="${col}" stroke-width="7" stroke-linecap="round" stroke-dasharray="125.6" stroke-dashoffset="125.6" data-ic-arc="${k}"/>
                        <g class="ic-gauge-needle" data-ic-needle="${k}" style="transform: rotate(-90deg)">
                          <line x1="50" y1="48" x2="50" y2="14" stroke="#f1f1ef" stroke-width="2.4" stroke-linecap="round"/>
                          <circle cx="50" cy="48" r="4" fill="${col}"/>
                        </g>
                      </svg>
                      <span class="ic-gauge-lbl">${title}</span>
                      <span class="ic-gauge-val" data-ic-val="${k}">0%</span>
                    </div>`
                    )
                    .join("")}
                </div>
              </div>
            </aside>
          </div>
        </div>
      `;
    }

    _q(name) {
      return this.root.querySelector(`[data-ic="${name}"]`);
    }

    _bindEvents() {
      const base = this._q("base-canvas");
      const overlay = this._q("overlay-canvas");
      const tooltip = this._q("tooltip");

      if (this._q("back")) this._q("back").onclick = () => this.onBack();
      if (this._q("animate")) this._q("animate").onclick = () => this.onAnimate && this.onAnimate(this.currentUrl);

      this._q("upload-input").onchange = async (e) => {
        const file = e.target.files?.[0];
        e.target.value = "";
        if (!file) return;
        this._setStatus("Subiendo imagen…");
        try {
          const dataUrl = await new Promise((resolve, reject) => {
            const fr = new FileReader();
            fr.onload = () => resolve(fr.result);
            fr.onerror = () => reject(new Error("No se pudo leer el archivo."));
            fr.readAsDataURL(file);
          });
          const res = await api("/api/inpaint-capas/save", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ image_b64: dataUrl }),
          });
          await this.loadImage(res.output_url, true);
          this.onSaved(res.output_url);
        } catch (err) {
          this._setStatus(err.message);
        }
      };

      this._q("detect").onclick = () => this.detectLayers(true);
      this._q("detect-text").onclick = () => this.detectTextLayers();
      this._q("ocr-remove-btn").onclick = () => this.applyExactText(true);
      this._q("ocr-apply-btn").onclick = () => this.applyExactText(false);
      this._q("save-asset").onclick = () => this.saveLayerAsAsset();
      this._q("insert-asset-btn").onclick = () => this.insertSelectedAsset();
      this.refreshAssets();
      this._q("undo").onclick = () => this.stepHistory(-1);
      this._q("redo").onclick = () => this.stepHistory(1);
      this._q("save").onclick = () => this.saveToGallery();
      this._q("clear-sel").onclick = () => this.clearSelection();

      this._q("mode-hover").onclick = () => this.setMode("hover");
      this._q("mode-point").onclick = () => this.setMode("point");
      this._q("mode-brush").onclick = () => this.setMode("brush");
      this._q("brush-size").oninput = (e) => (this.state.brushSize = Number(e.target.value));

      this.root.querySelectorAll("[data-ic-tab]").forEach((btn) => {
        btn.onclick = () => {
          const tab = btn.getAttribute("data-ic-tab");
          this.root.querySelectorAll("[data-ic-tab]").forEach((b) => b.classList.toggle("active", b === btn));
          this.root.querySelectorAll("[data-ic-pane]").forEach((p) => p.classList.toggle("hidden", p.getAttribute("data-ic-pane") !== tab));
        };
      });

      this._q("denoise").oninput = (e) => (this._q("denoise-val").textContent = Number(e.target.value).toFixed(2));
      this._q("dilation").oninput = (e) => (this._q("dilation-val").textContent = `${e.target.value} px`);
      this._q("apply-ai").onclick = () => this.applyAiInpaint();

      ["hue", "sat", "bright", "tint", "tint-alpha"].forEach((k) => {
        this._q(k).oninput = () => this._updateLiveColor();
      });
      this._q("reset-color").onclick = () => {
        this._resetColorControls();
        this._redrawBase();
      };
      this._q("commit-color").onclick = () => this.commitColorEdit();

      const canvasPt = (ev) => {
        const rect = overlay.getBoundingClientRect();
        return {
          x: ((ev.clientX - rect.left) * overlay.width) / Math.max(1, rect.width),
          y: ((ev.clientY - rect.top) * overlay.height) / Math.max(1, rect.height),
        };
      };

      overlay.addEventListener("pointermove", (ev) => {
        if (!this.state.baseImgEl) return;
        const pt = canvasPt(ev);
        if (this.state.mode === "brush" && this.state.drawing) {
          this._drawBrushStroke(this.state.lastPt, pt);
          this.state.lastPt = pt;
          return;
        }
        if (this.state.mode === "hover" && this.state.idMapData) {
          const ix = Math.max(0, Math.min(overlay.width - 1, Math.floor(pt.x)));
          const iy = Math.max(0, Math.min(overlay.height - 1, Math.floor(pt.y)));
          const idx = (iy * overlay.width + ix) * 4;
          const id = this.state.idMapData.data[idx] || 0;
          if (id !== this.state.hoverId) {
            this.state.hoverId = id;
            this._redrawOverlay();
            this._syncLayerListActive();
          }
          if (id > 0) {
            const layer = this.state.layers.find((l) => l.id === id);
            if (layer) {
              tooltip.textContent = layer.label;
              tooltip.style.left = `${ev.offsetX + 14}px`;
              tooltip.style.top = `${ev.offsetY - 12}px`;
              tooltip.classList.remove("hidden");
              return;
            }
          }
          tooltip.classList.add("hidden");
        } else {
          tooltip.classList.add("hidden");
        }
      });

      overlay.addEventListener("pointerleave", () => {
        tooltip.classList.add("hidden");
        if (this.state.hoverId !== 0) {
          this.state.hoverId = 0;
          this._redrawOverlay();
        }
      });

      overlay.addEventListener("pointerdown", async (ev) => {
        if (!this.state.baseImgEl || this.state.busy) return;
        const pt = canvasPt(ev);
        if (this.state.mode === "brush") {
          overlay.setPointerCapture(ev.pointerId);
          this.state.drawing = true;
          this.state.lastPt = pt;
          this._ensureBrushMask();
          this._drawBrushStroke(null, pt);
          return;
        }
        if (this.state.mode === "point") {
          await this.segmentPoint(pt.x, pt.y);
          return;
        }
        if (this.state.mode === "hover" && this.state.hoverId > 0) {
          const layer = this.state.layers.find((l) => l.id === this.state.hoverId);
          if (layer) this.selectLayer(layer);
        }
      });

      const stopDraw = () => {
        this.state.drawing = false;
        this.state.lastPt = null;
      };
      overlay.addEventListener("pointerup", stopDraw);
      overlay.addEventListener("pointercancel", stopDraw);
    }

    setMode(mode) {
      this.state.mode = mode;
      ["hover", "point", "brush"].forEach((m) => {
        this._q(`mode-${m}`).classList.toggle("active", m === mode);
      });
      this._q("brush-wrap").classList.toggle("hidden", mode !== "brush");
      this._q("overlay-canvas").style.cursor = mode === "hover" ? "pointer" : "crosshair";
    }

    _setStatus(msg) {
      this._q("status").textContent = msg;
    }

    async loadImage(url, autoDetect = false) {
      this.state.history = [url];
      this.state.histIdx = 0;
      await this._displayCurrentUrl();
      if (autoDetect) {
        await this.detectLayers(false);
      }
    }

    async _displayCurrentUrl() {
      const url = this.currentUrl;
      if (!url) return;
      const img = new Image();
      img.crossOrigin = "anonymous";
      await new Promise((resolve, reject) => {
        img.onload = resolve;
        img.onerror = () => reject(new Error("No se pudo cargar la imagen."));
        img.src = url;
      });
      this.state.baseImgEl = img;
      const base = this._q("base-canvas");
      const overlay = this._q("overlay-canvas");
      base.width = overlay.width = img.naturalWidth;
      base.height = overlay.height = img.naturalHeight;
      this._q("empty").classList.add("hidden");
      this._q("detect").disabled = false;
      this._q("detect-text").disabled = false;
      this._q("mode-point").disabled = false;
      this._q("mode-brush").disabled = false;
      this._q("save").disabled = false;
      if (this._q("animate")) this._q("animate").disabled = false;
      const dl = this._q("download");
      dl.href = url;
      dl.style.pointerEvents = "auto";
      dl.style.opacity = "1";
      this._syncHistoryButtons();
      this.clearSelection();
      this._redrawBase();
    }

    _syncHistoryButtons() {
      this._q("undo").disabled = this.state.histIdx <= 0;
      this._q("redo").disabled = this.state.histIdx >= this.state.history.length - 1;
    }

    async stepHistory(delta) {
      const next = this.state.histIdx + delta;
      if (next < 0 || next >= this.state.history.length) return;
      this.state.histIdx = next;
      await this._displayCurrentUrl();
      await this.detectLayers(false);
    }

    _redrawBase() {
      const base = this._q("base-canvas");
      const ctx = base.getContext("2d");
      if (!this.state.baseImgEl) return;
      ctx.clearRect(0, 0, base.width, base.height);
      ctx.drawImage(this.state.baseImgEl, 0, 0, base.width, base.height);
    }

    async detectLayers(force = false) {
      if (!this.currentUrl || this.state.busy) return;
      this.state.busy = true;
      this._q("detect").disabled = true;
      this._setStatus("Detectando capas…");
      if (this.fluid) this.fluid.show("Detectando capas…", this.state.baseImgEl);
      try {
        const res = await api("/api/inpaint-capas/detect", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ image_url: this.currentUrl, force }),
        });
        this.state.layers = res.layers || [];
        this.state.layerMasks.clear();
        await Promise.all(
          this.state.layers.map(
            (l) =>
              new Promise((resolve) => {
                const im = new Image();
                im.onload = () => {
                  this.state.layerMasks.set(l.id, im);
                  resolve();
                };
                im.onerror = resolve;
                im.src = l.mask_b64;
              })
          )
        );
        if (res.id_map_b64) {
          const mapIm = new Image();
          await new Promise((resolve) => {
            mapIm.onload = resolve;
            mapIm.onerror = resolve;
            mapIm.src = res.id_map_b64;
          });
          const mc = this.state.idMapCanvas;
          mc.width = res.width;
          mc.height = res.height;
          const mctx = mc.getContext("2d", { willReadFrequently: true });
          mctx.clearRect(0, 0, mc.width, mc.height);
          mctx.drawImage(mapIm, 0, 0);
          this.state.idMapData = mctx.getImageData(0, 0, mc.width, mc.height);
        }
        this._renderLayersList();
        this._redrawOverlay();
        this._setStatus(`${this.state.layers.length} capas detectadas · Pasa el mouse o haz clic en un objeto.`);
        this.setMode("hover");
      } catch (err) {
        this._setStatus(err.message);
      } finally {
        this.state.busy = false;
        this._q("detect").disabled = false;
      this._q("detect-text").disabled = false;
        if (this.fluid) this.fluid.hide();
      }
    }

    async segmentPoint(x, y) {
      if (!this.currentUrl || this.state.busy) return;
      this.state.busy = true;
      this._setStatus("Segmentando objeto…");
      if (this.fluid) this.fluid.show("Segmentando objeto…", this.state.baseImgEl);
      try {
        const res = await api("/api/inpaint-capas/segment-point", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ image_url: this.currentUrl, x, y, label: "Selección puntual" }),
        });
        const newId = (this.state.layers.reduce((m, l) => Math.max(m, l.id), 0) || 0) + 1;
        const layer = { id: newId, label: res.label, bbox: res.bbox, area: res.area, color: "#d8ff57", mask_b64: res.mask_b64 };
        const im = new Image();
        await new Promise((r) => {
          im.onload = r;
          im.onerror = r;
          im.src = res.mask_b64;
        });
        this.state.layerMasks.set(newId, im);
        this.state.layers.unshift(layer);
        this._renderLayersList();
        this.selectLayer(layer);
        this.setMode("hover");
        this._setStatus("Objeto segmentado con SAM 2.");
      } catch (err) {
        this._setStatus(err.message);
      } finally {
        this.state.busy = false;
        if (this.fluid) this.fluid.hide();
      }
    }

    _ensureBrushMask() {
      const base = this._q("base-canvas");
      if (!this.state.customMaskCanvas || this.state.customMaskCanvas.width !== base.width) {
        const c = document.createElement("canvas");
        c.width = base.width;
        c.height = base.height;
        const ctx = c.getContext("2d");
        ctx.fillStyle = "#000";
        ctx.fillRect(0, 0, c.width, c.height);
        this.state.customMaskCanvas = c;
      }
      if (!this.state.selectedLayer || this.state.selectedLayer.id !== -1) {
        this.state.selectedLayer = { id: -1, label: "Pincel libre", color: "#ff477e" };
        this._q("sel-label").textContent = "Pincel libre";
        this._q("editor-panel").classList.remove("hidden");
        this._resetColorControls();
      }
    }

    _drawBrushStroke(a, b) {
      const c = this.state.customMaskCanvas;
      const ctx = c.getContext("2d");
      const overlay = this._q("overlay-canvas");
      const lw = (this.state.brushSize * overlay.width) / Math.max(1, overlay.getBoundingClientRect().width);
      ctx.save();
      ctx.strokeStyle = "#fff";
      ctx.fillStyle = "#fff";
      ctx.lineWidth = lw;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.beginPath();
      if (!a) {
        ctx.arc(b.x, b.y, lw / 2, 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
      }
      ctx.restore();
      this._redrawOverlay();
    }

    _renderLayersList() {
      const list = this._q("layers-list");
      this._q("layer-count").textContent = String(this.state.layers.length);
      if (!this.state.layers.length) {
        list.innerHTML = '<div class="ic-muted">Sin objetos detectados. Usa "Selección por clic" o "Pincel libre".</div>';
        return;
      }
      list.innerHTML = this.state.layers
        .map(
          (l) => `
          <button type="button" class="ic-layer-item" data-layer-id="${l.id}">
            <span class="ic-swatch" style="background:${esc(l.color)}"></span>
            <span class="ic-layer-name">${esc(l.label)}</span>
          </button>`
        )
        .join("");

      list.querySelectorAll("[data-layer-id]").forEach((btn) => {
        const id = Number(btn.getAttribute("data-layer-id"));
        btn.onmouseenter = () => {
          this.state.hoverId = id;
          this._redrawOverlay();
        };
        btn.onmouseleave = () => {
          this.state.hoverId = 0;
          this._redrawOverlay();
        };
        btn.onclick = () => {
          const layer = this.state.layers.find((l) => l.id === id);
          if (layer) this.selectLayer(layer);
        };
      });
      this._syncLayerListActive();
    }

    _syncLayerListActive() {
      const selId = this.state.selectedLayer?.id || 0;
      const hovId = this.state.hoverId || 0;
      this._q("layers-list")
        .querySelectorAll("[data-layer-id]")
        .forEach((btn) => {
          const id = Number(btn.getAttribute("data-layer-id"));
          btn.classList.toggle("selected", id === selId);
          btn.classList.toggle("hovered", id === hovId && id !== selId);
        });
    }

    selectLayer(layer) {
      this.state.selectedLayer = layer;
      this.state.customMaskCanvas = null;
      this._q("sel-label").textContent = layer.label;
      this._q("editor-panel").classList.remove("hidden");
      if (layer.is_text && this._q("ocr-new-text")) {
        this._q("ocr-new-text").value = layer.text || "";
        this.root.querySelector('[data-ic-tab="text"]')?.click();
      }
      this._resetColorControls();
      this._redrawBase();
      this._redrawOverlay();
      this._syncLayerListActive();
    }

    clearSelection() {
      this.state.selectedLayer = null;
      this.state.customMaskCanvas = null;
      this._q("editor-panel").classList.add("hidden");
      this._redrawBase();
      this._redrawOverlay();
      this._syncLayerListActive();
    }

    _redrawOverlay() {
      const overlay = this._q("overlay-canvas");
      const ctx = overlay.getContext("2d");
      ctx.clearRect(0, 0, overlay.width, overlay.height);

      const drawTintedMask = (maskSource, hexColor, alpha) => {
        const tmp = document.createElement("canvas");
        tmp.width = overlay.width;
        tmp.height = overlay.height;
        const tctx = tmp.getContext("2d");
        tctx.drawImage(maskSource, 0, 0, tmp.width, tmp.height);
        // Convertir luminancia (blanco/negro) en canal alpha para pintar solo la silueta del objeto
        const r = parseInt(hexColor.slice(1, 3), 16) || 216;
        const g = parseInt(hexColor.slice(3, 5), 16) || 255;
        const b = parseInt(hexColor.slice(5, 7), 16) || 87;
        const imgData = tctx.getImageData(0, 0, tmp.width, tmp.height);
        const d = imgData.data;
        const w = tmp.width;
        const h = tmp.height;
        const out = new Uint8ClampedArray(d.length);
        for (let y = 0; y < h; y++) {
          for (let x = 0; x < w; x++) {
            const i = (y * w + x) * 4;
            if (d[i] <= 30) continue;
            const isEdge =
              x <= 1 || y <= 1 || x >= w - 2 || y >= h - 2 ||
              d[((y - 2) * w + x) * 4] <= 30 ||
              d[((y + 2) * w + x) * 4] <= 30 ||
              d[(y * w + (x - 2)) * 4] <= 30 ||
              d[(y * w + (x + 2)) * 4] <= 30;
            out[i] = r;
            out[i + 1] = g;
            out[i + 2] = b;
            out[i + 3] = isEdge ? 235 : Math.round(d[i] * alpha * 0.65);
          }
        }
        imgData.data.set(out);
        tctx.putImageData(imgData, 0, 0);
        ctx.drawImage(tmp, 0, 0);
      };

      if (this.state.hoverId > 0 && this.state.hoverId !== this.state.selectedLayer?.id) {
        const hovMask = this.state.layerMasks.get(this.state.hoverId);
        const hovLayer = this.state.layers.find((l) => l.id === this.state.hoverId);
        if (hovMask) drawTintedMask(hovMask, hovLayer?.color || "#d8ff57", 0.32);
      }

      if (this.state.selectedLayer) {
        if (this.state.selectedLayer.id === -1 && this.state.customMaskCanvas) {
          drawTintedMask(this.state.customMaskCanvas, "#ff477e", 0.45);
        } else {
          const selMask = this.state.layerMasks.get(this.state.selectedLayer.id);
          if (selMask) drawTintedMask(selMask, this.state.selectedLayer.color || "#d8ff57", 0.42);
        }
      }
    }

    _getActiveMaskB64() {
      if (!this.state.selectedLayer) return "";
      if (this.state.selectedLayer.id === -1 && this.state.customMaskCanvas) {
        return this.state.customMaskCanvas.toDataURL("image/png");
      }
      return this.state.selectedLayer.mask_b64 || "";
    }

    _resetColorControls() {
      this._q("hue").value = 0;
      this._q("sat").value = 100;
      this._q("bright").value = 100;
      this._q("tint-alpha").value = 0;
      this._q("hue-val").textContent = "0°";
      this._q("sat-val").textContent = "100%";
      this._q("bright-val").textContent = "100%";
      this._q("tint-val").textContent = "0%";
    }

    _updateLiveColor() {
      if (!this.state.selectedLayer || !this.state.baseImgEl) return;
      const hue = Number(this._q("hue").value);
      const sat = Number(this._q("sat").value);
      const bright = Number(this._q("bright").value);
      const tint = this._q("tint").value;
      const tintAlpha = Number(this._q("tint-alpha").value) / 100;
      this._q("hue-val").textContent = `${hue}°`;
      this._q("sat-val").textContent = `${sat}%`;
      this._q("bright-val").textContent = `${bright}%`;
      this._q("tint-val").textContent = `${Math.round(tintAlpha * 100)}%`;

      const base = this._q("base-canvas");
      const ctx = base.getContext("2d");
      ctx.clearRect(0, 0, base.width, base.height);
      ctx.drawImage(this.state.baseImgEl, 0, 0, base.width, base.height);

      const maskSrc = this.state.selectedLayer.id === -1 ? this.state.customMaskCanvas : this.state.layerMasks.get(this.state.selectedLayer.id);
      if (!maskSrc) return;

      const fx = document.createElement("canvas");
      fx.width = base.width;
      fx.height = base.height;
      const fctx = fx.getContext("2d");
      fctx.filter = `hue-rotate(${hue}deg) saturate(${sat}%) brightness(${bright}%)`;
      fctx.drawImage(this.state.baseImgEl, 0, 0, fx.width, fx.height);
      fctx.filter = "none";
      if (tintAlpha > 0) {
        fctx.globalCompositeOperation = "color";
        fctx.globalAlpha = tintAlpha;
        fctx.fillStyle = tint;
        fctx.fillRect(0, 0, fx.width, fx.height);
        fctx.globalCompositeOperation = "source-over";
        fctx.globalAlpha = 1;
      }

      // Recortar estrictamente con la máscara del objeto (luma -> alpha)
      const maskC = document.createElement("canvas");
      maskC.width = base.width;
      maskC.height = base.height;
      const mctx = maskC.getContext("2d");
      mctx.drawImage(maskSrc, 0, 0, maskC.width, maskC.height);
      const md = mctx.getImageData(0, 0, maskC.width, maskC.height);
      const d = md.data;
      for (let i = 0; i < d.length; i += 4) {
        d[i + 3] = d[i];
        d[i] = d[i + 1] = d[i + 2] = 255;
      }
      mctx.putImageData(md, 0, 0);

      fctx.globalCompositeOperation = "destination-in";
      fctx.drawImage(maskC, 0, 0);
      ctx.drawImage(fx, 0, 0);
    }

    async commitColorEdit() {
      const base = this._q("base-canvas");
      const dataUrl = base.toDataURL("image/png");
      this._setStatus("Guardando edición de color en el historial…");
      try {
        const res = await api("/api/inpaint-capas/save", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ image_b64: dataUrl }),
        });
        this.state.history = this.state.history.slice(0, this.state.histIdx + 1);
        this.state.history.push(res.output_url);
        this.state.histIdx = this.state.history.length - 1;
        await this._displayCurrentUrl();
        this.onSaved(res.output_url);
        this._setStatus("Color aplicado y guardado en galería.");
      } catch (err) {
        this._setStatus(err.message);
      }
    }

    async applyAiInpaint() {
      const mask_b64 = this._getActiveMaskB64();
      const prompt = this._q("prompt").value.trim();
      if (!mask_b64) return this._setStatus("Selecciona una capa o pinta una máscara primero.");
      if (!prompt) return this._setStatus("Escribe qué quieres generar en el objeto seleccionado.");
      if (this.state.busy) return;
      this.state.busy = true;
      this._q("apply-ai").disabled = true;
      this._setStatus("Aplicando edición con IA…");
      if (this.fluid) this.fluid.show("Editando objeto con IA…", this.state.baseImgEl);
      try {
        const protectFace = Boolean(this._q("protect-face")?.checked);
        const selLbl = String(this.state.selectedLayer?.label || "").toLowerCase();
        const isFaceLayer = selLbl.includes("face") || selLbl.includes("rostro");
        const faceMasks = protectFace && !isFaceLayer
          ? this.state.layers.filter((l) => /face|rostro/i.test(l.label || "") && l.mask_b64).map((l) => l.mask_b64)
          : [];
        const res = await api("/api/inpaint-capas/edit", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            image_url: this.currentUrl,
            mask_b64,
            prompt,
            denoise: Number(this._q("denoise").value),
            dilation: Number(this._q("dilation").value),
            protect_face: protectFace && !isFaceLayer,
            face_masks_b64: faceMasks,
            model_id: this._q("edit-model")?.value || "qwen_image_21_7B_turbo",
            preclean: Boolean(this._q("preclean")?.checked),
          }),
        });
        this.state.history = this.state.history.slice(0, this.state.histIdx + 1);
        this.state.history.push(res.output_url);
        this.state.histIdx = this.state.history.length - 1;
        await this._displayCurrentUrl();
        this.onSaved(res.output_url);
        await this.detectLayers(false);
        this._setStatus("¡Inpaint aplicado! Puedes seguir editando otra capa o deshacer.");
      } catch (err) {
        this._setStatus(err.message);
      } finally {
        this.state.busy = false;
        this._q("apply-ai").disabled = false;
        if (this.fluid) this.fluid.hide();
      }
    }

    async detectTextLayers() {
      if (!this.currentUrl || this.state.busy) return;
      this.state.busy = true;
      this._q("detect-text").disabled = true;
      this._setStatus("Detectando texto…");
      if (this.fluid) this.fluid.show("Detectando texto…", this.state.baseImgEl);
      try {
        const res = await api("/api/inpaint-capas/detect-text", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ image_url: this.currentUrl }),
        });
        this.state.layers = res.layers || [];
        this.state.layerMasks.clear();
        await Promise.all(
          this.state.layers.map(
            (l) =>
              new Promise((resolve) => {
                const im = new Image();
                im.onload = () => {
                  this.state.layerMasks.set(l.id, im);
                  resolve();
                };
                im.onerror = resolve;
                im.src = l.mask_b64;
              })
          )
        );
        if (res.id_map_b64) {
          const mapIm = new Image();
          await new Promise((resolve) => {
            mapIm.onload = resolve;
            mapIm.onerror = resolve;
            mapIm.src = res.id_map_b64;
          });
          const mc = this.state.idMapCanvas;
          mc.width = res.width;
          mc.height = res.height;
          const mctx = mc.getContext("2d", { willReadFrequently: true });
          mctx.clearRect(0, 0, mc.width, mc.height);
          mctx.drawImage(mapIm, 0, 0);
          this.state.idMapData = mctx.getImageData(0, 0, mc.width, mc.height);
        }
        this._renderLayersList();
        this._redrawOverlay();
        this._setStatus(`${this.state.layers.length} textos detectados · Selecciona uno para borrarlo o cambiarlo.`);
        this.setMode("hover");
      } catch (err) {
        this._setStatus(err.message);
      } finally {
        this.state.busy = false;
        this._q("detect-text").disabled = false;
        if (this.fluid) this.fluid.hide();
      }
    }

    async applyExactText(removeOnly = false) {
      const mask_b64 = this._getActiveMaskB64();
      const new_text = removeOnly ? "" : (this._q("ocr-new-text").value || "").trim();
      if (!mask_b64) return this._setStatus("Selecciona un texto o pinta una máscara primero.");
      if (!removeOnly && !new_text) return this._setStatus("Escribe el texto nuevo o usa 'Solo borrar'.");
      if (this.state.busy) return;
      this.state.busy = true;
      this._setStatus(removeOnly ? "Borrando texto original…" : "Reemplazando texto con perspectiva exacta…");
      if (this.fluid) this.fluid.show(removeOnly ? "Borrando letras…" : `Escribiendo "${new_text}"…`, this.state.baseImgEl);
      try {
        const res = await api("/api/inpaint-capas/edit-text", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            image_url: this.currentUrl,
            mask_b64,
            new_text,
            old_text: this.state.selectedLayer?.text || "",
            quad: this.state.selectedLayer?.quad || null,
            text_color: this._q("ocr-color").value,
            glow_color: this._q("ocr-glow").value,
            use_glow: this._q("ocr-use-glow").checked,
            remove_only: removeOnly,
            match_style_ai: Boolean(this._q("ocr-match-ai")?.checked),
          }),
        });
        this.state.history = this.state.history.slice(0, this.state.histIdx + 1);
        this.state.history.push(res.output_url);
        this.state.histIdx = this.state.history.length - 1;
        await this._displayCurrentUrl();
        this.onSaved(res.output_url);
        this._setStatus(removeOnly ? "Texto eliminado limpiamente." : `Texto cambiado a "${new_text}".`);
      } catch (err) {
        this._setStatus(err.message);
      } finally {
        this.state.busy = false;
        if (this.fluid) this.fluid.hide();
      }
    }

    async refreshAssets() {
      try {
        const res = await api("/api/inpaint-capas/assets");
        this.state.assets = res.assets || [];
        const grid = this._q("assets-grid");
        if (!grid) return;
        if (!this.state.assets.length) {
          grid.innerHTML = '<div class="ic-muted" style="grid-column:1/-1">Aún no guardas assets. Selecciona cualquier objeto y pulsa "Copiar y guardar como Asset".</div>';
          this._q("insert-asset-btn").disabled = true;
          return;
        }
        grid.innerHTML = this.state.assets
          .map(
            (a) => `
          <div class="ic-asset-card ${this.state.selectedAssetId === a.id ? "selected" : ""}" data-asset-id="${esc(a.id)}" title="${esc(a.name)}">
            <img src="${esc(a.url)}" alt="${esc(a.name)}">
            <span class="ic-asset-name">${esc(a.name)}</span>
          </div>`
          )
          .join("");
        grid.querySelectorAll("[data-asset-id]").forEach((card) => {
          card.onclick = () => {
            this.state.selectedAssetId = card.getAttribute("data-asset-id");
            grid.querySelectorAll("[data-asset-id]").forEach((c) => c.classList.toggle("selected", c === card));
            this._q("insert-asset-btn").disabled = false;
          };
        });
      } catch {}
    }

    async saveLayerAsAsset() {
      const mask_b64 = this._getActiveMaskB64();
      if (!mask_b64) return this._setStatus("Selecciona primero una capa u objeto para copiarlo.");
      const defName = this.state.selectedLayer?.label || "Asset";
      const name = window.prompt("Nombre para guardar este Asset (ej. Audífonos, Peinado):", defName);
      if (!name || !name.trim()) return;
      this._setStatus("Recortando capa con fondo transparente…");
      try {
        const res = await api("/api/inpaint-capas/assets/save", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ image_url: this.currentUrl, mask_b64, name: name.trim() }),
        });
        this.state.selectedAssetId = res.asset?.id || null;
        await this.refreshAssets();
        this._setStatus(`Asset "${res.asset?.name}" guardado en tu biblioteca.`);
      } catch (err) {
        this._setStatus(err.message);
      }
    }

    async insertSelectedAsset() {
      const mask_b64 = this._getActiveMaskB64();
      if (!mask_b64) return this._setStatus("Selecciona la capa o zona destino donde insertar.");
      if (!this.state.selectedAssetId) return this._setStatus("Elige primero un Asset de la lista.");
      if (this.state.busy) return;
      this.state.busy = true;
      this._q("insert-asset-btn").disabled = true;
      const blendAi = Boolean(this._q("asset-blend-ai")?.checked);
      this._setStatus(blendAi ? "Insertando y armonizando Asset…" : "Insertando Asset…");
      if (this.fluid) this.fluid.show(blendAi ? "Armonizando Asset en la escena…" : "Insertando Asset…", this.state.baseImgEl);
      try {
        const protectFace = Boolean(this._q("protect-face")?.checked);
        const selLbl = String(this.state.selectedLayer?.label || "").toLowerCase();
        const isFaceLayer = selLbl.includes("face") || selLbl.includes("rostro");
        const faceMasks = protectFace && !isFaceLayer
          ? this.state.layers.filter((l) => /face|rostro/i.test(l.label || "") && l.mask_b64).map((l) => l.mask_b64)
          : [];
        const res = await api("/api/inpaint-capas/assets/insert", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            image_url: this.currentUrl,
            mask_b64,
            asset_id: this.state.selectedAssetId,
            blend_ai: blendAi,
            protect_face: protectFace && !isFaceLayer,
            face_masks_b64: faceMasks,
            model_id: this._q("edit-model")?.value || "qwen_image_21_7B_turbo",
            preclean: Boolean(this._q("preclean")?.checked),
          }),
        });
        this.state.history = this.state.history.slice(0, this.state.histIdx + 1);
        this.state.history.push(res.output_url);
        this.state.histIdx = this.state.history.length - 1;
        await this._displayCurrentUrl();
        this.onSaved(res.output_url);
        await this.detectLayers(false);
        this._setStatus("¡Asset insertado! Puedes seguir editando o deshacer.");
      } catch (err) {
        this._setStatus(err.message);
      } finally {
        this.state.busy = false;
        this._q("insert-asset-btn").disabled = false;
        if (this.fluid) this.fluid.hide();
      }
    }

    async saveToGallery() {
      const dataUrl = this._q("base-canvas").toDataURL("image/png");
      this._setStatus("Guardando en galería…");
      try {
        const res = await api("/api/inpaint-capas/save", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ image_b64: dataUrl }),
        });
        this.onSaved(res.output_url);
        this._setStatus(`Guardado en galería (${res.filename}).`);
      } catch (err) {
        this._setStatus(err.message);
      }
    }
  }

  window.InpaintCapasEditor = InpaintCapasEditor;
})();
