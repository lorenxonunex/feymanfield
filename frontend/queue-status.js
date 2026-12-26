(() => {
  if (window.__feymanfieldQueueStatusInit) return;
  window.__feymanfieldQueueStatusInit = true;

  function fmtEta(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    if (s < 60) return `~${s} s`;
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return rem ? `~${m} min ${rem} s` : `~${m} min`;
  }

  function ensureBar() {
    let bar = document.getElementById("gpu-queue-bar");
    if (bar) return bar;
    bar = document.createElement("div");
    bar.id = "gpu-queue-bar";
    bar.className = "gpu-queue-bar idle";
    bar.setAttribute("role", "status");
    bar.setAttribute("aria-live", "polite");
    const target = document.querySelector("header .actions") || document.querySelector(".header-actions");
    if (target) {
      target.prepend(bar);
    } else {
      bar.classList.add("floating");
      document.body.appendChild(bar);
    }
    return bar;
  }

  async function syncAccountChip() {
    try {
      const res = await fetch("/api/auth/session", { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      const user = data?.user;
      if (!user) return;
      const nameEl = document.getElementById("account-name");
      const gpuEl = document.getElementById("account-gpu");
      if (nameEl) {
        const label = user.display_name || user.username || "Usuario";
        nameEl.textContent = label;
      }
      if (gpuEl) {
        gpuEl.textContent = `GPU ${Number(user.gpu_id || 0) + 1}`;
      }
    } catch (_err) {
      // ignore transient errors
    }
  }

  async function refreshQueue() {
    try {
      const res = await fetch("/api/queue-status", { cache: "no-store" });
      if (!res.ok) return;
      const q = await res.json();
      const bar = ensureBar();
      const gpus = q.active_gpus || 1;
      const gpuLabel = gpus === 1 ? "1 GPU" : `${gpus} GPUs`;
      if ((q.total_in_flight || 0) === 0) {
        bar.className = "gpu-queue-bar idle";
        bar.innerHTML = `<span class="q-dot"></span><b>${gpuLabel} lista${gpus > 1 ? "s" : ""}</b> · Sin cola`;
      } else {
        const parts = [];
        if (q.running_count) parts.push(`${q.running_count} en curso`);
        if (q.queued_count) parts.push(`${q.queued_count} en espera`);
        const etaSec = q.estimated_wait_seconds || q.max_queue_eta_seconds || 0;
        const etaText = etaSec > 0 ? ` · Espera aprox. ${fmtEta(etaSec)}` : "";
        bar.className = "gpu-queue-bar busy";
        bar.innerHTML = `<span class="q-dot"></span><b>Cola ${gpuLabel}:</b> ${parts.join(" · ")}${etaText}`;
      }
    } catch (_err) {
      // ignore transient poll errors
    }
  }

  function start() {
    syncAccountChip();
    refreshQueue();
    setInterval(refreshQueue, 4000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
