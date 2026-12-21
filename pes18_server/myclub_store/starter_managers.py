"""Authentic PES 2018 myClub original starter managers (Sabatini, Aramburu, Fischer, Roldan).

Verified directly against PES2018.exe:
  - CMD_GET_MYCLUB_SPECIAL_COACH_DATA_LIST (0x1425750F8..0x142575350, OnResponse sub_140EA4060)
  - formation_data 1056-byte Base64 layout (sub_140DF0450 + sub_140DE7BB0 + TacticsFormation.bin)
"""

from __future__ import annotations

import base64
import struct
from typing import Any

from ..msgpack_codec import packb

# Position IDs (TacticsFormation.bin / sub_14127C8A0):
# 0=GK, 1=CB, 2=LB, 3=RB, 4=DMF, 5=CMF, 6=LMF, 7=RMF, 8=AMF, 9=LWF, 10=RWF, 11=SS, 12=CF
_FORM_4231: tuple[tuple[int, int, int], ...] = (
    (0, 3, 52), (1, 11, 64), (1, 11, 40), (3, 13, 88), (2, 13, 16),
    (4, 19, 64), (4, 19, 40), (7, 31, 88), (6, 31, 16), (8, 31, 52), (12, 43, 52),
)
_FORM_433: tuple[tuple[int, int, int], ...] = (
    (0, 3, 52), (1, 10, 67), (1, 10, 37), (3, 15, 91), (2, 15, 13),
    (4, 20, 52), (5, 25, 67), (5, 25, 37), (10, 36, 86), (9, 36, 18), (12, 42, 52),
)
_FORM_4312: tuple[tuple[int, int, int], ...] = (
    (0, 3, 52), (1, 11, 64), (1, 11, 40), (3, 13, 86), (2, 15, 18),
    (4, 19, 52), (5, 26, 74), (5, 26, 30), (8, 34, 52), (12, 41, 64), (12, 41, 40),
)
_FORM_3133: tuple[tuple[int, int, int], ...] = (
    (0, 3, 52), (1, 11, 52), (1, 12, 74), (1, 12, 30), (4, 20, 52),
    (7, 28, 86), (6, 28, 18), (8, 29, 52), (10, 38, 84), (9, 38, 20), (12, 43, 52),
)


def encode_coach_formation(slots_11: tuple[tuple[int, int, int], ...]) -> str:
    """Encode 11 (pos_id, x, y) slots into PES2018.exe's 1056-byte Base64 formation_data."""
    buf = bytearray(1056)
    for half_off in (0, 396):
        cursor = half_off
        for phase in (0, 1, 2):
            for slot, (pos_id, x, y) in enumerate(slots_11[:11]):
                struct.pack_into("<IHBBI", buf, cursor, int(pos_id), 0, int(x), int(y), slot | (phase << 4))
                cursor += 12
    return base64.b64encode(bytes(buf)).decode("ascii")


def _pack_concept(
    transition: int = 0, build_up: int = 0, attacking_area: int = 0, mobility: int = 0,
    defence_type: int = 0, press_rule: int = 0, first_df: int = 0,
    passsupport_dist: int = 5, offence_num: int = 5, defence_line: int = 5,
    defence_compact: int = 5, defence_num: int = 5,
) -> bytes:
    return packb(
        {
            "transition": transition, "build_up": build_up, "attacking_area": attacking_area,
            "mobility": mobility, "defence_type": defence_type, "press_rule": press_rule,
            "first_df": first_df, "passsupport_dist": passsupport_dist, "offence_num": offence_num,
            "defence_line": defence_line, "defence_compact": defence_compact, "defence_num": defence_num,
        }
    )


# Authentic PES 2018 myClub initial managers (management=280, leadership=68, adaptability=65)
DEFAULT_STARTER_MANAGERS: tuple[dict[str, Any], ...] = (
    {
        "coach_id": 900001, "coach_name": "SABATINI", "nationality_id": 14,
        "formation_name": "4-2-3-1", "formation_data": encode_coach_formation(_FORM_4231),
        "management": 280, "overall": 68, "adaptability": 65,
        "off_concept": _pack_concept(transition=0, build_up=1, attacking_area=0, defence_type=1, passsupport_dist=6, defence_line=4, defence_compact=7),
        "def_concept": _pack_concept(transition=0, build_up=1, attacking_area=0, defence_type=1, passsupport_dist=5, defence_line=3, defence_compact=8),
    },
    {
        "coach_id": 900002, "coach_name": "ARAMBURU", "nationality_id": 22,
        "formation_name": "4-3-3", "formation_data": encode_coach_formation(_FORM_433),
        "management": 280, "overall": 68, "adaptability": 65,
        "off_concept": _pack_concept(transition=1, build_up=0, attacking_area=1, defence_type=0, passsupport_dist=4, defence_line=6, defence_compact=5),
        "def_concept": _pack_concept(transition=1, build_up=0, attacking_area=1, defence_type=1, passsupport_dist=4, defence_line=5, defence_compact=6),
    },
    {
        "coach_id": 900003, "coach_name": "FISCHER", "nationality_id": 12,
        "formation_name": "4-3-1-2", "formation_data": encode_coach_formation(_FORM_4312),
        "management": 280, "overall": 68, "adaptability": 65,
        "off_concept": _pack_concept(transition=0, build_up=0, attacking_area=0, defence_type=0, passsupport_dist=5, defence_line=6, defence_compact=6),
        "def_concept": _pack_concept(transition=0, build_up=0, attacking_area=0, defence_type=1, passsupport_dist=5, defence_line=4, defence_compact=7),
    },
    {
        "coach_id": 900004, "coach_name": "ROLDAN", "nationality_id": 144,
        "formation_name": "3-1-3-3", "formation_data": encode_coach_formation(_FORM_3133),
        "management": 280, "overall": 68, "adaptability": 65,
        "off_concept": _pack_concept(transition=1, build_up=1, attacking_area=1, mobility=1, defence_type=0, passsupport_dist=5, defence_line=7, defence_compact=5),
        "def_concept": _pack_concept(transition=0, build_up=1, attacking_area=1, mobility=0, defence_type=1, passsupport_dist=5, defence_line=5, defence_compact=6),
    },
)
STARTER_MANAGERS_BY_ID: dict[int, dict[str, Any]] = {int(m["coach_id"]): m for m in DEFAULT_STARTER_MANAGERS}


def pack_special_coach_data(entry: dict[str, Any]) -> bytes:
    """Serialize one special_coach_list entry matching CMD_GET_MYCLUB_SPECIAL_COACH_DATA_LIST (0x1425750F8)."""
    name = str(entry["coach_name"])
    return packb(
        {
            "coach_id": int(entry["coach_id"]),
            "nationality_id": int(entry["nationality_id"]),
            "coach_name": name,
            "coach_name_jpn": name,
            "offensive_main_concept": entry["off_concept"],
            "defensive_main_concept": entry["def_concept"],
        }
    )
