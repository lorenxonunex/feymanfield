(() => {
  const toggleBtn = document.getElementById("agent-mode-toggle");
  const panel = document.getElementById("agent-chat-panel");
  const composer = document.querySelector("#view-create .composer");
  if (!toggleBtn || !panel || !composer) return;

  const exitBtn = document.getElementById("agent-mode-exit");
  const resetBtn = document.getElementById("agent-chat-reset");
  const messagesEl = document.getElementById("agent-chat-messages");
  const emptyStateEl = document.getElementById("agent-empty-state");
  const inputEl = document.getElementById("agent-chat-input");
  const sendBtn = document.getElementById("agent-chat-send");
  const attachInput = document.getElementById("agent-attach-input");
  const attachChip = document.getElementById("agent-attach-chip");
  const attachName = document.getElementById("agent-attach-name");
  const attachClear = document.getElementById("agent-attach-clear");

  let sessionId = `agent-${Date.now()}`;
  let busy = false;
  let attachmentPath = "";

  const esc = (v) =>
    String(v ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[c]));

  const enterAgentMode = () => {
    composer.classList.add("agent-mode-active");
    panel.classList.remove("hidden");
    inputEl?.focus();
  };

  const exitAgentMode = () => {
    panel.classList.add("hidden");
    composer.classList.remove("agent-mode-active");
  };

  toggleBtn.addEventListener("click", enterAgentMode);
  exitBtn?.addEventListener("click", exitAgentMode);

  const appendMessage = (role, text, toolsUsed = [], pendingJobs = []) => {
    emptyStateEl?.classList.add("hidden");
    const box = document.createElement("div");
    box.className = `agent-msg ${role}`;
    const roleLabel = role === "user" ? "Tú" : "Agente Feyman";
    let html = `<span class="agent-msg-role">${roleLabel}</span><div class="agent-msg-text">${esc(text)}</div>`;
    if (toolsUsed.length) {
      const pills = toolsUsed
        .map((t) => `<span class="agent-tool-pill">⚙ ${esc(t.name)}</span>`)
        .join("");
      html += `<div class="agent-tools-row">${pills}</div>`;
    }
    box.innerHTML = html;
    messagesEl.appendChild(box);
    for (const job of pendingJobs) {
      attachLiveJobCard(box, job);
    }
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return box;
  };

  const pollUrlForJob = (job) =>
    `/api/agent/job-status?job_id=${encodeURIComponent(job.job_id)}&kind=${encodeURIComponent(job.kind || "generation")}`;

  const attachLiveJobCard = (parentBox, job) => {
    const card = document.createElement("div");
    card.className = "agent-job-card";
    card.innerHTML = `
      <div class="agent-job-head">
        <span>${esc(job.model_id || job.kind)} · <b>en cola</b></span>
        <span class="agent-job-pct">0%</span>
      </div>
      <div class="agent-job-bar"><i></i></div>
      <div class="agent-job-media"></div>
    `;
    parentBox.appendChild(card);

    const statusLabel = card.querySelector(".agent-job-head b");
    const pctLabel = card.querySelector(".agent-job-pct");
    const barFill = card.querySelector(".agent-job-bar i");
    const mediaHost = card.querySelector(".agent-job-media");

    const url = pollUrlForJob(job);
    const tick = async () => {
      try {
        const res = await fetch(url, { credentials: "same-origin", cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        const st = String(data.status || "");
        const pct = Math.max(0, Math.min(100, Number(data.progress || (st === "completed" ? 100 : 0))));
        statusLabel.textContent = data.message || st || "procesando";
        pctLabel.textContent = `${Math.round(pct)}%`;
        barFill.style.width = `${pct}%`;

        if (st === "completed") {
          const outUrl =
            data.output_url ||
            (Array.isArray(data.output_files) && data.output_files[0]
              ? `/api/outputs/${encodeURIComponent(data.output_files[0])}`
              : "");
          if (outUrl) {
            if (job.kind === "video" || /\.(mp4|webm|mov)$/i.test(outUrl)) {
              mediaHost.innerHTML = `<video controls playsinline preload="metadata" src="${esc(outUrl)}"></video><a class="agent-job-download" href="${esc(outUrl)}" download>Descargar video ↗</a>`;
            } else if (job.kind === "audio" || job.kind === "music" || /\.(wav|mp3|ogg|m4a)$/i.test(outUrl)) {
              mediaHost.innerHTML = `<audio controls src="${esc(outUrl)}"></audio><a class="agent-job-download" href="${esc(outUrl)}" download>Descargar audio ↗</a>`;
            } else {
              mediaHost.innerHTML = `<img src="${esc(outUrl)}" alt="Resultado generado"><a class="agent-job-download" href="${esc(outUrl)}" download>Descargar imagen ↗</a>`;
            }
          }
          messagesEl.scrollTop = messagesEl.scrollHeight;
          return;
        }
        if (st === "error" || st === "failed" || st === "cancelled") {
          statusLabel.textContent = data.error || st;
          return;
        }
      } catch (_) {}
      setTimeout(tick, 2000);
    };
    setTimeout(tick, 1200);
  };

  const sendMessage = async (overrideText) => {
    if (busy) return;
    const text = String(overrideText ?? inputEl.value ?? "").trim();
    if (!text) return;
    if (!overrideText) inputEl.value = "";
    busy = true;
    sendBtn.disabled = true;
    sendBtn.textContent = "Pensando…";

    appendMessage("user", text);
    const thinkingEl = document.createElement("div");
    thinkingEl.className = "agent-msg agent";
    thinkingEl.innerHTML = `
      <span class="agent-msg-role">Agente Feyman</span>
      <div class="agent-thinking-box">
        <div class="agent-thinking-row">
          <span class="agent-thinking-dots"><span></span><span></span><span></span></span>
          <span class="agent-thinking-label">Pensando y preparando herramientas…</span>
          <span class="agent-thinking-timer">0s</span>
        </div>
        <div class="agent-thinking-shimmer"></div>
      </div>
    `;
    messagesEl.appendChild(thinkingEl);
    messagesEl.scrollTop = messagesEl.scrollHeight;

    const thinkingStart = Date.now();
    const thinkingLabel = thinkingEl.querySelector(".agent-thinking-label");
    const thinkingTimer = thinkingEl.querySelector(".agent-thinking-timer");
    const thinkingInterval = setInterval(() => {
      const sec = Math.floor((Date.now() - thinkingStart) / 1000);
      if (thinkingTimer) thinkingTimer.textContent = `${sec}s`;
      if (thinkingLabel) {
        if (sec >= 12) thinkingLabel.textContent = "Ejecutando herramientas creativas en FeymanField…";
        else if (sec >= 5) thinkingLabel.textContent = "Optimizando prompt y seleccionando modelo…";
      }
    }, 500);

    try {
      const res = await fetch("/api/agent/chat", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          message: text,
          attachment_path: attachmentPath,
        }),
      });
      const data = await res.json().catch(() => ({}));
      clearInterval(thinkingInterval);
      thinkingEl.remove();
      if (!res.ok) {
        appendMessage("agent", data.detail || "No se pudo completar la respuesta del agente.");
      } else {
        appendMessage("agent", data.reply || "Listo.", data.tools_used || [], data.pending_jobs || []);
        if (attachmentPath) {
          attachmentPath = "";
          attachChip?.classList.add("hidden");
        }
      }
    } catch (err) {
      clearInterval(thinkingInterval);
      thinkingEl.remove();
      appendMessage("agent", `Error de conexión: ${err.message}`);
    } finally {
      busy = false;
      sendBtn.disabled = false;
      sendBtn.textContent = "Enviar ↗";
      inputEl?.focus();
    }
  };

  sendBtn?.addEventListener("click", () => void sendMessage());
  inputEl?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void sendMessage();
    }
  });

  panel.querySelectorAll(".agent-suggestion-chip").forEach((chip) => {
    chip.addEventListener("click", () => void sendMessage(chip.dataset.prompt || chip.textContent));
  });

  resetBtn?.addEventListener("click", async () => {
    try {
      await fetch("/api/agent/reset", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId }),
      });
    } catch (_) {}
    sessionId = `agent-${Date.now()}`;
    messagesEl.querySelectorAll(".agent-msg").forEach((el) => el.remove());
    emptyStateEl?.classList.remove("hidden");
  });

  attachInput?.addEventListener("change", async () => {
    const file = attachInput.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    attachName.textContent = `Subiendo ${file.name}…`;
    attachChip?.classList.remove("hidden");
    try {
      const res = await fetch("/api/uploads", {
        method: "POST",
        credentials: "same-origin",
        body: form,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo subir la imagen.");
      attachmentPath = data.path || data.url || "";
      attachName.textContent = `📎 ${file.name}`;
    } catch (err) {
      attachmentPath = "";
      attachChip?.classList.add("hidden");
      appendMessage("agent", `No se pudo adjuntar la imagen: ${err.message}`);
    } finally {
      attachInput.value = "";
    }
  });

  attachClear?.addEventListener("click", () => {
    attachmentPath = "";
    attachChip?.classList.add("hidden");
  });

  // Ajustes IA / Hermes modal
  const settingsOpen = document.getElementById("agent-settings-open");
  const settingsModal = document.getElementById("agent-settings-modal");
  const settingsClose = document.getElementById("agent-settings-close");
  const settingsForm = document.getElementById("agent-settings-form");
  const setMode = document.getElementById("agent-set-mode");
  const setHermesBin = document.getElementById("agent-set-hermes-bin");
  const setHermesStatus = document.getElementById("agent-set-hermes-status");
  const setLlmUrl = document.getElementById("agent-set-llm-url");
  const setLlmModel = document.getElementById("agent-set-llm-model");
  const setApiKey = document.getElementById("agent-set-api-key");
  const setKeyStatus = document.getElementById("agent-set-key-status");
  const settingsMsg = document.getElementById("agent-settings-msg");

  const loadAgentSettings = async () => {
    if (!settingsModal) return;
    settingsMsg.textContent = "Cargando…";
    try {
      const res = await fetch("/api/agent/settings", { credentials: "same-origin", cache: "no-store" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudieron cargar los ajustes.");
      setMode.value = data.agent_mode || "hermes";
      setHermesBin.value = data.hermes_bin || "";
      setHermesStatus.textContent = data.hermes_available
        ? "✓ Binario de Hermes detectado en el equipo."
        : "⚠ No se encontró ese binario de Hermes (usará API LLM como respaldo).";
      setLlmUrl.value = data.llm_remote_url || "";
      setLlmModel.value = data.llm_model_id || "";
      setApiKey.value = "";
      setKeyStatus.textContent = data.has_api_key
        ? "✓ Hay una API key guardada en wgp_config.json."
        : "Sin API key configurada todavía.";
      settingsMsg.textContent = "";
    } catch (err) {
      settingsMsg.textContent = err.message;
    }
  };

  settingsOpen?.addEventListener("click", () => {
    settingsModal?.classList.remove("hidden");
    settingsModal?.setAttribute("aria-hidden", "false");
    void loadAgentSettings();
  });
  const closeSettings = () => {
    settingsModal?.classList.add("hidden");
    settingsModal?.setAttribute("aria-hidden", "true");
  };
  settingsClose?.addEventListener("click", closeSettings);
  settingsModal?.addEventListener("click", (e) => {
    if (e.target === settingsModal) closeSettings();
  });
  settingsForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    settingsMsg.textContent = "Guardando…";
    try {
      const res = await fetch("/api/agent/settings", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          agent_mode: setMode.value,
          hermes_bin: setHermesBin.value.trim(),
          llm_remote_url: setLlmUrl.value.trim(),
          llm_model_id: setLlmModel.value.trim(),
          api_key: setApiKey.value.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudieron guardar los ajustes.");
      setApiKey.value = "";
      setHermesStatus.textContent = data.hermes_available
        ? "✓ Binario de Hermes detectado."
        : "⚠ Binario no encontrado en esa ruta.";
      setKeyStatus.textContent = data.has_api_key
        ? "✓ API key guardada."
        : "Sin API key configurada.";
      settingsMsg.textContent = "✓ Ajustes guardados.";
    } catch (err) {
      settingsMsg.textContent = err.message;
    }
  });
})();
