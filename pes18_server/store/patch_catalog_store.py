"""Admin-managed launcher CPK patch catalog store (`dlc/patch_manifest.json`).

Reads manually placed `.cpk` files from `dlc/`, validates metadata strictly against
the Revived Connect 1.3 launcher contract (`format: 1`), computes exact byte sizes
and streaming SHA-256 digests, and atomically writes both:
  - `dlc/.patch_catalog_state.json` (internal admin state including disabled entries)
  - `dlc/patch_manifest.json` (public launcher catalog with enabled entries only)
Removing an entry never deletes the underlying `.cpk` file on disk.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from .patch_catalog_validation import (
    MAX_CPK_BYTES,
    MIN_CPK_BYTES,
    build_manifest_entry,
    parse_entry_fields,
    validate_enabled_graph,
    validate_patch_cpk_name,
)

HASH_CHUNK_BYTES = 4 * 1024 * 1024


def compute_file_sha256(path: Path) -> tuple[int, int, str]:
    """Stream-hash a file in 4 MiB chunks; safe to invoke inside asyncio.to_thread."""
    st = path.stat()
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(HASH_CHUNK_BYTES)
            if not chunk:
                break
            h.update(chunk)
    return int(st.st_size), int(st.st_mtime_ns), h.hexdigest()


class PatchCatalogStore:
    """Thread-safe atomic manager for `dlc/patch_manifest.json` and admin catalog state."""

    def __init__(self, dlc_dir: str | Path = "dlc") -> None:
        self.dlc_dir = Path(dlc_dir)
        self.state_path = self.dlc_dir / ".patch_catalog_state.json"
        self.manifest_path = self.dlc_dir / "patch_manifest.json"
        self._lock = threading.Lock()

    def _resolve_safe_cpk(self, name: str, *, liveupdate_filename: str = "") -> tuple[Path | None, str]:
        ok, clean_or_err = validate_patch_cpk_name(name, liveupdate_filename=liveupdate_filename)
        if not ok:
            return None, clean_or_err
        self.dlc_dir.mkdir(parents=True, exist_ok=True)
        base = self.dlc_dir.resolve()
        cand = self.dlc_dir / clean_or_err
        if cand.is_symlink():
            return None, "Symbolic links are not allowed in dlc/"
        if not cand.is_file():
            return None, f"CPK file '{clean_or_err}' was not found in {self.dlc_dir}"
        resolved = cand.resolve()
        if resolved.parent != base:
            return None, "Path traversal rejected"
        return resolved, clean_or_err

    def _write_atomic(self, target: Path, payload: dict[str, Any]) -> None:
        self.dlc_dir.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, target)

    def _load_entries_unlocked(self) -> list[dict[str, Any]]:
        if self.state_path.is_file():
            try:
                raw = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("entries"), list):
                    return [dict(x) for x in raw["entries"] if isinstance(x, dict) and x.get("name")]
            except Exception:
                pass
        if self.manifest_path.is_file():
            try:
                raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("files"), list):
                    return [{**item, "enabled": True} for item in raw["files"] if isinstance(item, dict) and item.get("name")]
            except Exception:
                pass
        return []

    def _persist_unlocked(self, entries: list[dict[str, Any]]) -> None:
        ordered = sorted(entries, key=lambda e: (int(e.get("order") or 0), str(e["name"]).lower()))
        self._write_atomic(self.state_path, {"version": 1, "entries": ordered})
        manifest = {
            "format": 1,
            "files": [build_manifest_entry(e) for e in ordered if e.get("enabled", True)],
        }
        self._write_atomic(self.manifest_path, manifest)

    def list_summary(self, *, liveupdate_filename: str = "") -> dict[str, Any]:
        with self._lock:
            entries = self._load_entries_unlocked()
        disk_files: dict[str, int] = {}
        disk_mtime: dict[str, int] = {}
        if self.dlc_dir.is_dir():
            for child in sorted(self.dlc_dir.iterdir(), key=lambda p: p.name.lower()):
                if child.is_symlink() or not child.is_file():
                    continue
                ok, _ = validate_patch_cpk_name(child.name, liveupdate_filename=liveupdate_filename)
                if not ok:
                    continue
                st = child.stat()
                disk_files[child.name] = int(st.st_size)
                disk_mtime[child.name] = int(st.st_mtime_ns)

        disk_low = {k.lower(): k for k in disk_files}
        registered_low = {str(e["name"]).lower() for e in entries}
        enriched: list[dict[str, Any]] = []
        for e in entries:
            rec = dict(e)
            actual = disk_low.get(str(e["name"]).lower())
            if actual is None:
                rec["disk_status"] = "missing"
            elif disk_files[actual] != int(e.get("size") or -1) or (
                int(e.get("mtime_ns") or 0) > 0 and disk_mtime[actual] != int(e["mtime_ns"])
            ):
                rec["disk_status"] = "changed"
            else:
                rec["disk_status"] = "ok"
            enriched.append(rec)

        unregistered = [
            {"name": fname, "size": fsize}
            for fname, fsize in disk_files.items()
            if fname.lower() not in registered_low
        ]
        return {
            "dlc_dir": str(self.dlc_dir),
            "manifest_exists": self.manifest_path.is_file(),
            "enabled_count": sum(1 for e in enriched if e.get("enabled", True)),
            "total_count": len(enriched),
            "entries": enriched,
            "unregistered": unregistered,
            "disk_files": [{"name": k, "size": v} for k, v in disk_files.items()],
        }

    def save_entry(self, form: dict[str, Any], *, liveupdate_filename: str = "") -> tuple[bool, str]:
        fpath, name_or_err = self._resolve_safe_cpk(str(form.get("name") or ""), liveupdate_filename=liveupdate_filename)
        if fpath is None:
            return False, name_or_err
        fields, err = parse_entry_fields(form, name_or_err)
        if fields is None:
            return False, err

        st = fpath.stat()
        if st.st_size < MIN_CPK_BYTES or st.st_size > MAX_CPK_BYTES:
            return False, f"CPK size ({st.st_size} bytes) is outside allowed launcher range"

        with self._lock:
            existing = next((e for e in self._load_entries_unlocked() if str(e["name"]).lower() == name_or_err.lower()), None)
        need_hash = (
            existing is None
            or not re.fullmatch(r"[0-9a-f]{64}", str(existing.get("sha256") or "").lower())
            or int(existing.get("size") or -1) != int(st.st_size)
            or int(existing.get("mtime_ns") or 0) != int(st.st_mtime_ns)
        )
        if need_hash:
            size_b, mtime_ns, sha256 = compute_file_sha256(fpath)
        else:
            assert existing is not None
            size_b, mtime_ns, sha256 = int(existing["size"]), int(existing["mtime_ns"]), str(existing["sha256"]).lower()
        fields.update({"size": size_b, "mtime_ns": mtime_ns, "sha256": sha256})

        with self._lock:
            entries = [e for e in self._load_entries_unlocked() if str(e["name"]).lower() != name_or_err.lower()]
            entries.append(fields)
            ok_graph, gerr = validate_enabled_graph(entries)
            if not ok_graph:
                return False, gerr
            self._persist_unlocked(entries)
        return True, f"Saved catalog entry {name_or_err} ({size_b:,} bytes, sha256={sha256[:12]}...)"

    def toggle_entry(self, name: str, enabled: bool, *, liveupdate_filename: str = "") -> tuple[bool, str]:
        ok_name, clean_or_err = validate_patch_cpk_name(name, liveupdate_filename=liveupdate_filename)
        if not ok_name:
            return False, clean_or_err
        fpath: Path | None = None
        if enabled:
            fpath, ferr = self._resolve_safe_cpk(clean_or_err, liveupdate_filename=liveupdate_filename)
            if fpath is None:
                return False, ferr
        rehash_result: tuple[int, int, str] | None = None
        if enabled and fpath is not None:
            st = fpath.stat()
            with self._lock:
                cur = next((e for e in self._load_entries_unlocked() if str(e["name"]).lower() == clean_or_err.lower()), None)
            if cur is None:
                return False, f"Catalog entry '{clean_or_err}' not found"
            if int(cur.get("size") or -1) != int(st.st_size) or int(cur.get("mtime_ns") or 0) != int(st.st_mtime_ns):
                rehash_result = compute_file_sha256(fpath)

        with self._lock:
            entries = self._load_entries_unlocked()
            target = next((e for e in entries if str(e["name"]).lower() == clean_or_err.lower()), None)
            if target is None:
                return False, f"Catalog entry '{clean_or_err}' not found"
            target["enabled"] = bool(enabled)
            if rehash_result is not None:
                target["size"], target["mtime_ns"], target["sha256"] = rehash_result
            ok_graph, gerr = validate_enabled_graph(entries)
            if not ok_graph:
                return False, gerr
            self._persist_unlocked(entries)
        return True, f"{clean_or_err} {'enabled' if enabled else 'disabled'} in patch_manifest.json"

    def delete_entry(self, name: str) -> tuple[bool, str]:
        raw = str(name or "").strip()
        if not raw or "/" in raw or "\\" in raw or ".." in raw:
            return False, "Invalid CPK filename"
        with self._lock:
            entries = self._load_entries_unlocked()
            remaining = [e for e in entries if str(e["name"]).lower() != raw.lower()]
            if len(remaining) == len(entries):
                return False, f"Catalog entry '{raw}' not found"
            ok_graph, gerr = validate_enabled_graph(remaining)
            if not ok_graph:
                return False, gerr
            self._persist_unlocked(remaining)
        return True, f"Removed '{raw}' from catalog (CPK file on disk was kept)"

    def rehash_entry(self, name: str = "", *, liveupdate_filename: str = "") -> tuple[bool, str]:
        with self._lock:
            entries = self._load_entries_unlocked()
        targets = (
            [e for e in entries if str(e["name"]).lower() == name.strip().lower()]
            if name.strip()
            else list(entries)
        )
        if not targets:
            return False, "No matching catalog entry to rehash"
        computed: dict[str, tuple[int, int, str]] = {}
        for e in targets:
            fpath, ferr = self._resolve_safe_cpk(str(e["name"]), liveupdate_filename=liveupdate_filename)
            if fpath is None:
                if name.strip():
                    return False, ferr
                continue
            computed[str(e["name"]).lower()] = compute_file_sha256(fpath)
        if not computed:
            return False, "No CPK files found on disk to rehash"
        with self._lock:
            fresh = self._load_entries_unlocked()
            for e in fresh:
                res = computed.get(str(e["name"]).lower())
                if res is not None:
                    e["size"], e["mtime_ns"], e["sha256"] = res
            self._persist_unlocked(fresh)
        return True, f"Rehashed {len(computed)} patch catalog entr{'y' if len(computed) == 1 else 'ies'}"
