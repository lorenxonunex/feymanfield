/* FeymanField React: proyectos/sesiones aisladas, menu Imagen/Video,
 * composer flotante con modal borroso y visor Inpaint Capas integrado. */
(() => {
  const esc = (v) =>
    String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  async function api(url, opts = {}) {
    const res = await fetch(url, opts);
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || `Error HTTP ${res.status}`);
    return body;
  }

  function init() {
    const navBtn = document.querySelector("#feyman-react-nav");
    if (!navBtn) return;

    const root = document.createElement("div");
    root.id = "feyman-react-root";
    root.className = "fr-root hidden";
    root.innerHTML = `
      <header class="fr-topbar">
        <div class="fr-brand">
          <button type="button" class="ic-btn ic-btn-ghost" id="fr-exit">← Estudio clásico</button>
          <button type="button" class="ic-btn ic-btn-ghost hidden" id="fr-back-projects">☰ Proyectos</button>
          <b>FEYMANFIELD</b>
          <span class="fr-badge">REACT</span>
          <span class="fr-pill hidden" id="fr-proj-pill" style="cursor:pointer" title="Clic para renombrar"><b id="fr-proj-name">Proyecto</b></span>
        </div>

        <nav class="fr-nav-menus hidden" id="fr-workspace-menus">
          <div class="fr-menu-wrap">
            <button type="button" class="fr-menu-btn active" id="fr-btn-image">▧ Imagen ▾</button>
            <div class="fr-dropdown hidden" id="fr-menu-image">
              <button type="button" data-fr-action="img:Text2Image"><strong>Generar Imagen</strong><small>Texto a imagen con modelos locales</small></button>
              <button type="button" data-fr-action="img:Image2Image"><strong>Imagen a Imagen</strong><small>Transforma una imagen de referencia</small></button>
              <button type="button" data-fr-action="img:InpaintCapas"><strong>✦ Inpaint Capas</strong><small>Detección semántica + edición por objetos</small></button>
              <button type="button" data-fr-action="img:UploadCapas"><strong>📤 Subir a Inpaint Capas</strong><small>Abre una foto de tu disco en el editor</small></button>
              <button type="button" data-fr-action="classic:Inpaint"><strong>Inpaint Pincel clásico</strong><small>Ir al inpaint de pincel en Crear</small></button>
              <button type="button" data-fr-action="classic:Outpaint"><strong>Outpaint / Upscale</strong><small>Expandir lienzo o escalar resolución</small></button>
            </div>
          </div>

          <div class="fr-menu-wrap">
            <button type="button" class="fr-menu-btn" id="fr-btn-video">▣ Video ▾</button>
            <div class="fr-dropdown hidden" id="fr-menu-video">
              <button type="button" data-fr-action="vid:Image2Video"><strong>Imagen a Video</strong><small>Anima cualquier imagen del proyecto</small></button>
              <button type="button" data-fr-action="vid:Text2Video"><strong>Texto a Video</strong><small>Genera un clip desde cero</small></button>
              <button type="button" data-fr-action="vid:Audio+Imagen2Video"><strong>Audio + Imagen a Video</strong><small>Lip-sync y voz guiada</small></button>
              <button type="button" data-fr-action="classic-view:podcast-studio"><strong>🎙️ Podcast Studio</strong><small>Abrir estudio de podcast</small></button>
              <button type="button" data-fr-action="classic-view:influencer-studio"><strong>✨ Influencer Studio</strong><small>Sesiones y lotes de video</small></button>
            </div>
          </div>
        </nav>

        <div class="fr-top-right">
          <span class="fr-pill hidden" id="fr-mode-pill">Modo: <b id="fr-active-mode">Texto a imagen</b></span>
          <span class="fr-pill">Fotons: <b id="fr-credits">--</b></span>
          <button type="button" class="ic-btn ic-btn-accent" id="fr-upload-btn">+ Subir foto</button>
          <input type="file" accept="image/*" id="fr-quick-upload" style="position:fixed;left:-9999px;opacity:0;width:1px;height:1px">
        </div>
      </header>

      <main class="fr-main">
        <section class="fr-projects-view" id="fr-projects-view">
          <div class="fr-projects-head">
            <div>
              <h2>Proyectos / Sesiones</h2>
              <p>Cada proyecto inicia limpio y guarda automáticamente todo lo que crees o edites dentro de esa sesión.</p>
            </div>
            <button type="button" class="ic-btn ic-btn-accent" id="fr-new-project-top">+ Nuevo proyecto</button>
          </div>
          <div class="fr-projects-grid" id="fr-projects-grid"></div>
        </section>

        <section class="fr-gallery-wrap hidden" id="fr-gallery-view">
          <div class="fr-gallery-head">
            <div class="fr-filters">
              <button type="button" class="fr-chip active" data-fr-filter="all">Todo</button>
              <button type="button" class="fr-chip" data-fr-filter="image">Imágenes</button>
              <button type="button" class="fr-chip" data-fr-filter="video">Videos</button>
            </div>
            <input type="search" class="fr-search" id="fr-search" placeholder="Buscar en este proyecto…">
          </div>
          <div class="fr-grid" id="fr-grid"></div>
        </section>

        <section class="fr-viewer-wrap hidden" id="fr-viewer-view"></section>
      </main>

      <div class="fr-composer-dock hidden" id="fr-composer">
        <textarea id="fr-prompt" rows="2" placeholder="Describe lo que quieres crear en este proyecto…"></textarea>
        <div class="fr-composer-row">
          <div class="fr-composer-opts">
            <select id="fr-model"></select>
            <select id="fr-ratio">
              <option value="16:9">16:9</option>
              <option value="9:16">9:16</option>
              <option value="1:1">1:1</option>
            </select>
            <select id="fr-res">
              <option value="720p">720p</option>
              <option value="1080p">1080p</option>
            </select>
            <span class="ic-status" id="fr-gen-status"></span>
          </div>
          <button type="button" class="ic-btn ic-btn-accent" id="fr-generate-btn">✦ Generar</button>
        </div>
      </div>
    `;
    document.body.appendChild(root);

    const state = {
      kind: "image",
      mode: "Text2Image",
      filter: "all",
      query: "",
      models: [],
      projects: [],
      currentProject: null,
      refPath: "",
      modelLocked: true,
    };

    const q = (s) => root.querySelector(s);

    async function addItemToCurrentProject(url, kind = "image", prompt = "") {
      if (!state.currentProject || !url) return;
      try {
        const res = await api(`/api/react/projects/${encodeURIComponent(state.currentProject.id)}/add-item`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url, kind, prompt }),
        });
        if (res.project) {
          state.currentProject = res.project;
          renderGrid();
        }
      } catch {}
    }

    const editor = new window.InpaintCapasEditor(q("#fr-viewer-view"), {
      onBack: () => closeViewer(),
      onSaved: (newUrl) => addItemToCurrentProject(newUrl, "image", "Editado en Inpaint Capas"),
      onAnimate: (url) => {
        closeViewer();
        state.kind = "video";
        state.mode = "Image2Video";
        state.refPath = url;
        q("#fr-active-mode").textContent = "Imagen a Video (con referencia)";
        q("#fr-btn-video").classList.add("active");
        q("#fr-btn-image").classList.remove("active");
        renderModels();
        q("#fr-prompt").focus();
      },
    });

    function openReact() {
      document.body.classList.add("feyman-react-mode");
      root.classList.remove("hidden");
      showProjectsList();
      refreshMetaAndProjects();
    }

    function exitReact() {
      document.body.classList.remove("feyman-react-mode");
      root.classList.add("hidden");
      document.querySelector('.nav[data-view="create"]')?.click();
    }

    function showProjectsList() {
      state.currentProject = null;
      q("#fr-projects-view").classList.remove("hidden");
      q("#fr-gallery-view").classList.add("hidden");
      q("#fr-viewer-view").classList.add("hidden");
      q("#fr-composer").classList.add("hidden");
      q("#fr-workspace-menus").classList.add("hidden");
      q("#fr-back-projects").classList.add("hidden");
      q("#fr-proj-pill").classList.add("hidden");
      q("#fr-mode-pill").classList.add("hidden");
      loadProjects();
    }

    function openProject(proj) {
      state.currentProject = proj;
      q("#fr-projects-view").classList.add("hidden");
      q("#fr-viewer-view").classList.add("hidden");
      q("#fr-gallery-view").classList.remove("hidden");
      q("#fr-composer").classList.remove("hidden");
      q("#fr-workspace-menus").classList.remove("hidden");
      q("#fr-back-projects").classList.remove("hidden");
      q("#fr-proj-pill").classList.remove("hidden");
      q("#fr-mode-pill").classList.remove("hidden");
      q("#fr-proj-name").textContent = proj.name || "Proyecto";
      renderGrid();
    }

    function openViewer(url, autoDetect = true) {
      q("#fr-gallery-view").classList.add("hidden");
      q("#fr-composer").classList.add("hidden");
      q("#fr-viewer-view").classList.remove("hidden");
      editor.loadImage(url, autoDetect);
    }

    function closeViewer() {
      if (!state.currentProject) return showProjectsList();
      q("#fr-viewer-view").classList.add("hidden");
      q("#fr-gallery-view").classList.remove("hidden");
      q("#fr-composer").classList.remove("hidden");
    }

    async function refreshMetaAndProjects() {
      try {
        const [modelsRes, creditsRes] = await Promise.all([
          api("/api/models").catch(() => ({ models: [] })),
          api("/api/credits").catch(() => ({ balance: "--" })),
        ]);
        state.models = (modelsRes.models || []).filter((m) => m.status === "ready");
        q("#fr-credits").textContent = creditsRes.balance ?? "--";
        renderModels();
      } catch {}
      await loadProjects();
    }

    async function loadProjects() {
      try {
        const res = await api("/api/react/projects");
        state.projects = res.projects || [];
        renderProjectsGrid();
      } catch {}
    }

    async function createNewProject() {
      try {
        const res = await api("/api/react/projects", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: `Sesión ${state.projects.length + 1}` }),
        });
        if (res.project) openProject(res.project);
      } catch {}
    }

    function renderProjectsGrid() {
      const grid = q("#fr-projects-grid");
      const newCard = `<article class="fr-proj-card fr-proj-new" id="fr-proj-create-card"><span style="font-size:26px">＋</span><span>Nuevo proyecto limpio</span></article>`;
      const cards = state.projects
        .map((p) => {
          const first = (p.items || [])[0];
          const thumb = first
            ? first.kind === "video"
              ? `<video src="${esc(first.url)}" muted preload="metadata"></video>`
              : `<img src="${esc(first.url)}" loading="lazy" alt="">`
            : `<span>Sesión vacía</span>`;
          return `
            <article class="fr-proj-card" data-proj-id="${esc(p.id)}">
              <div class="fr-proj-thumb">${thumb}</div>
              <div class="fr-proj-info">
                <div>
                  <b>${esc(p.name)}</b>
                  <small>${(p.items || []).length} elementos</small>
                </div>
                <button type="button" class="fr-proj-del" data-proj-del="${esc(p.id)}" title="Eliminar proyecto">✕</button>
              </div>
            </article>`;
        })
        .join("");
      grid.innerHTML = newCard + cards;

      q("#fr-proj-create-card").onclick = () => createNewProject();
      grid.querySelectorAll("[data-proj-id]").forEach((card) => {
        card.onclick = (e) => {
          if (e.target.closest("[data-proj-del]")) return;
          const proj = state.projects.find((x) => x.id === card.getAttribute("data-proj-id"));
          if (proj) openProject(proj);
        };
      });
      grid.querySelectorAll("[data-proj-del]").forEach((btn) => {
        btn.onclick = async (e) => {
          e.stopPropagation();
          const pid = btn.getAttribute("data-proj-del");
          await api(`/api/react/projects/${encodeURIComponent(pid)}/delete`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {});
          loadProjects();
        };
      });
    }

    function renderModels() {
      const sel = q("#fr-model");
      let list = state.models.filter((m) => (state.kind === "video" ? m.kind === "video" : m.kind === "image"));
      if (state.kind === "image") {
        const allowedImgs = list.filter((m) =>
          ["qwen_image_21_7B_turbo", "krea2_turbo_edit", "krea2_turbo"].includes(m.maestro_model_type || "") ||
          /qwen_image_21_7B_turbo|krea2_turbo/i.test(String(m.id || ""))
        );
        if (allowedImgs.length) list = allowedImgs;
      }
      sel.innerHTML = list.length
        ? list.map((m) => `<option value="${esc(m.id)}">${esc(m.name)}</option>`).join("")
        : `<option value="">Sin modelos ${state.kind} listos</option>`;
      if (state.kind === "image") {
        const qwen = list.find((m) => String(m.id || "").includes("qwen_image_21_7B_turbo") || m.maestro_model_type === "qwen_image_21_7B_turbo");
        if (qwen) sel.value = qwen.id;
        sel.disabled = false;
        sel.title = "Modelos permitidos: Qwen 2.1 Turbo, Krea 2 Edit, Gonza Lomo Krea 2";
      } else {
        sel.disabled = false;
        sel.title = "";
      }
    }

    function renderGrid() {
      const grid = q("#fr-grid");
      const term = state.query.trim().toLowerCase();
      const rawItems = state.currentProject?.items || [];
      const items = rawItems.filter((g) => {
        if (!g.url) return false;
        const isVid = g.kind === "video" || /\.(mp4|webm|mov)$/i.test(g.url);
        if (state.filter === "image" && isVid) return false;
        if (state.filter === "video" && !isVid) return false;
        if (term && !String(g.prompt || "").toLowerCase().includes(term)) return false;
        return true;
      });
      if (!items.length) {
        grid.innerHTML = `<div class="ic-muted" style="grid-column:1/-1;padding:40px 0;text-align:center">Este proyecto está limpio. Escribe un prompt abajo o sube una foto para empezar.</div>`;
        return;
      }
      grid.innerHTML = items
        .map((g) => {
          const isVid = g.kind === "video" || /\.(mp4|webm|mov)$/i.test(g.url);
          return `
            <article class="fr-card" data-fr-url="${esc(g.url)}" data-fr-kind="${isVid ? "video" : "image"}">
              ${isVid ? `<video src="${esc(g.url)}" muted playsinline preload="metadata"></video>` : `<img src="${esc(g.url)}" loading="lazy" alt="">`}
              <span class="fr-card-tag">${isVid ? "VIDEO" : "IMAGEN"}</span>
              <div class="fr-card-meta">${esc(g.prompt || "Sin prompt")}</div>
            </article>`;
        })
        .join("");

      grid.querySelectorAll(".fr-card").forEach((card) => {
        card.onclick = () => {
          const url = card.getAttribute("data-fr-url");
          const kind = card.getAttribute("data-fr-kind");
          if (kind === "image") openViewer(url, true);
          else window.open(url, "_blank");
        };
      });
    }

    const closeDrops = () => {
      q("#fr-menu-image").classList.add("hidden");
      q("#fr-menu-video").classList.add("hidden");
    };
    q("#fr-btn-image").onclick = (e) => {
      e.stopPropagation();
      const wasHidden = q("#fr-menu-image").classList.contains("hidden");
      closeDrops();
      if (wasHidden) q("#fr-menu-image").classList.remove("hidden");
    };
    q("#fr-btn-video").onclick = (e) => {
      e.stopPropagation();
      const wasHidden = q("#fr-menu-video").classList.contains("hidden");
      closeDrops();
      if (wasHidden) q("#fr-menu-video").classList.remove("hidden");
    };
    document.addEventListener("click", closeDrops);

    root.querySelectorAll("[data-fr-action]").forEach((btn) => {
      btn.onclick = () => {
        const act = btn.getAttribute("data-fr-action");
        closeDrops();
        if (act === "img:InpaintCapas") {
          const firstImg = (state.currentProject?.items || []).find((g) => g.url && g.kind !== "video");
          if (firstImg) openViewer(firstImg.url, true);
          else openViewer("", false);
          return;
        }
        if (act === "img:UploadCapas") return q("#fr-quick-upload").click();
        if (act.startsWith("img:")) {
          closeViewer();
          state.kind = "image";
          state.mode = act.slice(4);
          q("#fr-btn-image").classList.add("active");
          q("#fr-btn-video").classList.remove("active");
          q("#fr-active-mode").textContent = btn.querySelector("strong")?.textContent || state.mode;
          renderModels();
          return;
        }
        if (act.startsWith("vid:")) {
          closeViewer();
          state.kind = "video";
          state.mode = act.slice(4);
          q("#fr-btn-video").classList.add("active");
          q("#fr-btn-image").classList.remove("active");
          q("#fr-active-mode").textContent = btn.querySelector("strong")?.textContent || state.mode;
          renderModels();
          return;
        }
        if (act.startsWith("classic:")) {
          exitReact();
          document.querySelector(`[data-image-workflow="${act.slice(8)}"]`)?.click();
          return;
        }
        if (act.startsWith("classic-view:")) {
          exitReact();
          document.querySelector(`.nav[data-view="${act.slice(13)}"]`)?.click();
        }
      };
    });

    q("#fr-upload-btn").onclick = () => q("#fr-quick-upload").click();
    q("#fr-quick-upload").onchange = async (e) => {
      const file = e.target.files?.[0];
      e.target.value = "";
      if (!file) return;
      q("#fr-gen-status").textContent = "Subiendo imagen…";
      try {
        if (!state.currentProject) {
          const created = await api("/api/react/projects", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: file.name.replace(/\.[^.]+$/, "").slice(0, 40) || "Foto editada" }),
          });
          if (created?.project) openProject(created.project);
        }
        const dataUrl = await new Promise((resolve, reject) => {
          const fr = new FileReader();
          fr.onload = () => resolve(fr.result);
          fr.onerror = () => reject(new Error("No se pudo leer la imagen."));
          fr.readAsDataURL(file);
        });
        const res = await api("/api/inpaint-capas/save", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ image_b64: dataUrl }),
        });
        q("#fr-gen-status").textContent = "";
        await addItemToCurrentProject(res.output_url, "image", file.name);
        openViewer(res.output_url, true);
      } catch (err) {
        q("#fr-gen-status").textContent = err.message;
      }
    };

    root.querySelectorAll("[data-fr-filter]").forEach((btn) => {
      btn.onclick = () => {
        state.filter = btn.getAttribute("data-fr-filter");
        root.querySelectorAll("[data-fr-filter]").forEach((b) => b.classList.toggle("active", b === btn));
        renderGrid();
      };
    });
    q("#fr-search").oninput = (e) => {
      state.query = e.target.value;
      renderGrid();
    };
    q("#fr-new-project-top").onclick = () => createNewProject();
    q("#fr-back-projects").onclick = () => showProjectsList();
    q("#fr-exit").onclick = () => exitReact();
    q(".fr-badge").ondblclick = () => {
      state.modelLocked = !state.modelLocked;
      renderModels();
      q("#fr-gen-status").textContent = state.modelLocked ? "Modelo bloqueado en Qwen Turbo" : "Selector de modelo desbloqueado";
    };
    q("#fr-proj-pill").onclick = async () => {
      if (!state.currentProject) return;
      const next = window.prompt("Nombre del proyecto:", state.currentProject.name);
      if (!next || !next.trim()) return;
      const res = await api(`/api/react/projects/${encodeURIComponent(state.currentProject.id)}/rename`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: next.trim() }),
      }).catch(() => null);
      if (res?.project) {
        state.currentProject = res.project;
        q("#fr-proj-name").textContent = res.project.name;
      }
    };

    q("#fr-generate-btn").onclick = async () => {
      const prompt = q("#fr-prompt").value.trim();
      const model_id = q("#fr-model").value;
      if (!prompt) return (q("#fr-gen-status").textContent = "Escribe un prompt primero.");
      if (!model_id) return (q("#fr-gen-status").textContent = "Selecciona un modelo listo.");
      q("#fr-generate-btn").disabled = true;
      q("#fr-gen-status").textContent = "Enviando generación…";
      let backdrop = null;
      let fluidCtrl = null;
      const closeBackdrop = () => {
        if (fluidCtrl) fluidCtrl.hide();
        if (backdrop) backdrop.remove();
        fluidCtrl = null;
        backdrop = null;
      };
      try {
        if (window.FeymanFluidOverlay) {
          backdrop = document.createElement("div");
          backdrop.className = "fr-gen-backdrop";
          backdrop.innerHTML = `
            <div class="fr-gen-backdrop-head">
              <span>${esc(prompt)}</span>
              <button type="button" class="ic-btn ic-btn-ghost" data-fr-min>Minimizar</button>
            </div>
            <div class="fr-gen-stage"></div>
          `;
          root.appendChild(backdrop);
          backdrop.querySelector("[data-fr-min]").onclick = closeBackdrop;
          fluidCtrl = new window.FeymanFluidOverlay(backdrop.querySelector(".fr-gen-stage"));
          fluidCtrl.show("Creando… mueve el mouse para interactuar");
        }
        const payload = {
          prompt,
          model_id,
          kind: state.kind,
          mode: state.mode,
          ratio: q("#fr-ratio").value,
          resolution: q("#fr-res").value,
          duration: 5,
          references: state.refPath ? [state.refPath] : [],
        };
        const job = await api("/api/generations", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        state.refPath = "";
        q("#fr-gen-status").textContent = `Generando (${job.id.slice(0, 6)})…`;
        for (let i = 0; i < 600; i++) {
          const hist = await api("/api/generations");
          const cur = (hist.generations || []).find((x) => x.id === job.id);
          if (cur) {
            const msg = `${cur.message || cur.status} ${Math.round(cur.progress || 0)}%`;
            q("#fr-gen-status").textContent = msg;
            if (fluidCtrl) fluidCtrl.setText(msg);
            if (cur.status === "completed") {
              q("#fr-gen-status").textContent = "¡Listo!";
              closeBackdrop();
              const outUrl = cur.output_url || (cur.output_files?.[0] ? `/api/maestro-output/${encodeURIComponent(cur.output_files[0])}` : "");
              if (outUrl) {
                await addItemToCurrentProject(outUrl, cur.kind || state.kind, prompt);
                if (cur.kind !== "video") openViewer(outUrl, true);
              }
              break;
            }
            if (cur.status === "error" || cur.status === "cancelled") {
              q("#fr-gen-status").textContent = cur.error || "Cancelado";
              break;
            }
          }
          await new Promise((r) => setTimeout(r, 1200));
        }
      } catch (err) {
        q("#fr-gen-status").textContent = err.message;
      } finally {
        q("#fr-generate-btn").disabled = false;
        closeBackdrop();
      }
    };

    navBtn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      openReact();
    });

    const classicBtn = document.querySelector('[data-image-workflow="InpaintCapas"]');
    const classicPanel = document.querySelector("#image-inpaint-capas-panel");
    const classicMount = document.querySelector("#image-inpaint-capas-mount");
    const classicClose = document.querySelector("#image-inpaint-capas-close");
    if (classicBtn && classicPanel && classicMount) {
      let classicEditor = null;
      classicBtn.onclick = (ev) => {
        ev.stopPropagation();
        document.querySelector("#mode-picker")?.classList.remove("open");
        classicPanel.classList.remove("hidden");
        if (!classicEditor) classicEditor = new window.InpaintCapasEditor(classicMount, { onSaved: () => {} });
        classicPanel.scrollIntoView({ behavior: "smooth", block: "start" });
      };
      if (classicClose) classicClose.onclick = () => classicPanel.classList.add("hidden");
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
