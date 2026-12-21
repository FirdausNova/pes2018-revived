"""Constants, binary-verified enums, templates, and payload validation for Online Competitions.

All enum values and field semantics were reverse-engineered directly from PES2018.exe:
  - sub_1402B5190 (condition)
  - sub_1402B5290 (gametime)
  - sub_1402B5570 (compe_license)
  - sub_1402B5970 (compe_kind)
"""

from __future__ import annotations

import base64
import json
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
    {
        "compe_id": 50,
        "compe_mode": "MYCLUB",
        "compe_kind": "MyClub_Open",
        "compe_license": "NO_LICENSE",
        "compe_name": "myClub Open Cup",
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
        "compe_id": 51,
        "compe_mode": "MYCLUB",
        "compe_kind": "MyClub_Open_Coach_Mode",
        "compe_license": "NO_LICENSE",
        "compe_name": "myClub SIM Championship",
        "category": "",
        "use_national": "YES",
        "use_club": "YES",
        "gametime": ["TIME_10", "TIME_10", "TIME_10"],
        "condition": "NORMAL",
        "player_capacity": 100,
        "duration_minutes": 60,
        "guest_count": 0,
        "is_coach_mode": "YES",
        "is_random_selection": "NO",
        "is_e_sports": "NO",
        "is_equalization": "NO",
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
