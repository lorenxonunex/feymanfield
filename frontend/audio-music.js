(() => {
  const MODEL = "ace_step_v1_5_turbo_lm_0_6b";
  const state = { model: null, job: null, prompt: "", lyrics: "", instrumental: true, duration: 5, seed: 0 };
  const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
  const toast = message => typeof window.toast === "function" ? window.toast(message) : alert(message);
  const root = document.createElement("div");
  root.id = "audio-music-overlay-root";
  document.body.append(root);

  async function api(path, options = {}) {
    const response = await fetch(path, { credentials: "same-origin", ...options });
    const data = await response.json().catch(() => ({}));
    if (response.status === 401) { location.assign("/"); throw new Error("La sesión terminó. Inicia sesión de nuevo."); }
    if (response.status === 402) { document.querySelector("#credits-open")?.click(); throw new Error(data.detail || "No tienes Fotons suficientes."); }
    if (!response.ok) throw new Error(data.detail || `Error ${response.status}`);
    return data;
  }
  const post = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

  function banner() {
    const model = state.model || {};
    if (model.status === "ready") return `<div class="music-model-status ready" role="status">● ${esc(model.name || "ACE-Step 1.5 Turbo · 0.6B")} listo</div>`;
    if (model.status === "downloading") return `<div class="music-model-status loading" role="status"><i></i> Descargando y preparando ACE-Step…</div>`;
    if (model.status === "unavailable") return `<div class="music-model-status error" role="alert">${esc(model.message || "Feyman Engine no está disponible.")}</div>`;
    return `<div class="music-model-status missing" role="status"><span>${esc(model.error || model.message || "ACE-Step requiere descarga inicial (aprox. 4 GB).")}</span><button id="music-install-model" type="button">Descargar modelo</button></div>`;
  }
  function jobMarkup() {
    const job = state.job;
    if (!job) return "";
    const done = job.status === "completed", failed = job.status === "failed";
    return `<section class="music-job-card ${esc(job.status)}" aria-live="polite"><div class="music-job-heading"><div><b>${done ? "Pista lista" : failed ? "No se pudo crear" : "Generando música…"}</b><small>${esc(job.message || "ACE-Step está procesando la pista.")}</small></div><strong>${Math.round(Number(job.progress) || 0)}%</strong></div><div class="music-progress"><i style="width:${Math.max(0, Math.min(100, Number(job.progress) || 0))}%"></i></div>${job.error ? `<p class="music-job-error">${esc(job.error)}</p>` : ""}${done && job.output_url ? `<div class="music-output"><audio controls preload="metadata" src="${esc(job.output_url)}"></audio><a href="${esc(job.output_url)}" download="feymanfield-music.wav">Descargar pista ↓</a></div>` : ""}</section>`;
  }
  function render() {
    root.innerHTML = `<div class="music-overlay" role="presentation"><section class="music-dialog" role="dialog" aria-modal="true" aria-labelledby="music-title"><header class="music-head"><div><p>FEYMANFIELD · AUDIO</p><h1 id="music-title">Crear música</h1><small>Genera una pista con ACE-Step 1.5.</small></div><button id="music-close" type="button" aria-label="Cerrar">×</button></header>${banner()}<label class="music-label" for="music-prompt">Estilo y descripción</label><textarea id="music-prompt" maxlength="2000" placeholder="Ej. Synth cinematográfico suave, percusión lenta y ambiente nocturno">${esc(state.prompt)}</textarea><label class="music-switch"><input id="music-instrumental" type="checkbox" ${state.instrumental ? "checked" : ""}><span>Solo instrumental</span></label>${state.instrumental ? "" : `<label class="music-label" for="music-lyrics">Letra</label><textarea id="music-lyrics" maxlength="5000" placeholder="Escribe la letra de la canción">${esc(state.lyrics)}</textarea>`}<div class="music-options"><label>Duración<select id="music-duration"><option value="5" ${state.duration===5?"selected":""}>5 segundos · prueba rápida</option><option value="10" ${state.duration===10?"selected":""}>10 segundos</option><option value="15" ${state.duration===15?"selected":""}>15 segundos</option></select></label><label>Semilla<input id="music-seed" type="number" min="0" max="2147483647" value="${Number(state.seed)||0}"></label></div><div class="music-footer"><span>1 Foton por pista</span><button id="music-generate" type="button" ${state.model?.status!=="ready" || state.job?.status==="queued" || state.job?.status==="running" ? "disabled" : ""}>♫ Generar música</button></div><div id="music-job-area">${jobMarkup()}</div></section></div>`;
    root.querySelector("#music-close").onclick = close;
    root.querySelector(".music-overlay").onclick = event => { if (event.target.classList.contains("music-overlay")) close(); };
    root.querySelector("#music-prompt").oninput = event => { state.prompt = event.target.value; syncGenerate(); };
    root.querySelector("#music-instrumental").onchange = event => { state.instrumental = event.target.checked; render(); };
    root.querySelector("#music-lyrics")?.addEventListener("input", event => { state.lyrics = event.target.value; syncGenerate(); });
    root.querySelector("#music-duration").onchange = event => { state.duration = Number(event.target.value); };
    root.querySelector("#music-seed").oninput = event => { state.seed = Number(event.target.value); };
    root.querySelector("#music-generate").onclick = generate;
    root.querySelector("#music-install-model")?.addEventListener("click", installModel);
    syncGenerate();
  }
  function syncGenerate() {
    const button = root.querySelector("#music-generate");
    if (!button) return;
    const valid = state.prompt.trim() && (state.instrumental || state.lyrics.trim());
    button.disabled = state.model?.status !== "ready" || !valid || ["queued", "running"].includes(state.job?.status);
  }
  async function loadModel() {
    try { state.model = await api("/api/audio/music/model"); }
    catch (error) { state.model = { status: "unavailable", message: error.message }; }
    if (root.querySelector(".music-overlay")) {
      const current = root.querySelector(".music-model-status");
      if (current) current.outerHTML = banner();
      root.querySelector("#music-install-model")?.addEventListener("click", installModel);
      syncGenerate();
    }
  }
  async function installModel() {
    const button = root.querySelector("#music-install-model");
    if (button) button.disabled = true;
    try {
      await api("/api/audio/music/models/download", { method: "POST" });
      state.model = { ...(state.model || {}), status: "downloading" };
      render();
      for (let index = 0; index < 1200; index++) {
        await new Promise(resolve => setTimeout(resolve, 2500));
        await loadModel();
        if (state.model?.status === "ready") return;
        if (state.model?.status === "failed") throw new Error(state.model.error || "La descarga de ACE-Step falló.");
      }
      throw new Error("La preparación de ACE-Step excedió el tiempo esperado.");
    } catch (error) { toast(error.message); await loadModel(); }
  }
  async function loadLatestJob() {
    try {
      const data = await api("/api/audio/music/jobs");
      const job = (data.jobs || [])[0];
      if (job) {
        state.job = job;
        const area = root.querySelector("#music-job-area"); if (area) area.innerHTML = jobMarkup();
        syncGenerate();
        if (["queued", "running"].includes(job.status)) pollJob(job.id);
      }
    } catch {}
  }
  async function generate() {
    const body = { prompt: root.querySelector("#music-prompt").value.trim(), instrumental: state.instrumental,
      lyrics: state.instrumental ? "" : root.querySelector("#music-lyrics")?.value.trim() || "",
      duration_seconds: Number(root.querySelector("#music-duration").value), seed: Number(root.querySelector("#music-seed").value) };
    if (!body.prompt || (!body.instrumental && !body.lyrics)) { toast("Describe el estilo y, si no es instrumental, escribe la letra."); return; }
    state.prompt = body.prompt; state.lyrics = body.lyrics;
    const button = root.querySelector("#music-generate"); button.disabled = true; button.textContent = "Enviando…";
    try {
      const job = await api("/api/audio/music/generate", post("POST", body));
      state.job = { ...job, status: "queued", progress: 0, message: "En espera de la GPU…" };
      await refreshCredits(); render(); pollJob(job.id);
    } catch (error) { toast(error.message); button.disabled = false; button.textContent = "♫ Generar música"; }
  }
  async function pollJob(id) {
    for (let index = 0; index < 1800; index++) {
      await new Promise(resolve => setTimeout(resolve, 2000));
      try { state.job = await api(`/api/audio/music/jobs/${encodeURIComponent(id)}`); }
      catch { return; }
      if (!root.querySelector(".music-overlay")) return;
      const area = root.querySelector("#music-job-area"); if (area) area.innerHTML = jobMarkup();
      syncGenerate();
      if (["completed", "failed"].includes(state.job.status)) return;
    }
  }
  async function refreshCredits() {
    try { const data = await api("/api/credits"); const balance = document.querySelector("#credits-balance"); if (balance) balance.textContent = Number(data.balance || 0).toLocaleString("en-US"); } catch {}
  }
  function close() { root.innerHTML = ""; }
  async function open() {
    document.querySelector("#mode-picker")?.classList.remove("open");
    state.job = null; state.model = null; render();
    await Promise.all([loadModel(), loadLatestJob()]);
  }
  document.addEventListener("click", event => {
    const button = event.target.closest?.('[data-audio-workflow="Music"]');
    if (!button) return;
    event.preventDefault(); event.stopImmediatePropagation(); open();
  }, true);
  document.addEventListener("keydown", event => { if (event.key === "Escape" && root.querySelector(".music-overlay")) close(); });
})();
