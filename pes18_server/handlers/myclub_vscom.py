"""PES 2018 myClub Phase 4a handlers: VS COM Match Info, Opponent, Result, Game Bonus & Squad Bonus."""

from __future__ import annotations

import hashlib
import logging
import secrets
import time
from typing import Any

from ..msgpack_codec import packb
from ..myclub_store.constants import DEFAULT_COACH_ADAPTABILITY_RATE
from ..myclub_store.recruit_serializers import pack_owned_agent
from ..myclub_store.serializers import _default_player_concept
from ..myclub_store.vscom import _parse_team_ids, _parse_vscom_scores
from .myclub import _pack_pes_pname
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class MyClubVscomHandlersMixin:
    """myClub Phase 4a VS COM match handlers mixed into CommandDispatcher."""

    def _myclub_vscom_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_MYCLUB_COM_MATCH_INFO": self._cmd_get_myclub_com_match_info,
            "CMD_GET_MYCLUB_VSCOM_OPPONENT": self._cmd_get_myclub_vscom_opponent,
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT": self._cmd_set_myclub_vscom_gameresult,
            "CMD_GET_MYCLUB_GAME_BONUS": self._cmd_get_myclub_game_bonus,
            "CMD_GET_MYCLUB_SQUAD_BONUS_TARGET_PLAYERLIST": self._cmd_get_myclub_squad_bonus_target_playerlist,
            "CMD_GET_MYCLUB_COMMENTARY_INFO": self._cmd_get_myclub_commentary_info,
        }

    def _cmd_get_myclub_com_match_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_141A79D70 / dec sub_141A7A343
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        rating = p.rating if p else 400
        st = self.db.ensure_myclub_vscom_state(pid)
        return {
            "match_stats": packb(
                {
                    "division": "D12",
                    "rating": rating,
                    "match_num": int(st["match_num"]),
                    "win_num": int(st["win_num"]),
                    "lose_num": int(st["lose_num"]),
                    "draw_num": int(st["draw_num"]),
                    "contWin_num": int(st["cont_win_num"]),
                    "contWinMax_num": int(st["cont_win_max"]),
                    "goal": int(st["goal"]),
                    "lostGoal": int(st["lost_goal"]),
                }
            )
        }

    def _cmd_get_myclub_vscom_opponent(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_141A90A70 / dec sub_141A91130
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        is_coach = str(req.get("is_coach_mode") or "NO").upper() == "YES"
        is_power = str(req.get("is_team_power_lv") or "NO").upper() == "YES"
        opp = self.db.build_myclub_vscom_opponent(
            pid, is_coach_mode=is_coach, is_team_power_lv=is_power
        )
        member_ids: list[int] = opp["member_ids"]
        p_lvl = int(opp["player_level"])
        members = [
            packb(
                {
                    "gameplayer_id": int(gp_id),
                    "uniform_number": idx,
                    "player_level": p_lvl,
                    "parameters": "",
                }
            )
            for idx, gp_id in enumerate(member_ids, start=1)
        ]
        concept_blob = _default_player_concept()
        concepts = [
            packb({"gameplayer_id": int(gp_id), "concept": concept_blob})
            for gp_id in member_ids
        ]
        coach_id = int(opp["coach_id"])
        cpu_pid = int(opp["cpu_pid"])
        team_name = str(opp["team_name"])
        session.extra["vscom_match_active"] = True
        session.extra["vscom_match_token"] = f"vscom:{pid}:{int(time.time() * 1000)}:{secrets.token_hex(4)}"
        return {
            "side": str(opp["side"]),
            "cpu_level": str(opp["cpu_level"]),
            "team_name": team_name,
            "team_name_short": str(opp["team_name_short"]),
            "base_team_id": int(opp["base_team_id"]),
            "team_data": packb(
                {
                    "squad_id": 1,
                    "name": team_name,
                    "member_list": members,
                    "member_num": len(members),
                    "is_entry_compe": "NO",
                    "coach_id_list": [coach_id, 0, 0],
                    "coach_unique_id_list": [1, 0, 0],
                    "gameplan_data_size": 0,
                    "gameplan_data": "",
                }
            ),
            "pes_pname": _pack_pes_pname(team_name, cpu_pid),
            "pid": cpu_pid,
            "gameplan_data_size": 0,
            "gameplan_data": "",
            "coach_adaptability_rate": [DEFAULT_COACH_ADAPTABILITY_RATE, 0, 0],
            "concept_data": concepts,
            "team_name_commentary_id": 0,
        }

    def _cmd_set_myclub_vscom_gameresult(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_1418CC8D0 / dec sub_1418CE590
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        name = p.name if p else ""
        rating = p.rating if p else 400
        reason = str(req.get("gameend_reason") or "NORMAL_END")
        is_interrupt = str(req.get("is_interrupt") or "NO").upper() == "YES"
        past_pid = int(req.get("past_game_played_pid") or 0)
        winner_side = str(req.get("winner_side") or "WINNER_NONE").strip().upper()
        h_score, a_score = _parse_vscom_scores(req)
        t_home, t_away = _parse_team_ids(req.get("team"))
        played_info = req.get("gameplayer_played_info_list") or []
        played_count = len(played_info) if isinstance(played_info, (list, tuple)) else 0
        vscom_active = bool(session.extra.get("vscom_match_active"))
        cont_win = p.cont_win_num if p else 0
        log.info(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT pid=%d reason=%s winner=%s interrupt=%s past_pid=%d teams=%d/%d score=%d-%d played=%d active=%s",
            pid, reason, winner_side, is_interrupt, past_pid, t_home, t_away, h_score, a_score, played_count, vscom_active,
        )
        # PES2018.exe sub_140E63590 sends CMD_SET_MYCLUB_VSCOM_GAMERESULT on login with
        # winner=WINNER_NONE, score=0-0, played=0, past_pid=0; completed matches send
        # past_pid=<user_pid> & played>=11 (interrupt=YES only on mid-match disconnect flush).
        has_real_match = (
            winner_side in ("WINNER_HOME", "WINNER_AWAY")
            or h_score > 0
            or a_score > 0
            or played_count > 0
            or vscom_active
        )
        if not is_interrupt and has_real_match:
            tok = str(session.extra.get("vscom_match_token") or f"vscom:{pid}:direct")
            fp_src = repr((
                winner_side,
                req.get("team"),
                req.get("score"),
                req.get("goal_player_list"),
                req.get("assist_player_list"),
                req.get("gameplayer_played_info_list"),
            )).encode("utf-8")
            match_key = f"{tok}:{hashlib.sha1(fp_src).hexdigest()[:16]}"
            session.extra["vscom_match_active"] = False
            res = self.db.record_myclub_vscom_result(pid, req, match_key=match_key)
            cont_win = int(res.get("cont_win_num") or 0)
            log.info(
                "myClub VS COM result pid=%d res=%s lvl=%s->%s gain_gp=%d dup=%s",
                pid, res["game_res"], res["old_cpu_level"], res["new_cpu_level"], res["gain_gp"], res.get("deduplicated", False),
            )
        return {
            "player_data": packb(
                {
                    "pid": pid,
                    "pes_pname": _pack_pes_pname(name, pid),
                    "rating_type": "RATING",
                    "rating": rating,
                    "oldrating": rating,
                    "rating_boost_type": "NONE",
                    "rating_boost_rate": 100,
                    "rating_compe": rating,
                    "team_id": 0,
                    "side": "HOME",
                    "contWin_num": cont_win,
                    "is_first": "NO",
                }
            ),
            "gameend_reason": reason,
        }

    def _cmd_get_myclub_game_bonus(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_1419D0020 / dec sub_1419D0590
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        b = self.db.claim_myclub_game_bonus(pid)
        gp_bonus_packed = [
            packb({"bonus_kind": str(x["bonus_kind"]), "bonus_rate": int(x["bonus_rate"])})
            for x in b["gp_bonus_list"]
        ]
        agent_packed = pack_owned_agent(b["scout"], b["scout_rate_table"], b["scout_rate_counts"])
        return {
            "gain_gp": int(b["gain_gp"]),
            "gp": int(b["gp"]),
            "agent": agent_packed,
            "special_match_bonus_list": [],
            "squad_bonus_item_list": [],
            "gp_bonus_list": gp_bonus_packed,
            "gp_bonus_list_num": len(gp_bonus_packed),
            "gp_bonus_elected_myplayer_num": 0,
            "base_gp": int(b["base_gp"]),
            "game_res": str(b["game_res"]),
            "match_num": int(b["match_num"]),
            "new_cpu_level": str(b["new_cpu_level"]),
            "old_cpu_level": str(b["old_cpu_level"]),
            "is_first_win": str(b["is_first_win"]),
            "is_cpu_match_ss_trophy": str(b["is_cpu_match_ss_trophy"]),
        }

    def _cmd_get_myclub_squad_bonus_target_playerlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_14199EB10 / dec sub_14199F050
        compe_id = int(req.get("compe_id") or 0)
        ids, need_num = self.db.get_myclub_squad_bonus_targets(compe_id)
        return {
            "gameplayer_id_list": ids,
            "gameplayer_id_list_num": len(ids),
            "need_player_num": need_num,
        }

    def _cmd_get_myclub_commentary_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141993440 / OnResponse sub_140E9FCC0
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        st = self.db.ensure_myclub_vscom_state(pid)
        return {
            "team_spirit_prematch": int(req.get("team_spirit") or 70),
            "team_power_level_prematch": int(req.get("team_power_level") or 1),
            "total_match_num": int(st["match_num"]),
            "cont_win_num": int(st["cont_win_num"]),
            "cont_win_max": int(st["cont_win_max"]),
            "coach_match_num": int(st["match_num"]),
            "is_coach_norma_clear": "NO",
            "coach_extended": "NO",
            "gameplayer_extended_list": [],
            "is_compe_winner": "NO",
            "division_num": [0] * 13,
            "division_stats": [],
            "get_player_result": [],
        }
