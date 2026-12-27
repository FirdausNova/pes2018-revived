"""LiveUpdate / DLC CPK hosting store for PES 2018 CMD_GET_DLC_FILELIST.

Protocol verified in PES2018.exe:
  - sub_141A1B1C0: CMD_GET_DLC_FILELIST JSON response schema
  - sub_141D21BB0: LiveDataSetFlow.cpp (MD5 32-hex or SHA-256 64-hex hash check,
    NO RSA signature; compares atoi(dlc_version) vs version_wu.bin via sub_141257600)
  - sub_1411AEC00: Saves downloaded raw CPK into SaveData slot 26 (LIVE00000000)
    and mounts into global CRI binder at priority 100
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from ..config import RESULT_OK

MAX_LIVEUPDATE_BYTES = 32 * 1024 * 1024
DEFAULT_PROGRAM_VERSION = 10500
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def sanitize_dlc_filename(name: str) -> str:
    base = Path(name or "").name.strip()
    if not base or base.startswith(".") or not _SAFE_NAME_RE.match(base):
        return ""
    if base in (".", "..") or "/" in base or "\\" in base:
        return ""
    return base


def format_wu_version_str(ver_int: int) -> str:
    """Format integer dlc_version (e.g. 100) into version string ('1.00') for CMD_GET_SVRVERSION."""
    if ver_int <= 0:
        return "0.00"
    major, minor = divmod(int(ver_int), 100)
    return f"{major}.{minor:02d}"


def _hash_bytes(data: bytes) -> tuple[str, str]:
    return hashlib.md5(data).hexdigest(), hashlib.sha256(data).hexdigest()


class DlcStore:
    """Manages server-hosted LiveUpdate CPK metadata and downloadable files."""

    def __init__(self, dlc_dir: str | Path = "dlc") -> None:
        self.dlc_dir = Path(dlc_dir)
        self.meta_path = self.dlc_dir / "liveupdate.json"

    def _load_meta_raw(self) -> dict[str, Any] | None:
        if not self.meta_path.exists():
            return None
        try:
            raw = json.loads(self.meta_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else None
        except Exception:
            return None

    def _save_meta_raw(self, meta: dict[str, Any]) -> None:
        self.dlc_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.meta_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        os.replace(tmp, self.meta_path)

    def get_liveupdate_meta(self) -> dict[str, Any] | None:
        meta = self._load_meta_raw()
        if not meta:
            return None
        fname = sanitize_dlc_filename(str(meta.get("filename", "")))
        if not fname:
            return None
        fpath = self.dlc_dir / fname
        if not fpath.is_file():
            return None
        st = fpath.stat()
        if int(meta.get("size", -1)) != st.st_size or not meta.get("md5"):
            data = fpath.read_bytes()
            md5, sha256 = _hash_bytes(data)
            meta["size"] = len(data)
            meta["md5"] = md5
            meta["sha256"] = sha256
            self._save_meta_raw(meta)
        return {
            "filename": fname,
            "dlc_version": int(meta.get("dlc_version", 100)),
            "required_program_version": int(
                meta.get("required_program_version", DEFAULT_PROGRAM_VERSION)
            ),
            "size": int(meta["size"]),
            "md5": str(meta["md5"]),
            "sha256": str(meta.get("sha256", "")),
            "enabled": bool(meta.get("enabled", True)),
            "updated_at": int(meta.get("updated_at", 0)),
        }

    def active_livedata_version_str(self) -> str:
        meta = self.get_liveupdate_meta()
        if not meta or not meta["enabled"]:
            return "0.00"
        return format_wu_version_str(meta["dlc_version"])

    def save_liveupdate(
        self,
        filename: str,
        data: bytes,
        dlc_version: int = 100,
        required_program_version: int = DEFAULT_PROGRAM_VERSION,
        enabled: bool = True,
    ) -> tuple[bool, str]:
        fname = sanitize_dlc_filename(filename or "LIVE00000000.cpk")
        if not fname:
            return False, "Invalid filename (use letters, digits, ., _, -)"
        if not data or len(data) < 64:
            return False, "CPK payload is empty or too small"
        if len(data) > MAX_LIVEUPDATE_BYTES:
            return False, f"CPK exceeds {MAX_LIVEUPDATE_BYTES // (1024 * 1024)} MB LiveUpdate RAM limit"
        if data[:4] != b"CPK ":
            return False, "Invalid file format (missing CRIWARE 'CPK ' header)"
        if dlc_version < 1 or dlc_version > 999999:
            return False, "dlc_version must be between 1 and 999999"

        self.dlc_dir.mkdir(parents=True, exist_ok=True)
        target = self.dlc_dir / fname
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)

        md5, sha256 = _hash_bytes(data)
        meta = {
            "filename": fname,
            "dlc_version": int(dlc_version),
            "required_program_version": int(required_program_version),
            "size": len(data),
            "md5": md5,
            "sha256": sha256,
            "enabled": bool(enabled),
            "updated_at": int(time.time()),
        }
        self._save_meta_raw(meta)
        return True, f"Saved {fname} v{dlc_version} ({len(data):,} bytes, md5={md5[:10]}...)"

    def set_enabled(self, enabled: bool) -> tuple[bool, str]:
        meta = self.get_liveupdate_meta()
        if not meta:
            return False, "No LiveUpdate CPK configured"
        meta["enabled"] = bool(enabled)
        self._save_meta_raw(meta)
        state = "enabled" if enabled else "disabled"
        return True, f"LiveUpdate {meta['filename']} v{meta['dlc_version']} {state}"

    def delete_liveupdate(self) -> bool:
        meta = self._load_meta_raw()
        removed = False
        if meta:
            fname = sanitize_dlc_filename(str(meta.get("filename", "")))
            if fname:
                fpath = self.dlc_dir / fname
                if fpath.is_file():
                    fpath.unlink()
                    removed = True
        if self.meta_path.is_file():
            self.meta_path.unlink()
            removed = True
        return removed

    def resolve_dlc_path(self, filename: str) -> Path | None:
        raw = str(filename or "").strip()
        if not raw or "/" in raw or "\\" in raw or ".." in raw or raw.startswith("."):
            return None
        fname = sanitize_dlc_filename(raw)
        if not fname:
            return None
        base_dir = self.dlc_dir.resolve()
        fpath = self.dlc_dir / fname
        if fpath.is_symlink() or not fpath.is_file():
            return None
        resolved = fpath.resolve()
        if resolved.parent != base_dir:
            return None
        return resolved

    def read_dlc_file(self, filename: str) -> bytes | None:
        fpath = self.resolve_dlc_path(filename)
        if fpath is None:
            return None
        return fpath.read_bytes()

    def get_patch_manifest(self, manifest_name: str = "patch_manifest.json") -> dict[str, Any] | None:
        fpath = self.resolve_dlc_path(manifest_name)
        if fpath is None:
            return None
        try:
            raw = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not isinstance(raw, dict) or not isinstance(raw.get("files"), list):
            return None
        return raw

    def build_filelist_response(
        self,
        rqid: int,
        base_url: str,
        file_type: str = "LIVEDATA",
    ) -> dict[str, Any]:
        entries: list[dict[str, Any]] = []
        ft = (file_type or "LIVEDATA").upper()
        meta = self.get_liveupdate_meta()
        if ft == "LIVEDATA" and meta and meta["enabled"]:
            base = base_url.rstrip("/")
            entries.append(
                {
                    "name": meta["filename"],
                    "size": meta["size"],
                    "url": f"{base}/dlc/{meta['filename']}",
                    "hash": meta["md5"],
                    "dlc_version": str(meta["dlc_version"]),
                    "required_program_version": meta["required_program_version"],
                }
            )
        return {
            "msgid": "CMD_GET_DLC_FILELIST",
            "rqid": rqid,
            "result": RESULT_OK,
            "dlcfile_list_count": len(entries),
            "dlcfile_list": entries,
        }
