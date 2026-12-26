"""Authenticated forwarding to the Strata service configured for this installation."""
import http.client
import json
import os
from urllib.parse import urlparse

try:
    from .settings_store import get_setting
except ImportError:
    from settings_store import get_setting


def forward(handler, action):
    if action not in ("models", "chat"):
        return handler.send_json({"detail": "Operación de Strata desconocida."}, 400)
    base = str(os.getenv("FEYMAN_STRATA_URL") or get_setting("services", "strata_url", "")).strip()
    parsed = urlparse(base if "://" in base else ("http://" + base if base else ""))
    if not parsed.hostname:
        return handler.send_json({"detail": "Configura la URL de Strata en Ajustes."}, 503)
    headers = {"Accept": "application/json"}
    token = handler.headers.get("Authorization", "")
    if token.startswith("Bearer "): headers["Authorization"] = token
    path = (parsed.path.rstrip("/") or "") + "/v1/models"
    body = None
    if action == "chat":
        try:
            length = int(handler.headers.get("Content-Length", "0"))
            if not 0 < length <= 1048576: raise ValueError()
            data = json.loads(handler.rfile.read(length)); model, messages = data["model"], data["messages"]
            if not isinstance(model, str) or not model.strip() or not isinstance(messages, list) or not 1 <= len(messages) <= 32: raise ValueError()
            clean = []
            for message in messages:
                role, text = message["role"], message["content"]
                if role not in ("system", "user", "assistant") or not isinstance(text, str): raise ValueError()
                clean.append({"role": role, "content": text})
        except (KeyError, TypeError, ValueError): return handler.send_json({"detail": "Revisa el modelo y los mensajes de chat."}, 400)
        path = (parsed.path.rstrip("/") or "") + "/v1/chat/completions"
        body = json.dumps({"model": model, "messages": clean, "stream": False, "chat_template_kwargs": {"enable_thinking": False}}).encode()
        headers["Content-Type"] = "application/json"
    conn_class = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    conn = conn_class(parsed.hostname, parsed.port, timeout=8)
    try:
        conn.connect(); conn.sock.settimeout(180 if body else 15)
        conn.request("POST" if body else "GET", path, body=body, headers=headers)
        response = conn.getresponse()
        if response.status != 200: return handler.send_json({"detail": f"Strata respondió HTTP {response.status}. Revisa el modelo y la clave."}, response.status if 400 <= response.status < 600 else 502)
        payload = json.loads(response.read(4 * 1024 * 1024))
        if not isinstance(payload, dict): raise ValueError()
        return handler.send_json(payload)
    except TimeoutError: return handler.send_json({"detail": "Strata tardó demasiado. Comprueba si el modelo está ocupado."}, 504)
    except (OSError, ValueError, http.client.HTTPException): return handler.send_json({"detail": "No se pudo obtener una respuesta válida de Strata."}, 502)
    finally: conn.close()
