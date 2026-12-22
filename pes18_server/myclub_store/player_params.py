"""PES 2018 94-field PlayerParam CSV encoder (verified from PES2018.exe).

Reverse-engineered directly from:
  - sub_140DF7920: splits `parameters` string on ',' into 94 decimal integers and
    writes them via sub_141272B80(out_param_struct, idx, val) for idx in 0..93.
  - sub_140EED680 (CMD_GET_MYCLUB_CONFIRM_COOP_SQUAD) & sub_140E6E320
    (CMD_WATCH_COOP_VSCOM_OPPONENT): unconditionally zero the 40-byte PlayerParam
    struct and populate it from `member_list[i].parameters` with NO local-DB
    fallback — sending "" causes all abilities=40, position=GK, and zeroed
    height/weight (Slenderman body bug).
  - sub_141273490 (a3 == 0): exact bitfield extraction from a 192-byte Player.bin
    record into fields 0..93.
"""

from __future__ import annotations

import struct

# Exact 94-field extraction table from 192-byte Player.bin words w[0..12]
# Verified at PES2018.exe sub_141273490 (0x1412734BB..0x1412747AC).
# Each entry is (word_idx, bit_shift, bit_mask, add_offset).
_PLAYER_BIN_FIELD_SPECS: tuple[tuple[int, int, int, int], ...] = (
    (9, 9, 0x0F, 0),    #  0: registered position (0=GK .. 12=CF)
    (10, 14, 0x03, 0),  #  1: playable pos 0 (GK)
    (10, 26, 0x03, 0),  #  2: playable pos 1
    (10, 16, 0x03, 0),  #  3: playable pos 2
    (10, 22, 0x03, 0),  #  4: playable pos 3
    (10, 8, 0x03, 0),   #  5: playable pos 4
    (9, 28, 0x03, 0),   #  6: playable pos 5
    (10, 0, 0x03, 0),   #  7: playable pos 6
    (10, 20, 0x03, 0),  #  8: playable pos 7
    (10, 4, 0x03, 0),   #  9: playable pos 8
    (10, 12, 0x03, 0),  # 10: playable pos 9
    (5, 30, 0x03, 0),   # 11: playable pos 10
    (10, 18, 0x03, 0),  # 12: playable pos 11
    (6, 30, 0x03, 0),   # 13: playable pos 12
    (8, 0, 0x3F, 40),   # 14: ability 14 (Attacking Prowess)
    (4, 26, 0x3F, 40),  # 15: ability 15
    (6, 24, 0x3F, 40),  # 16: ability 16
    (7, 18, 0x3F, 40),  # 17: ability 17
    (5, 0, 0x3F, 40),   # 18: ability 18
    (6, 12, 0x3F, 40),  # 19: ability 19
    (4, 14, 0x3F, 40),  # 20: ability 20
    (8, 18, 0x3F, 40),  # 21: ability 21
    (5, 6, 0x3F, 40),   # 22: ability 22
    (6, 6, 0x3F, 40),   # 23: ability 23
    (3, 26, 0x3F, 40),  # 24: ability 24
    (7, 0, 0x3F, 40),   # 25: ability 25
    (5, 18, 0x3F, 40),  # 26: ability 26
    (4, 20, 0x3F, 40),  # 27: ability 27
    (6, 18, 0x3F, 40),  # 28: ability 28
    (5, 24, 0x3F, 40),  # 29: ability 29
    (10, 6, 0x03, 0),   # 30: weak foot / star param
    (6, 0, 0x3F, 40),   # 31: ability 31
    (8, 12, 0x3F, 40),  # 32: ability 32
    (8, 6, 0x3F, 40),   # 33: ability 33
    (7, 24, 0x3F, 40),  # 34: ability 34
    (7, 12, 0x3F, 40),  # 35: ability 35
    (5, 12, 0x3F, 40),  # 36: ability 36
    (7, 6, 0x3F, 40),   # 37: ability 37
    (9, 13, 0x07, 0),   # 38: form
    (10, 2, 0x03, 0),   # 39: injury resistance
    (11, 23, 0x01, 0),  # 40: flag
    (11, 19, 0x01, 0),  # 41: flag
    (9, 30, 0x03, 0),   # 42: weak foot usage
    (8, 24, 0x3F, 15),  # 43: age (+15)
    (3, 18, 0xFF, 100), # 44: height cm (+100, mod 256)
    (4, 0, 0x7F, 30),   # 45: weight kg (+30)
    (9, 25, 0x07, 0),   # 46: motion / style
    (8, 30, 0x03, 0),   # 47: weak foot acc
    (10, 28, 0x03, 0),  # 48: motion
    (10, 10, 0x03, 0),  # 49: motion
    (9, 19, 0x07, 0),   # 50: motion
    (10, 24, 0x03, 0),  # 51: motion
    (9, 22, 0x07, 0),   # 52: motion
    (9, 5, 0x0F, 0),    # 53: motion
    (7, 30, 0x03, 0),   # 54: motion
    (9, 16, 0x07, 0),   # 55: motion
    (4, 7, 0x7F, 0),    # 56: celebration 1
    (4, 7, 0x7F, 0),    # 57: celebration 2 (same shifted dl in sub_141273490)
    (9, 0, 0x1F, 0),    # 58: playing style
    (11, 5, 0x01, 0),   # 59: stronger foot (0=R, 1=L)
    (12, 5, 0x01, 0),   # 60..93: 34 player skill & COM playing style bits
    (12, 0, 0x01, 0),
    (11, 20, 0x01, 0),
    (12, 3, 0x01, 0),
    (10, 30, 0x01, 0),
    (11, 17, 0x01, 0),
    (11, 28, 0x01, 0),
    (11, 2, 0x01, 0),
    (11, 11, 0x01, 0),
    (10, 31, 0x01, 0),
    (12, 2, 0x01, 0),
    (11, 31, 0x01, 0),
    (11, 10, 0x01, 0),
    (12, 1, 0x01, 0),
    (11, 22, 0x01, 0),
    (11, 24, 0x01, 0),
    (11, 15, 0x01, 0),
    (11, 21, 0x01, 0),
    (11, 16, 0x01, 0),
    (11, 1, 0x01, 0),
    (11, 0, 0x01, 0),
    (11, 9, 0x01, 0),
    (11, 25, 0x01, 0),
    (11, 4, 0x01, 0),
    (11, 6, 0x01, 0),
    (11, 29, 0x01, 0),
    (11, 30, 0x01, 0),
    (11, 7, 0x01, 0),
    (11, 13, 0x01, 0),
    (11, 27, 0x01, 0),
    (12, 4, 0x01, 0),
    (11, 8, 0x01, 0),
    (11, 26, 0x01, 0),
    (11, 3, 0x01, 0),
)

_PARAMS_BY_PID: dict[int, str] = {}


def encode_player_params_csv(rec: bytes) -> str:
    """Encode a 192-byte PES 2018 Player.bin record into the 94-int CSV for sub_140DF7920."""
    if len(rec) < 52:
        return default_player_params_csv()
    words = struct.unpack_from("<13I", rec, 0)
    vals: list[str] = []
    for idx, (wi, shift, mask, add) in enumerate(_PLAYER_BIN_FIELD_SPECS):
        raw = ((words[wi] >> shift) & mask) + add
        if idx == 44:
            raw &= 0xFF
        vals.append(str(raw))
    return ",".join(vals)


def default_player_params_csv(reg_pos: int = 5, stat: int = 72) -> str:
    """Fallback 94-int CSV when running without a local CPK (avoids OVR 40 / Slenderman)."""
    vals = [0] * 94
    pos = max(0, min(12, int(reg_pos)))
    vals[0] = pos
    vals[1 + pos] = 2
    s = max(40, min(99, int(stat)))
    for i in range(14, 38):
        if i != 30:
            vals[i] = s
    vals[30] = 2
    vals[38] = 5  # form
    vals[39] = 2  # injury resistance
    vals[42] = 2  # weak foot usage
    vals[43] = 24  # age
    vals[44] = 180  # height cm
    vals[45] = 75  # weight kg
    vals[47] = 2  # weak foot acc
    return ",".join(str(v) for v in vals)


def set_player_params_map(mapping: dict[int, str]) -> None:
    _PARAMS_BY_PID.clear()
    _PARAMS_BY_PID.update(mapping)


def clear_player_params_map() -> None:
    _PARAMS_BY_PID.clear()


def get_player_params_csv(gameplayer_id: int, fallback_pos: int = 5, fallback_ovr: int = 72) -> str:
    """Return cached 94-int CSV from local Player.bin or a valid non-zero fallback."""
    csv = _PARAMS_BY_PID.get(int(gameplayer_id))
    if csv:
        return csv
    return default_player_params_csv(reg_pos=fallback_pos, stat=fallback_ovr)
