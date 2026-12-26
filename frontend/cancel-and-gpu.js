(() => {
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

  // 1) Multi-GPU selector (Auto + all detected GPUs)
  const gpuSelect = document.querySelector("#gpu-select");
  if (gpuSelect) {
    const STORAGE_KEY = "feymanfield_selected_gpu";
    let saved = localStorage.getItem(STORAGE_KEY) || "auto";

    async function refreshGpus() {
      try {
        const res = await fetch("/api/gpus", { cache: "no-store", credentials: "same-origin" });
        if (!res.ok) return;
        const data = await res.json();
        const gpus = Array.isArray(data.gpus) ? data.gpus : [];
        const current = gpuSelect.value || saved || "auto";
        const idleCount = gpus.filter((g) => g.available && !g.busy).length;
        const totalActive = gpus.filter((g) => g.available).length;
        const autoText = totalActive > 1
          ? `⚡ GPU: Auto (${idleCount}/${totalActive} libres)`
          : (idleCount > 0 ? "⚡ GPU: Auto (libre)" : "⚡ GPU: Auto (en cola)");

        const opts = [`<option value="auto">${esc(autoText)}</option>`];
        for (const g of gpus) {
          const dot = !g.available ? "⚪" : (g.busy ? "🟡" : "🟢");
          const stateText = !g.available ? "sin motor" : (g.busy ? `ocupada · ${g.in_flight}` : "libre");
          const vram = g.vram_total_gb ? ` · ${g.vram_total_gb.toFixed(0)}GB` : "";
          opts.push(
            `<option value="${g.id}" ${g.available ? "" : "disabled"}>${dot} ${esc(g.label)}${vram} (${stateText})</option>`
          );
        }
        gpuSelect.innerHTML = opts.join("");
        if ([...gpuSelect.options].some((o) => o.value === current && !o.disabled)) {
          gpuSelect.value = current;
        } else {
          gpuSelect.value = "auto";
        }
      } catch (_) {}
    }

    gpuSelect.addEventListener("change", () => {
      saved = gpuSelect.value || "auto";
      localStorage.setItem(STORAGE_KEY, saved);
    });
    gpuSelect.addEventListener("focus", refreshGpus);
    refreshGpus();
    setInterval(refreshGpus, 12000);
  }

  // 2) Keep Fast Conv / NAD VAE selection synced
  document.addEventListener("change", (e) => {
    if (e.target && e.target.name === "advanced-vae" && typeof window.advancedVideoVae !== "undefined") {
      window.advancedVideoVae = e.target.value || "fast";
    }
  });

  // 3) Cancel & delete ALL active jobs button
  const activeStatuses = new Set(["queued", "downloading", "running", "processing", "cancelling"]);

  function resetStageUI() {
    try {
      if (typeof generationClock !== "undefined" && generationClock && generationClock.interval) {
        clearInterval(generationClock.interval);
        generationClock.interval = null;
        generationClock.jobId = null;
      }
      if (typeof memoryGaugeTimer !== "undefined" && memoryGaugeTimer) {
        clearInterval(memoryGaugeTimer);
        memoryGaugeTimer = null;
        memoryGaugeJobId = null;
      }
      if (typeof activeJob !== "undefined") {
        activeJob = null;
      }
    } catch (_) {}
    document.querySelector("#stage-running")?.classList.add("hidden");
    document.querySelector(".stage-empty")?.classList.remove("hidden");
    const footer = document.querySelector("#stage-footer");
    if (footer) footer.textContent = "Explora tus posibilidades";
  }

  async function postJson(url) {
    const res = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    return { ok: res.ok, status: res.status, data: await res.json().catch(() => ({})) };
  }

  document.addEventListener("click", async (event) => {
    const btn = event.target?.closest?.("#cancel-generation");
    if (!btn || btn.disabled) return;
    btn.disabled = true;
    const prevText = btn.textContent;
    btn.textContent = "Cancelando…";
    resetStageUI();
    try {
      const listRes = await fetch("/api/generations", { cache: "no-store", credentials: "same-origin" });
      const listData = listRes.ok ? await listRes.json() : { generations: [] };
      const all = Array.isArray(listData.generations) ? listData.generations : [];
      const targets = all.filter((j) => activeStatuses.has(String(j.status || "").toLowerCase()));
      if (!targets.length) {
        showToast("No hay trabajos activos; espacio limpiado.");
        return;
      }
      for (const job of targets) {
        await postJson(`/api/generations/${encodeURIComponent(job.id)}/cancel`).catch(() => {});
      }
      showToast(`Cancelando ${targets.length} trabajo(s) en el motor…`);
      for (let attempt = 0; attempt < 25; attempt++) {
        await new Promise((r) => setTimeout(r, 800));
        const checkRes = await fetch("/api/generations", { cache: "no-store", credentials: "same-origin" }).catch(() => null);
        const checkData = checkRes && checkRes.ok ? await checkRes.json().catch(() => ({})) : {};
        const stillActive = targets.some((t) => {
          const found = (checkData.generations || []).find((g) => g.id === t.id);
          return found && activeStatuses.has(String(found.status || "").toLowerCase());
        });
        if (!stillActive) break;
      }
      let deleted = 0;
      for (const job of targets) {
        const del = await postJson(`/api/generations/${encodeURIComponent(job.id)}/delete`).catch(() => ({ ok: false }));
        if (del.ok) deleted++;
      }
      if (typeof window.refreshCredits === "function") await window.refreshCredits();
      showToast(deleted > 0 ? `Cancelado(s) y eliminado(s) ${deleted} trabajo(s).` : "Cancelación aplicada en el motor.");
    } catch (err) {
      showToast(err?.message || "No se pudo cancelar el trabajo.");
    } finally {
      btn.disabled = false;
      btn.textContent = prevText;
    }
  });
})();

// 4) Model precision / quantization selector (below model dropdown)
(() => {
  const sel = document.querySelector("#precision-select");
  const hint = document.querySelector("#precision-vram-hint");
  if (!sel) return;
  const KEY = "feymanfield_precision";
  const saved = localStorage.getItem(KEY) || "auto";
  if ([...sel.options].some((o) => o.value === saved)) sel.value = saved;

  function syncHint() {
    if (!hint) return;
    const v = sel.value || "auto";
    const highVram = v === "fp8" || v === "bf16" || v === "fp16";
    hint.classList.toggle("is-high-vram", highVram);
    if (v === "bf16") {
      hint.textContent = "⚠ Usar BF16 solo si tienes 24–32 GB+ VRAM (ej. RTX 4090 / 5090). Puede descargar pesos BF16.";
    } else if (v === "fp8") {
      hint.textContent = "⚠ Usar FP8 solo si tienes 24 GB+ VRAM (RTX 40xx / 50xx).";
    } else if (v === "fp16") {
      hint.textContent = "⚠ Usar FP16 solo si tienes 24 GB+ VRAM. En LTX se recomienda INT8 / BF16.";
    } else {
      hint.textContent = "Usar FP8 / BF16 solo si tienes 24 GB+ VRAM (ej. RTX 4090 / 5090).";
    }
  }
  sel.addEventListener("change", () => {
    localStorage.setItem(KEY, sel.value || "auto");
    syncHint();
  });
  syncHint();
})();
