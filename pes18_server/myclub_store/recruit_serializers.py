"""IDA-verified MessagePack serializers for PES 2018 myClub Phase 3 (Agents, Managers, Loans, Auctions)."""

from __future__ import annotations

from typing import Any

from ..msgpack_codec import packb
from .serializers import _default_coach_concept, pack_myclub_player


def pack_agent_rate(rate_table: list[int], rate_player_num: list[int]) -> bytes:
    """Serialize nested rate struct (5-element [White, Bronze, Silver, Gold, Black])."""
    return packb(
        {
            "rate_table": [int(x) for x in rate_table[:5]],
            "rate_player_num": [int(x) for x in rate_player_num[:5]],
        }
    )


def pack_market_agent(agent: dict[str, Any], rate_table: list[int], rate_player_num: list[int], use_count: int = 0) -> bytes:
    """Serialize one market_agent_list entry (PES2018.exe sub_1418E13C0)."""
    name = str(agent.get("name") or "")
    return packb(
        {
            "agent_id": int(agent["agent_id"]),
            "name": name,
            "name_jp": name,
            "skill": str(agent.get("skill") or "SPECIAL"),
            "grade": int(agent.get("grade") or 5),
            "pes_point": int(agent.get("pes_point") or 250),
            "gp": int(agent.get("gp") or 10000),
            "rate": pack_agent_rate(rate_table, rate_player_num),
            "type": str(agent.get("type") or "SPECIAL"),
            "target_level": int(agent.get("target_level") or 30),
            "limit_count": int(agent.get("limit_count") or 0),
            "use_count": int(use_count),
            "bgm_id": int(agent.get("bgm_id") or 0),
        }
    )


def pack_owned_agent(row: dict[str, Any], rate_table: list[int], rate_player_num: list[int]) -> bytes:
    """Serialize one agent_list entry (PES2018.exe sub_1419844F0 / sub_14191B300)."""
    name = str(row.get("name") or "")
    return packb(
        {
            "agent_id": int(row["agent_id"]),
            "name": name,
            "name_jp": name,
            "skill": str(row.get("skill") or "SPECIAL"),
            "grade": int(row.get("grade") or 3),
            "count": int(row.get("count") or 1),
            "type": str(row.get("agent_type") or row.get("type") or "SCOUT"),
            "rate": pack_agent_rate(rate_table, rate_player_num),
            "target_level": int(row.get("target_level") or 1),
            "team_id": int(row.get("team_id") or 0),
            "nation_id": int(row.get("nation_id") or 0),
            "sell_gp": int(row.get("sell_gp") or 0),
            "bgm_id": int(row.get("bgm_id") or 0),
        }
    )


def pack_procurable_player(gameplayer_id: int, level_limit: int = 30) -> bytes:
    """Serialize one procurable gameplayer_list entry (PES2018.exe sub_141A82161 / sub_141A83A70)."""
    return packb({"gameplayer_id": int(gameplayer_id), "level_limit": int(level_limit)})


def pack_market_coach(entry: dict[str, Any], is_locked: bool = False) -> bytes:
    """Serialize one market_coach_list entry (PES2018.exe sub_141A7FC30 / sub_140DF0450).

    Empty formation_data instructs PES2018.exe to load the manager's real formation/tactics
    directly from local Coach.bin (verified at sub_140DF0450 -> sub_1412690B0).
    """
    concept = _default_coach_concept()
    return packb(
        {
            "coach_id": int(entry["coach_id"]),
            "gp": int(entry.get("gp") or 10000),
            "pes_point": int(entry.get("pes_point") or 250),
            "overall": int(entry.get("overall") or 75),
            "offensive_main_concept": concept,
            "defensive_main_concept": concept,
            "formation_data": "",
            "is_locked": "YES" if is_locked else "NO",
            "management": int(entry.get("management") or 500),
            "adaptability": int(entry.get("adaptability") or 75),
            "adaptability_rate": 100000,
            "is_use_variable_formation": "NO",
        }
    )


def pack_rental_player_entry(
    player_row: dict[str, Any],
    gp: int,
    pes_point: int,
    open_date: int,
    close_date: int,
) -> bytes:
    """Serialize one rental_gameplayer_list entry (PES2018.exe sub_141A89950 / sub_141A8C190)."""
    rental_row = dict(player_row)
    packed_player = pack_myclub_player(rental_row)
    return packb(
        {
            "gameplayer": packed_player,
            "gp": int(gp),
            "pes_point": int(pes_point),
            "open_date": int(open_date),
            "close_date": int(close_date),
        }
    )


def pack_auction_info(item: dict[str, Any]) -> bytes:
    """Serialize one auction_info_list / auction_report_list entry (PES2018.exe sub_141922460 / sub_140DE9170).

    NOTE: Exact Konami typo `is_highest_bider` (single 'd') verified in PES2018.exe 0x141922460!
    """
    return packb(
        {
            "product_id": int(item["product_id"]),
            "scout_id": int(item["scout_id"]),
            "grade": int(item["grade"]),
            "agent_skill": str(item["agent_skill"]),
            "agent_skill_team": int(item.get("agent_skill_team") or 0),
            "agent_skill_nation": int(item.get("agent_skill_nation") or 0),
            "price_now": int(item["price_now"]),
            "bid_num": int(item["bid_num"]),
            "time_limit": int(item["time_limit"]),
            "finalround_end_time": int(item["finalround_end_time"]),
            "auction_state": str(item["auction_state"]),
            "is_bid_user_max": "YES" if item.get("is_bid_user_max") else "NO",
            "update_time": int(item["update_time"]),
            "is_highest_bider": "YES" if item.get("is_highest_bidder") else "NO",
            "is_register_watchlist": "YES" if item.get("is_register_watchlist") else "NO",
            "is_bid": "YES" if item.get("is_bid") else "NO",
        }
    )


def pack_auction_scout_detail(detail: dict[str, Any]) -> bytes:
    """Serialize auction_scout_detail (PES2018.exe sub_141925E70 / sub_140DE8FF0).

    NOTE: Uses `is_highest_bidder` (double 'd'), unlike auction_info_list!
    """
    return packb(
        {
            "product_id": int(detail["product_id"]),
            "scout_id": int(detail["scout_id"]),
            "grade": int(detail["grade"]),
            "agent_skill": str(detail["agent_skill"]),
            "agent_skill_team": int(detail.get("agent_skill_team") or 0),
            "agent_skill_nation": int(detail.get("agent_skill_nation") or 0),
            "price_now": int(detail["price_now"]),
            "price_start": int(detail["price_start"]),
            "bid_num": int(detail["bid_num"]),
            "auction_state": str(detail["auction_state"]),
            "auction_start_time": int(detail["auction_start_time"]),
            "auction_end_time": int(detail["auction_end_time"]),
            "finalround_end_time": int(detail["finalround_end_time"]),
            "is_bid": "YES" if detail.get("is_bid") else "NO",
            "is_highest_bidder": "YES" if detail.get("is_highest_bidder") else "NO",
            "is_bid_user_max": "YES" if detail.get("is_bid_user_max") else "NO",
            "is_reservation": "YES" if detail.get("is_reservation") else "NO",
            "second_price": int(detail.get("second_price") or 0),
            "third_price": int(detail.get("third_price") or 0),
            "my_price": int(detail.get("my_price") or 0),
            "reservation_price": int(detail.get("reservation_price") or 0),
        }
    )


def pack_auction_watch_update(detail: dict[str, Any]) -> bytes:
    """Serialize update_auction_scout_detail (PES2018.exe sub_141937CB0)."""
    return packb(
        {
            "auction_agent_id": int(detail["product_id"]),
            "price_now": int(detail["price_now"]),
            "bid_num": int(detail["bid_num"]),
            "auction_state": str(detail["auction_state"]),
            "is_finished": "YES" if detail.get("is_finished") else "NO",
            "successful_bid_pid": int(detail.get("successful_bid_pid") or 0),
            "is_bid_user_max": "YES" if detail.get("is_bid_user_max") else "NO",
            "second_price": int(detail.get("second_price") or 0),
            "third_price": int(detail.get("third_price") or 0),
            "my_price": int(detail.get("my_price") or 0),
            "reservation_price": int(detail.get("reservation_price") or 0),
        }
    )


def pack_auction_wish_item(row: dict[str, Any]) -> bytes:
    """Serialize one wish_info_list entry (PES2018.exe sub_1419B52F0)."""
    return packb(
        {
            "wishlist_id": int(row["wishlist_id"]),
            "skill": str(row["skill"]),
            "grade": int(row["grade"]),
            "team_id": int(row.get("team_id") or 0),
            "nation_id": int(row.get("nation_id") or 0),
            "is_exhibited": "YES" if row.get("is_exhibited") else "NO",
        }
    )


def pack_auction_price_rank_item(row: dict[str, Any]) -> bytes:
    """Serialize one auction_price_ranking entry (PES2018.exe sub_1418EDEA0)."""
    return packb(
        {
            "product_id": int(row["product_id"]),
            "rank": int(row["rank"]),
            "scout_id": int(row["scout_id"]),
            "grade": int(row["grade"]),
            "skill": str(row["skill"]),
            "team_id": int(row.get("team_id") or 0),
            "nation_id": int(row.get("nation_id") or 0),
            "price": int(row["price"]),
            "end_time": int(row["end_time"]),
        }
    )
