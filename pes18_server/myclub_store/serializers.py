"""MessagePack payload serializers for PES 2018 myClub players, coaches, and squads."""

from __future__ import annotations

import base64
import json
from typing import Any

from ..msgpack_codec import packb
from .constants import (
    DEFAULT_COACH_ADAPTABILITY_RATE,
    DEFAULT_COACH_CONTRACT_COINS,
    DEFAULT_COACH_CONTRACT_GP,
    DEFAULT_COACH_SELL_GP,
    DEFAULT_LEVEL_NEED_EXP,
    DEFAULT_LEVEL_STEP_EXP,
    DEFAULT_PLAYER_CONTRACT_COINS,
    DEFAULT_PLAYER_CONTRACT_GP,
    DEFAULT_PLAYER_SELL_GP,
)
from .recruit_catalog import get_player_cost, get_player_default_ovr
from .starter_managers import STARTER_MANAGERS_BY_ID


def _default_player_concept(affinity: int = 80) -> bytes:
    val = max(0, min(99, int(affinity)))
    return packb(
        {
            "transition_counter": val,
            "transition_possession": val,
            "build_up_long": val,
            "build_up_short": val,
            "attacking_area_side": val,
            "attacking_area_center": val,
            "mobility_fix": val,
            "mobility_float": val,
            "defence_type_forecheck": val,
            "defence_type_retreat": val,
            "press_rule_net_defence": val,
            "press_rule_seal_off": val,
            "first_df_aggressive": val,
            "first_df_safety": val,
        }
    )


def _default_coach_concept() -> bytes:
    return packb(
        {
            "transition": 0,
            "build_up": 0,
            "attacking_area": 0,
            "mobility": 0,
            "defence_type": 0,
            "press_rule": 0,
            "first_df": 0,
            "passsupport_dist": 5,
            "offence_num": 5,
            "defence_line": 5,
            "defence_compact": 5,
            "defence_num": 5,
        }
    )


def pack_myclub_player(row: dict[str, Any]) -> bytes:
    """Serialize one myclub_players row matching CMD_GET_MYCLUB_GAMEPLAYERLIST (0x1418D9AEC)."""
    gp_id = int(row["gameplayer_id"])
    lvl = max(1, int(row["level"]))
    lvl_lim = max(lvl, int(row["level_limit"]))
    exp_total = int(row["exp_total"])
    next_idx = min(lvl, len(DEFAULT_LEVEL_NEED_EXP) - 1)
    exp_to_next = max(0, DEFAULT_LEVEL_NEED_EXP[next_idx] - exp_total)
    default_ovr = get_player_default_ovr(gp_id)
    player_cost = get_player_cost(gp_id)
    return packb(
        {
            "gameplayer_id": gp_id,
            "games": int(row["games"]),
            "goal": int(row["goals"]),
            "assist": int(row["assists"]),
            "injury": packb(
                {"part": 0, "symptom": 0, "level": 0, "level_no_self_conscious": 0, "mcount_left": 0}
            ),
            "tiredness": int(row["tiredness"]),
            "contract_term": int(row["contract_term"]),
            "gameplayer_cost": player_cost,
            "rating": default_ovr,
            "concept": _default_player_concept(int(row.get("affinity") or 80)),
            "is_rental": "NO",
            "sell_gp": DEFAULT_PLAYER_SELL_GP,
            "contract_gp": DEFAULT_PLAYER_CONTRACT_GP,
            "contract_pes_point": DEFAULT_PLAYER_CONTRACT_COINS,
            "uniform_number": int(row["uniform_number"]),
            "player_level_need_exp": list(DEFAULT_LEVEL_STEP_EXP),
            "level_info": pack_level_info(lvl, lvl_lim, exp_total, exp_to_next),
            "is_protected": "YES" if int(row["is_protected"]) else "NO",
            "redcard_info_list": [],
            "default_overall": default_ovr,
        }
    )


def pack_myclub_coach(row: dict[str, Any]) -> bytes:
    """Serialize one myclub_coaches row matching CMD_GET_MYCLUB_COACHLIST (0x14199C03B)."""
    cid = int(row["coach_id"])
    starter = STARTER_MANAGERS_BY_ID.get(cid)
    off_c = starter["off_concept"] if starter else _default_coach_concept()
    def_c = starter["def_concept"] if starter else off_c
    form_data = str(starter["formation_data"]) if starter else ""
    overall = int(starter["overall"]) if starter else 75
    return packb(
        {
            "coach_unique_id": int(row["coach_unique_id"]),
            "coach_id": cid,
            "contract_term": int(row["contract_term"]),
            "offensive_main_concept": off_c,
            "defensive_main_concept": def_c,
            "formation_data": form_data,
            "overall": overall,
            "management": int(row["management"]),
            "adaptability": int(row["adaptability"]),
            "adaptability_rate": int(row.get("adaptability_rate") or DEFAULT_COACH_ADAPTABILITY_RATE),
            "sell_gp": DEFAULT_COACH_SELL_GP,
            "contract_gp": DEFAULT_COACH_CONTRACT_GP,
            "contract_pes_point": DEFAULT_COACH_CONTRACT_COINS,
            "current_point_division": int(row.get("current_point_division") or 0),
            "current_point_sim": int(row.get("current_point_sim") or 0),
            "current_point_vscom": int(row.get("current_point_vscom") or 0),
            "is_use_variable_formation": "NO",
            "is_coach_texture_use": "NO",
        }
    )


def raw_gameplan_byte_size(gp_data: str) -> int:
    """Return raw decoded byte length of a myClub squad Base64 gameplan blob.

    Verified in PES2018.exe sub_140E7F490 -> sub_140DE7D20 -> sub_140DE7C60:
    client strictly requires `gameplan_data_size == 528` (decoded bytes) for a
    saved 704-char Base64 gameplan; sending Base64 char length (704) causes
    the client to reject the blob and snap positions back to Coach.bin defaults.
    """
    text = (gp_data or "").strip()
    if not text:
        return 0
    try:
        return len(base64.b64decode(text, validate=True))
    except Exception:
        return len(text)


def pack_myclub_squad(
    squad_row: dict[str, Any],
    player_by_id: dict[int, dict[str, Any]],
) -> bytes:
    """Serialize one myclub_squads row matching CMD_GET_MYCLUB_SQUADLIST (0x14193DA47)."""
    members: list[bytes] = []
    for idx, gp_id in enumerate(squad_row.get("member_ids") or [], start=1):
        p_row = player_by_id.get(int(gp_id))
        members.append(
            packb(
                {
                    "gameplayer_id": int(gp_id),
                    "uniform_number": int(p_row["uniform_number"]) if p_row else idx,
                    "player_level": int(p_row["level"]) if p_row else 1,
                    "parameters": "",
                }
            )
        )
    coach_id = int(squad_row.get("coach_id") or 0)
    coach_uid = int(squad_row.get("coach_unique_id") or 0)
    coach_ids = list(squad_row.get("coach_id_list") or [coach_id, 0, 0])[:3]
    coach_uids = list(squad_row.get("coach_unique_id_list") or [coach_uid, 0, 0])[:3]
    while len(coach_ids) < 3:
        coach_ids.append(0)
    while len(coach_uids) < 3:
        coach_uids.append(0)
    gp_data = str(squad_row.get("gameplan_data") or "")
    return packb(
        {
            "squad_id": int(squad_row["squad_id"]),
            "name": str(squad_row["name"]),
            "member_list": members,
            "member_num": len(members),
            "is_entry_compe": "NO",
            "coach_id_list": coach_ids,
            "coach_unique_id_list": coach_uids,
            "gameplan_data_size": raw_gameplan_byte_size(gp_data),
            "gameplan_data": gp_data,
        }
    )


def pack_myclub_present(row: dict[str, Any]) -> bytes:
    """Serialize one myclub_inbox row matching CMD_GET_MYCLUB_PRESENTLIST (0x1418F1F5B)."""
    item_type = str(row.get("item_type") or "GP").upper()
    amount = int(row.get("amount") or 0)
    title = str(row.get("title") or "Gift")
    raw_meta = row.get("payload_json") or "{}"
    try:
        meta = json.loads(raw_meta) if isinstance(raw_meta, str) else (dict(raw_meta) if isinstance(raw_meta, dict) else {})
    except Exception:
        meta = {}
    is_agent = item_type in ("SPECIAL_AGENT", "TOP_AGENT", "SCOUT")
    is_item = item_type == "ITEM"
    content_name = str(meta.get("name") or "")
    if not content_name:
        if is_agent:
            content_name = title
        elif is_item:
            content_name = str(meta.get("item_sub_type") or title)
        else:
            content_name = f"{amount:,} {item_type}" if amount > 0 else title
    item_sub = {
        "item_type": str(meta.get("item_sub_type") or "") if is_item else "",
        "item_variation": str(meta.get("item_variation") or "NONE") if is_item else "",
        "item_effect_arg": int(meta.get("item_effect_arg") or 0) if is_item else 0,
        "count": amount if is_item else 0,
        "pes_point_price": int(meta.get("pes_point_price") or 0) if is_item else 0,
    }
    return packb(
        {
            "present_id": int(row["present_id"]),
            "name": content_name,
            "title": title,
            "body": str(meta.get("body") or f"Reward: {content_name}"),
            "entity_id": int(meta.get("entity_id") or 0),
            "grade": int(meta.get("grade") or (5 if item_type in ("SPECIAL_AGENT", "TOP_AGENT") else 0)),
            "skill": str(meta.get("skill") or ("SPECIAL" if item_type == "SPECIAL_AGENT" else "")),
            "player_level": int(meta.get("target_level") or (30 if item_type in ("SPECIAL_AGENT", "TOP_AGENT") else 0)),
            "contract_term": int(meta.get("contract_term") or 0),
            "present_type": item_type,
            "item": packb(item_sub),
            "date": int(row.get("created_at") or 0),
            "count": amount,
            "team_id": int(meta.get("team_id") or 0),
            "nation_id": int(meta.get("nation_id") or 0),
        }
    )


def pack_level_info(level: int, level_limit: int, exp_total: int, exp_to_next: int) -> bytes:
    """Serialize level_info / exp_info_pre / exp_info_post sub-struct."""
    lvl = max(1, int(level))
    lvl_start = DEFAULT_LEVEL_NEED_EXP[min(lvl - 1, len(DEFAULT_LEVEL_NEED_EXP) - 1)]
    exp_in_level = max(0, int(exp_total) - lvl_start)
    return packb(
        {
            "level": lvl,
            "level_limit": int(level_limit),
            "exp_total": int(exp_total),
            "exp_current_level": exp_in_level,
            "exp_to_next_level": int(exp_to_next),
            "parameters": "",
        }
    )


def pack_myclub_item(row: dict[str, Any]) -> bytes:
    """Serialize one myclub_items row matching CMD_GET_MYCLUB_ITEMLIST (0x1419695AB)."""
    return packb(
        {
            "item_type": str(row.get("item_type") or ""),
            "item_variation": str(row.get("item_variation") or "NONE"),
            "item_effect_arg": int(row.get("item_effect_arg") or 0),
            "count": int(row.get("count") or 0),
            "pes_point_price": int(row.get("pes_point_price") or 0),
        }
    )


def pack_myclub_staff(row: dict[str, Any]) -> bytes:
    """Serialize one myclub_staff EXP trainer row matching CMD_GET_MYCLUB_STAFF_LIST (0x1418EF970)."""
    return packb(
        {
            "id": int(row["staff_id"]),
            "base_player_info": packb(
                {
                    "gameplayer_id": int(row["gameplayer_id"]),
                    "gameplayer_level": int(row.get("gameplayer_level") or 1),
                    "registared_position": str(row.get("registered_position") or "CMF"),
                    "position": [str(x) for x in (row.get("position") or [])],
                    "stronger_foot": str(row.get("stronger_foot") or "STRONGER_FOOT_RIGHT"),
                    "overall": int(row.get("overall") or 65),
                    "ability": [int(x) for x in (row.get("ability") or [])],
                    "play_style": str(row.get("play_style") or "PLAY_STYLE_NONE"),
                    "nation_id": int(row.get("nation_id") or 0),
                    "club_team_id": int(row.get("club_team_id") or 0),
                }
            ),
            "base_exp": int(row.get("base_exp") or 1200),
        }
    )


def pack_empty_training_result() -> bytes:
    """Serialize one zero-delta traning_result entry (PES2018.exe 0x1418F6EB0)."""
    return packb(
        {
            "m_offense_decision": 0, "m_trap": 0, "m_dribble": 0,
            "m_short_pass": 0, "m_long_pass": 0, "m_shot": 0,
            "m_place_kicking": 0, "m_ball_spin_control": 0, "m_heading": 0,
            "m_defense_decision": 0, "m_intercept": 0, "m_kick_power": 0,
            "m_speed": 0, "m_agility": 0, "m_body_control": 0,
            "m_body_balance": 0, "m_jump": 0, "m_gk_decision": 0,
            "m_catching": 0, "m_clearances": 0, "m_collapsing": 0,
            "m_deflecting": 0, "m_stamina": 0,
        }
    )
