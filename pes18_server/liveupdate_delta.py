"""PES 2018 binary LiveUpdate delta encoder/decoder (PlayerWeekly.bin & TeamWeekly.bin).

Binary format verified in PES2018.exe (PC x64, Patch 1.05.00, Data Pack 4.00):
  - sub_141D21BB0: LiveDataSetFlow.cpp copies 14 root .bin files into v123 fixed arrays
  - sub_141D1E130: Record sizes (PlayerWeekly.bin = 12 B, TeamWeekly.bin = 8 B)
  - sub_1412984F0: Parses v123 PlayerWeekly.bin (at +8, count at +0x39EF48) & TeamWeekly.bin
      * PlayerWeekly record (12 B): <III (player_id, reserved=0, condition_code & 7)
      * TeamWeekly record (8 B):    <II  (team_id, condition_code & 7)
  - sub_1412AFBB0: Queries PlayerWeekly table (max 0x4B00 = 19,200 entries); returns 0..4 (or 5/-1 none)
  - sub_141D1FAE0 / sub_141E06950 / sub_140BF4620:
      * 4 = A (ratingUpdate_0, Best / Green)
      * 3 = B (ratingUpdate_1, Good / Light Green)
      * 2 = C (ratingUpdate_2, Normal / Yellow)
      * 1 = D (ratingUpdate_3, Poor / Orange)
      * 0 = E (ratingUpdate_4, Worst / Red)
"""

from __future__ import annotations

import random
import struct
import tempfile
import zlib
from pathlib import Path
from typing import Any

from .cpk import write_cpk

MAX_PLAYER_WEEKLY = 19200
MAX_TEAM_WEEKLY = 600

CONDITION_TO_CODE: dict[str, int] = {"E": 0, "D": 1, "C": 2, "B": 3, "A": 4}
CODE_TO_CONDITION: dict[int, str] = {v: k for k, v in CONDITION_TO_CODE.items()}

LIVEUPDATE_14_FILES: tuple[str, ...] = (
    "PlayerWeekly.bin",
    "Tactics.bin",
    "TacticsFormation.bin",
    "PlayerAssignment.bin",
    "Player.bin",
    "PlayerAppearance.bin",
    "PlayerAppearanceSpike.bin",
    "PlayerDeleteList.bin",
    "CoachAssignment.bin",
    "Coach.bin",
    "CoachDeleteList.bin",
    "TeamWeekly.bin",
    "TeamWeeklyDiffList.bin",
    "PlayerLoan.bin",
)


def normalize_condition(value: str | int) -> tuple[str, int]:
    """Normalize a Live Update condition rating ('A'..'E' or 0..4) to (letter, code)."""
    if isinstance(value, int) and not isinstance(value, bool):
        if value in CODE_TO_CONDITION:
            return CODE_TO_CONDITION[value], value
        raise ValueError(f"Condition code must be 0..4, got {value}")
    s = str(value or "").strip().upper()
    if s in CONDITION_TO_CODE:
        return s, CONDITION_TO_CODE[s]
    if s.isdigit() and int(s) in CODE_TO_CONDITION:
        code = int(s)
        return CODE_TO_CONDITION[code], code
    raise ValueError(f"Condition must be A, B, C, D, or E (got {value!r})")


def wrap_wesys(raw: bytes) -> bytes:
    """Wrap raw binary bytes in PES 2018 WESYS zlib container."""
    z = zlib.compress(raw, level=9)
    return b"\x04\x10\x81WESYS" + struct.pack("<II", len(z), len(raw)) + z


def unwrap_wesys(data: bytes) -> bytes:
    """Unwrap PES 2018 WESYS zlib container (or return raw bytes if uncompressed)."""
    if len(data) >= 16 and data[3:8] == b"WESYS":
        comp_len, raw_len = struct.unpack_from("<II", data, 8)
        out = zlib.decompress(data[16 : 16 + comp_len])
        if len(out) != raw_len:
            raise ValueError(f"WESYS decompressed size mismatch: {len(out)} != {raw_len}")
        return out
    return data


def make_version_wu_bin(version_int: int) -> bytes:
    """Build 30-byte common/etc/version/version_wu.bin parsed by sub_141257890 + sub_141257600."""
    raw = str(int(version_int)).encode("ascii")[:9]
    return raw.ljust(30, b"\x00")


def encode_player_weekly(player_forms: dict[int, int], *, compress: bool = True) -> bytes:
    """Encode PlayerWeekly.bin (12 bytes/record, max 19,200 entries)."""
    items = sorted((int(pid), int(code) & 7) for pid, code in player_forms.items() if int(pid) > 0)
    if len(items) > MAX_PLAYER_WEEKLY:
        raise ValueError(f"PlayerWeekly.bin supports at most {MAX_PLAYER_WEEKLY} records (got {len(items)})")
    buf = bytearray(len(items) * 12)
    for idx, (pid, code) in enumerate(items):
        struct.pack_into("<III", buf, idx * 12, pid, 0, code)
    raw = bytes(buf)
    return wrap_wesys(raw) if compress else raw


def decode_player_weekly(data: bytes) -> dict[int, int]:
    """Decode PlayerWeekly.bin (WESYS or raw) into {player_id: condition_code}."""
    raw = unwrap_wesys(data)
    if len(raw) % 12 != 0:
        raise ValueError(f"PlayerWeekly.bin size {len(raw)} is not a multiple of 12")
    out: dict[int, int] = {}
    for off in range(0, len(raw), 12):
        pid, _res, flags = struct.unpack_from("<III", raw, off)
        if pid > 0:
            out[int(pid)] = int(flags) & 7
    return out


def encode_team_weekly(team_forms: dict[int, int], *, compress: bool = True) -> bytes:
    """Encode TeamWeekly.bin (8 bytes/record, max 600 entries)."""
    items = sorted((int(tid), int(code) & 7) for tid, code in team_forms.items() if int(tid) > 0)
    if len(items) > MAX_TEAM_WEEKLY:
        raise ValueError(f"TeamWeekly.bin supports at most {MAX_TEAM_WEEKLY} records (got {len(items)})")
    buf = bytearray(len(items) * 8)
    for idx, (tid, code) in enumerate(items):
        struct.pack_into("<II", buf, idx * 8, tid, code)
    raw = bytes(buf)
    return wrap_wesys(raw) if compress else raw


def decode_team_weekly(data: bytes) -> dict[int, int]:
    """Decode TeamWeekly.bin (WESYS or raw) into {team_id: condition_code}."""
    raw = unwrap_wesys(data)
    if len(raw) % 8 != 0:
        raise ValueError(f"TeamWeekly.bin size {len(raw)} is not a multiple of 8")
    out: dict[int, int] = {}
    for off in range(0, len(raw), 8):
        tid, flags = struct.unpack_from("<II", raw, off)
        if tid > 0:
            out[int(tid)] = int(flags) & 7
    return out


def build_weekly_liveupdate_cpk_bytes(
    player_forms: dict[int, int],
    team_forms: dict[int, int] | None = None,
    *,
    version_int: int = 100,
) -> bytes:
    """Build a complete PES 2018 LIVE00000000.cpk (Sorted=1 TOC) containing weekly form deltas."""
    empty_wesys = wrap_wesys(b"")
    files: dict[str, bytes] = {
        "common/etc/version/version_wu.bin": make_version_wu_bin(version_int),
    }
    for fname in LIVEUPDATE_14_FILES:
        if fname == "PlayerWeekly.bin":
            files[fname] = encode_player_weekly(player_forms, compress=True)
        elif fname == "TeamWeekly.bin":
            files[fname] = encode_team_weekly(team_forms or {}, compress=True)
        else:
            files[fname] = empty_wesys
    with tempfile.TemporaryDirectory() as td:
        out_path = Path(td) / "LIVE00000000.cpk"
        write_cpk(out_path, files)
        return out_path.read_bytes()


def simulate_weekly_forms(
    catalog_players: list[dict[str, Any]],
    *,
    limit: int = 200,
    seed: int | None = None,
    full_random: bool = False,
) -> tuple[dict[int, int], dict[int, int]]:
    """Generate weekly A/B/C/D/E ratings across non-legend players (weighted top-OVR or uniform full-random)."""
    rng = random.Random(seed)
    eligible = [p for p in catalog_players if not p.get("is_legend") and int(p.get("player_id") or 0) > 0]
    cap = max(1, min(int(limit), MAX_PLAYER_WEEKLY))

    if full_random:
        chosen = rng.sample(eligible, cap) if len(eligible) > cap else list(eligible)
        rng.shuffle(chosen)
        codes = (0, 1, 2, 3, 4)
        weights = None
    else:
        eligible.sort(key=lambda p: (-int(p.get("ovr") or 0), int(p.get("player_id") or 0)))
        chosen = eligible[:cap]
        bucket_weights = [(4, 24), (3, 32), (2, 14), (1, 20), (0, 10)]
        codes = tuple(c for c, _w in bucket_weights)
        weights = [w for _c, w in bucket_weights]

    player_forms: dict[int, int] = {}
    team_scores: dict[int, list[int]] = {}
    for p in chosen:
        pid = int(p["player_id"])
        code = rng.choice(codes) if weights is None else rng.choices(codes, weights=weights, k=1)[0]
        player_forms[pid] = code
        tid = int(p.get("team_id") or 0)
        if tid > 0:
            team_scores.setdefault(tid, []).append(code)

    team_ids = list(team_scores.keys())
    if full_random and len(team_ids) > MAX_TEAM_WEEKLY:
        team_ids = rng.sample(team_ids, MAX_TEAM_WEEKLY)
    else:
        team_ids = sorted(team_ids)[:MAX_TEAM_WEEKLY]

    team_forms: dict[int, int] = {}
    for tid in sorted(team_ids):
        if full_random:
            team_forms[tid] = rng.choice((0, 1, 2, 3, 4))
        else:
            vals = team_scores[tid]
            team_forms[tid] = max(0, min(4, int(round(sum(vals) / len(vals)))))
    return player_forms, team_forms
