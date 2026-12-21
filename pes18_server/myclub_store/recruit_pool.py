"""Curated DP4 numeric recruitment pools and ball-spin/scout matching for myClub Phase 3.

Only numeric PES 2018 DP4 IDs and tactical/rarity tags are stored here. All player/manager
names, faces, stats, and formations are loaded locally by PES2018.exe from its own CPKs.

Ball rarity array index order (verified in PES2018.exe sub_140C92400 @ unk_142DB5B68 = [4,3,2,1,0]):
  index 0 = White (< 70 OVR)
  index 1 = Bronze (70-74 OVR)
  index 2 = Silver (75-79 OVR)
  index 3 = Gold (80-84 OVR)
  index 4 = Black (85+ OVR)
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from .constants import STARTER_GK_IDS, STARTER_OUTFIELD_IDS


@dataclass(frozen=True)
class RecruitPlayer:
    gameplayer_id: int
    rarity: int          # 0=White, 1=Bronze, 2=Silver, 3=Gold, 4=Black
    pos_group: str       # "FW" | "MF" | "DF" | "GK"
    pos_skill: str       # e.g. "POSITION_CF"
    league_skill: str    # e.g. "LEAGUE_SPA"
    region_skill: str    # e.g. "NATION_EURO"
    team_id: int         # official DP4 club ID
    nation_id: int       # official DP4 nation ID
    ovr: int = 0         # exact Lv.30 OVR (0 -> fallback to RARITY_DEFAULT_OVR)
    name: str = ""       # optional display name loaded from local CPK at runtime
    is_legend: bool = False  # True for Classic/EXTRA Legends (excluded from Scouts & regular Agents)


# Verified PES 2018 DP4 numeric gameplayer_ids across FW/MF/DF/GK and Black/Gold/Silver/Bronze/White
RECRUIT_PLAYERS: tuple[RecruitPlayer, ...] = (
    # --- FW: Black (4) ---
    RecruitPlayer(7511, 4, "FW", "POSITION_RWG", "LEAGUE_SPA", "NATION_AME", 108, 144),
    RecruitPlayer(4522, 4, "FW", "POSITION_LWG", "LEAGUE_SPA", "NATION_EURO", 109, 228),
    RecruitPlayer(40352, 4, "FW", "POSITION_LWG", "LEAGUE_FRA", "NATION_AME", 114, 146),
    RecruitPlayer(34881, 4, "FW", "POSITION_CF", "LEAGUE_SPA", "NATION_AME", 108, 152),
    RecruitPlayer(40002, 4, "FW", "POSITION_CF", "LEAGUE_OTHER_EURO", "NATION_EURO", 0, 227),
    RecruitPlayer(42316, 4, "FW", "POSITION_ST", "LEAGUE_SPA", "NATION_EURO", 172, 208),
    RecruitPlayer(35496, 4, "FW", "POSITION_RWG", "LEAGUE_SPA", "NATION_EURO", 109, 241),
    RecruitPlayer(36998, 4, "FW", "POSITION_LWG", "LEAGUE_ENG", "NATION_EURO", 102, 197),
    RecruitPlayer(33633, 4, "FW", "POSITION_CF", "LEAGUE_ITA", "NATION_AME", 120, 144),
    RecruitPlayer(40323, 4, "FW", "POSITION_CF", "LEAGUE_ENG", "NATION_AFR", 101, 56),
    RecruitPlayer(33702, 4, "FW", "POSITION_CF", "LEAGUE_ENG", "NATION_AME", 173, 144),
    RecruitPlayer(47179, 4, "FW", "POSITION_ST", "LEAGUE_ITA", "NATION_AME", 120, 144),
    # --- FW: Gold (3) / Silver (2) ---
    RecruitPlayer(110718, 3, "FW", "POSITION_CF", "LEAGUE_FRA", "NATION_EURO", 114, 208),
    RecruitPlayer(40122, 3, "FW", "POSITION_CF", "LEAGUE_ENG", "NATION_EURO", 100, 197),
    RecruitPlayer(46637, 3, "FW", "POSITION_CF", "LEAGUE_ITA", "NATION_AME", 119, 144),
    RecruitPlayer(57304, 3, "FW", "POSITION_LWG", "LEAGUE_ENG", "NATION_AFR", 103, 83),
    RecruitPlayer(100159, 3, "FW", "POSITION_CF", "LEAGUE_ENG", "NATION_EURO", 204, 204),
    RecruitPlayer(102901, 3, "FW", "POSITION_LWG", "LEAGUE_ENG", "NATION_EURO", 173, 210),
    RecruitPlayer(108200, 3, "FW", "POSITION_CF", "LEAGUE_ENG", "NATION_AME", 173, 146),
    RecruitPlayer(110626, 3, "FW", "POSITION_RWG", "LEAGUE_SPA", "NATION_EURO", 108, 208),
    RecruitPlayer(47711, 2, "FW", "POSITION_LWG", "LEAGUE_ENG", "NATION_EURO", 100, 208),
    RecruitPlayer(110638, 2, "FW", "POSITION_CF", "LEAGUE_ENG", "NATION_EURO", 100, 204),
    RecruitPlayer(116652, 2, "FW", "POSITION_CF", "LEAGUE_OTHER_EURO", "NATION_EURO", 5010, 210),
    # --- MF: Black (4) ---
    RecruitPlayer(34098, 4, "MF", "POSITION_CMF", "LEAGUE_SPA", "NATION_EURO", 109, 200),
    RecruitPlayer(36770, 4, "MF", "POSITION_CMF", "LEAGUE_SPA", "NATION_EURO", 109, 210),
    RecruitPlayer(36714, 4, "MF", "POSITION_CMF", "LEAGUE_OTHER_EURO", "NATION_AME", 0, 147),
    RecruitPlayer(45023, 4, "MF", "POSITION_CMF", "LEAGUE_ENG", "NATION_EURO", 100, 208),
    RecruitPlayer(44379, 4, "MF", "POSITION_OMF", "LEAGUE_ENG", "NATION_EURO", 173, 197),
    RecruitPlayer(38240, 4, "MF", "POSITION_OMF", "LEAGUE_ENG", "NATION_EURO", 101, 210),
    RecruitPlayer(4073, 4, "MF", "POSITION_CMF", "LEAGUE_SPA", "NATION_EURO", 108, 236),
    RecruitPlayer(38568, 4, "MF", "POSITION_DMF", "LEAGUE_SPA", "NATION_EURO", 108, 236),
    RecruitPlayer(101334, 4, "MF", "POSITION_DMF", "LEAGUE_ENG", "NATION_EURO", 102, 208),
    RecruitPlayer(46003, 4, "MF", "POSITION_CMF", "LEAGUE_FRA", "NATION_EURO", 114, 215),
    RecruitPlayer(40871, 4, "MF", "POSITION_OMF", "LEAGUE_ENG", "NATION_EURO", 179, 203),
    RecruitPlayer(42556, 4, "MF", "POSITION_OMF", "LEAGUE_SPA", "NATION_EURO", 109, 236),
    # --- MF: Gold (3) / Silver (2) ---
    RecruitPlayer(42641, 3, "MF", "POSITION_OMF", "LEAGUE_SPA", "NATION_AME", 108, 146),
    RecruitPlayer(42669, 3, "MF", "POSITION_DMF", "LEAGUE_SPA", "NATION_AME", 109, 146),
    RecruitPlayer(63497, 3, "MF", "POSITION_CMF", "LEAGUE_SPA", "NATION_EURO", 172, 236),
    RecruitPlayer(40240, 3, "MF", "POSITION_DMF", "LEAGUE_ENG", "NATION_EURO", 100, 233),
    RecruitPlayer(40295, 3, "MF", "POSITION_CMF", "LEAGUE_ENG", "NATION_EURO", 103, 204),
    RecruitPlayer(38082, 3, "MF", "POSITION_CMF", "LEAGUE_ENG", "NATION_EURO", 101, 241),
    RecruitPlayer(47051, 2, "MF", "POSITION_CMF", "LEAGUE_FRA", "NATION_EURO", 114, 208),
    RecruitPlayer(60380, 2, "MF", "POSITION_CMF", "LEAGUE_OTHER_EURO", "NATION_EURO", 184, 210),
    RecruitPlayer(109005, 2, "MF", "POSITION_CMF", "LEAGUE_OTHER_EURO", "NATION_EURO", 0, 210),
    RecruitPlayer(108662, 2, "MF", "POSITION_CMF", "LEAGUE_NET", "NATION_EURO", 116, 224),
    # --- DF: Black (4) ---
    RecruitPlayer(7329, 4, "DF", "POSITION_CB", "LEAGUE_SPA", "NATION_EURO", 109, 236),
    RecruitPlayer(40350, 4, "DF", "POSITION_CB", "LEAGUE_OTHER_EURO", "NATION_EURO", 0, 210),
    RecruitPlayer(8851, 4, "DF", "POSITION_CB", "LEAGUE_ITA", "NATION_EURO", 120, 215),
    RecruitPlayer(33079, 4, "DF", "POSITION_CB", "LEAGUE_ITA", "NATION_EURO", 121, 215),
    RecruitPlayer(8639, 4, "DF", "POSITION_CB", "LEAGUE_SPA", "NATION_EURO", 108, 236),
    RecruitPlayer(34908, 4, "DF", "POSITION_LSB", "LEAGUE_SPA", "NATION_AME", 109, 146),
    RecruitPlayer(39173, 4, "DF", "POSITION_CB", "LEAGUE_FRA", "NATION_AME", 114, 146),
    RecruitPlayer(41124, 4, "DF", "POSITION_LSB", "LEAGUE_OTHER_EURO", "NATION_EURO", 0, 194),
    RecruitPlayer(43985, 4, "DF", "POSITION_LSB", "LEAGUE_ITA", "NATION_AME", 120, 146),
    RecruitPlayer(7312, 4, "DF", "POSITION_RSB", "LEAGUE_FRA", "NATION_AME", 114, 146),
    RecruitPlayer(5770, 4, "DF", "POSITION_CB", "LEAGUE_ENG", "NATION_EURO", 173, 197),
    # --- DF: Gold (3) / Silver (2) ---
    RecruitPlayer(43076, 3, "DF", "POSITION_CB", "LEAGUE_SPA", "NATION_EURO", 109, 208),
    RecruitPlayer(45330, 3, "DF", "POSITION_CB", "LEAGUE_SPA", "NATION_EURO", 108, 208),
    RecruitPlayer(40425, 3, "DF", "POSITION_LSB", "LEAGUE_SPA", "NATION_EURO", 108, 236),
    RecruitPlayer(44840, 3, "DF", "POSITION_CB", "LEAGUE_ENG", "NATION_EURO", 103, 224),
    RecruitPlayer(102757, 3, "DF", "POSITION_CB", "LEAGUE_ITA", "NATION_AFR", 327, 83),
    RecruitPlayer(40097, 3, "DF", "POSITION_CB", "LEAGUE_ITA", "NATION_EURO", 125, 211),
    RecruitPlayer(41119, 3, "DF", "POSITION_RSB", "LEAGUE_ENG", "NATION_EURO", 173, 204),
    RecruitPlayer(104647, 2, "DF", "POSITION_CB", "LEAGUE_ENG", "NATION_AFR", 100, 47),
    RecruitPlayer(111174, 2, "DF", "POSITION_CB", "LEAGUE_ITA", "NATION_EURO", 119, 234),
    RecruitPlayer(58839, 2, "DF", "POSITION_CB", "LEAGUE_SPA", "NATION_AME", 172, 152),
    # --- GK: Black (4) / Gold (3) / Silver (2) ---
    RecruitPlayer(33185, 4, "GK", "POSITION_HAS_OVER_4", "LEAGUE_OTHER_EURO", "NATION_EURO", 0, 210),
    RecruitPlayer(983, 4, "GK", "POSITION_HAS_OVER_4", "LEAGUE_ITA", "NATION_EURO", 120, 215),
    RecruitPlayer(44383, 4, "GK", "POSITION_HAS_OVER_4", "LEAGUE_ENG", "NATION_EURO", 102, 197),
    RecruitPlayer(44104, 4, "GK", "POSITION_HAS_OVER_4", "LEAGUE_SPA", "NATION_EURO", 172, 235),
    RecruitPlayer(8574, 4, "GK", "POSITION_HAS_OVER_4", "LEAGUE_ENG", "NATION_EURO", 179, 208),
    RecruitPlayer(39777, 4, "GK", "POSITION_HAS_OVER_4", "LEAGUE_SPA", "NATION_AME", 109, 112),
    RecruitPlayer(61672, 4, "GK", "POSITION_HAS_OVER_4", "LEAGUE_SPA", "NATION_EURO", 108, 210),
    RecruitPlayer(46815, 3, "GK", "POSITION_HAS_OVER_4", "LEAGUE_ENG", "NATION_AME", 173, 146),
    RecruitPlayer(108279, 3, "GK", "POSITION_HAS_OVER_4", "LEAGUE_ITA", "NATION_EURO", 121, 215),
    RecruitPlayer(47472, 3, "GK", "POSITION_HAS_OVER_4", "LEAGUE_ITA", "NATION_AME", 274, 146),
    RecruitPlayer(9042, 3, "GK", "POSITION_HAS_OVER_4", "LEAGUE_ENG", "NATION_EURO", 204, 203),
    RecruitPlayer(40937, 3, "GK", "POSITION_HAS_OVER_4", "LEAGUE_ITA", "NATION_EURO", 120, 227),
    RecruitPlayer(45144, 3, "GK", "POSITION_HAS_OVER_4", "LEAGUE_OTHER_EURO", "NATION_EURO", 0, 210),
    RecruitPlayer(47286, 2, "GK", "POSITION_HAS_OVER_4", "LEAGUE_ENG", "NATION_EURO", 177, 204),
    RecruitPlayer(113403, 2, "GK", "POSITION_HAS_OVER_4", "LEAGUE_ENG", "NATION_EURO", 103, 210),
    RecruitPlayer(109010, 2, "GK", "POSITION_HAS_OVER_4", "LEAGUE_FRA", "NATION_EURO", 114, 210),
    RecruitPlayer(43202, 2, "GK", "POSITION_HAS_OVER_4", "LEAGUE_SPA", "NATION_AME", 110, 146),
    # --- Bronze (1) / White (0) fallbacks from starter pool ---
    RecruitPlayer(STARTER_GK_IDS[0], 0, "GK", "POSITION_HAS_OVER_4", "NO_LEAGUE", "NATION_EURO", 0, 204),
    RecruitPlayer(STARTER_OUTFIELD_IDS[0], 1, "DF", "POSITION_CB", "NO_LEAGUE", "NATION_EURO", 0, 204),
    RecruitPlayer(STARTER_OUTFIELD_IDS[4], 1, "MF", "POSITION_CMF", "NO_LEAGUE", "NATION_EURO", 0, 208),
    RecruitPlayer(STARTER_OUTFIELD_IDS[10], 1, "FW", "POSITION_CF", "NO_LEAGUE", "NATION_AME", 0, 146),
)

# Market Agents catalog (Top Agents + Special Agents; agent_id 1001..2003)
MARKET_AGENTS: tuple[dict[str, Any], ...] = (
    {
        "agent_id": 1001, "type": "TOP", "skill": "TOP_POSITION_LARGE_FW", "grade": 5,
        "name": "Top Agent: FW", "gp": 10000, "pes_point": 250, "target_level": 30,
        "limit_count": 0, "bgm_id": 0, "pos_filter": "FW", "min_rarity": 2,
    },
    {
        "agent_id": 1002, "type": "TOP", "skill": "TOP_POSITION_LARGE_MF", "grade": 5,
        "name": "Top Agent: MF", "gp": 10000, "pes_point": 250, "target_level": 30,
        "limit_count": 0, "bgm_id": 0, "pos_filter": "MF", "min_rarity": 2,
    },
    {
        "agent_id": 1003, "type": "TOP", "skill": "TOP_POSITION_LARGE_DF", "grade": 5,
        "name": "Top Agent: DF", "gp": 10000, "pes_point": 250, "target_level": 30,
        "limit_count": 0, "bgm_id": 0, "pos_filter": "DF", "min_rarity": 2,
    },
    {
        "agent_id": 1004, "type": "TOP", "skill": "TOP_POSITION_LARGE_GK", "grade": 5,
        "name": "Top Agent: GK", "gp": 10000, "pes_point": 250, "target_level": 30,
        "limit_count": 0, "bgm_id": 0, "pos_filter": "GK", "min_rarity": 2,
    },
    {
        "agent_id": 2001, "type": "SPECIAL", "skill": "SPECIAL", "grade": 5,
        "name": "PES 18 Revived Stars", "gp": 10000, "pes_point": 250, "target_level": 30,
        "limit_count": 0, "bgm_id": 1, "pos_filter": "", "min_rarity": 3,
    },
    {
        "agent_id": 2002, "type": "SPECIAL", "skill": "SPECIAL", "grade": 5,
        "name": "European Club Stars", "gp": 10000, "pes_point": 250, "target_level": 30,
        "limit_count": 0, "bgm_id": 2, "league_filter": ("LEAGUE_SPA", "LEAGUE_ENG", "LEAGUE_ITA"), "min_rarity": 2,
    },
    {
        "agent_id": 2003, "type": "SPECIAL", "skill": "SPECIAL", "grade": 5,
        "name": "Black Ball Showcase", "gp": 25000, "pes_point": 250, "target_level": 30,
        "limit_count": 5, "bgm_id": 3, "pos_filter": "", "min_rarity": 4,
    },
)

MARKET_AGENT_BY_ID: dict[int, dict[str, Any]] = {int(a["agent_id"]): a for a in MARKET_AGENTS}

# Authentic Konami PES 2018 starter kit: 1 tutorial Special Agent + 3 modest 3* Silver-cap Scouts
STARTER_OWNED_AGENTS: tuple[dict[str, Any], ...] = (
    {"agent_id": 9001, "type": "SPECIAL", "skill": "SPECIAL", "grade": 5, "team_id": 0, "nation_id": 0, "count": 1, "target_level": 30, "name": "Welcome Special Agent", "sell_gp": 0},
    {"agent_id": 5001, "type": "SCOUT", "skill": "LEAGUE_ENG", "grade": 3, "team_id": 0, "nation_id": 0, "count": 1, "target_level": 1, "name": "", "sell_gp": 250},
    {"agent_id": 5002, "type": "SCOUT", "skill": "NATION_EURO", "grade": 3, "team_id": 0, "nation_id": 0, "count": 1, "target_level": 1, "name": "", "sell_gp": 250},
    {"agent_id": 5003, "type": "SCOUT", "skill": "POSITION_CF", "grade": 3, "team_id": 0, "nation_id": 0, "count": 1, "target_level": 1, "name": "", "sell_gp": 250},
)

# Verified PES 2018 DP4 Coach.bin IDs for Sign Managers (formation_data="" loads real Coach.bin tactics!)
MARKET_COACHES: tuple[dict[str, Any], ...] = (
    {"coach_id": 238, "management": 840, "overall": 88, "adaptability": 88, "gp": 28000, "pes_point": 700},
    {"coach_id": 52, "management": 810, "overall": 87, "adaptability": 86, "gp": 25000, "pes_point": 620},
    {"coach_id": 100751, "management": 800, "overall": 86, "adaptability": 86, "gp": 24000, "pes_point": 600},
    {"coach_id": 262360, "management": 840, "overall": 89, "adaptability": 88, "gp": 29000, "pes_point": 720},
    {"coach_id": 362884, "management": 830, "overall": 88, "adaptability": 87, "gp": 27000, "pes_point": 680},
    {"coach_id": 362381, "management": 790, "overall": 85, "adaptability": 85, "gp": 22000, "pes_point": 560},
    {"coach_id": 262194, "management": 760, "overall": 83, "adaptability": 83, "gp": 19000, "pes_point": 480},
    {"coach_id": 131212, "management": 750, "overall": 83, "adaptability": 84, "gp": 18000, "pes_point": 450},
    {"coach_id": 231350, "management": 720, "overall": 81, "adaptability": 82, "gp": 16000, "pes_point": 400},
    {"coach_id": 100771, "management": 680, "overall": 80, "adaptability": 80, "gp": 14000, "pes_point": 350},
    {"coach_id": 31, "management": 620, "overall": 78, "adaptability": 79, "gp": 12000, "pes_point": 300},
    {"coach_id": 123, "management": 600, "overall": 77, "adaptability": 78, "gp": 11000, "pes_point": 280},
    {"coach_id": 69, "management": 560, "overall": 76, "adaptability": 77, "gp": 9500, "pes_point": 240},
    {"coach_id": 2, "management": 520, "overall": 75, "adaptability": 76, "gp": 8500, "pes_point": 210},
    {"coach_id": 30, "management": 500, "overall": 74, "adaptability": 75, "gp": 8000, "pes_point": 200},
    {"coach_id": 144, "management": 460, "overall": 73, "adaptability": 74, "gp": 7000, "pes_point": 180},
)

MARKET_COACH_BY_ID: dict[int, dict[str, Any]] = {int(c["coach_id"]): c for c in MARKET_COACHES}

# Authentic Konami PES 2018 Loan Players (verified in both SmokePatch X20 & DP4 Player.bin)
LOAN_PLAYERS: tuple[dict[str, Any], ...] = (
    {"gameplayer_id": 2586, "gp": 4200, "pes_point": 100, "matches": 5, "level_limit": 42},   # Z. IBRAHIMOVIĆ (90 CF)
    {"gameplayer_id": 35496, "gp": 4200, "pes_point": 100, "matches": 5, "level_limit": 42},  # G. BALE (90 RWF)
    {"gameplayer_id": 40002, "gp": 4200, "pes_point": 100, "matches": 5, "level_limit": 42},  # R. LEWANDOWSKI (90 CF)
    {"gameplayer_id": 3997, "gp": 3800, "pes_point": 95, "matches": 6, "level_limit": 42},    # A. ROBBEN (89 RWF)
    {"gameplayer_id": 36718, "gp": 3800, "pes_point": 95, "matches": 6, "level_limit": 43},   # A. SÁNCHEZ (89 LWF)
    {"gameplayer_id": 36998, "gp": 3800, "pes_point": 95, "matches": 6, "level_limit": 44},   # E. HAZARD (89 LWF)
    {"gameplayer_id": 45023, "gp": 3600, "pes_point": 90, "matches": 6, "level_limit": 45},   # P. POGBA (89 CMF)
    {"gameplayer_id": 40323, "gp": 3200, "pes_point": 80, "matches": 7, "level_limit": 44},   # P. AUBAMEYANG (87 CF)
)

LOAN_PLAYER_BY_ID: dict[int, dict[str, Any]] = {int(p["gameplayer_id"]): p for p in LOAN_PLAYERS}

# Auction House rolling scout templates (skill, grade, team_id, nation_id, start_price)
AUCTION_SCOUT_TEMPLATES: tuple[tuple[str, int, int, int, int], ...] = (
    ("LEAGUE_SPA", 5, 0, 0, 5000),
    ("LEAGUE_ENG", 5, 0, 0, 5000),
    ("LEAGUE_ITA", 5, 0, 0, 4000),
    ("LEAGUE_FRA", 5, 0, 0, 4000),
    ("SPECIAL_TEAM", 5, 108, 0, 8000),
    ("SPECIAL_TEAM", 5, 109, 0, 8000),
    ("SPECIAL_TEAM", 5, 114, 0, 7000),
    ("SPECIAL_TEAM", 5, 173, 0, 7000),
    ("SPECIAL_NATIONALY", 5, 0, 144, 6000),
    ("SPECIAL_NATIONALY", 5, 0, 146, 6000),
    ("SPECIAL_NATIONALY", 5, 0, 208, 6000),
    ("SPECIAL_NATIONALY", 5, 0, 236, 5000),
    ("POSITION_CF", 5, 0, 0, 5000),
    ("POSITION_LWG", 4, 0, 0, 3000),
    ("POSITION_CMF", 4, 0, 0, 3000),
    ("POSITION_CB", 4, 0, 0, 3000),
    ("NATION_EURO", 4, 0, 0, 2500),
    ("NATION_AME", 4, 0, 0, 2500),
)


def max_rarity_for_scout_grade(avg_grade: float) -> int:
    """Scout star grade cap: 5★->Black(4), 4★->Gold(3), 3★->Silver(2), 2★->Bronze(1), 1★->White(0)."""
    g = int(avg_grade)
    return max(0, min(4, g - 1))


def filter_players_for_agent(agent: dict[str, Any]) -> list[RecruitPlayer]:
    """Return candidate players matching a Top Agent or Special Agent definition."""
    pos_f = str(agent.get("pos_filter") or "").strip().upper()
    raw_leagues = agent.get("league_filter") or ()
    if isinstance(raw_leagues, str):
        leagues_f = tuple(x.strip() for x in raw_leagues.split(",") if x.strip())
    else:
        leagues_f = tuple(str(x).strip() for x in raw_leagues if str(x).strip())
    min_r = int(agent.get("min_rarity") or 0)
    max_r = int(agent.get("max_rarity") if agent.get("max_rarity") is not None else 4)
    nation_f = int(agent.get("nation_id") or 0)
    raw_pids = agent.get("player_ids") or ""
    pid_set = _parse_int_id_set(raw_pids)
    team_set = _parse_int_id_set(agent.get("team_ids") or "")
    if int(agent.get("team_id") or 0) > 0:
        team_set.add(int(agent["team_id"]))
    from .recruit_catalog import get_active_recruit_players

    pool = get_active_recruit_players()
    if pid_set:
        out = [p for p in pool if p.gameplayer_id in pid_set]
        return out or [p for p in pool if not p.is_legend][:80]
    want_legends = bool(agent.get("legend_only") or agent.get("include_legends") or ("LEAGUE_LEGENDS" in leagues_f) or team_set)
    out = [
        p for p in pool
        if (want_legends or not p.is_legend)
        and (not agent.get("legend_only") or p.is_legend)
        and min_r <= p.rarity <= max_r
        and (not pos_f or pos_f == "ALL" or p.pos_group == pos_f)
        and (not leagues_f or p.league_skill in leagues_f)
        and (not team_set or p.team_id in team_set)
        and (nation_f <= 0 or p.nation_id == nation_f)
    ]
    return out or [p for p in pool if not p.is_legend][:80]


def _parse_int_id_set(raw: Any) -> set[int]:
    items = raw.split(",") if isinstance(raw, str) else (raw or ())
    return {int(str(x).strip()) for x in items if str(x).strip().isdigit() and int(str(x).strip()) > 0}


def _player_matches_scout(p: RecruitPlayer, skill: str, team_id: int, nation_id: int) -> bool:
    if not skill or skill == "SPECIAL":
        return True
    if skill == "SPECIAL_TEAM" and team_id > 0:
        return p.team_id == team_id
    if skill == "SPECIAL_NATIONALY" and nation_id > 0:
        return p.nation_id == nation_id
    if skill.startswith("LEAGUE_") or skill == "NO_LEAGUE":
        return p.league_skill == skill
    if skill.startswith("NATION_"):
        return p.region_skill == skill
    if skill.startswith("POSITION_"):
        return p.pos_skill == skill
    if skill.startswith("TOP_POSITION_LARGE_"):
        return p.pos_group == skill[-2:]
    return True


def filter_players_for_scouts(scouts: list[dict[str, Any]]) -> list[RecruitPlayer]:
    """Return intersection of players matching 1..3 combined Scouts."""
    if not scouts:
        return []
    avg_grade = sum(max(1, int(s.get("grade") or 3)) for s in scouts) / len(scouts)
    cap = max_rarity_for_scout_grade(avg_grade)
    from .recruit_catalog import get_active_recruit_players

    candidates = [p for p in get_active_recruit_players() if (not p.is_legend) and p.rarity <= cap]
    for s in scouts:
        sk = str(s.get("skill") or "")
        tid = int(s.get("team_id") or 0)
        nid = int(s.get("nation_id") or 0)
        candidates = [p for p in candidates if _player_matches_scout(p, sk, tid, nid)]
    return candidates


def compute_rate_info(players: list[RecruitPlayer]) -> tuple[list[int], list[int]]:
    """Return (rate_table[5], rate_player_num[5]) in verified [White, Bronze, Silver, Gold, Black] order."""
    counts = [0, 0, 0, 0, 0]
    for p in players:
        counts[max(0, min(4, p.rarity))] += 1
    total = sum(counts)
    if total <= 0:
        return [0, 0, 0, 0, 0], counts
    # PES 2018 displays rate_table[i] / 1000 as percentage (100000 = 100.000%)
    rates = [int(round(c * 100000 / total)) for c in counts]
    diff = 100000 - sum(rates)
    if diff != 0:
        max_idx = max(range(5), key=lambda i: counts[i])
        rates[max_idx] = max(0, rates[max_idx] + diff)
    return rates, counts


# Default Level-30 OVR baseline per rarity tier [White, Bronze, Silver, Gold, Black]
RARITY_DEFAULT_OVR: tuple[int, ...] = (65, 72, 77, 82, 87)
RARITY_PLAYER_COST: tuple[int, ...] = (10, 14, 19, 27, 38)

PLAYER_DEFAULT_OVR_BY_ID: dict[int, int] = {
    p.gameplayer_id: (p.ovr if p.ovr > 0 else RARITY_DEFAULT_OVR[max(0, min(4, p.rarity))])
    for p in RECRUIT_PLAYERS
}
PLAYER_COST_BY_ID: dict[int, int] = {
    p.gameplayer_id: RARITY_PLAYER_COST[max(0, min(4, p.rarity))] for p in RECRUIT_PLAYERS
}


def build_lottery_ball_counts(players: list[RecruitPlayer], target_rarity: int) -> list[int]:
    """Build 5-element lottery_ball_cnt_list [White, Bronze, Silver, Gold, Black] summing to EXACTLY 100.

    CRITICAL (PES2018.exe sub_140C92340 @ 0x140C923CD):
      Client checks `sum(lottery_ball_cnt_list[0..4]) == 100 (0x64)` (`cmp edi, 64h; setz al`);
      any other total causes PES2018.exe to skip the ball-spin roulette animation entirely!
    """
    _, counts = compute_rate_info(players)
    total = sum(counts) or 1
    balls = [int(round(c * 100 / total)) for c in counts]
    for i, c in enumerate(counts):
        if c > 0 and balls[i] == 0:
            balls[i] = 1
    t = max(0, min(4, int(target_rarity)))
    if balls[t] == 0:
        balls[t] = 1
    # Adjust largest non-zero bucket so sum is ALWAYS exactly 100
    diff = 100 - sum(balls)
    if diff != 0:
        # Pick largest bucket (avoiding zeroing out target_rarity)
        order = sorted(range(5), key=lambda i: balls[i], reverse=True)
        for idx in order:
            if balls[idx] + diff >= (1 if idx == t else 0):
                balls[idx] += diff
                break
    return balls


def roll_player_from_pool(
    candidates: list[RecruitPlayer],
    owned_ids: set[int],
    rng: random.Random | None = None,
) -> RecruitPlayer:
    """Pick an unowned player uniformly from candidates so draw odds match Chances of signing 1:1."""
    r = rng or random.Random()
    pool = [p for p in candidates if p.gameplayer_id not in owned_ids] or list(candidates) or list(RECRUIT_PLAYERS)
    return r.choice(pool)
