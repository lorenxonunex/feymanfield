(() => {
  if (window.__ffLoraTooltipsInit) return;
  window.__ffLoraTooltipsInit = true;

  let dataMap = {};
  fetch("/assets/lora-tooltips-data.json?v=20261204-1")
    .then((r) => (r.ok ? r.json() : {}))
    .then((d) => {
      if (d && typeof d === "object") dataMap = d;
    })
    .catch(() => {});

  const style = document.createElement("style");
  style.textContent = `
    .ff-lora-tooltip {
      position: fixed;
      z-index: 99999;
      max-width: 340px;
      background: rgba(15, 19, 27, 0.97);
      border: 1px solid rgba(216, 255, 87, 0.55);
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.65);
      border-radius: 12px;
      padding: 11px 13px;
      color: #eef3fb;
      font-size: 0.82rem;
      line-height: 1.45;
      pointer-events: none;
      opacity: 0;
      transform: translateY(4px);
      transition: opacity 0.14s ease, transform 0.14s ease;
    }
    .ff-lora-tooltip.visible {
      opacity: 1;
      transform: translateY(0);
    }
    .ff-lora-tt-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      margin-bottom: 5px;
    }
    .ff-lora-tt-head b {
      color: #d8ff57;
      font-size: 0.86rem;
    }
    .ff-lora-tt-base {
      background: rgba(56, 189, 248, 0.16);
      color: #7dd3fc;
      border-radius: 999px;
      padding: 1px 7px;
      font-size: 0.7rem;
      font-weight: 700;
      white-space: nowrap;
    }
    .ff-lora-tt-desc {
      color: #d4dce8;
      margin: 0 0 6px;
    }
    .ff-lora-tt-meta {
      font-size: 0.74rem;
      color: #9aa7bc;
      display: flex;
      flex-direction: column;
      gap: 3px;
    }
    .ff-lora-tt-meta code {
      background: rgba(255, 255, 255, 0.08);
      padding: 1px 5px;
      border-radius: 5px;
      color: #f3f7ff;
    }
  `;
  document.head.appendChild(style);

  const tip = document.createElement("div");
  tip.className = "ff-lora-tooltip";
  tip.setAttribute("role", "tooltip");
  document.body.appendChild(tip);

  let hoverTimer = null;
  let activeRow = null;
  let lastX = 0;
  let lastY = 0;

  const esc = (s) =>
    String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");

  const extractLoraName = (row) => {
    const chk = row.querySelector("[data-lora-check]");
    if (chk) return chk.dataset.loraCheck || "";
    const span = row.querySelector(".advanced-lora-name, .inf-lora-check span");
    if (span) {
      const t = span.getAttribute("data-lora-orig-title") || span.getAttribute("title") || span.textContent || "";
      if (span.getAttribute("title")) {
        span.setAttribute("data-lora-orig-title", span.getAttribute("title"));
        span.removeAttribute("title"); // suppress browser default native tooltip
      }
      return t.replace(/^NEW\s*/i, "").trim();
    }
    return "";
  };

  const positionTip = (x, y) => {
    const pad = 14;
    const w = tip.offsetWidth || 320;
    const h = tip.offsetHeight || 120;
    let left = x + 16;
    let top = y + 16;
    if (left + w + pad > window.innerWidth) left = Math.max(pad, x - w - 14);
    if (top + h + pad > window.innerHeight) top = Math.max(pad, y - h - 14);
    tip.style.left = `${left}px`;
    tip.style.top = `${top}px`;
  };

  const showForRow = (row) => {
    const rawName = extractLoraName(row);
    if (!rawName) return;
    const info = dataMap[rawName.toLowerCase()];
    const title = (info && info.title) || rawName.replace(/\.safetensors$/i, "");
    const base = (info && info.base_model) || "";
    const desc =
      (info && info.description) ||
      "LoRA local instalado en Feyman Engine. Puedes agregarle una descripción personalizada en data/lora_descriptions_custom.json.";
    const triggers = (info && Array.isArray(info.triggers) && info.triggers.length) ? info.triggers.join(", ") : "";
    const weight = (info && info.weight) || "";

    tip.innerHTML = `
      <div class="ff-lora-tt-head">
        <b>${esc(title)}</b>
        ${base ? `<span class="ff-lora-tt-base">${esc(base)}</span>` : ""}
      </div>
      <p class="ff-lora-tt-desc">${esc(desc)}</p>
      <div class="ff-lora-tt-meta">
        ${triggers ? `<div><b>Trigger:</b> <code>${esc(triggers)}</code></div>` : ""}
        ${weight ? `<div><b>Peso recomendado:</b> <code>${esc(weight)}</code></div>` : ""}
        <div style="opacity:0.7;">${esc(rawName)}</div>
      </div>
    `;
    positionTip(lastX, lastY);
    tip.classList.add("visible");
  };

  const hideTip = () => {
    if (hoverTimer) {
      clearTimeout(hoverTimer);
      hoverTimer = null;
    }
    activeRow = null;
    tip.classList.remove("visible");
  };

  document.addEventListener("mouseover", (ev) => {
    const row = ev.target && ev.target.closest ? ev.target.closest(".advanced-lora-row, .inf-lora-row") : null;
    if (!row) {
      if (activeRow) hideTip();
      return;
    }
    if (row === activeRow) return;
    hideTip();
    activeRow = row;
    lastX = ev.clientX;
    lastY = ev.clientY;
    hoverTimer = setTimeout(() => {
      if (activeRow === row) showForRow(row);
    }, 380);
  });

  document.addEventListener("mousemove", (ev) => {
    lastX = ev.clientX;
    lastY = ev.clientY;
    if (tip.classList.contains("visible")) positionTip(lastX, lastY);
  });

  document.addEventListener("mouseout", (ev) => {
    if (!activeRow) return;
    const to = ev.relatedTarget;
    if (!to || !activeRow.contains(to)) hideTip();
  });

  document.addEventListener("scroll", hideTip, true);
})();
