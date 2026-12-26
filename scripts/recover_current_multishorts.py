#!/usr/bin/env python3
"""Wait for the active MultiShort, then queue the interrupted current series."""

import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
JOBS_FILE = ROOT / "data" / "short_video_jobs.json"
LOG_FILE = ROOT / "logs" / "short-recovery-watchdog.log"
CURRENT_ID = "41f353d83947459da73ea59a77f90691"
RECOVERY_IDS = (
    "e60532e51be945a987c4e0d0594d15a2",
    "9ddc85019ef94cebaf647d449a59d784",
    CURRENT_ID,
)


def log(message):
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now().astimezone().isoformat(timespec='seconds')} {message}"
    with LOG_FILE.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    print(line, flush=True)


def read_jobs():
    for _ in range(10):
        try:
            return json.loads(JOBS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            time.sleep(1)
    raise RuntimeError("No se pudo leer short_video_jobs.json de forma estable")


def write_jobs(jobs):
    temporary = JOBS_FILE.with_suffix(".recovery.tmp")
    temporary.write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, JOBS_FILE)


def job_by_id(jobs, operation_id):
    return next((job for job in jobs if job.get("id") == operation_id), None)


def prepare_recovery(jobs):
    queued = []
    for order, operation_id in enumerate(RECOVERY_IDS, 1):
        job = job_by_id(jobs, operation_id)
        if not job or job.get("status") == "completed":
            continue
        statuses = list(job.get("clip_statuses") or [])
        work_dir = ROOT / "data" / "video_jobs" / operation_id
        for index, status in enumerate(statuses):
            clip_path = work_dir / f"clip_{index + 1:02d}.mp4"
            if status.get("status") != "completed" or not clip_path.is_file():
                statuses[index] = {"status": "pending", "progress": 0}
        job.update(
            status="queued",
            phase="queued",
            progress=0,
            error="",
            message="En cola de recuperación automática",
            cancel_requested=False,
            recovery_requested=True,
            recovery_order=order,
            recovery_attempts=0,
            clip_statuses=statuses,
        )
        queued.append(operation_id)
    return queued


def main():
    log(f"Vigilando el Short activo {CURRENT_ID}")
    while True:
        jobs = read_jobs()
        current = job_by_id(jobs, CURRENT_ID)
        if not current:
            raise RuntimeError(f"No existe la operación activa {CURRENT_ID}")
        status = str(current.get("status") or "")
        if status in {"completed", "failed", "cancelled"}:
            log(f"El Short activo terminó con estado {status}")
            break
        time.sleep(15)

    # The producer is no longer writing this operation. Mark only the current
    # series and let FeymanField's startup recovery worker run it sequentially.
    jobs = read_jobs()
    queued = prepare_recovery(jobs)
    if not queued:
        log("No quedaron Shorts pendientes; no es necesario reiniciar")
        return
    write_jobs(jobs)
    log("Recuperaciones preparadas: " + ", ".join(queued))
    subprocess.run(
        ["systemctl", "--user", "restart", "feymanfield.service"],
        check=True,
        timeout=90,
    )
    log("FeymanField reiniciado; la recuperación secuencial quedó activa")

    while True:
        jobs = read_jobs()
        states = {operation_id: (job_by_id(jobs, operation_id) or {}).get("status") for operation_id in queued}
        log("Estado: " + ", ".join(f"{key[:8]}={value}" for key, value in states.items()))
        if all(value in {"completed", "failed", "cancelled"} for value in states.values()):
            return
        time.sleep(60)


if __name__ == "__main__":
    main()
