(() => {
  const field = document.querySelector("#short-developed");
  if (!field || field.dataset.customScrollReady) return;
  field.dataset.customScrollReady = "true";

  const box = document.createElement("div");
  box.className = "short-script-scrollbox";
  field.parentNode.insertBefore(box, field);
  box.appendChild(field);

  const track = document.createElement("div");
  track.className = "short-script-scrollbar";
  track.setAttribute("role", "scrollbar");
  track.setAttribute("aria-label", "Desplazar guion");
  track.setAttribute("aria-controls", field.id);
  track.setAttribute("aria-orientation", "vertical");
  track.tabIndex = 0;
  const thumb = document.createElement("div");
  thumb.className = "short-script-scrollbar-thumb";
  track.appendChild(thumb);
  box.appendChild(track);

  let dragStart = null;
  const update = () => {
    const range = Math.max(0, field.scrollHeight - field.clientHeight);
    const trackHeight = track.clientHeight;
    const thumbHeight = range ? Math.max(34, trackHeight * field.clientHeight / field.scrollHeight) : trackHeight;
    const thumbRange = Math.max(0, trackHeight - thumbHeight);
    const top = range ? thumbRange * field.scrollTop / range : 0;
    thumb.style.height = `${thumbHeight}px`;
    thumb.style.transform = `translateY(${top}px)`;
    track.classList.toggle("scrollable", range > 0);
    track.setAttribute("aria-valuemin", "0");
    track.setAttribute("aria-valuemax", String(range));
    track.setAttribute("aria-valuenow", String(Math.round(field.scrollTop)));
  };
  const setScrollFromPointer = event => {
    const rect = track.getBoundingClientRect();
    const thumbHeight = thumb.getBoundingClientRect().height;
    const thumbRange = Math.max(1, rect.height - thumbHeight);
    const offset = dragStart?.offset ?? thumbHeight / 2;
    const position = Math.max(0, Math.min(thumbRange, event.clientY - rect.top - offset));
    field.scrollTop = Math.max(0, field.scrollHeight - field.clientHeight) * position / thumbRange;
  };
  field.addEventListener("scroll", update, { passive: true });
  window.addEventListener("resize", update);
  track.addEventListener("pointerdown", event => {
    event.preventDefault();
    if (event.target === thumb) {
      dragStart = { offset: event.clientY - thumb.getBoundingClientRect().top };
      thumb.setPointerCapture(event.pointerId);
    } else {
      dragStart = null;
      setScrollFromPointer(event);
    }
  });
  thumb.addEventListener("pointermove", event => { if (dragStart) setScrollFromPointer(event); });
  thumb.addEventListener("pointerup", () => { dragStart = null; });
  track.addEventListener("keydown", event => {
    if (event.key === "ArrowDown") field.scrollTop += 40;
    else if (event.key === "ArrowUp") field.scrollTop -= 40;
    else if (event.key === "PageDown") field.scrollTop += field.clientHeight;
    else if (event.key === "PageUp") field.scrollTop -= field.clientHeight;
    else return;
    event.preventDefault();
  });
  new ResizeObserver(update).observe(field);
  requestAnimationFrame(update);
})();
