"""PES 2018 myClub main menu, divisions, squad selection, bonuses, and feed handlers."""

from __future__ import annotations

from typing import Any

from ..msgpack_codec import packb
from ..myclub_store.serializers import pack_myclub_item, pack_myclub_present, raw_gameplan_byte_size
from .myclub_divisions import pack_myclub_division_state
from .session import ClientSession


def _pack_myclub_division_entry(rating: int) -> bytes:
    return packb(
        {
            "division": "D12",
            "demotion_point": 0,
            "promotion_point": 3,
            "doublerank_promotion_point": 9,
            "other_match_num": 10,
            "match_record": packb(
                {
                    "win_count": 0,
                    "draw_count": 0,
                    "lose_count": 0,
                    "win_s_max": 0,
                    "rating": rating,
                }
            ),
            "match_history_list": [],
        }
    )


def _pack_empty_present() -> bytes:
    return packb(
        {
            "present_id": 0,
            "name": "",
            "title": "",
            "body": "",
            "entity_id": 0,
            "grade": 0,
            "skill": "",
            "player_level": 0,
            "contract_term": 0,
            "present_type": "NONE",
            "item": packb(
                {
                    "item_type": "",
                    "item_variation": "",
                    "item_effect_arg": 0,
                    "count": 0,
                    "pes_point_price": 0,
                }
            ),
            "date": 0,
            "count": 0,
            "team_id": 0,
            "nation_id": 0,
        }
    )


class MyClubMenuHandlersMixin:
    """myClub Main Menu, Division Info, Squad Gameplan, and Bonus handlers.

    Expects on `self` (provided by CommandDispatcher / Database):
      - `self.db`: Database (with MyClubStoreMixin)
      - `self._resolve_session_player(session, req)` (from PlayerHandlersMixin)
    """

    def _myclub_menu_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_MYCLUB_SQUAD_GAMEPLAN": self._cmd_get_myclub_squad_gameplan,
            "CMD_SET_MYCLUB_MAIN_SQUAD": self._cmd_set_myclub_main_squad,
            "CMD_SET_MYCLUB_CLOUD_SQUAD": self._cmd_set_myclub_cloud_squad,
            "CMD_GET_MYCLUB_ITEMLIST": self._cmd_get_myclub_itemlist,
            "CMD_GET_MYCLUB_DIVISION_INFO": self._cmd_get_myclub_division_info,
            "CMD_FINISH_MYCLUB_SEASON": self._cmd_finish_myclub_season,
            "CMD_GET_MYCLUB_LOGIN_BONUS": self._cmd_get_myclub_login_bonus,
            "CMD_GET_MYCLUB_CLOUDMATCH_BONUS": self._cmd_get_myclub_cloudmatch_bonus,
            "CMD_GET_MYCLUB_MAINMENU_INFO": self._cmd_get_myclub_mainmenu_info,
            "CMD_GET_MYCLUB_EVENT_FEED": self._cmd_get_myclub_event_feed,
        }

    def _cmd_get_myclub_squad_gameplan(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14192FFAC..0x141930010
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        squad_id = int(req.get("squad_id") or 0)
        gp_data = self.db.get_myclub_squad_gameplan(pid, squad_id)
        return {"gameplan_data_size": raw_gameplan_byte_size(gp_data), "gameplan_data": gp_data}

    def _cmd_set_myclub_main_squad(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe ctor 0x14199A239 (empty response)
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        squad_id = int(req.get("squad_id") or 0)
        if pid > 0 and squad_id > 0:
            self.db.set_myclub_main_squad(pid, squad_id)
        return {}

    def _cmd_set_myclub_cloud_squad(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe ctor 0x141990809 (empty response)
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        squad_id = int(req.get("cloud_squad_id") or 0)
        if pid > 0 and squad_id > 0:
            self.db.set_myclub_cloud_squad(pid, squad_id)
        return {}

    def _cmd_get_myclub_itemlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419695AB..0x141969B36
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        rows = self.db.list_myclub_items(pid) if pid > 0 else []
        packed = [pack_myclub_item(r) for r in rows]
        return {"item_list": packed, "item_list_num": len(packed)}

    def _cmd_get_myclub_division_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141A7E1FB..0x141A7F089:
        # division_info is a 2-element array [Divisions (Online 1v1), Divisions (SIM)]
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        if pid <= 0:
            entry = _pack_myclub_division_entry(400)
            return {"division_info": [entry, entry]}
        online_st = self.db.get_or_create_myclub_division(pid, is_coach=False)
        online_m = self.db.get_myclub_division_matches(pid, False, int(online_st["season_no"]))
        sim_st = self.db.get_or_create_myclub_division(pid, is_coach=True)
        sim_m = self.db.get_myclub_division_matches(pid, True, int(sim_st["season_no"]))
        return {
            "division_info": [
                pack_myclub_division_state(online_st, online_m),
                pack_myclub_division_state(sim_st, sim_m),
            ]
        }

    def _cmd_finish_myclub_season(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe 0x14259F0A8 (req is_coach; resp player_extend_ticket_num)
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        is_coach = str(req.get("is_coach") or "NO").strip().upper() in ("YES", "1", "TRUE")
        if pid <= 0:
            return {"player_extend_ticket_num": 0}
        res = self.db.finish_myclub_division_season(pid, is_coach=is_coach)
        return {"player_extend_ticket_num": int(res["player_extend_ticket_num"])}

    def _cmd_get_myclub_login_bonus(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14196F2AB..0x141970283 (0x14256B500..0x14256B970)
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        if pid <= 0:
            return {"login_bonus_list": [], "login_bonus_list_num": 0, "today_bonus_number": 0, "is_bonus": "NO"}
        res = self.db.claim_myclub_daily_login_bonus(pid)
        packed = [pack_myclub_present(it) for it in res["items"]]
        return {
            "login_bonus_list": packed,
            "login_bonus_list_num": len(packed),
            "today_bonus_number": int(res["today_bonus_number"]),
            "is_bonus": "YES" if res["is_bonus"] else "NO",
        }

    def _cmd_get_myclub_cloudmatch_bonus(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141989BA1..0x14198C30C (0x1425708B0)
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        res = self.db.claim_myclub_cloudmatch_bonus(pid) if pid > 0 else {"match_num": 0, "win_num": 0, "lose_num": 0, "draw_num": 0, "bonus_present": None}
        pres = res.get("bonus_present")
        return {
            "cloud_bonus": pack_myclub_present(pres) if pres else _pack_empty_present(),
            "match_num": int(res["match_num"]),
            "win_num": int(res["win_num"]),
            "lose_num": int(res["lose_num"]),
            "draw_num": int(res["draw_num"]),
            "match_list": [],
            "match_list_num": 0,
        }

    def _cmd_get_myclub_mainmenu_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419CC251..0x1419CD95E & OnResponse sub_140EB5020:
        # Note Konami bug at sub_140EB5020: is_free_enable, is_pesleague_enable, and is_coop_enable
        # all write to the SAME byte [v86+76] (Friendly Match lock), so all three must be "YES".
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        inbox = self.db.list_myclub_inbox(pid, unclaimed_only=True) if pid > 0 else []
        ex_vs, ex_vs_nc = self.db.get_myclub_compev_menu_flags(pid, "EVENT_COM_COMPE") if pid > 0 else ("NO", "NO")
        ex_on, ex_on_nc = self.db.get_myclub_compev_menu_flags(pid, "EVENT_COMPE") if pid > 0 else ("NO", "NO")
        myclub_compes = self.db.list_competitions("NOW_PLAY", compe_mode="MYCLUB")
        has_compe = "YES" if myclub_compes else "NO"
        vs_st = self.db.ensure_myclub_vscom_state(pid) if pid > 0 else {}
        rank_on, tot_on, rank_sim, tot_sim = self.db.get_myclub_rank_summary(pid) if pid > 0 else (1, 1, 1, 1)
        wdl_rows, com_rows = self.db.get_myclub_recent_wdl(pid, limit=5) if pid > 0 else ([], [])
        ach_sum = (
            self.db.get_myclub_achievement_summary(pid)
            if pid > 0
            else {"achievement_num": 0, "achievement_total_num": 0, "achievement_notice_kind": "NONE"}
        )
        packed_wdl = [packb({"team_id": int(w["team_id"]), "game_result": str(w["game_result"])}) for w in wdl_rows]
        packed_com = [
            packb({
                "team_id": int(c["team_id"]),
                "com_level": str(c["com_level"]),
                "oppo_level": int(c["oppo_level"]),
                "game_result": str(c["game_result"]),
            })
            for c in com_rows
        ]
        return {
            "com_countWin_num": int(vs_st.get("cont_win_num") or 0),
            "com_match_num": int(vs_st.get("match_num") or 0),
            "cpu_level": str(vs_st.get("cpu_level") or "NORMAL"),
            "oppo_level": 1 if int(vs_st.get("match_num") or 0) > 0 else 0,
            "com_result_list_num": len(packed_com),
            "com_result_list": packed_com,
            "rank": rank_on,
            "rank_total_num": tot_on,
            "rank_coach": rank_sim,
            "rank_coach_total_num": tot_sim,
            "present_num": len(inbox),
            "scount_num": self.db.count_myclub_owned_scouts(pid) if pid > 0 else 0,
            "resume_match": "NO",
            "exist_compe": has_compe,
            "exist_compe_joinnable": has_compe,
            "exist_vscom_challenge": ex_vs,
            "exist_vscom_challenge_not_cleared": ex_vs_nc,
            "exist_online_challenge": ex_on,
            "exist_online_challenge_not_cleared": ex_on_nc,
            "is_free_enable": "YES",
            "is_coop_enable": "YES",
            "is_pesleague_enable": "YES",
            "game_result_wdl": packed_wdl,
            "is_auction_state_changed": "NO",
            "achievement_info": packb(ach_sum),
        }

    def _cmd_get_myclub_event_feed(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141956C8E..0x141957C13 (0x142566300..0x142566768)
        items = self.db.list_myclub_event_feed()
        packed = [
            packb(
                {
                    "kind": str(ev["kind"]),
                    "announce_id": int(ev["announce_id"]),
                    "begin_date": int(ev["begin_date"]),
                    "end_date": int(ev["end_date"]),
                    "match_num": int(ev["match_num"]),
                    "text": str(ev["text"]),
                    "category": str(ev["category"]),
                }
            )
            for ev in items
        ]
        return {"news_info": packed, "news_user": []}
