"""YouTube Data API v3 & Analytics API OAuth 2.0 integration for FeymanField MCP Server.

Supports:
- OAuth 2.0 authorization URL generation, token exchange/refresh
- Channel listing, existing video listing, thumbnails, and YouTube Analytics (views, CTR, retention, subscribers)
- Private video upload with title, description, tags, category, audience (madeForKids),
  synthetic media declaration (containsSyntheticMedia), and custom thumbnail
- Explicit, independent publish action and America/Tijuana scheduled publishing
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx
try:
    from app.settings_store import get_setting, load_private_settings
except Exception:
    def get_setting(section, key, default=""):
        return default
    def load_private_settings():
        return {}

DEFAULT_USER = str(get_setting("profile", "default_user", "default")).strip() or "default"

OAUTH_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
YT_API_BASE = "https://www.googleapis.com/youtube/v3"
YT_UPLOAD_BASE = "https://www.googleapis.com/upload/youtube/v3"
YT_ANALYTICS_BASE = "https://youtubeanalytics.googleapis.com/v2"
TIJUANA_TZ = ZoneInfo("America/Tijuana")

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


class YouTubeOAuthError(RuntimeError):
    """Structured YouTube OAuth/API error."""

    def __init__(self, message: str, *, code: str = "youtube_error") -> None:
        super().__init__(message)
        self.code = code


class YouTubeOAuthManager:
    """Manages per-user YouTube OAuth 2.0 tokens, uploads, analytics, and schedules."""

    def __init__(self, *, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.tokens_file = data_dir / "mcp_youtube_tokens.json"
        self.schedules_file = data_dir / "mcp_youtube_schedules.json"
        self.client_secret_file = Path(
            os.getenv("FEYMAN_YOUTUBE_CLIENT_SECRET_FILE", str(data_dir / "youtube_client_secret.json"))
        )
        self._pending_states: dict[str, dict[str, Any]] = {}

    def _load_client_config(self) -> tuple[str, str]:
        credentials = (load_private_settings().get("credentials") or {})
        cid = (os.getenv("FEYMAN_YOUTUBE_CLIENT_ID") or credentials.get("youtube_client_id") or "").strip()
        csec = (os.getenv("FEYMAN_YOUTUBE_CLIENT_SECRET") or credentials.get("youtube_client_secret") or "").strip()
        if cid and csec:
            return cid, csec
        if self.client_secret_file.is_file():
            raw = json.loads(self.client_secret_file.read_text(encoding="utf-8"))
            section = raw.get("installed") or raw.get("web") or raw
            cid = str(section.get("client_id") or "").strip()
            csec = str(section.get("client_secret") or "").strip()
            if cid and csec:
                return cid, csec
        raise YouTubeOAuthError(
            "Faltan credenciales OAuth de Google/YouTube. Configura FEYMAN_YOUTUBE_CLIENT_ID y "
            f"FEYMAN_YOUTUBE_CLIENT_SECRET o guarda el JSON de Google Cloud en {self.client_secret_file}.",
            code="missing_oauth_client",
        )

    def _load_tokens(self) -> dict[str, Any]:
        try:
            if self.tokens_file.is_file():
                raw = json.loads(self.tokens_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return raw
        except Exception:
            pass
        return {}

    def _save_tokens(self, tokens: dict[str, Any]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.tokens_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(tokens, ensure_ascii=False, indent=2), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.tokens_file)

    def _load_schedules(self) -> list[dict[str, Any]]:
        try:
            if self.schedules_file.is_file():
                raw = json.loads(self.schedules_file.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    return raw
        except Exception:
            pass
        return []

    def _save_schedules(self, schedules: list[dict[str, Any]]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.schedules_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(schedules, ensure_ascii=False, indent=2), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.schedules_file)

    def status(self, user: str = DEFAULT_USER) -> dict[str, Any]:
        uname = user.strip().lower()
        client_ready = True
        client_error = ""
        try:
            self._load_client_config()
        except YouTubeOAuthError as exc:
            client_ready = False
            client_error = str(exc)

        tokens = self._load_tokens()
        entry = tokens.get(uname) or {}
        private = load_private_settings().get("credentials") or {}
        has_refresh = bool(entry.get("refresh_token") or private.get("youtube_refresh_token"))
        return {
            "user": uname,
            "oauth_client_configured": client_ready,
            "oauth_client_error": client_error,
            "authorized": has_refresh,
            "channels": (entry or {}).get("channels") or [],
            "updated_at": (entry or {}).get("updated_at"),
        }

    def begin_oauth(self, user: str = DEFAULT_USER, redirect_uri: str = "") -> dict[str, Any]:
        uname = user.strip().lower()
        cid, _ = self._load_client_config()
        redirect_uri = (redirect_uri or os.getenv("FEYMAN_YOUTUBE_REDIRECT_URI") or str(get_setting("services", "youtube_redirect_uri", ""))).strip()
        if not redirect_uri:
            raise YouTubeOAuthError("Configura la URI de retorno OAuth de YouTube en Ajustes.", code="missing_redirect_uri")
        state = secrets.token_urlsafe(24)
        self._pending_states[state] = {"user": uname, "redirect_uri": redirect_uri, "created_at": time.time()}
        params = {
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
        return {
            "user": uname,
            "state": state,
            "redirect_uri": redirect_uri,
            "authorization_url": f"{OAUTH_AUTH_URL}?{urlencode(params)}",
        }

    async def complete_oauth(self, code: str, state: str = "", user: str = DEFAULT_USER) -> dict[str, Any]:
        pending = self._pending_states.pop(state, None) if state else None
        uname = str((pending or {}).get("user") or user).strip().lower()
        cid, csec = self._load_client_config()
        redirect_uri = (pending or {}).get("redirect_uri") or os.getenv("FEYMAN_YOUTUBE_REDIRECT_URI") or str(get_setting("services", "youtube_redirect_uri", ""))
        if not redirect_uri:
            raise YouTubeOAuthError("Configura la URI de retorno OAuth de YouTube en Ajustes.", code="missing_redirect_uri")

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                OAUTH_TOKEN_URL,
                data={
                    "code": code.strip(),
                    "client_id": cid,
                    "client_secret": csec,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
        if resp.status_code >= 400:
            raise YouTubeOAuthError(f"Error intercambiando código OAuth: {resp.text}", code="oauth_exchange_failed")
        payload = resp.json()
        access_token = payload.get("access_token") or ""
        if not access_token:
            raise YouTubeOAuthError("Google OAuth no devolvió access_token.", code="oauth_exchange_failed")

        tokens = self._load_tokens()
        prev = tokens.get(uname) or {}
        tokens[uname] = {
            "access_token": access_token,
            "refresh_token": payload.get("refresh_token") or prev.get("refresh_token") or "",
            "expires_at": time.time() + int(payload.get("expires_in", 3600)) - 60,
            "scope": payload.get("scope") or " ".join(SCOPES),
            "updated_at": time.time(),
        }
        self._save_tokens(tokens)
        channels = await self.list_channels(user=uname)
        tokens = self._load_tokens()
        tokens[uname]["channels"] = channels.get("channels") or []
        self._save_tokens(tokens)
        return {"authorized": True, "user": uname, "channels": tokens[uname]["channels"]}

    async def _get_access_token(self, user: str) -> str:
        uname = user.strip().lower()
        tokens = self._load_tokens()
        entry = tokens.get(uname) or {}
        if time.time() < float(entry.get("expires_at", 0)) and entry.get("access_token"):
            return str(entry["access_token"])

        private = load_private_settings().get("credentials") or {}
        refresh_token = str(entry.get("refresh_token") or private.get("youtube_refresh_token") or "")
        if not refresh_token:
            raise YouTubeOAuthError("Token expirado y sin refresh_token; autoriza de nuevo.", code="token_expired")

        cid, csec = self._load_client_config()
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                OAUTH_TOKEN_URL,
                data={
                    "client_id": cid,
                    "client_secret": csec,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        if resp.status_code >= 400:
            raise YouTubeOAuthError(f"Error refrescando token YouTube: {resp.text}", code="token_refresh_failed")
        payload = resp.json()
        entry["access_token"] = payload["access_token"]
        entry["expires_at"] = time.time() + int(payload.get("expires_in", 3600)) - 60
        entry["updated_at"] = time.time()
        tokens[uname] = entry
        self._save_tokens(tokens)
        return str(entry["access_token"])

    async def list_channels(self, user: str = DEFAULT_USER) -> dict[str, Any]:
        token = await self._get_access_token(user)
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                f"{YT_API_BASE}/channels",
                params={"part": "snippet,statistics,contentDetails", "mine": "true"},
                headers={"Authorization": f"Bearer {token}"},
            )
        if resp.status_code >= 400:
            raise YouTubeOAuthError(f"Error consultando canales de YouTube: {resp.text}", code="youtube_api_error")
        items = resp.json().get("items") or []
        channels = [
            {
                "channel_id": ch.get("id"),
                "title": (ch.get("snippet") or {}).get("title"),
                "custom_url": (ch.get("snippet") or {}).get("customUrl"),
                "subscribers": int((ch.get("statistics") or {}).get("subscriberCount") or 0),
                "views": int((ch.get("statistics") or {}).get("viewCount") or 0),
                "video_count": int((ch.get("statistics") or {}).get("videoCount") or 0),
                "uploads_playlist": ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads"),
            }
            for ch in items
        ]
        return {"user": user.strip().lower(), "channels": channels}

    async def list_videos(self, user: str = DEFAULT_USER, *, channel_id: str = "", max_results: int = 20) -> dict[str, Any]:
        token = await self._get_access_token(user)
        ch_data = await self.list_channels(user=user)
        channels = ch_data.get("channels") or []
        if not channels:
            return {"user": user, "videos": []}
        target_ch = next((c for c in channels if c["channel_id"] == channel_id), channels[0]) if channel_id else channels[0]
        uploads_pl = target_ch.get("uploads_playlist")
        if not uploads_pl:
            return {"user": user, "channel_id": target_ch["channel_id"], "videos": []}

        async with httpx.AsyncClient(timeout=30.0) as client:
            pl_resp = await client.get(
                f"{YT_API_BASE}/playlistItems",
                params={"part": "contentDetails", "playlistId": uploads_pl, "maxResults": max(1, min(50, max_results))},
                headers={"Authorization": f"Bearer {token}"},
            )
            if pl_resp.status_code >= 400:
                raise YouTubeOAuthError(f"Error listando playlist de subidas: {pl_resp.text}", code="youtube_api_error")
            video_ids = [
                (it.get("contentDetails") or {}).get("videoId")
                for it in (pl_resp.json().get("items") or [])
                if (it.get("contentDetails") or {}).get("videoId")
            ]
            if not video_ids:
                return {"user": user, "channel_id": target_ch["channel_id"], "videos": []}

            v_resp = await client.get(
                f"{YT_API_BASE}/videos",
                params={"part": "snippet,statistics,status,contentDetails", "id": ",".join(video_ids)},
                headers={"Authorization": f"Bearer {token}"},
            )
            if v_resp.status_code >= 400:
                raise YouTubeOAuthError(f"Error consultando videos: {v_resp.text}", code="youtube_api_error")

        videos = []
        for v in v_resp.json().get("items") or []:
            sn = v.get("snippet") or {}
            st = v.get("statistics") or {}
            vs = v.get("status") or {}
            cd = v.get("contentDetails") or {}
            thumbs = sn.get("thumbnails") or {}
            thumb_url = (thumbs.get("maxres") or thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url")
            videos.append({
                "video_id": v.get("id"),
                "title": sn.get("title"),
                "published_at": sn.get("publishedAt"),
                "privacy_status": vs.get("privacyStatus"),
                "made_for_kids": vs.get("madeForKids"),
                "contains_synthetic_media": vs.get("containsSyntheticMedia"),
                "duration": cd.get("duration"),
                "thumbnail_url": thumb_url,
                "views": int(st.get("viewCount") or 0),
                "likes": int(st.get("likeCount") or 0),
                "comments": int(st.get("commentCount") or 0),
            })
        return {"user": user, "channel_id": target_ch["channel_id"], "count": len(videos), "videos": videos}

    async def get_analytics(
        self,
        user: str = DEFAULT_USER,
        *,
        channel_id: str = "",
        video_id: str = "",
        days: int = 28,
    ) -> dict[str, Any]:
        token = await self._get_access_token(user)
        ch_data = await self.list_channels(user=user)
        channels = ch_data.get("channels") or []
        target_ch = next((c for c in channels if c["channel_id"] == channel_id), channels[0]) if channels else {}

        end_d = dt.date.today()
        start_d = end_d - dt.timedelta(days=max(1, min(365, days)))
        ids_param = f"channel=={target_ch.get('channel_id')}" if target_ch.get("channel_id") else "channel==MINE"

        base_params: dict[str, str] = {
            "ids": ids_param,
            "startDate": start_d.isoformat(),
            "endDate": end_d.isoformat(),
            "metrics": "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,subscribersLost",
        }
        if video_id:
            base_params["filters"] = f"video=={video_id}"

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                f"{YT_ANALYTICS_BASE}/reports",
                params=base_params,
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code >= 400:
                raise YouTubeOAuthError(f"Error en YouTube Analytics: {resp.text}", code="analytics_error")
            data = resp.json()

            # Try CTR / impressions separately (YouTube Analytics may restrict CTR on certain scopes/filters)
            ctr_data: dict[str, Any] = {}
            ctr_params = {
                "ids": ids_param,
                "startDate": start_d.isoformat(),
                "endDate": end_d.isoformat(),
                "metrics": "videoThumbnailImpressions,videoThumbnailImpressionsClickRate",
            }
            if video_id:
                ctr_params["filters"] = f"video=={video_id}"
            ctr_resp = await client.get(
                f"{YT_ANALYTICS_BASE}/reports",
                params=ctr_params,
                headers={"Authorization": f"Bearer {token}"},
            )
            if ctr_resp.status_code == 200:
                c_json = ctr_resp.json()
                c_rows = c_json.get("rows") or []
                if c_rows:
                    ctr_data = {
                        "impressions": c_rows[0][0],
                        "ctr_percent": round(float(c_rows[0][1]) * 100.0, 2) if c_rows[0][1] is not None else None,
                    }

        headers = [h.get("name") for h in (data.get("columnHeaders") or [])]
        rows = data.get("rows") or []
        summary = dict(zip(headers, rows[0])) if rows else {}
        return {
            "user": user,
            "channel_id": target_ch.get("channel_id"),
            "subscribers_total": target_ch.get("subscribers"),
            "video_id": video_id or None,
            "period": {"start_date": start_d.isoformat(), "end_date": end_d.isoformat()},
            "metrics": {**summary, **ctr_data},
        }

    async def upload_private(
        self,
        *,
        user: str,
        video_path: Path,
        title: str,
        description: str = "",
        tags: list[str] | None = None,
        channel_id: str = "",
        thumbnail_path: Path | None = None,
        category_id: str = "22",
        made_for_kids: bool = False,
        contains_synthetic_media: bool = True,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if dry_run:
            return {
                "dry_run": True,
                "would_upload": True,
                "privacy_status": "private",
                "title": title[:100],
                "category_id": str(category_id or "22"),
                "made_for_kids": bool(made_for_kids),
                "contains_synthetic_media": bool(contains_synthetic_media),
                "channel_id": channel_id or "default",
                "has_thumbnail": bool(thumbnail_path),
            }

        if not video_path.is_file():
            raise YouTubeOAuthError(f"Archivo de video no encontrado: {video_path}", code="file_not_found")
        if thumbnail_path is not None and not thumbnail_path.is_file():
            raise YouTubeOAuthError(f"Miniatura no encontrada: {thumbnail_path}", code="file_not_found")

        token = await self._get_access_token(user)
        if channel_id:
            ch_res = await self.list_channels(user)
            allowed_ids = {c["channel_id"] for c in ch_res.get("channels") or []}
            if channel_id not in allowed_ids:
                raise YouTubeOAuthError(
                    f"El canal '{channel_id}' no pertenece a la cuenta autorizada ({sorted(allowed_ids)}).",
                    code="channel_mismatch",
                )

        metadata = {
            "snippet": {
                "title": title[:100],
                "description": description[:5000],
                "tags": [str(t).strip() for t in (tags or []) if str(t).strip()][:30],
                "categoryId": str(category_id or "22"),
            },
            "status": {
                "privacyStatus": "private",
                "selfDeclaredMadeForKids": bool(made_for_kids),
                "containsSyntheticMedia": bool(contains_synthetic_media),
            },
        }

        file_size = video_path.stat().st_size
        async with httpx.AsyncClient(timeout=600.0) as client:
            init_resp = await client.post(
                f"{YT_UPLOAD_BASE}/videos",
                params={"uploadType": "resumable", "part": "snippet,status"},
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json; charset=UTF-8",
                    "X-Upload-Content-Length": str(file_size),
                    "X-Upload-Content-Type": "video/mp4",
                },
                json=metadata,
            )
            if init_resp.status_code >= 400:
                raise YouTubeOAuthError(f"Error iniciando subida a YouTube: {init_resp.text}", code="upload_init_failed")
            upload_url = init_resp.headers.get("Location")
            if not upload_url:
                raise YouTubeOAuthError("YouTube no devolvió URL de subida resumable.", code="upload_init_failed")

            video_bytes = video_path.read_bytes()
            put_resp = await client.put(
                upload_url,
                headers={"Content-Type": "video/mp4", "Content-Length": str(file_size)},
                content=video_bytes,
            )
            if put_resp.status_code >= 400:
                raise YouTubeOAuthError(f"Error subiendo video a YouTube: {put_resp.text}", code="upload_failed")
            uploaded = put_resp.json()
            yt_video_id = uploaded.get("id") or ""

            thumb_uploaded = False
            if thumbnail_path is not None and yt_video_id:
                mime = "image/png" if thumbnail_path.suffix.lower() == ".png" else "image/jpeg"
                t_resp = await client.post(
                    f"{YT_UPLOAD_BASE}/thumbnails/set",
                    params={"videoId": yt_video_id},
                    headers={"Authorization": f"Bearer {token}", "Content-Type": mime},
                    content=thumbnail_path.read_bytes(),
                )
                if t_resp.status_code >= 400:
                    raise YouTubeOAuthError(
                        f"Video subido ({yt_video_id}), pero falló la miniatura: {t_resp.text}",
                        code="thumbnail_failed",
                    )
                thumb_uploaded = True

        return {
            "uploaded": True,
            "youtube_video_id": yt_video_id,
            "privacy_status": "private",
            "made_for_kids": bool(made_for_kids),
            "contains_synthetic_media": bool(contains_synthetic_media),
            "thumbnail_uploaded": thumb_uploaded,
            "studio_url": f"https://studio.youtube.com/video/{yt_video_id}/edit",
            "watch_url": f"https://www.youtube.com/watch?v={yt_video_id}",
        }

    async def set_thumbnail(
        self,
        *,
        user: str,
        youtube_video_id: str,
        image_base64: str = "",
        mime_type: str = "image/jpeg",
        thumbnail_path: Path | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        vid = str(youtube_video_id or "").strip()
        if not vid:
            raise YouTubeOAuthError("youtube_video_id es obligatorio.", code="invalid_video_id")

        raw_b64 = str(image_base64 or "").strip()
        mime = str(mime_type or "image/jpeg").strip().lower()
        if mime == "image/jpg":
            mime = "image/jpeg"

        image_bytes: bytes | None = None
        source_kind = "image_base64"

        if raw_b64:
            data_url_match = re.match(r"^data:([^;]+);base64,(.+)$", raw_b64, flags=re.DOTALL | re.IGNORECASE)
            if data_url_match:
                detected_mime = data_url_match.group(1).strip().lower()
                if detected_mime == "image/jpg":
                    detected_mime = "image/jpeg"
                if not mime_type or mime_type == "image/jpeg":
                    mime = detected_mime
                raw_b64 = data_url_match.group(2)
            cleaned_b64 = re.sub(r"\s+", "", raw_b64)
            try:
                image_bytes = base64.b64decode(cleaned_b64, validate=True)
            except Exception as exc:
                raise YouTubeOAuthError(f"image_base64 inválido: {exc}", code="invalid_base64") from exc
        elif thumbnail_path is not None:
            source_kind = "thumbnail_path"
            if not thumbnail_path.is_file():
                raise YouTubeOAuthError(f"Miniatura no encontrada: {thumbnail_path}", code="file_not_found")
            image_bytes = thumbnail_path.read_bytes()
            if not mime_type:
                mime = "image/png" if thumbnail_path.suffix.lower() == ".png" else "image/jpeg"
        elif not dry_run:
            raise YouTubeOAuthError("Debes proporcionar image_base64 (o thumbnail_path).", code="missing_image")

        if mime not in {"image/jpeg", "image/png"}:
            raise YouTubeOAuthError(
                f"mime_type '{mime}' no soportado por YouTube thumbnails.set; usa 'image/jpeg' o 'image/png'.",
                code="invalid_mime_type",
            )

        bytes_size = len(image_bytes) if image_bytes is not None else 0
        if image_bytes is not None:
            if bytes_size == 0:
                raise YouTubeOAuthError("La imagen de miniatura está vacía.", code="empty_image")
            if bytes_size > 2 * 1024 * 1024:
                raise YouTubeOAuthError(
                    f"La miniatura excede el límite de 2 MB de YouTube ({bytes_size} bytes).",
                    code="thumbnail_too_large",
                )
            is_png = image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
            is_jpeg = image_bytes.startswith(b"\xff\xd8\xff")
            if mime == "image/png" and not is_png:
                raise YouTubeOAuthError("Los bytes no corresponden a una imagen PNG válida.", code="invalid_image_bytes")
            if mime == "image/jpeg" and not is_jpeg:
                raise YouTubeOAuthError("Los bytes no corresponden a una imagen JPEG válida.", code="invalid_image_bytes")

        token = await self._get_access_token(user)

        if dry_run:
            video_verified = False
            video_title = ""
            privacy_status = ""
            upload_status = ""
            async with httpx.AsyncClient(timeout=30.0) as client:
                v_resp = await client.get(
                    f"{YT_API_BASE}/videos",
                    params={"part": "snippet,status", "id": vid},
                    headers={"Authorization": f"Bearer {token}"},
                )
                if v_resp.status_code >= 400:
                    raise YouTubeOAuthError(
                        f"Error verificando video {vid} en YouTube: {v_resp.text}",
                        code="video_lookup_failed",
                    )
                items = v_resp.json().get("items") or []
                if items:
                    video_verified = True
                    video_title = str((items[0].get("snippet") or {}).get("title") or "")
                    st = items[0].get("status") or {}
                    privacy_status = str(st.get("privacyStatus") or "")
                    upload_status = str(st.get("uploadStatus") or "")

            return {
                "dry_run": True,
                "would_set_thumbnail": True,
                "youtube_video_id": vid,
                "user": user,
                "mime_type": mime,
                "source": source_kind if image_bytes is not None else "none",
                "bytes_size": bytes_size,
                "within_youtube_2mb_limit": bytes_size <= 2 * 1024 * 1024,
                "video_verified": video_verified,
                "video_title": video_title,
                "privacy_status": privacy_status,
                "upload_status": upload_status,
                "endpoint": f"{YT_UPLOAD_BASE}/thumbnails/set?videoId={vid}",
            }

        assert image_bytes is not None
        async with httpx.AsyncClient(timeout=120.0) as client:
            t_resp = await client.post(
                f"{YT_UPLOAD_BASE}/thumbnails/set",
                params={"videoId": vid},
                headers={"Authorization": f"Bearer {token}", "Content-Type": mime},
                content=image_bytes,
            )
            if t_resp.status_code >= 400:
                raise YouTubeOAuthError(
                    f"Error subiendo miniatura para {vid}: {t_resp.text}",
                    code="thumbnail_failed",
                )
            payload = t_resp.json()

        return {
            "thumbnail_uploaded": True,
            "youtube_video_id": vid,
            "user": user,
            "mime_type": mime,
            "bytes_size": bytes_size,
            "thumbnails": payload.get("items") or payload,
            "studio_url": f"https://studio.youtube.com/video/{vid}/edit",
            "watch_url": f"https://www.youtube.com/watch?v={vid}",
        }

    async def publish_video(
        self,
        *,
        user: str,
        youtube_video_id: str,
        privacy_status: str = "public",
        confirm_publish: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if not confirm_publish:
            raise YouTubeOAuthError(
                "La publicación pública requiere confirm_publish=true de forma explícita.",
                code="confirmation_required",
            )
        target_privacy = str(privacy_status or "public").strip().lower()
        if target_privacy not in {"public", "unlisted", "private"}:
            raise YouTubeOAuthError("privacy_status debe ser 'public', 'unlisted' o 'private'.", code="invalid_privacy")
        if dry_run:
            return {
                "dry_run": True,
                "would_publish": True,
                "youtube_video_id": youtube_video_id,
                "target_privacy": target_privacy,
            }

        token = await self._get_access_token(user)
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.put(
                f"{YT_API_BASE}/videos",
                params={"part": "status"},
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"id": youtube_video_id.strip(), "status": {"privacyStatus": target_privacy}},
            )
        if resp.status_code >= 400:
            raise YouTubeOAuthError(f"Error cambiando privacidad en YouTube: {resp.text}", code="publish_failed")
        data = resp.json()
        return {
            "published": target_privacy == "public",
            "youtube_video_id": data.get("id") or youtube_video_id,
            "privacy_status": (data.get("status") or {}).get("privacyStatus") or target_privacy,
            "watch_url": f"https://www.youtube.com/watch?v={youtube_video_id}",
        }

    @staticmethod
    def _parse_tijuana_datetime(publish_at_tijuana: str) -> dt.datetime:
        raw = str(publish_at_tijuana or "").strip()
        if not raw:
            raise YouTubeOAuthError("Debes indicar fecha y hora (ej. '2026-12-23 14:00').", code="invalid_schedule")
        parsed = dt.datetime.fromisoformat(raw.replace(" ", "T"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=TIJUANA_TZ)
        else:
            parsed = parsed.astimezone(TIJUANA_TZ)
        return parsed

    def schedule_publish(
        self,
        *,
        user: str,
        youtube_video_id: str,
        publish_at_tijuana: str,
        privacy_status: str = "public",
        confirm_schedule: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if not confirm_schedule:
            raise YouTubeOAuthError(
                "Programar una publicación requiere confirm_schedule=true de forma explícita.",
                code="confirmation_required",
            )
        target_privacy = str(privacy_status or "public").strip().lower()
        if target_privacy not in {"public", "unlisted"}:
            raise YouTubeOAuthError("privacy_status programado debe ser 'public' o 'unlisted'.", code="invalid_privacy")
        when_tj = self._parse_tijuana_datetime(publish_at_tijuana)
        if when_tj.timestamp() <= time.time() + 10:
            raise YouTubeOAuthError("La fecha/hora en America/Tijuana debe estar en el futuro.", code="invalid_schedule")

        if dry_run:
            return {
                "dry_run": True,
                "would_schedule": True,
                "youtube_video_id": youtube_video_id,
                "privacy_status": target_privacy,
                "publish_at_tijuana": when_tj.isoformat(),
                "publish_at_utc": when_tj.astimezone(dt.timezone.utc).isoformat(),
            }

        sched_id = secrets.token_hex(8)
        record = {
            "schedule_id": sched_id,
            "user": user.strip().lower(),
            "youtube_video_id": youtube_video_id.strip(),
            "privacy_status": target_privacy,
            "publish_at_tijuana": when_tj.isoformat(),
            "publish_at_epoch": when_tj.timestamp(),
            "status": "scheduled",
            "created_at": time.time(),
            "error": "",
        }
        schedules = self._load_schedules()
        schedules.append(record)
        self._save_schedules(schedules)
        return record

    def list_schedules(self, user: str = DEFAULT_USER) -> dict[str, Any]:
        uname = user.strip().lower()
        items = [s for s in self._load_schedules() if s.get("user") == uname]
        return {"user": uname, "count": len(items), "schedules": items}

    def cancel_schedule(self, schedule_id: str, user: str = DEFAULT_USER) -> dict[str, Any]:
        uname = user.strip().lower()
        schedules = self._load_schedules()
        for s in schedules:
            if s.get("schedule_id") == schedule_id and s.get("user") == uname:
                if s.get("status") != "scheduled":
                    raise YouTubeOAuthError(f"La programación ya está en estado '{s.get('status')}'.", code="invalid_state")
                s["status"] = "cancelled"
                self._save_schedules(schedules)
                return s
        raise YouTubeOAuthError(f"Programación '{schedule_id}' no encontrada.", code="not_found")

    async def run_due_schedules(self) -> None:
        schedules = self._load_schedules()
        now = time.time()
        changed = False
        for s in schedules:
            if s.get("status") != "scheduled":
                continue
            if float(s.get("publish_at_epoch") or 0) <= now:
                changed = True
                try:
                    await self.publish_video(
                        user=s["user"],
                        youtube_video_id=s["youtube_video_id"],
                        privacy_status=s.get("privacy_status", "public"),
                        confirm_publish=True,
                    )
                    s["status"] = "published"
                    s["published_at"] = time.time()
                except Exception as exc:
                    s["status"] = "error"
                    s["error"] = str(exc)
        if changed:
            self._save_schedules(schedules)
