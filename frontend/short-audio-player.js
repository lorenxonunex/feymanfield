(() => {
  const audio = document.querySelector("#short-voice-preview");
  const player = document.querySelector("#short-audio-player");
  if (!audio || !player || player.dataset.bound) return;
  player.dataset.bound = "true";

  const play = player.querySelector(".short-audio-play");
  const elapsed = player.querySelector(".short-audio-elapsed");
  const duration = player.querySelector(".short-audio-duration");
  const rail = player.querySelector(".short-audio-rail");
  const fill = player.querySelector(".short-audio-fill");
  const volume = player.querySelector(".short-audio-volume");
  const volumeButton = player.querySelector(".short-audio-volume-button");
  const time = value => {
    if (!Number.isFinite(value)) return "0:00";
    const seconds = Math.max(0, Math.floor(value));
    return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  };
  const sync = () => {
    const total = Number.isFinite(audio.duration) ? audio.duration : 0;
    elapsed.textContent = time(audio.currentTime);
    duration.textContent = time(total);
    fill.style.width = `${total ? Math.min(100, audio.currentTime / total * 100) : 0}%`;
    play.innerHTML = audio.paused
      ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>'
      : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h4v14H7zm6 0h4v14h-4z"/></svg>';
    play.setAttribute("aria-label", audio.paused ? "Reproducir narración" : "Pausar narración");
    volume.value = String(audio.muted ? 0 : audio.volume);
    volumeButton.setAttribute("aria-label", audio.muted || audio.volume === 0 ? "Activar sonido" : "Silenciar");
    volumeButton.classList.toggle("muted", audio.muted || audio.volume === 0);
    const hasAudio = Boolean(audio.currentSrc || audio.src);
    player.classList.toggle("has-audio", hasAudio);
    player.classList.toggle("hidden", !hasAudio);
  };
  play.addEventListener("click", async () => {
    if (audio.paused) {
      try { await audio.play(); } catch (_) {}
    } else audio.pause();
    sync();
  });
  rail.addEventListener("pointerdown", event => {
    if (!Number.isFinite(audio.duration) || !audio.duration) return;
    const rect = rail.getBoundingClientRect();
    audio.currentTime = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)) * audio.duration;
  });
  volume.addEventListener("input", () => {
    audio.volume = Number(volume.value);
    audio.muted = audio.volume === 0;
    sync();
  });
  volumeButton.addEventListener("click", () => {
    audio.muted = !audio.muted;
    if (!audio.muted && audio.volume === 0) audio.volume = 0.75;
    sync();
  });
  ["loadstart", "loadedmetadata", "durationchange", "timeupdate", "play", "pause", "ended", "volumechange", "emptied"].forEach(name => audio.addEventListener(name, sync));
  sync();
})();
