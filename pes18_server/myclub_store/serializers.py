"""MessagePack payload serializers for PES 2018 myClub players, coaches, and squads."""

from __future__ import annotations

from typing import Any

from ..msgpack_codec import packb
from .constants import DEFAULT_COACH_ADAPTABILITY_RATE, DEFAULT_LEVEL_NEED_EXP


def _default_player_concept() -> bytes:
    return packb(
        {
            "transition_counter": 80,
            "transition_possession": 80,
            "build_up_long": 80,
            "build_up_short": 80,
            "attacking_area_side": 80,
            "attacking_area_center": 80,
            "mobility_fix": 80,
            "mobility_float": 80,
            "defence_type_forecheck": 80,
            "defence_type_retreat": 80,
            "press_rule_net_defence": 80,
            "press_rule_seal_off": 80,
            "first_df_aggressive": 80,
            "first_df_safety": 80,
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
    lvl = max(1, int(row["level"]))
    lvl_lim = max(lvl, int(row["level_limit"]))
    exp_total = int(row["exp_total"])
    next_idx = min(lvl, len(DEFAULT_LEVEL_NEED_EXP) - 1)
    exp_to_next = max(0, DEFAULT_LEVEL_NEED_EXP[next_idx] - exp_total)
    return packb(
        {
            "gameplayer_id": int(row["gameplayer_id"]),
            "games": int(row["games"]),
            "goal": int(row["goals"]),
            "assist": int(row["assists"]),
            "injury": packb(
                {"part": 0, "symptom": 0, "level": 0, "level_no_self_conscious": 0, "mcount_left": 0}
            ),
            "tiredness": int(row["tiredness"]),
            "contract_term": int(row["contract_term"]),
            "gameplayer_cost": 10,
            "rating": 65,
            "concept": _default_player_concept(),
            "is_rental": "NO",
            "sell_gp": 200,
            "contract_gp": 400,
            "contract_pes_point": 10,
            "uniform_number": int(row["uniform_number"]),
            "player_level_need_exp": list(DEFAULT_LEVEL_NEED_EXP),
            "level_info": packb(
                {
                    "level": lvl,
                    "level_limit": lvl_lim,
                    "exp_total": exp_total,
                    "exp_current_level": exp_total,
                    "exp_to_next_level": exp_to_next,
                    "parameters": "",
                }
            ),
            "is_protected": "YES" if int(row["is_protected"]) else "NO",
            "redcard_info_list": [],
            "default_overall": 65,
        }
    )


def pack_myclub_coach(row: dict[str, Any]) -> bytes:
    """Serialize one myclub_coaches row matching CMD_GET_MYCLUB_COACHLIST (0x14199C03B)."""
    concept = _default_coach_concept()
    return packb(
        {
            "coach_unique_id": int(row["coach_unique_id"]),
            "coach_id": int(row["coach_id"]),
            "contract_term": int(row["contract_term"]),
            "offensive_main_concept": concept,
            "defensive_main_concept": concept,
            "formation_data": "",
            "overall": 75,
            "management": int(row["management"]),
            "adaptability": int(row["adaptability"]),
            "adaptability_rate": DEFAULT_COACH_ADAPTABILITY_RATE,
            "sell_gp": 1000,
            "contract_gp": 1500,
            "contract_pes_point": 40,
            "current_point_division": 0,
            "current_point_sim": 0,
            "current_point_vscom": 0,
            "is_use_variable_formation": "NO",
            "is_coach_texture_use": "NO",
        }
    )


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
    gp_data = str(squad_row.get("gameplan_data") or "")
    return packb(
        {
            "squad_id": int(squad_row["squad_id"]),
            "name": str(squad_row["name"]),
            "member_list": members,
            "member_num": len(members),
            "is_entry_compe": "NO",
            "coach_id_list": [coach_id, 0, 0],
            "coach_unique_id_list": [coach_uid, 0, 0],
            "gameplan_data_size": len(gp_data),
            "gameplan_data": gp_data,
        }
    )


def pack_myclub_present(row: dict[str, Any]) -> bytes:
    """Serialize one myclub_inbox row matching CMD_GET_MYCLUB_PRESENTLIST (0x1418F1F5B)."""
    item_type = str(row.get("item_type") or "GP").upper()
    amount = int(row.get("amount") or 0)
    title = str(row.get("title") or "Gift")
    return packb(
        {
            "present_id": int(row["present_id"]),
            "name": f"{amount:,} {item_type}" if amount > 0 else title,
            "title": title,
            "body": f"Reward: {amount:,} {item_type}",
            "entity_id": 0,
            "grade": 0,
            "skill": "",
            "player_level": 0,
            "contract_term": 0,
            "present_type": item_type,
            "item": packb(
                {
                    "item_type": "",
                    "item_variation": "",
                    "item_effect_arg": 0,
                    "count": 0,
                    "pes_point_price": 0,
                }
            ),
            "date": int(row.get("created_at") or 0),
            "count": amount,
            "team_id": 0,
            "nation_id": 0,
        }
    )
