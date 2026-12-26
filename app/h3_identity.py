"""Persistent MiniMax H3 character identity library & LoRA availability manager."""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote


H3_CURATED_LORAS = [
    {
        "key": "realism_people",
        "name": "Realism People LoRA",
        "repo": "fal/MiniMax-H3-Realism-People-LoRA",
        "default_file": "h3-realism-people-t2v-i2v-r2v.safetensors",
        "match_patterns": ("realism-people", "realism_people"),
        "min_strength": 0.0,
        "max_strength": 1.5,
        "default_strength": 0.7,
        "compatible_modes": ["Text2Video", "Image2Video", "Frames", "References", "Avatar", "Blend", "Animate"],
        "requires_omni": False,
        "tooltip": "Mejora el realismo facial, textura de piel y proporciones humanas en MiniMax H3 (T2V, I2V y Ref2VA).",
    },
    {
        "key": "character_swap",
        "name": "Character Swap LoRA v1.5",
        "repo": "akatz-ai/MiniMax-H3-Character-Swap-LoRA",
        "default_file": "h3_character_swap_v1.5.safetensors",
        "match_patterns": ("character_swap", "character-swap"),
        "min_strength": 0.0,
        "max_strength": 1.5,
        "default_strength": 0.85,
        "compatible_modes": ["References", "Animate", "Blend", "Avatar"],
        "requires_omni": True,
        "tooltip": "Intercambia o preserva la identidad del personaje usando imagen de referencia + escena/video (requiere H3 Omni / Singularity References).",
    },
    {
        "key": "crossview_warp",
        "name": "CrossView Warp v1",
        "repo": "Cseti/MiniMax-H3_Ref2VA-LoRA-CrossView-Warp_v1",
        "default_file": "MiniMax-H3_Ref2VA-LoRA-CrossView-Warp_v1_3500.safetensors",
        "match_patterns": ("crossview-warp", "crossview_warp"),
        "min_strength": 0.0,
        "max_strength": 1.5,
        "default_strength": 0.8,
        "compatible_modes": ["References", "Avatar", "Blend", "Animate"],
        "requires_omni": True,
        "tooltip": "Mejora la consistencia facial y corporal durante cambios de perspectiva y movimientos de cámara en H3 Ref2VA / Omni.",
    },
]

PHOTO_SLOTS = ("main", "front", "profile", "three_quarter", "expression")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
ADAPTER_EXTS = {".safetensors"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_owner(owner: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", str(owner or "default")).strip("._")
    return cleaned or "default"


class H3IdentityStore:
    def __init__(self, data_dir: Path, loras_dir: Path, uploads_dir: Path):
        self.data_dir = Path(data_dir)
        self.loras_dir = Path(loras_dir)
        self.uploads_dir = Path(uploads_dir)
        self.base_dir = self.data_dir / "h3_identities"
        self.db_file = self.data_dir / "h3_identities.json"
        self._lock = threading.Lock()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _read_all(self) -> list[dict[str, Any]]:
        if not self.db_file.is_file():
            return []
        try:
            data = json.loads(self.db_file.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _write_all(self, items: list[dict[str, Any]]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.db_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.db_file)

    def h3_loras_dir(self) -> Path:
        candidate = self.loras_dir / "minimax_h3"
        return candidate if candidate.is_dir() else self.loras_dir

    def list_installed_h3_loras(self) -> list[str]:
        directory = self.h3_loras_dir()
        if not directory.is_dir():
            return []
        found = []
        for entry in sorted(directory.iterdir()):
            if entry.name.startswith("."):
                continue
            if entry.suffix.lower() == ".safetensors" and entry.is_file():
                found.append(entry.name)
        return found

    def tool_status(self) -> dict[str, Any]:
        installed = self.list_installed_h3_loras()
        curated = []
        for item in H3_CURATED_LORAS:
            matched = [
                f for f in installed
                if f == item["default_file"]
                or any(pat in f.lower() for pat in item["match_patterns"])
            ]
            curated.append({
                **item,
                "installed": bool(matched),
                "installed_files": matched,
                "selected_file": matched[0] if matched else item["default_file"],
            })
        return {
            "engine": "Feyman Engine (Feyman Core + Feyman VRAM)",
            "loras_dir": str(self.h3_loras_dir()),
            "installed_h3_loras": installed,
            "curated_loras": curated,
            "comfy_only_tools": [
                {
                    "key": "refmods",
                    "name": "H3RefMods (ComfyUI)",
                    "available_in_wangp": False,
                    "note": "Nodo exclusivo de ComfyUI. En FeymanField (Feyman Engine) usa la Biblioteca de Personajes + Referencias multimodales H3 Omni (<Picture N>) y adaptadores .safetensors.",
                },
                {
                    "key": "facerefine",
                    "name": "H3 FaceRefine (ComfyUI)",
                    "available_in_wangp": False,
                    "note": "Nodo exclusivo de ComfyUI. En FeymanField (Feyman Engine) usa 720p + Sliding Window + Realism People LoRA + RTX VSR.",
                },
            ],
        }

    def _public_profile(self, rec: dict[str, Any]) -> dict[str, Any]:
        out = dict(rec)
        pid = rec["id"]
        owner_dir = self.base_dir / _safe_owner(rec["owner"]) / pid
        photos_pub = {}
        for slot in PHOTO_SLOTS:
            entries = rec.get("photos", {}).get(slot) or []
            pub_list = []
            for item in entries:
                fname = item.get("filename") or ""
                fpath = owner_dir / fname
                if fname and fpath.is_file():
                    pub_list.append({
                        "filename": fname,
                        "name": item.get("name") or fname,
                        "url": f"/api/h3/identities/{quote(pid)}/file/{quote(fname)}",
                        "upload_path": item.get("upload_path") or str(fpath),
                    })
            photos_pub[slot] = pub_list
        out["photos"] = photos_pub
        thumb = rec.get("thumbnail") or ""
        out["thumbnail_url"] = (
            f"/api/h3/identities/{quote(pid)}/file/{quote(thumb)}"
            if thumb and (owner_dir / thumb).is_file()
            else (photos_pub["main"][0]["url"] if photos_pub["main"] else "")
        )
        adapter = rec.get("adapter_file") or ""
        out["adapter_installed"] = bool(adapter and (self.h3_loras_dir() / adapter).is_file())
        return out

    def list_profiles(self, owner: str) -> list[dict[str, Any]]:
        with self._lock:
            items = [r for r in self._read_all() if r.get("owner") == owner]
        return [self._public_profile(r) for r in items]

    def get_profile(self, owner: str, profile_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = next((r for r in self._read_all() if r.get("id") == profile_id and r.get("owner") == owner), None)
        return self._public_profile(rec) if rec else None

    def upsert_profile(self, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name") or "").strip()[:80]
        if not name:
            raise ValueError("El nombre del personaje es obligatorio.")
        profile_id = str(payload.get("id") or "").strip()
        notes = str(payload.get("notes") or "").strip()[:500]
        preferred_config = payload.get("preferred_config")
        if not isinstance(preferred_config, dict):
            preferred_config = {}
        adapter_file = str(payload.get("adapter_file") or "").strip()
        if adapter_file and ("/" in adapter_file or "\\" in adapter_file or not adapter_file.lower().endswith(".safetensors")):
            raise ValueError("El adaptador debe ser un archivo .safetensors válido.")

        with self._lock:
            items = self._read_all()
            existing = next((r for r in items if r.get("id") == profile_id and r.get("owner") == owner), None) if profile_id else None
            if existing:
                existing["name"] = name
                existing["notes"] = notes
                existing["preferred_config"] = preferred_config
                if "adapter_file" in payload:
                    existing["adapter_file"] = adapter_file
                existing["updated_at"] = _now_iso()
                rec = existing
            else:
                new_id = uuid.uuid4().hex[:12]
                rec = {
                    "id": new_id,
                    "owner": owner,
                    "name": name,
                    "notes": notes,
                    "photos": {slot: [] for slot in PHOTO_SLOTS},
                    "thumbnail": "",
                    "adapter_file": adapter_file,
                    "preferred_config": preferred_config,
                    "created_at": _now_iso(),
                    "updated_at": _now_iso(),
                }
                items.insert(0, rec)
                (self.base_dir / _safe_owner(owner) / new_id).mkdir(parents=True, exist_ok=True)
            self._write_all(items)
        return self._public_profile(rec)

    def add_asset(
        self,
        owner: str,
        profile_id: str,
        slot: str,
        filename: str,
        raw_bytes: bytes,
        register_upload_fn=None,
    ) -> dict[str, Any]:
        slot = str(slot or "main").strip().lower()
        clean_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(filename or "asset").name)
        ext = Path(clean_name).suffix.lower()
        if slot == "adapter":
            if ext not in ADAPTER_EXTS:
                raise ValueError("El adaptador personalizado debe ser un archivo .safetensors.")
            target_dir = self.h3_loras_dir()
            target_dir.mkdir(parents=True, exist_ok=True)
            target_name = f"h3_char_{profile_id}_{clean_name}"
            target_path = target_dir / target_name
            target_path.write_bytes(raw_bytes)
            with self._lock:
                items = self._read_all()
                rec = next((r for r in items if r.get("id") == profile_id and r.get("owner") == owner), None)
                if not rec:
                    raise ValueError("Perfil de personaje no encontrado.")
                rec["adapter_file"] = target_name
                rec["updated_at"] = _now_iso()
                self._write_all(items)
            return self._public_profile(rec)

        if slot not in PHOTO_SLOTS:
            raise ValueError(f"Categoría de foto no válida: {slot}")
        if ext not in IMAGE_EXTS:
            raise ValueError("Solo se aceptan imágenes PNG, JPG, WebP o BMP.")

        # Validate image bytes with PIL
        from PIL import Image
        import io
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.verify()

        owner_dir = self.base_dir / _safe_owner(owner) / profile_id
        owner_dir.mkdir(parents=True, exist_ok=True)
        stored_name = f"{slot}_{uuid.uuid4().hex[:8]}{ext}"
        stored_path = owner_dir / stored_name
        stored_path.write_bytes(raw_bytes)

        # Also copy to engine uploads dir so it can be directly passed as H3 reference image
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        up_name = f"h3id_{profile_id}_{stored_name}"
        up_path = self.uploads_dir / up_name
        shutil.copy2(stored_path, up_path)
        if callable(register_upload_fn):
            register_upload_fn(up_path, owner)

        thumb_name = ""
        if slot == "main":
            try:
                with Image.open(io.BytesIO(raw_bytes)) as img:
                    rgb = img.convert("RGB")
                    rgb.thumbnail((256, 256))
                    thumb_name = f"thumb_{profile_id}.jpg"
                    rgb.save(owner_dir / thumb_name, format="JPEG", quality=85)
            except Exception:
                thumb_name = stored_name

        with self._lock:
            items = self._read_all()
            rec = next((r for r in items if r.get("id") == profile_id and r.get("owner") == owner), None)
            if not rec:
                raise ValueError("Perfil de personaje no encontrado.")
            photos = rec.setdefault("photos", {s: [] for s in PHOTO_SLOTS})
            slot_list = photos.setdefault(slot, [])
            if slot == "main":
                slot_list[:] = [{"filename": stored_name, "name": clean_name, "upload_path": str(up_path)}]
                if thumb_name:
                    rec["thumbnail"] = thumb_name
            else:
                slot_list.append({"filename": stored_name, "name": clean_name, "upload_path": str(up_path)})
                if not rec.get("thumbnail"):
                    rec["thumbnail"] = stored_name
            rec["updated_at"] = _now_iso()
            self._write_all(items)
        return self._public_profile(rec)

    def resolve_file(self, owner: str, profile_id: str, filename: str) -> Path | None:
        if not filename or "/" in filename or "\\" in filename or ".." in filename:
            return None
        candidate = (self.base_dir / _safe_owner(owner) / profile_id / filename).resolve()
        root = (self.base_dir / _safe_owner(owner) / profile_id).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            return None
        return candidate

    def delete_profile(self, owner: str, profile_id: str) -> bool:
        with self._lock:
            items = self._read_all()
            before = len(items)
            items = [r for r in items if not (r.get("id") == profile_id and r.get("owner") == owner)]
            if len(items) == before:
                return False
            self._write_all(items)
        owner_dir = self.base_dir / _safe_owner(owner) / profile_id
        if owner_dir.is_dir():
            shutil.rmtree(owner_dir, ignore_errors=True)
        return True
