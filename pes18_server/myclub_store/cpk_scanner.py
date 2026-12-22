"""Optional local PES 2018 CPK scanner (vanilla DP4 or any custom patch) for myClub pools.

Discovers the highest-priority database CPK via download/DpFileList.bin using the exact
PES2018.exe overlay order (no game files are bundled in the repository, and no third-party
patch filename is hardcoded). Uses the verified PES2018.exe bitfield unpacker (sub_141273490)
and OVR engine (sub_141B1AC30) so ball colors and player ratings match PES2018.exe exactly.
"""

from __future__ import annotations

import logging
import os
import struct
import zlib
from pathlib import Path
from typing import Any

from ..cpk import parse_dpfilelist, read_cpk
from .player_params import encode_player_params_csv, set_player_params_map

log = logging.getLogger("pes18.myclub.cpk")

# Exact PES2018.exe OVR tables (verified at sub_141B1AC30 / 0x1425CA280..0x1425CA9B0)
_POS_ORDER: tuple[int, ...] = (12, 9, 11, 10, 5, 6, 8, 7, 4, 3, 2, 1, 0)
_REG_TO_OVR_POS: dict[int, int] = {
    0: 12, 1: 9, 2: 11, 3: 10, 4: 5, 5: 6, 6: 8, 7: 7, 8: 4, 9: 3, 10: 2, 11: 1, 12: 0,
}
_REG_TO_GROUP: tuple[str, ...] = (
    "GK", "DF", "DF", "DF", "MF", "MF", "MF", "MF", "MF", "FW", "FW", "FW", "FW",
)
_REG_TO_SKILL: tuple[str, ...] = (
    "POSITION_HAS_OVER_4", "POSITION_CB", "POSITION_LSB", "POSITION_RSB",
    "POSITION_DMF", "POSITION_CMF", "POSITION_LMF", "POSITION_RMF",
    "POSITION_OMF", "POSITION_LWG", "POSITION_RWG", "POSITION_ST", "POSITION_CF",
)
_SLOT_20: tuple[int, ...] = (14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 30, 31, 32, 33, 34)
_SLOT_19: tuple[int, ...] = (14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 30, 31, 32, 33)
_BONUS_SAME: tuple[int, ...] = (8, 8, 9, 9, 9, 8, 8, 8, 8, 10, 10, 9, 8)
_WEIGHTS_20X13: tuple[tuple[int, ...], ...] = (
    (0, 0, 6, 6, 7, 5, 7, 7, 14, 17, 17, 15, 31),
    (0, 0, 10, 10, 18, 24, 15, 15, 24, 19, 19, 19, 24),
    (0, 0, 14, 14, 15, 24, 25, 25, 24, 22, 22, 19, 14),
    (0, 0, 0, 0, 18, 24, 7, 7, 22, 5, 5, 9, 0),
    (0, 0, 14, 14, 19, 21, 12, 12, 14, 9, 9, 9, 0),
    (0, 0, 0, 0, 0, 0, 0, 0, 17, 11, 11, 14, 36),
    (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    (0, 0, 0, 0, 12, 0, 4, 4, 0, 0, 0, 0, 0),
    (0, 23, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 3),
    (0, 26, 14, 14, 8, 3, 0, 0, 0, 0, 0, 0, 0),
    (0, 26, 13, 13, 4, 0, 0, 0, 0, 0, 0, 0, 0),
    (0, 0, 0, 0, 0, 0, 0, 0, 0, 5, 5, 6, 3),
    (0, 10, 16, 16, 3, 4, 24, 24, 5, 15, 15, 9, 5),
    (0, 0, 14, 14, 3, 6, 22, 22, 7, 15, 15, 22, 5),
    (11, 20, 12, 12, 13, 5, 0, 0, 5, 6, 6, 7, 9),
    (11, 20, 12, 12, 5, 0, 0, 0, 0, 0, 0, 0, 3),
    (49, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    (49, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    (0, 9, 14, 14, 14, 17, 13, 13, 3, 6, 6, 4, 0),
    (0, 24, 58, 58, 24, 24, 56, 56, 38, 47, 47, 38, 38),
)
_LUT_100: tuple[int, ...] = (
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50,
    51, 52, 56, 59, 62, 65, 67, 70, 73, 75, 77, 79, 82, 83, 85, 87, 89, 90, 92, 93,
    94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113,
)
_AB_PAIRS: tuple[tuple[int, int], ...] = (
    (14, 14), (18, 15), (17, 16), (20, 17), (21, 18), (19, 19), (24, 20), (25, 21),
    (22, 22), (15, 23), (23, 24), (34, 25), (31, 26), (35, 27), (32, 28), (33, 29),
    (36, 30), (16, 31), (37, 33), (30, 34), (29, 35), (27, 36), (28, 37), (26, 38),
)

# PES 2018 CompetitionEntry.bin domestic league competition_id -> Scout league skill
_DOMESTIC_COMP_TO_LEAGUE: dict[int, str] = {
    15: "LEAGUE_ENG", 16: "LEAGUE_ITA", 17: "LEAGUE_SPA", 18: "LEAGUE_FRA",
    19: "LEAGUE_NET", 20: "LEAGUE_POR", 21: "LEAGUE_BRA", 22: "LEAGUE_ARG",
    23: "LEAGUE_CHL",
}
# Verified DP4 SpecialPlayerAssignment.bin (kind=5 EXTRA) official myClub Legend IDs (numeric only)
OFFICIAL_DP4_LEGEND_IDS: frozenset[int] = frozenset({
    141, 815, 816, 817, 822, 824, 840, 880, 962, 963, 990, 1006, 1255, 1624, 1625,
    1630, 1631, 1674, 1675, 1732, 1737, 1770, 2214, 2331, 2388, 2397, 2429, 2430,
    2453, 2829, 2840, 2843, 3239, 113368, 113369, 113373, 115886, 115888, 115893,
    115894, 117559, 118718,
})
_FAKE_TEAM_IDS: frozenset[int] = frozenset({199, 200})  # PES UNITED / WE UNITED dummy teams


def _nation_to_region(nation_id: int) -> str:
    if 1 <= nation_id <= 99:
        return "NATION_AFR"
    if 100 <= nation_id <= 159:
        return "NATION_AME"
    if 160 <= nation_id <= 189:
        return "NATION_ASI"
    if 190 <= nation_id <= 255:
        return "NATION_EURO"
    return "NATION_EURO"


def ovr_to_rarity(ovr: int) -> int:
    """PES 2018 ball rarity: 0=White(<70), 1=Bronze(70-74), 2=Silver(75-79), 3=Gold(80-84), 4=Black(85+)."""
    if ovr >= 85:
        return 4
    if ovr >= 80:
        return 3
    if ovr >= 75:
        return 2
    if ovr >= 70:
        return 1
    return 0


def decode_player_record(rec: bytes) -> tuple[int, int, int, int] | None:
    """Decode one 192-byte PES 2018 Player.bin record -> (player_id, nation_id, reg_pos, ovr)."""
    if len(rec) < 192:
        return None
    a2 = struct.unpack_from("<13I", rec, 0)
    pid = int(a2[2])
    if pid <= 0 or pid > 0xFFFFFF:
        return None
    nat = int(a2[3] & 0x1FF)
    v5, v12, v16, v6, v9, v15, v13, v8 = a2[3], a2[4], a2[5], a2[6], a2[7], a2[8], a2[9], a2[10]
    reg_pos_raw = int((v13 >> 9) & 0xF)
    if reg_pos_raw > 12:
        return None
    ab = {
        14: (v15 & 0x3F) + 40, 15: (v12 >> 26) + 40, 16: ((v6 >> 24) & 0x3F) + 40,
        17: ((v9 >> 18) & 0x3F) + 40, 18: (v16 & 0x3F) + 40, 19: ((v6 >> 12) & 0x3F) + 40,
        20: ((v12 >> 14) & 0x3F) + 40, 21: ((v15 >> 18) & 0x3F) + 40, 22: ((v16 >> 6) & 0x3F) + 40,
        23: ((v6 >> 6) & 0x3F) + 40, 24: (v5 >> 26) + 40, 25: (v9 & 0x3F) + 40,
        26: ((v16 >> 18) & 0x3F) + 40, 27: ((v12 >> 20) & 0x3F) + 40, 28: ((v6 >> 18) & 0x3F) + 40,
        29: ((v16 >> 24) & 0x3F) + 40, 30: (v8 & 0xFF) >> 6, 31: (v6 & 0x3F) + 40,
        32: ((v15 >> 12) & 0x3F) + 40, 33: ((v15 >> 6) & 0x3F) + 40, 34: ((v9 >> 24) & 0x3F) + 40,
        35: ((v9 >> 12) & 0x3F) + 40, 36: ((v16 >> 12) & 0x3F) + 40, 37: ((v9 >> 6) & 0x3F) + 40,
    }
    v19 = [0] * 39
    ovr_pos = _REG_TO_OVR_POS[reg_pos_raw]
    v19[0] = ovr_pos
    for aid, slot in _AB_PAIRS:
        v19[slot] = ab[aid]
    p_idx = _POS_ORDER.index(ovr_pos)
    v4 = 0
    for r, s in enumerate(_SLOT_20):
        if s == 28:
            v14 = (v19[28] + v19[29]) >> 1
        elif s == 31:
            v14 = (v19[31] + v19[35]) >> 1
        elif s == 32:
            v14 = (v19[37] + v19[38] + v19[36]) // 3
        else:
            v14 = v19[s]
        v4 += (1 if v14 < 25 else v14 - 25) * _WEIGHTS_20X13[r][p_idx]
    ovr = _BONUS_SAME[p_idx] + (v4 + 50) // 100
    if ovr_pos != 12:
        v2 = 0
        for s in _SLOT_19:
            if s == 28:
                v2 += (v19[28] + v19[29]) >> 1
            elif s == 31:
                v2 += (v19[35] + v19[31]) >> 1
            elif s == 32:
                v2 += (v19[37] + v19[38] + v19[36]) // 3
            else:
                v2 += v19[s]
        v26 = (100 * v2 // 19 + 50) // 100
        v27 = _LUT_100[v26] if v26 < 100 else 70
        ovr = (60 * ovr + 40 * v27 + 50) // 100
    return pid, nat, reg_pos_raw, max(40, min(99, int(ovr)))


def _read_cpk_bin(cpk_path: Path, rel_lower: str) -> bytes | None:
    try:
        entries = read_cpk(cpk_path)
    except Exception:
        return None
    target = next((e for e in entries if e.full_path.lower() == rel_lower), None)
    if target is None:
        return None
    with open(cpk_path, "rb") as f:
        f.seek(target.abs_offset)
        raw = f.read(target.file_size)
    if len(raw) > 16 and raw[:8].endswith(b"WESYS"):
        return zlib.decompress(raw[16:])
    return raw


def _cpk_has_file(cpk_path: Path, rel_lower: str) -> bool:
    try:
        return any(e.full_path.lower() == rel_lower for e in read_cpk(cpk_path))
    except Exception:
        return False


def _resolve_db_cpk_from_root(root: Path) -> Path | None:
    """Resolve the highest-priority CPK containing Player.bin using PES2018.exe DpFileList order."""
    dl_dir = root / "download"
    dp_file = dl_dir / "DpFileList.bin"
    if dp_file.is_file():
        try:
            entries = parse_dpfilelist(dp_file.read_bytes())
        except Exception:
            entries = []
        # PES2018.exe overlays CPKs bottom-to-top: the last enabled entry has highest priority.
        for name, _dp_ver, _exe_ver, enabled in reversed(entries):
            if not name or enabled == 0:
                continue
            cand = dl_dir / name
            if cand.is_file() and _cpk_has_file(cand, "common/etc/pesdb/player.bin"):
                return cand
    for rel in (Path("download") / "dt80_400E_x64.cpk", Path("Data") / "dt10_x64.cpk"):
        cand = root / rel
        if cand.is_file() and _cpk_has_file(cand, "common/etc/pesdb/player.bin"):
            return cand
    return None


def resolve_local_cpk_path(pes_game_dir: str | None = None) -> Path | None:
    """Locate the highest-priority local Player.bin CPK via DpFileList.bin (any patch or vanilla DP4)."""
    candidates: list[Path] = []
    if pes_game_dir:
        candidates.append(Path(pes_game_dir))
    env_dir = os.environ.get("PES18_GAME_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))
    for default_dir in (
        Path(r"E:\Pro Evolution Soccer 2018"),
        Path(r"C:\Program Files (x86)\Steam\steamapps\common\PRO EVOLUTION SOCCER 2018"),
        Path(r"D:\Games\Pro Evolution Soccer 2018"),
    ):
        if default_dir not in candidates:
            candidates.append(default_dir)
    for root in candidates:
        found = _resolve_db_cpk_from_root(root)
        if found is not None:
            return found
    return None


def _decode_cstr(buf: bytes) -> str:
    return buf.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()


def _build_cpk_overlay_stack(primary_cpk: Path) -> list[Path]:
    """Build PES2018.exe-order CPK fallback stack (primary -> lower DpFileList -> DP4 -> dt10)."""
    stack: list[Path] = [primary_cpk]
    parent = primary_cpk.parent
    root = parent.parent if parent.name.lower() in ("download", "data") else parent
    dl_dir = root / "download"
    dp_file = dl_dir / "DpFileList.bin"
    if dp_file.is_file():
        try:
            for name, _dp, _ex, enabled in reversed(parse_dpfilelist(dp_file.read_bytes())):
                if name and enabled != 0:
                    cand = dl_dir / name
                    if cand.is_file() and cand not in stack:
                        stack.append(cand)
        except Exception:
            pass
    for rel in (Path("download") / "dt80_400E_x64.cpk", Path("Data") / "dt10_x64.cpk"):
        cand = root / rel
        if cand.is_file() and cand not in stack:
            stack.append(cand)
    return stack


def _read_overlay_bin(stack: list[Path], rel_lower: str) -> bytes | None:
    for cpk_path in stack:
        data = _read_cpk_bin(cpk_path, rel_lower)
        if data is not None:
            return data
    return None


def _scan_team_and_nation_names(
    stack: list[Path],
) -> tuple[dict[int, str], dict[int, str], set[int], set[int]]:
    """Extract club/nation names plus Classic (ttype=2) and ML-Default (ttype=10) team IDs."""
    teams: dict[int, str] = {}
    classic_tids: set[int] = set()
    excluded_tids: set[int] = set(_FAKE_TEAM_IDS)
    tbin = _read_overlay_bin(stack, "common/etc/pesdb/team.bin")
    if tbin and len(tbin) >= 1400:
        for i in range(len(tbin) // 1400):
            rec = tbin[i * 1400 : (i + 1) * 1400]
            tid = int(struct.unpack_from("<I", rec, 8)[0])
            ttype = (struct.unpack_from("<I", rec, 20)[0] >> 8) & 0xF
            if ttype == 2:
                classic_tids.add(tid)
            elif ttype == 10:
                excluded_tids.add(tid)
            name = _decode_cstr(rec[24:94])
            if tid > 0 and name:
                teams[tid] = name
    nations: dict[int, str] = {}
    cbin = _read_overlay_bin(stack, "common/etc/pesdb/country.bin")
    if cbin and len(cbin) >= 1348:
        for i in range(len(cbin) // 1348):
            rec = cbin[i * 1348 : (i + 1) * 1348]
            cid = int((struct.unpack_from("<I", rec, 0)[0] >> 10) & 0x1FF)
            name = _decode_cstr(rec[288:358]) or _decode_cstr(rec[218:288])
            if cid > 0 and name:
                nations[cid] = name
    return teams, nations, classic_tids, excluded_tids


def _scan_special_player_sets(stack: list[Path]) -> tuple[set[int], set[int]]:
    """Read SpecialPlayerAssignment.bin & PlayerDeleteList.bin -> (legend_pids, excluded_pids)."""
    legend_pids: set[int] = set(OFFICIAL_DP4_LEGEND_IDS)
    excluded_pids: set[int] = set()
    spa = _read_overlay_bin(stack, "common/etc/pesdb/specialplayerassignment.bin")
    if spa and len(spa) >= 8:
        for i in range(0, len(spa) - 7, 8):
            pid, _slot, kind = struct.unpack_from("<IHH", spa, i)
            if kind == 5:
                legend_pids.add(int(pid))
            elif kind in (1, 2, 3, 4, 6):
                excluded_pids.add(int(pid))
    pdl = _read_overlay_bin(stack, "common/etc/pesdb/playerdeletelist.bin")
    if pdl and len(pdl) >= 4:
        for i in range(0, len(pdl) - 3, 4):
            excluded_pids.add(int(struct.unpack_from("<I", pdl, i)[0]))
    return legend_pids, excluded_pids


def scan_local_cpk_players(cpk_path: Path) -> tuple[list[dict[str, Any]], list[int], dict[int, str], dict[int, str]]:
    """Scan Player.bin, PlayerAssignment.bin, CompetitionEntry.bin, Team.bin, Country.bin & Coach.bin."""
    stack = _build_cpk_overlay_stack(cpk_path)
    pbin = _read_overlay_bin(stack, "common/etc/pesdb/player.bin")
    if not pbin or len(pbin) < 192:
        return [], [], {}, {}
    teams_by_id, nations_by_id, classic_tids, excluded_tids = _scan_team_and_nation_names(stack)
    legend_pids, excluded_pids = _scan_special_player_sets(stack)
    p_team: dict[int, int] = {}
    pabin = _read_overlay_bin(stack, "common/etc/pesdb/playerassignment.bin")
    if pabin:
        for i in range(0, len(pabin) - 15, 16):
            _, pid, tid, _ = struct.unpack_from("<4I", pabin, i)
            if tid >= 100 and pid not in p_team:
                p_team[pid] = tid
    team_league: dict[int, str] = {}
    cebin = _read_overlay_bin(stack, "common/etc/pesdb/competitionentry.bin")
    if cebin:
        for i in range(0, len(cebin) - 11, 12):
            tid, _u1, _eid, _u2, cid = struct.unpack_from("<I4H", cebin, i)
            if cid in _DOMESTIC_COMP_TO_LEAGUE:
                team_league[tid] = _DOMESTIC_COMP_TO_LEAGUE[cid]
            elif cid in (11, 12) and tid not in team_league:
                team_league[tid] = "LEAGUE_OTHER_EURO"
    players: list[dict[str, Any]] = []
    params_by_pid: dict[int, str] = {}
    seen: set[int] = set()
    legend_cnt = 0
    for i in range(len(pbin) // 192):
        rec = pbin[i * 192 : (i + 1) * 192]
        decoded = decode_player_record(rec)
        if decoded is None:
            continue
        pid, nat, reg_pos, ovr = decoded
        if pid not in params_by_pid:
            params_by_pid[pid] = encode_player_params_csv(rec)
        tid = p_team.get(pid, 0)
        if pid in seen or pid in excluded_pids or tid in excluded_tids or (55249 <= pid <= 55271):
            continue
        seen.add(pid)
        pname = _decode_cstr(rec[144:192]) or _decode_cstr(rec[98:144]) or f"Player #{pid}"
        jpn = _decode_cstr(rec[52:98])
        is_legend = (tid in classic_tids) or (pid in legend_pids) or ("★" in pname) or ("★" in jpn)
        if is_legend:
            legend_cnt += 1
        players.append(
            {
                "gameplayer_id": pid, "name": pname, "ovr": ovr, "rarity": ovr_to_rarity(ovr),
                "pos_group": _REG_TO_GROUP[reg_pos], "pos_skill": _REG_TO_SKILL[reg_pos],
                "league_skill": "LEAGUE_LEGENDS" if is_legend else team_league.get(tid, "NO_LEAGUE"),
                "region_skill": _nation_to_region(nat), "team_id": tid, "nation_id": nat,
                "is_legend": is_legend,
            }
        )
    coach_ids: list[int] = []
    cbin = _read_overlay_bin(stack, "common/etc/pesdb/coach.bin")
    if cbin and len(cbin) >= 108:
        for i in range(len(cbin) // 108):
            cid = struct.unpack_from("<I", cbin, i * 108)[0]
            if cid > 0:
                coach_ids.append(int(cid))
    set_player_params_map(params_by_pid)
    log.info(
        "Loaded %d players (%d regular, %d legends), %d clubs, %d nations, %d coaches from %s",
        len(players), len(players) - legend_cnt, legend_cnt, len(teams_by_id), len(nations_by_id), len(coach_ids), cpk_path.name,
    )
    return players, coach_ids, teams_by_id, nations_by_id
