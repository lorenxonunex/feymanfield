"""Resolve media tools from PATH or Maestro's bundled wrappers."""

import shutil
from pathlib import Path


def resolve_media_tool(name, app_dir=None):
    found = shutil.which(name)
    if found:
        return found
    root = Path(app_dir) if app_dir else Path(__file__).resolve().parents[2]
    bundled = root / "ffmpeg_wrappers" / name
    return str(bundled) if bundled.is_file() else name
