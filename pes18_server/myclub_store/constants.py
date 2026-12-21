"""Constants and deterministic starter IDs for PES 2018 myClub Phase 1.

Only numeric IDs are stored here; all player/coach master attributes, names,
faces, and textures are loaded locally by PES2018.exe from its own CPKs.
"""

from __future__ import annotations

MYCLUB_SCHEMA_VERSION = 15
COACH_CONTRACT_NORMA_TARGET = 15

# Player contract_term is stored in minutes (90 = 1 match; verified at PES2018.exe 0x140DFF64A)
CONTRACT_MINUTES_PER_MATCH = 90
DEFAULT_PLAYER_CONTRACT_TERM = 10 * CONTRACT_MINUTES_PER_MATCH

# Coach adaptability_rate is scaled by 100,000 (0x186A0 = 100%; verified at PES2018.exe 0x1412DFB6F)
DEFAULT_COACH_ADAPTABILITY_RATE = 100000

# CMD_RECV_MYCLUB_PRESENT receive_result_list[].result enum (verified at PES2018.exe 0x1402C2260)
PRESENT_RESULT_SUCCESS_ADDED = "SUCCESS_ADDED"
PRESENT_RESULT_SUCCESS_EXTEND = "SUCCESS_EXTEND"
PRESENT_RESULT_FAIL_DUPLICATE = "FAIL_DUPLICATE"
PRESENT_RESULT_FAIL_FULL = "FAIL_FULL"

# Valid progress_status enum strings verified in PES2018.exe (0x142548038..0x142548110)
VALID_PROGRESS_STATUSES = (
    "PROGRESS_CREATE_TEAM",
    "PROGRESS_MEMBER_CHANGE",
    "PROGRESS_CONTRACT_SPECIAL_AGENT",
    "PROGRESS_SCOUT_SETTING",
    "PROGRESS_ACHIEVEMENT_LIST",
    "PROGRESS_INFO_MYCLUB",
    "PROGRESS_CONTINUE_MYCLUB",
)

# Default starting economy balances (server-authoritative, authentic PES 2018 scale)
DEFAULT_MYCLUB_GP = 10000
DEFAULT_MYCLUB_COINS = 250
WELCOME_INBOX_GP = 2500
RESET_TEAM_GP = 0
DEFAULT_PLAYER_SLOT_MAX = 50
DEFAULT_SCOUT_SLOT_MAX = 50
DEFAULT_BASE_TEAM_ID = 108  # FC Barcelona (official DP4 club ID)

# Server-authoritative Phase 2 economy costs & steps
DEFAULT_PLAYER_SELL_GP = 200
DEFAULT_PLAYER_CONTRACT_GP = 400
DEFAULT_PLAYER_CONTRACT_COINS = 10
DEFAULT_COACH_SELL_GP = 1000
DEFAULT_COACH_CONTRACT_GP = 1500
DEFAULT_COACH_CONTRACT_COINS = 40
DEFAULT_COACH_CONTRACT_TERM = 25
PLAYER_SLOT_STEP = 5
SCOUT_SLOT_STEP = 5
EXTEND_SLOT_GP = 10000
EXTEND_SLOT_COINS = 100
RECOVERY_COINS_COST = 10
BASE_TRAINER_EXP = 1200
MAX_COACH_ADAPTABILITY_RATE = 120000
MAX_COACH_MANAGEMENT = 990

# Starter consumable items (enum verified at PES2018.exe sub_1402BBB70 / sub_1402BBCA0)
STARTER_ITEMS: tuple[tuple[str, str, int, int, int], ...] = (
    ("EXTEND_PLAYER", "NONE", 0, 1, 0),
    ("RECOVERY_ALL", "NONE", 0, 1, 10),
    ("TACTICS_TRAINING", "NONE", 0, 1, 0),
    ("IMPROVE_TEAM_ADAPTABILITY_RATE", "NONE", 5, 1, 0),
    ("IMPROVE_MANAGEMENT", "NONE", 10, 1, 0),
)

# Official PES 2018 DP4 myClub original starter pool (I. Hettich .. A. Hervey)
# Ordered with GK slots first so every deterministic 18-man squad has GKs + outfielders.
STARTER_GK_IDS: tuple[int, ...] = (55249, 55250, 55251)
STARTER_OUTFIELD_IDS: tuple[int, ...] = (
    55252, 55253, 55254, 55255, 55256, 55257, 55258, 55259,
    55260, 55261, 55262, 55263, 55264, 55265, 55266, 55267,
    55268, 55269, 55270, 55271,
)

# Official PES 2018 DP4 Coach.bin IDs (Jorge Jesus, G. Gasperini, D. Simeone)
STARTER_COACH_IDS: tuple[int, ...] = (2, 30, 52)

PLAYER_LEVEL_MAX = 50

# Cumulative XP curve for levels 1..50 (server-side total XP thresholds)
DEFAULT_LEVEL_NEED_EXP: tuple[int, ...] = tuple(
    0 if lvl == 1 else int(120 * (lvl - 1) * (lvl - 1))
    for lvl in range(1, PLAYER_LEVEL_MAX + 1)
)

# Per-level step XP sent in wire `player_level_need_exp` (index i = XP needed for Lv.(i+1) -> Lv.(i+2))
# Verified live in PES2018.exe Experience Points screen: client deducts step[lvl-1] per level-up.
# Telescoping sum: sum(120 * (2*k - 1) for k=1..L-1) == 120 * (L-1)^2 == DEFAULT_LEVEL_NEED_EXP[L-1].
DEFAULT_LEVEL_STEP_EXP: tuple[int, ...] = tuple(
    int(120 * (2 * lvl - 1))
    for lvl in range(1, PLAYER_LEVEL_MAX + 1)
)
