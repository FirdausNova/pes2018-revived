"""PNG banner, logo, and adfile asset storage for Online Competitions (COMPLG)."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from .constants import MAX_COMP_ASSET_BYTES, PNG_MAGIC, VALID_ASSET_KINDS


class CompetitionAssetsMixin:
    """Manages SQLite PNG assets (`comp_assets`) served via PES 2018 UtilDlImg.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
      - `self.competition_exists(compe_id)` (from CompetitionCatalogMixin)
      - `self._row_to_competition_template(row)` (from CompetitionCatalogMixin)
      - `self._materialize_competition(tpl, now=...)` (from CompetitionCatalogMixin)
    """

    _conn: sqlite3.Connection

    def _migrate_asset_filenames(self) -> None:
        # PES2018.exe OnlineCompeTex (sub_140C27D80 -> sub_141C23FB0) registers
        # custom PNG textures in the UI map under the verbatim `fname` string,
        # whereas AFP's bitmap resolver (sub_140DAFE60 -> sub_140052380 ->
        # sub_1400C83E0) strips everything from '.' (ASCII 46) onwards before
        # lookup. Any '.' (e.g. ".png"), '/' or '\\' causes lookup failure (-4)
        # and leaves loadingIcon_on spinning forever. Strip extensions on legacy
        # rows so existing uploads work immediately.
        rows = self._conn.execute(
            "SELECT compe_id, kind, filename FROM comp_assets WHERE filename LIKE '%.%'"
        ).fetchall()
        for r in rows:
            old_fn = str(r["filename"])
            new_fn = old_fn.split(".", 1)[0].replace("/", "_").replace("\\", "_")
            if not new_fn or new_fn == old_fn:
                continue
            conflict = self._conn.execute(
                "SELECT 1 FROM comp_assets WHERE filename = ?", (new_fn,)
            ).fetchone()
            if conflict is not None:
                new_fn = f"{new_fn}_{int(time.time() * 1000)}"
            self._conn.execute(
                "UPDATE comp_assets SET filename = ? WHERE compe_id = ? AND kind = ?",
                (new_fn, int(r["compe_id"]), str(r["kind"])),
            )

    def get_competition_assets(self, compe_id: int) -> dict[str, str]:
        rows = self._conn.execute(
            "SELECT kind, filename FROM comp_assets WHERE compe_id = ?",
            (int(compe_id),),
        ).fetchall()
        return {str(r["kind"]): str(r["filename"]) for r in rows}

    def set_competition_asset(
        self, compe_id: int, kind: str, png_bytes: bytes
    ) -> tuple[bool, str]:
        cid = int(compe_id)
        k = (kind or "").strip().lower()
        if not self.competition_exists(cid):
            return False, "Competition not found"
        if k not in VALID_ASSET_KINDS:
            return False, f"Invalid asset kind (must be {', '.join(VALID_ASSET_KINDS)})"
        raw = bytes(png_bytes)
        if not raw:
            return False, "Empty file"
        if len(raw) > MAX_COMP_ASSET_BYTES:
            return False, f"File exceeds 256 KB PES 2018 UtilDlImg limit ({len(raw)} bytes)"
        if not raw.startswith(PNG_MAGIC):
            return False, "File must be a valid PNG image"
        ts_ms = int(time.time() * 1000)
        # Must NOT contain '.', '/', or '\\': PES2018.exe sub_140C27D80 registers
        # the verbatim filename in the texture atlas, while sub_1400C83E0 strips
        # everything from '.' onwards during AFP lookup (matching Konami's own
        # extensionless names such as "compeBanner-konami" / "compeLogo-konami").
        filename = f"compe_{cid}_{k}_{ts_ms}"
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO comp_assets (compe_id, kind, filename, png_data, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(compe_id, kind) DO UPDATE SET
                    filename = excluded.filename,
                    png_data = excluded.png_data,
                    updated_at = excluded.updated_at
                """,
                (cid, k, filename, sqlite3.Binary(raw), int(time.time())),
            )
        return True, filename

    def delete_competition_asset(self, compe_id: int, kind: str) -> bool:
        k = (kind or "").strip().lower()
        if k not in VALID_ASSET_KINDS:
            return False
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM comp_assets WHERE compe_id = ? AND kind = ?",
                (int(compe_id), k),
            )
        return cur.rowcount > 0

    def get_competition_asset_by_filename(self, filename: str) -> bytes | None:
        clean = (filename or "").strip()
        if not clean:
            return None
        row = self._conn.execute(
            "SELECT png_data FROM comp_assets WHERE filename = ?",
            (clean,),
        ).fetchone()
        return bytes(row["png_data"]) if row is not None else None

    def list_competition_assets_summary(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT compe_id, kind, filename, LENGTH(png_data) AS size_bytes FROM comp_assets"
        ).fetchall()
        by_cid: dict[int, dict[str, dict[str, Any]]] = {}
        for r in rows:
            by_cid.setdefault(int(r["compe_id"]), {})[str(r["kind"])] = {
                "filename": str(r["filename"]),
                "size": int(r["size_bytes"] or 0),
            }
        comp_rows = self._conn.execute(
            "SELECT * FROM competitions ORDER BY compe_id ASC"
        ).fetchall()
        now = int(time.time())
        out: list[dict[str, Any]] = []
        for r in comp_rows:
            tpl = self._row_to_competition_template(r)
            cid = int(tpl["compe_id"])
            mat = self._materialize_competition(tpl, now=now)
            assets = by_cid.get(cid, {})
            rem = max(0, int(mat["compe_end_time"]) - now)
            out.append(
                {
                    **tpl,
                    "player_num": int(mat["player_num"]),
                    "remaining_seconds": rem,
                    "playoff_phase": str(mat.get("playoff_phase", "QUALIFIER")),
                    "playoff_round": int(mat.get("playoff_round", 0)),
                    "banner": assets.get("banner"),
                    "logo": assets.get("logo"),
                    "adfile": assets.get("adfile"),
                }
            )
        return out
