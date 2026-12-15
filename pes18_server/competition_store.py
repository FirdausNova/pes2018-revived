"""SQLite Online Competition (COMPLG) catalog, entry, and standings store mixin.

All competition enum values and field semantics were reverse-engineered directly
from PES2018.exe (sub_1402B5190..sub_1402B9ED0, CMD_GET_COMPLG_LIST @ 0x1419FB040,
CMD_GET_COMPLG_INFO @ 0x1419F6E10, CMD_GET_COMPLG_PRE_RESULTS @ 0x141A078B0).
"""

from __future__ import annotations

import base64
import json
import sqlite3
import time
from typing import Any

# PES2018.exe UtilDlImg (sub_140F3CE10 / sub_140F3D4C0) allocates a 256 KB buffer
# and decodes raw PNG bytes via libpng 1.6.28 (sub_1418B9B80).
MAX_COMP_ASSET_BYTES = 256 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
VALID_ASSET_KINDS = ("banner", "logo", "adfile")

# Verified in PES2018.exe sub_140C36A50 (0x140C36A8F):
# The competition "Time Left" UI computes `minutes = remaining_seconds // 60` and
# clamps `if minutes > 99` to `99:59` (frozen whenever remaining >= 6000s / 100m).
# Official PES 2018 Online Competitions use a 60-minute fixed qualifier window.
COMPETITION_CYCLE_SECONDS = 3600
COMPETITION_MIN_REMAIN_IDLE_SECONDS = 900
MIN_DURATION_MINUTES = 5
MAX_DURATION_MINUTES = 99

# Exact enum tables verified directly in PES2018.exe:
# - sub_1402B5190 (condition)
# - sub_1402B5290 (gametime)
# - sub_1402B5570 (compe_license)
# - sub_1402B5970 (compe_kind)
VALID_COMPE_MODES: tuple[str, ...] = ("NORMAL", "PESLEAGUE", "MYCLUB", "MYCLUB_PESLEAGUE")
VALID_GAMETIMES: tuple[str, ...] = ("TIME_5", "TIME_10", "TIME_15")
VALID_CONDITIONS: tuple[str, ...] = ("NORMAL", "LIVEUPDATE")
VALID_COMPE_LICENSES: tuple[str, ...] = (
    "NO_LICENSE",
    "UEFA_CHAMPIONS_LEAGUE",
    "COPA_BRIDGESTONE_LIBERTADORES",
    "COPA_BRIDGESTONE_LIBERTADORES_NEXT",
    "OTHER",
)
VALID_COMPE_KINDS: tuple[str, ...] = (
    "WEPES_CLUB_OPEN",
    "WEPES_NATIONAL_OPEN",
    "WEPES_CHAMPIONSHIP",
    "UEFA_Champions_League",
    "International_Cup_Online",
    "International_Club_Championship",
    "Copa_Bridgestone_Libertadores",
    "Copa_Bridgestone_Libertadores_Update",
    "KONAMI_CHAMPIONSHIP",
    "Novice_Cup",
    "PES_LEAGUE",
    "MyClub_Open",
    "MyClub_Open_Coach_Mode",
    "MyClub_Novice_Cup",
    "MyClub_PES_LEAGUE",
)
_VALID_COMPE_KINDS_LOWER: dict[str, str] = {k.lower(): k for k in VALID_COMPE_KINDS}

# Default seed competitions created automatically on a fresh database.
COMPETITION_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "compe_id": 1,
        "compe_mode": "NORMAL",
        "compe_kind": "WEPES_CLUB_OPEN",
        "compe_license": "NO_LICENSE",
        "compe_name": "PES 18 Revived Open Cup",
        "category": "",
        "use_national": "YES",
        "use_club": "YES",
        "gametime": ["TIME_10", "TIME_10", "TIME_10"],
        "condition": "NORMAL",
        "player_capacity": 100,
        "duration_minutes": 60,
        "guest_count": 0,
        "is_coach_mode": "NO",
        "is_random_selection": "NO",
        "is_e_sports": "NO",
        "is_equalization": "NO",
        "enabled": 1,
    },
    {
        "compe_id": 2,
        "compe_mode": "NORMAL",
        "compe_kind": "UEFA_Champions_League",
        "compe_license": "UEFA_CHAMPIONS_LEAGUE",
        "compe_name": "Champions Challenge",
        "category": "",
        "use_national": "NO",
        "use_club": "YES",
        "gametime": ["TIME_10", "TIME_10", "TIME_10"],
        "condition": "NORMAL",
        "player_capacity": 100,
        "duration_minutes": 60,
        "guest_count": 0,
        "is_coach_mode": "NO",
        "is_random_selection": "NO",
        "is_e_sports": "NO",
        "is_equalization": "NO",
        "enabled": 1,
    },
    {
        "compe_id": 3,
        "compe_mode": "NORMAL",
        "compe_kind": "International_Cup_Online",
        "compe_license": "NO_LICENSE",
        "compe_name": "International Cup",
        "category": "",
        "use_national": "YES",
        "use_club": "NO",
        "gametime": ["TIME_10", "TIME_10", "TIME_10"],
        "condition": "NORMAL",
        "player_capacity": 100,
        "duration_minutes": 60,
        "guest_count": 0,
        "is_coach_mode": "NO",
        "is_random_selection": "NO",
        "is_e_sports": "NO",
        "is_equalization": "NO",
        "enabled": 1,
    },
    {
        "compe_id": 4,
        "compe_mode": "PESLEAGUE",
        "compe_kind": "PES_LEAGUE",
        "compe_license": "NO_LICENSE",
        "compe_name": "PES League Open",
        "category": "",
        "use_national": "YES",
        "use_club": "YES",
        "gametime": ["TIME_10", "TIME_10", "TIME_10"],
        "condition": "NORMAL",
        "player_capacity": 100,
        "duration_minutes": 60,
        "guest_count": 0,
        "is_coach_mode": "NO",
        "is_random_selection": "NO",
        "is_e_sports": "YES",
        "is_equalization": "YES",
        "enabled": 1,
    },
)


def _normalize_yes_no(val: Any, default: str = "NO") -> str:
    s = str(val if val is not None else default).strip().upper()
    return "YES" if s in ("YES", "1", "TRUE", "ON") else "NO"


def _validate_competition_payload(data: dict[str, Any]) -> tuple[bool, dict[str, Any] | str]:
    name = str(data.get("compe_name") or "").strip()[:64]
    if not name:
        return False, "Cup name is required"

    mode = str(data.get("compe_mode") or "NORMAL").strip().upper()
    if mode not in VALID_COMPE_MODES:
        return False, f"Invalid compe_mode (must be {', '.join(VALID_COMPE_MODES)})"

    raw_kind = str(data.get("compe_kind") or "WEPES_CLUB_OPEN").strip()
    kind = _VALID_COMPE_KINDS_LOWER.get(raw_kind.lower())
    if kind is None:
        return False, "Invalid compe_kind"

    lic = str(data.get("compe_license") or "NO_LICENSE").strip().upper()
    if lic not in VALID_COMPE_LICENSES:
        return False, f"Invalid compe_license (must be {', '.join(VALID_COMPE_LICENSES)})"

    cond = str(data.get("condition") or "NORMAL").strip().upper()
    if cond not in VALID_CONDITIONS:
        return False, f"Invalid condition (must be {', '.join(VALID_CONDITIONS)})"

    gt_pre = str(data.get("gametime_pre") or "TIME_10").strip().upper()
    gt_po = str(data.get("gametime_playoff") or gt_pre).strip().upper()
    gt_fin = str(data.get("gametime_final") or gt_po).strip().upper()
    for gt in (gt_pre, gt_po, gt_fin):
        if gt not in VALID_GAMETIMES:
            return False, f"Invalid gametime (must be {', '.join(VALID_GAMETIMES)})"

    use_club = _normalize_yes_no(data.get("use_club"), "YES")
    use_national = _normalize_yes_no(data.get("use_national"), "YES")
    if use_club == "NO" and use_national == "NO":
        return False, "At least one of Club Teams or National Teams must be enabled"

    try:
        cap = int(data.get("player_capacity") or 100)
    except (TypeError, ValueError):
        return False, "Player capacity must be an integer"
    cap = max(2, min(1000, cap))

    try:
        dur = int(data.get("duration_minutes") or 60)
    except (TypeError, ValueError):
        return False, "Duration must be an integer"
    if dur < MIN_DURATION_MINUTES or dur > MAX_DURATION_MINUTES:
        return (
            False,
            f"Duration must be between {MIN_DURATION_MINUTES} and {MAX_DURATION_MINUTES} minutes "
            f"(PES 2018 clamps Time Left at 99:59)",
        )

    enabled_raw = data.get("enabled", 1)
    enabled = 1 if str(enabled_raw).strip().lower() in ("1", "true", "yes", "on") else 0

    return True, {
        "compe_mode": mode,
        "compe_kind": kind,
        "compe_license": lic,
        "compe_name": name,
        "category": str(data.get("category") or "").strip()[:32],
        "use_national": use_national,
        "use_club": use_club,
        "gametime_pre": gt_pre,
        "gametime_playoff": gt_po,
        "gametime_final": gt_fin,
        "condition": cond,
        "player_capacity": cap,
        "duration_minutes": dur,
        "is_coach_mode": _normalize_yes_no(data.get("is_coach_mode"), "NO"),
        "is_random_selection": _normalize_yes_no(data.get("is_random_selection"), "NO"),
        "is_e_sports": _normalize_yes_no(data.get("is_e_sports"), "NO"),
        "is_equalization": _normalize_yes_no(data.get("is_equalization"), "NO"),
        "enabled": enabled,
    }


def _encode_blobs(blobs: list[bytes]) -> str:
    return json.dumps([base64.b64encode(bytes(b)).decode("ascii") for b in blobs])


def _decode_blobs(raw: str | None) -> list[bytes]:
    if not raw:
        return []
    try:
        items = json.loads(raw)
        if isinstance(items, list):
            return [base64.b64decode(s) for s in items if isinstance(s, str)]
    except Exception:
        pass
    return []


class CompetitionStoreMixin:
    """SQLite persistence + in-memory watcher state for Online Competitions (COMPLG).

    Expects on `self` (provided by Database):
      - `self._conn`: sqlite3.Connection
      - `self.get_player_by_pid(pid)`
    """

    _conn: sqlite3.Connection
    comp_watchers: dict[int, set[int]]
    comp_active_matches: dict[int, dict[int, dict[str, Any]]]
    comp_windows: dict[int, tuple[int, int]]

    def _init_competition_schema(self) -> None:
        self.comp_watchers = {}
        self.comp_active_matches = {}
        self.comp_windows = {}
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS competitions (
                compe_id INTEGER PRIMARY KEY AUTOINCREMENT,
                compe_mode TEXT NOT NULL DEFAULT 'NORMAL',
                compe_kind TEXT NOT NULL DEFAULT 'WEPES_CLUB_OPEN',
                compe_license TEXT NOT NULL DEFAULT 'NO_LICENSE',
                compe_name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT '',
                use_national TEXT NOT NULL DEFAULT 'YES',
                use_club TEXT NOT NULL DEFAULT 'YES',
                gametime_pre TEXT NOT NULL DEFAULT 'TIME_10',
                gametime_playoff TEXT NOT NULL DEFAULT 'TIME_10',
                gametime_final TEXT NOT NULL DEFAULT 'TIME_10',
                condition TEXT NOT NULL DEFAULT 'NORMAL',
                player_capacity INTEGER NOT NULL DEFAULT 100,
                duration_minutes INTEGER NOT NULL DEFAULT 60,
                is_coach_mode TEXT NOT NULL DEFAULT 'NO',
                is_random_selection TEXT NOT NULL DEFAULT 'NO',
                is_e_sports TEXT NOT NULL DEFAULT 'NO',
                is_equalization TEXT NOT NULL DEFAULT 'NO',
                enabled INTEGER NOT NULL DEFAULT 1,
                updated_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS comp_entries (
                compe_id INTEGER NOT NULL,
                pid INTEGER NOT NULL,
                team_id INTEGER NOT NULL DEFAULT 0,
                team_name TEXT NOT NULL DEFAULT '',
                member_json TEXT NOT NULL DEFAULT '[]',
                joined_at INTEGER NOT NULL,
                win_count INTEGER NOT NULL DEFAULT 0,
                lose_count INTEGER NOT NULL DEFAULT 0,
                draw_count INTEGER NOT NULL DEFAULT 0,
                point INTEGER NOT NULL DEFAULT 0,
                score INTEGER NOT NULL DEFAULT 0,
                loss INTEGER NOT NULL DEFAULT 0,
                continuous_win INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (compe_id, pid)
            );

            CREATE TABLE IF NOT EXISTS comp_matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                compe_id INTEGER NOT NULL,
                played_at INTEGER NOT NULL,
                home_pid INTEGER NOT NULL,
                away_pid INTEGER NOT NULL,
                home_team_id INTEGER NOT NULL DEFAULT 0,
                home_team_name TEXT NOT NULL DEFAULT '',
                away_team_id INTEGER NOT NULL DEFAULT 0,
                away_team_name TEXT NOT NULL DEFAULT '',
                home_score INTEGER NOT NULL DEFAULT 0,
                away_score INTEGER NOT NULL DEFAULT 0,
                home_pk INTEGER NOT NULL DEFAULT 0,
                away_pk INTEGER NOT NULL DEFAULT 0,
                winner_side TEXT NOT NULL DEFAULT 'WINNER_NONE',
                gameend_reason TEXT NOT NULL DEFAULT 'NORMAL_END'
            );

            CREATE TABLE IF NOT EXISTS comp_assets (
                compe_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                filename TEXT NOT NULL UNIQUE,
                png_data BLOB NOT NULL,
                updated_at INTEGER NOT NULL,
                PRIMARY KEY (compe_id, kind)
            );

            CREATE INDEX IF NOT EXISTS idx_comp_entries_pid
                ON comp_entries(pid);
            CREATE INDEX IF NOT EXISTS idx_comp_matches_compe
                ON comp_matches(compe_id, id DESC);
            CREATE INDEX IF NOT EXISTS idx_comp_assets_filename
                ON comp_assets(filename);
            """
        )
        self._seed_default_competitions()
        self._migrate_asset_filenames()
        self._conn.commit()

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

    def _seed_default_competitions(self) -> None:
        row = self._conn.execute("SELECT COUNT(*) AS cnt FROM competitions").fetchone()
        if row and int(row["cnt"]) > 0:
            return
        now = int(time.time())
        for tpl in COMPETITION_TEMPLATES:
            gt = list(tpl["gametime"])
            self._conn.execute(
                """
                INSERT INTO competitions (
                    compe_id, compe_mode, compe_kind, compe_license, compe_name,
                    category, use_national, use_club,
                    gametime_pre, gametime_playoff, gametime_final,
                    condition, player_capacity, duration_minutes,
                    is_coach_mode, is_random_selection, is_e_sports, is_equalization,
                    enabled, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(tpl["compe_id"]),
                    str(tpl["compe_mode"]),
                    str(tpl["compe_kind"]),
                    str(tpl["compe_license"]),
                    str(tpl["compe_name"]),
                    str(tpl["category"]),
                    str(tpl["use_national"]),
                    str(tpl["use_club"]),
                    str(gt[0]),
                    str(gt[1]),
                    str(gt[2]),
                    str(tpl["condition"]),
                    int(tpl["player_capacity"]),
                    int(tpl.get("duration_minutes", 60)),
                    str(tpl["is_coach_mode"]),
                    str(tpl["is_random_selection"]),
                    str(tpl["is_e_sports"]),
                    str(tpl["is_equalization"]),
                    int(tpl.get("enabled", 1)),
                    now,
                ),
            )

    def clear_competition_store(self) -> None:
        if hasattr(self, "comp_watchers"):
            self.comp_watchers.clear()
        if hasattr(self, "comp_active_matches"):
            self.comp_active_matches.clear()
        if hasattr(self, "comp_windows"):
            self.comp_windows.clear()

    def _row_to_competition_template(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "compe_id": int(row["compe_id"]),
            "compe_mode": str(row["compe_mode"]),
            "compe_kind": str(row["compe_kind"]),
            "compe_license": str(row["compe_license"]),
            "compe_name": str(row["compe_name"]),
            "category": str(row["category"] or ""),
            "use_national": str(row["use_national"]),
            "use_club": str(row["use_club"]),
            "gametime": [
                str(row["gametime_pre"]),
                str(row["gametime_playoff"]),
                str(row["gametime_final"]),
            ],
            "gametime_pre": str(row["gametime_pre"]),
            "gametime_playoff": str(row["gametime_playoff"]),
            "gametime_final": str(row["gametime_final"]),
            "condition": str(row["condition"]),
            "player_capacity": int(row["player_capacity"]),
            "duration_minutes": max(
                MIN_DURATION_MINUTES, min(MAX_DURATION_MINUTES, int(row["duration_minutes"] or 60))
            ),
            "guest_count": 0,
            "is_coach_mode": str(row["is_coach_mode"]),
            "is_random_selection": str(row["is_random_selection"]),
            "is_e_sports": str(row["is_e_sports"]),
            "is_equalization": str(row["is_equalization"]),
            "enabled": int(row["enabled"]),
        }

    def _get_competition_window(
        self, compe_id: int, ts: int, player_num: int, duration_seconds: int = COMPETITION_CYCLE_SECONDS
    ) -> tuple[int, int]:
        """Return a stable (start_ts, end_ts) window for `compe_id`.

        Rolls to a fresh cycle when uninitialized, expired, or when the
        competition is empty and less than 25% (capped at 15 min) remains.
        While active, the window stays fixed so every client sees a live countdown.
        """
        cid = int(compe_id)
        dur = max(MIN_DURATION_MINUTES * 60, min(MAX_DURATION_MINUTES * 60, int(duration_seconds)))
        min_idle = min(COMPETITION_MIN_REMAIN_IDLE_SECONDS, dur // 4)
        start, end = self.comp_windows.get(cid, (0, 0))
        if end <= ts or (player_num == 0 and (end - ts) < min_idle):
            start = ts - (ts % 60)
            end = start + dur
            self.comp_windows[cid] = (start, end)
        return start, end

    def _materialize_competition(self, tpl: dict[str, Any], now: int | None = None) -> dict[str, Any]:
        ts = int(now) if now is not None else int(time.time())
        compe_id = int(tpl["compe_id"])
        player_num = self.get_competition_player_count(compe_id)
        dur_secs = int(tpl.get("duration_minutes", 60)) * 60
        start_ts, end_ts = self._get_competition_window(compe_id, ts, player_num, duration_seconds=dur_secs)
        assets = self.get_competition_assets(compe_id)
        item = dict(tpl)
        item["gametime"] = list(tpl["gametime"])
        item["status"] = "STARTED"
        item["entry_start_time"] = start_ts
        item["entry_end_time"] = end_ts
        item["match_start_time"] = start_ts
        item["match_end_time"] = end_ts
        item["compe_end_time"] = end_ts
        item["player_num"] = player_num
        item["banner_file_name"] = assets.get("banner", "")
        item["logo_file_name"] = assets.get("logo", "")
        item["ad_file_name"] = assets.get("adfile", "")
        # Verified in PES2018.exe sub_140DE44C0 + sub_140C36EA0 + sub_140C360A0:
        # Licensed themes (notably UEFA_CHAMPIONS_LEAGUE / UEFA_Champions_League)
        # load sub_140D11860 which has a static licensed emblem baked permanently
        # behind the custom logo slot, causing text/emblem overlap. Whenever a
        # custom logo is uploaded, serve the clean NO_LICENSE menu scene
        # (sub_140D15E80) so the custom logo displays cleanly with no overlap.
        if item["logo_file_name"]:
            if item["compe_license"] != "NO_LICENSE":
                item["compe_license"] = "NO_LICENSE"
            if item["compe_kind"] == "UEFA_Champions_League":
                item["compe_kind"] = (
                    "WEPES_NATIONAL_OPEN"
                    if item.get("use_club") == "NO" and item.get("use_national") == "YES"
                    else "WEPES_CLUB_OPEN"
                )
        return item

    def competition_exists(self, compe_id: int) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM competitions WHERE compe_id = ?", (int(compe_id),)
        ).fetchone()
        return row is not None

    def create_competition(self, data: dict[str, Any]) -> tuple[bool, int | str]:
        ok, cleaned = _validate_competition_payload(data)
        if not ok:
            return False, str(cleaned)
        assert isinstance(cleaned, dict)
        now = int(time.time())
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO competitions (
                    compe_mode, compe_kind, compe_license, compe_name,
                    category, use_national, use_club,
                    gametime_pre, gametime_playoff, gametime_final,
                    condition, player_capacity, duration_minutes,
                    is_coach_mode, is_random_selection, is_e_sports, is_equalization,
                    enabled, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cleaned["compe_mode"],
                    cleaned["compe_kind"],
                    cleaned["compe_license"],
                    cleaned["compe_name"],
                    cleaned["category"],
                    cleaned["use_national"],
                    cleaned["use_club"],
                    cleaned["gametime_pre"],
                    cleaned["gametime_playoff"],
                    cleaned["gametime_final"],
                    cleaned["condition"],
                    cleaned["player_capacity"],
                    cleaned["duration_minutes"],
                    cleaned["is_coach_mode"],
                    cleaned["is_random_selection"],
                    cleaned["is_e_sports"],
                    cleaned["is_equalization"],
                    cleaned["enabled"],
                    now,
                ),
            )
            cid = int(cur.lastrowid)
        self.comp_windows.pop(cid, None)
        return True, cid

    def update_competition(self, compe_id: int, data: dict[str, Any]) -> tuple[bool, str]:
        cid = int(compe_id)
        old = self._conn.execute(
            "SELECT duration_minutes FROM competitions WHERE compe_id = ?", (cid,)
        ).fetchone()
        if old is None:
            return False, "Competition not found"
        ok, cleaned = _validate_competition_payload(data)
        if not ok:
            return False, str(cleaned)
        assert isinstance(cleaned, dict)
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                """
                UPDATE competitions
                   SET compe_mode = ?,
                       compe_kind = ?,
                       compe_license = ?,
                       compe_name = ?,
                       category = ?,
                       use_national = ?,
                       use_club = ?,
                       gametime_pre = ?,
                       gametime_playoff = ?,
                       gametime_final = ?,
                       condition = ?,
                       player_capacity = ?,
                       duration_minutes = ?,
                       is_coach_mode = ?,
                       is_random_selection = ?,
                       is_e_sports = ?,
                       is_equalization = ?,
                       enabled = ?,
                       updated_at = ?
                 WHERE compe_id = ?
                """,
                (
                    cleaned["compe_mode"],
                    cleaned["compe_kind"],
                    cleaned["compe_license"],
                    cleaned["compe_name"],
                    cleaned["category"],
                    cleaned["use_national"],
                    cleaned["use_club"],
                    cleaned["gametime_pre"],
                    cleaned["gametime_playoff"],
                    cleaned["gametime_final"],
                    cleaned["condition"],
                    cleaned["player_capacity"],
                    cleaned["duration_minutes"],
                    cleaned["is_coach_mode"],
                    cleaned["is_random_selection"],
                    cleaned["is_e_sports"],
                    cleaned["is_equalization"],
                    cleaned["enabled"],
                    now,
                    cid,
                ),
            )
        if int(old["duration_minutes"]) != int(cleaned["duration_minutes"]):
            self.comp_windows.pop(cid, None)
        return True, f"Updated cup #{cid} ({cleaned['compe_name']})"

    def delete_competition(self, compe_id: int) -> bool:
        cid = int(compe_id)
        with self._conn:
            cur = self._conn.execute("DELETE FROM competitions WHERE compe_id = ?", (cid,))
            if cur.rowcount == 0:
                return False
            self._conn.execute("DELETE FROM comp_assets WHERE compe_id = ?", (cid,))
            self._conn.execute("DELETE FROM comp_entries WHERE compe_id = ?", (cid,))
        self.comp_windows.pop(cid, None)
        self.comp_watchers.pop(cid, None)
        self.comp_active_matches.pop(cid, None)
        return True

    def reset_competition_timer(self, compe_id: int, now: int | None = None) -> bool:
        cid = int(compe_id)
        row = self._conn.execute(
            "SELECT duration_minutes FROM competitions WHERE compe_id = ?", (cid,)
        ).fetchone()
        if row is None:
            return False
        ts = int(now) if now is not None else int(time.time())
        dur = max(
            MIN_DURATION_MINUTES * 60,
            min(MAX_DURATION_MINUTES * 60, int(row["duration_minutes"] or 60) * 60),
        )
        start = ts - (ts % 60)
        self.comp_windows[cid] = (start, start + dur)
        return True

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
                    "banner": assets.get("banner"),
                    "logo": assets.get("logo"),
                    "adfile": assets.get("adfile"),
                }
            )
        return out

    def list_competitions(
        self,
        compe_list_kind: str = "NOW_PLAY",
        compe_mode: str = "NORMAL",
    ) -> list[dict[str, Any]]:
        list_kind = (compe_list_kind or "NOW_PLAY").strip().upper()
        mode = (compe_mode or "NORMAL").strip().upper()
        if list_kind in ("OLD_ALL", "OLD_MY", "SCHEDULE"):
            return []
        now = int(time.time())
        if mode:
            rows = self._conn.execute(
                "SELECT * FROM competitions WHERE enabled = 1 AND UPPER(compe_mode) = ? ORDER BY compe_id ASC",
                (mode,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM competitions WHERE enabled = 1 ORDER BY compe_id ASC"
            ).fetchall()
        return [self._materialize_competition(self._row_to_competition_template(r), now) for r in rows]

    def get_competition(self, compe_id: int, now: int | None = None) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM competitions WHERE compe_id = ?",
            (int(compe_id),),
        ).fetchone()
        if row is None:
            return None
        return self._materialize_competition(self._row_to_competition_template(row), now=now)

    def get_first_competition(self, now: int | None = None) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM competitions WHERE enabled = 1 ORDER BY compe_id ASC LIMIT 1"
        ).fetchone()
        if row is None:
            row = self._conn.execute(
                "SELECT * FROM competitions ORDER BY compe_id ASC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return self._materialize_competition(self._row_to_competition_template(row), now=now)

    def get_competition_player_count(self, compe_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM comp_entries WHERE compe_id = ?",
            (int(compe_id),),
        ).fetchone()
        return int(row["cnt"]) if row else 0

    def get_player_competition_id(self, pid: int) -> int:
        row = self._conn.execute(
            "SELECT compe_id FROM comp_entries WHERE pid = ? ORDER BY joined_at DESC LIMIT 1",
            (int(pid),),
        ).fetchone()
        return int(row["compe_id"]) if row else 0

    def get_competition_entry(self, compe_id: int, pid: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM comp_entries WHERE compe_id = ? AND pid = ?",
            (int(compe_id), int(pid)),
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["members"] = _decode_blobs(d.get("member_json"))
        return d

    def join_competition(self, compe_id: int, pid: int) -> dict[str, Any]:
        """Enter `pid` into `compe_id` (leaving any other competition first)."""
        cid = int(compe_id)
        p = int(pid)
        existing = self.get_competition_entry(cid, p)
        if existing is not None:
            return existing
        now = int(time.time())
        with self._conn:
            # A player can be actively entered in one competition at a time.
            self._conn.execute(
                "DELETE FROM comp_entries WHERE pid = ? AND compe_id != ?",
                (p, cid),
            )
            self._conn.execute(
                """
                INSERT INTO comp_entries (
                    compe_id, pid, team_id, team_name, member_json,
                    joined_at, updated_at
                ) VALUES (?, ?, 0, '', '[]', ?, ?)
                """,
                (cid, p, now, now),
            )
        entry = self.get_competition_entry(cid, p)
        assert entry is not None
        return entry

    def leave_competition(self, pid: int, compe_id: int | None = None) -> int:
        """Remove `pid` from `compe_id` (or their active competition). Returns removed compe_id."""
        p = int(pid)
        target_cid = int(compe_id) if compe_id else self.get_player_competition_id(p)
        if target_cid <= 0:
            return 0
        with self._conn:
            self._conn.execute(
                "DELETE FROM comp_entries WHERE compe_id = ? AND pid = ?",
                (target_cid, p),
            )
        watchers = self.comp_watchers.get(target_cid)
        if watchers is not None:
            watchers.discard(p)
        return target_cid

    def set_competition_team(
        self,
        pid: int,
        compe_id: int,
        team_id: int,
        team_name: str,
        member_blobs: list[bytes] | None = None,
    ) -> dict[str, Any]:
        cid = int(compe_id)
        p = int(pid)
        if self.get_competition_entry(cid, p) is None:
            self.join_competition(cid, p)
        now = int(time.time())
        encoded = _encode_blobs(list(member_blobs or []))
        with self._conn:
            self._conn.execute(
                """
                UPDATE comp_entries
                   SET team_id = ?,
                       team_name = ?,
                       member_json = ?,
                       updated_at = ?
                 WHERE compe_id = ? AND pid = ?
                """,
                (int(team_id), str(team_name or "")[:64], encoded, now, cid, p),
            )
        entry = self.get_competition_entry(cid, p)
        assert entry is not None
        return entry

    def record_competition_match(
        self,
        *,
        compe_id: int,
        home_pid: int,
        away_pid: int,
        home_score: int,
        away_score: int,
        home_pk: int = 0,
        away_pk: int = 0,
        winner_side: str = "WINNER_NONE",
        gameend_reason: str = "NORMAL_END",
        home_team_id: int = 0,
        away_team_id: int = 0,
        played_at: int | None = None,
    ) -> int:
        """Record a completed competition match and update both players' qualifier standings."""
        cid = int(compe_id)
        ts = int(played_at) if played_at is not None else int(time.time())
        h_entry = self.get_competition_entry(cid, home_pid)
        a_entry = self.get_competition_entry(cid, away_pid)
        h_tid = int(home_team_id or (h_entry["team_id"] if h_entry else 0))
        a_tid = int(away_team_id or (a_entry["team_id"] if a_entry else 0))
        h_tname = str(h_entry["team_name"] if h_entry else "")
        a_tname = str(a_entry["team_name"] if a_entry else "")

        if winner_side == "WINNER_HOME":
            h_res = (1, 0, 0, 3, True)
            a_res = (0, 1, 0, 0, False)
        elif winner_side == "WINNER_AWAY":
            h_res = (0, 1, 0, 0, False)
            a_res = (1, 0, 0, 3, True)
        else:
            h_res = (0, 0, 1, 1, False)
            a_res = (0, 0, 1, 1, False)

        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO comp_matches (
                    compe_id, played_at, home_pid, away_pid,
                    home_team_id, home_team_name, away_team_id, away_team_name,
                    home_score, away_score, home_pk, away_pk,
                    winner_side, gameend_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid,
                    ts,
                    int(home_pid),
                    int(away_pid),
                    h_tid,
                    h_tname,
                    a_tid,
                    a_tname,
                    int(home_score),
                    int(away_score),
                    int(home_pk),
                    int(away_pk),
                    str(winner_side or "WINNER_NONE"),
                    str(gameend_reason or "NORMAL_END"),
                ),
            )
            match_row_id = int(cur.lastrowid)
            for p_id, (w, l, d, pts, won), gf, ga in (
                (int(home_pid), h_res, int(home_score), int(away_score)),
                (int(away_pid), a_res, int(away_score), int(home_score)),
            ):
                self._conn.execute(
                    """
                    UPDATE comp_entries
                       SET win_count = win_count + ?,
                           lose_count = lose_count + ?,
                           draw_count = draw_count + ?,
                           point = point + ?,
                           score = score + ?,
                           loss = loss + ?,
                           continuous_win = CASE WHEN ? THEN continuous_win + 1 ELSE 0 END,
                           updated_at = ?
                     WHERE compe_id = ? AND pid = ?
                    """,
                    (w, l, d, pts, gf, ga, 1 if won else 0, ts, cid, p_id),
                )
        return match_row_id

    def get_competition_pre_results(
        self,
        compe_id: int,
        *,
        start_rank: int = 1,
        get_count: int = 50,
        get_pid: int = 0,
    ) -> tuple[int, int, list[dict[str, Any]]]:
        """Return (total_count, effective_start_rank, ranked_rows) for qualifier standings."""
        rows = self._conn.execute(
            """
            SELECT e.*, p.name AS player_name, p.rating AS player_rating
              FROM comp_entries e
              LEFT JOIN players p ON p.pid = e.pid
             WHERE e.compe_id = ?
             ORDER BY e.point DESC,
                      (e.score - e.loss) DESC,
                      e.score DESC,
                      e.win_count DESC,
                      e.joined_at ASC,
                      e.pid ASC
            """,
            (int(compe_id),),
        ).fetchall()

        team_ranks: dict[int, int] = {}
        ranked: list[dict[str, Any]] = []
        for idx, r in enumerate(rows, 1):
            tid = int(r["team_id"] or 0)
            team_ranks[tid] = team_ranks.get(tid, 0) + 1
            d = dict(r)
            d["rank"] = idx
            d["rank_by_team"] = team_ranks[tid]
            d["scorediff"] = int(r["score"]) - int(r["loss"])
            d["is_qualifier"] = "YES" if idx <= 16 else "NO"
            ranked.append(d)

        total = len(ranked)
        if get_pid > 0:
            matched = [item for item in ranked if int(item["pid"]) == int(get_pid)]
            if matched:
                return total, int(matched[0]["rank"]), matched

        eff_start = max(1, int(start_rank or 1))
        limit = max(1, min(100, int(get_count or 50)))
        offset = eff_start - 1
        return total, eff_start, ranked[offset : offset + limit]

    def get_competition_my_results(
        self, compe_id: int, pid: int, limit: int = 30
    ) -> tuple[int, dict[str, Any] | None, list[dict[str, Any]]]:
        """Return (my_rank, entry_or_none, chronological_matches) for `pid` in `compe_id`."""
        cid = int(compe_id)
        p = int(pid)
        entry = self.get_competition_entry(cid, p)
        _, _, matched = self.get_competition_pre_results(cid, get_pid=p)
        my_rank = int(matched[0]["rank"]) if matched and int(matched[0]["pid"]) == p else 0
        rows = self._conn.execute(
            """
            SELECT m.*,
                   hp.name AS home_name, hp.rating AS home_rating,
                   ap.name AS away_name, ap.rating AS away_rating
              FROM comp_matches m
              LEFT JOIN players hp ON hp.pid = m.home_pid
              LEFT JOIN players ap ON ap.pid = m.away_pid
             WHERE m.compe_id = ? AND (m.home_pid = ? OR m.away_pid = ?)
             ORDER BY m.id DESC
             LIMIT ?
            """,
            (cid, p, p, int(limit)),
        ).fetchall()
        return my_rank, entry, [dict(r) for r in rows]

    def get_competition_team_ranking(self, compe_id: int) -> list[dict[str, int]]:
        rows = self._conn.execute(
            """
            SELECT team_id, COUNT(*) AS user_num
              FROM comp_entries
             WHERE compe_id = ? AND team_id > 0
             GROUP BY team_id
             ORDER BY user_num DESC, team_id ASC
            """,
            (int(compe_id),),
        ).fetchall()
        return [{"team_id": int(r["team_id"]), "user_num": int(r["user_num"])} for r in rows]

    def get_competition_goal_ranking(
        self,
        compe_id: int,
        *,
        start_rank: int = 1,
        get_count: int = 50,
    ) -> tuple[int, int, list[dict[str, Any]]]:
        rows = self._conn.execute(
            """
            SELECT e.*, p.name AS player_name
              FROM comp_entries e
              LEFT JOIN players p ON p.pid = e.pid
             WHERE e.compe_id = ?
             ORDER BY e.score DESC, e.win_count DESC, e.pid ASC
            """,
            (int(compe_id),),
        ).fetchall()
        ranked = []
        for idx, r in enumerate(rows, 1):
            d = dict(r)
            d["rank"] = idx
            ranked.append(d)
        eff_start = max(1, int(start_rank or 1))
        limit = max(1, min(100, int(get_count or 50)))
        return len(ranked), eff_start, ranked[eff_start - 1 : eff_start - 1 + limit]
