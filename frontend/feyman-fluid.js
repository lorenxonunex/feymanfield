/* Capa animada fluida estilo bokeh organico que se mueve lento y reacciona
 * al arrastre del mouse en la misma direccion del puntero. */
(() => {
  class FeymanFluidOverlay {
    constructor(container) {
      this.container = container;
      this.el = document.createElement("div");
      this.el.className = "ff-fluid-overlay hidden";
      this.canvas = document.createElement("canvas");
      this.canvas.width = 160;
      this.canvas.height = 100;
      this.label = document.createElement("div");
      this.label.className = "ff-fluid-label";
      this.el.appendChild(this.canvas);
      this.el.appendChild(this.label);
      this.container.appendChild(this.el);

      this.ctx = this.canvas.getContext("2d");
      this.active = false;
      this.raf = 0;
      this.lastMouse = null;
      this.dragVx = 0;
      this.dragVy = 0;
      this.blobs = this._makeBlobs();

      this._onMove = (e) => {
        if (!this.active) return;
        const rect = this.el.getBoundingClientRect();
        const nx = (e.clientX - rect.left) / Math.max(1, rect.width);
        const ny = (e.clientY - rect.top) / Math.max(1, rect.height);
        if (this.lastMouse) {
          const dx = nx - this.lastMouse.x;
          const dy = ny - this.lastMouse.y;
          // Impulso en el mismo sentido que lleva el mouse
          this.dragVx = Math.max(-0.08, Math.min(0.08, this.dragVx + dx * 0.45));
          this.dragVy = Math.max(-0.08, Math.min(0.08, this.dragVy + dy * 0.45));
        }
        this.lastMouse = { x: nx, y: ny };
      };
      this._onLeave = () => {
        this.lastMouse = null;
      };
      this.el.addEventListener("pointermove", this._onMove);
      this.el.addEventListener("pointerleave", this._onLeave);
    }

    _makeBlobs(palette) {
      const colors = palette || [
        "rgba(205, 135, 78, 0.85)",
        "rgba(232, 168, 145, 0.80)",
        "rgba(165, 118, 68, 0.82)",
        "rgba(122, 138, 102, 0.72)",
        "rgba(62, 54, 48, 0.88)",
        "rgba(216, 255, 87, 0.28)",
      ];
      return colors.map((color, i) => ({
        x: 0.2 + ((i * 0.17) % 0.65),
        y: 0.22 + ((i * 0.23) % 0.58),
        r: 0.34 + (i % 3) * 0.09,
        phase: i * 1.35,
        speed: 0.28 + (i % 3) * 0.09,
        color,
      }));
    }

    setPaletteFromImage(imgEl) {
      if (!imgEl || !imgEl.naturalWidth) return;
      try {
        const tmp = document.createElement("canvas");
        tmp.width = 16;
        tmp.height = 10;
        const tctx = tmp.getContext("2d");
        tctx.drawImage(imgEl, 0, 0, 16, 10);
        const data = tctx.getImageData(0, 0, 16, 10).data;
        const picks = [[3, 2], [12, 2], [8, 5], [4, 7], [11, 7], [8, 2]];
        const colors = picks.map(([px, py], i) => {
          const idx = (py * 16 + px) * 4;
          return `rgba(${data[idx]}, ${data[idx + 1]}, ${data[idx + 2]}, ${i === 4 ? 0.85 : 0.82})`;
        });
        this.blobs.forEach((b, i) => {
          if (colors[i]) b.color = colors[i];
        });
      } catch {}
    }

    show(text = "Generando…", imgEl = null) {
      if (imgEl) this.setPaletteFromImage(imgEl);
      this.label.textContent = text;
      this.el.classList.remove("hidden");
      if (!this.active) {
        this.active = true;
        const start = performance.now();
        const tick = (now) => {
          if (!this.active) return;
          this._draw((now - start) * 0.001);
          this.raf = requestAnimationFrame(tick);
        };
        this.raf = requestAnimationFrame(tick);
      }
    }

    setText(text) {
      this.label.textContent = text;
    }

    hide() {
      this.active = false;
      if (this.raf) cancelAnimationFrame(this.raf);
      this.raf = 0;
      this.lastMouse = null;
      this.dragVx = 0;
      this.dragVy = 0;
      this.el.classList.add("hidden");
    }

    _draw(t) {
      const ctx = this.ctx;
      const w = this.canvas.width;
      const h = this.canvas.height;
      ctx.fillStyle = "#181412";
      ctx.fillRect(0, 0, w, h);

      // Inercia suave del arrastre del mouse
      this.dragVx *= 0.92;
      this.dragVy *= 0.92;

      for (const b of this.blobs) {
        b.x = (b.x + this.dragVx + 1.4) % 1.4;
        b.y = (b.y + this.dragVy + 1.4) % 1.4;
        const bx = ((b.x - 0.2) + Math.sin(t * b.speed + b.phase) * 0.14) * w;
        const by = ((b.y - 0.2) + Math.cos(t * (b.speed * 0.85) + b.phase) * 0.14) * h;
        const rad = b.r * Math.max(w, h);
        const grad = ctx.createRadialGradient(bx, by, 0, bx, by, rad);
        grad.addColorStop(0, b.color);
        grad.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.arc(bx, by, rad, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  window.FeymanFluidOverlay = FeymanFluidOverlay;
})();
