"""Private, local-only settings shared by FeymanField and the MCP server."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SETTINGS_FILE = ROOT / "settings" / "settings.local.json"

FIELD_MAP = {
    "default_user": ("profile", "default_user"),
    "display_name": ("profile", "display_name"),
    "engine_urls": ("services", "engine_urls"),
    "strata_url": ("services", "strata_url"),
    "mcp_public_url": ("services", "mcp_public_url"),
    "youtube_redirect_uri": ("services", "youtube_redirect_uri"),
    "checkpoints_dir": ("paths", "checkpoints_dir"),
    "loras_dir": ("paths", "loras_dir"),
    "pi_h3_models_dir": ("paths", "pi_h3_models_dir"),
    "omnivoice_model_dir": ("paths", "omnivoice_model_dir"),
    "prompt_model_path": ("paths", "prompt_model_path"),
    "agent_mode": ("agent", "mode"),
    "hermes_bin": ("agent", "hermes_bin"),
    "llm_remote_url": ("agent", "llm_remote_url"),
    "llm_model_id": ("agent", "llm_model_id"),
}
SECRET_FIELDS = {
    "youtube_client_id": ("credentials", "youtube_client_id"),
    "youtube_client_secret": ("credentials", "youtube_client_secret"),
    "youtube_refresh_token": ("credentials", "youtube_refresh_token"),
    "openai_api_key": ("credentials", "openai_api_key"),
    "mcp_bearer_token": ("credentials", "mcp_bearer_token"),
}
MAX_FIELD_LENGTH = 8192


def settings_file() -> Path:
    return Path(os.environ.get("FEYMAN_SETTINGS_FILE") or DEFAULT_SETTINGS_FILE).expanduser()


def load_private_settings() -> dict[str, Any]:
    path = settings_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def get_setting(section: str, key: str, default: Any = "") -> Any:
    return (load_private_settings().get(section) or {}).get(key, default)


def _store_setting(data: dict[str, Any], field: str, value: Any) -> None:
    section, key = field.split(".", 1)
    child = data.setdefault(section, {})
    if not isinstance(child, dict):
        child = data[section] = {}
    child[key] = value


def update_section(section: str, values: dict[str, Any]) -> dict[str, Any]:
    data = load_private_settings()
    current = data.get(section)
    if not isinstance(current, dict):
        current = data[section] = {}
    current.update(values)
    _write_private(data)
    return data


def _write_private(data: dict[str, Any]) -> None:
    path = settings_file()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd, temporary = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def public_settings() -> dict[str, Any]:
    data = load_private_settings()
    result: dict[str, Any] = {}
    for field, (section, key) in FIELD_MAP.items():
        values = data.get(section) if isinstance(data.get(section), dict) else {}
        result[field] = values.get(key, "")
    credentials = data.get("credentials") if isinstance(data.get("credentials"), dict) else {}
    for field, (section, key) in SECRET_FIELDS.items():
        values = data.get(section) if isinstance(data.get(section), dict) else {}
        result[f"has_{field}"] = bool(values.get(key))
    return result


def save_public_settings(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("La configuración debe ser un objeto.")
    data = load_private_settings()
    for field, (section, key) in FIELD_MAP.items():
        if field not in payload:
            continue
        value = str(payload.get(field) or "").strip()
        if len(value) > MAX_FIELD_LENGTH:
            raise ValueError(f"{field} supera el máximo de longitud permitido.")
        _store_setting(data, f"{section}.{key}", value)
    clear_fields = payload.get("clear_secrets") or []
    if not isinstance(clear_fields, list):
        raise ValueError("clear_secrets debe ser una lista.")
    for field, (section, key) in SECRET_FIELDS.items():
        values = data.setdefault(section, {})
        if field in clear_fields:
            values.pop(key, None)
        elif field in payload:
            value = str(payload.get(field) or "").strip()
            if value:
                if len(value) > MAX_FIELD_LENGTH:
                    raise ValueError(f"{field} supera el máximo de longitud permitido.")
                values[key] = value
    _write_private(data)
    return public_settings()
