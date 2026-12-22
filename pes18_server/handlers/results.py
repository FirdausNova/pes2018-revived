"""Post-match verdict building, score/foul telemetry, and match history handlers."""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb
from ..team_data import get_team_info
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class ResultsHandlersMixin:
    """In-match score/foul tracking, post-match verdicts, and match history queries.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database)
      - From RoomHandlersMixin:
        - `_push_to_pid(pid, msgid, body)`
    Helpers consumed by MatchHandlersMixin:
      - `_build_verdict(rm)`
    """

    def _build_verdict(self, rm: Any) -> dict[str, Any]:
        # Verified push schema in PES2018.exe sub_141A6B050 (CMD_WATCH_GAMEADDPOINT)
        home_goals = sum(1 for _, s in rm.goals if s == "HOME")
        away_goals = sum(1 for _, s in rm.goals if s == "AWAY")
        pk_home = sum(1 for _, s in rm.pk_goals if s == "HOME")
        pk_away = sum(1 for _, s in rm.pk_goals if s == "AWAY")
        if home_goals == away_goals and rm.pk_goals:
            winner_side = "WINNER_HOME" if pk_home > pk_away else ("WINNER_AWAY" if pk_away > pk_home else "WINNER_NONE")
        else:
            winner_side = (
                "WINNER_HOME" if home_goals > away_goals else ("WINNER_AWAY" if away_goals > home_goals else "WINNER_NONE")
            )
        participants = rm.active_participants()
        home_pid = next((m for m in participants if rm.side_for_player(m) == "HOME"), rm.owner_pid)
        away_pid = next((m for m in participants if rm.side_for_player(m) == "AWAY" and m != home_pid), 0)
        elo_stats: dict[int, dict[str, Any]] = {}
        if home_pid and away_pid:
            match_id = str(100000 + rm.room_id * 100 + rm.game_no)
            matching_type = str(getattr(rm, "matching_type", "") or "")
            is_division_match = bool(rm.is_quick_match and matching_type == "OC_RANK")
            is_myclub_div = bool(rm.is_quick_match and matching_type in ("MYCLUB_RANK", "MYCLUB_RANK_SIM"))
            is_compe_match = bool(rm.is_quick_match and matching_type in ("COMPE", "MYCLUB_COMPE"))
            is_pesleague_match = bool(rm.is_quick_match and matching_type == "PES_LEAGUE")
            match_category = (
                "RANK_MATCH"
                if (is_division_match or is_myclub_div or is_compe_match or is_pesleague_match)
                else ("QUICK_MATCH" if rm.is_quick_match else ("TEAM_FREE_MATCH" if rm.is_multi_lobby else "FREE_MATCH_1VS1"))
            )
            home_team_id = int(rm.teams.get(home_pid, 0))
            away_team_id = int(rm.teams.get(away_pid, 0))
            elo_stats = self.db.record_match_result(
                match_id=match_id,
                room_id=rm.room_id,
                home_pid=home_pid,
                away_pid=away_pid,
                home_team_id=home_team_id,
                away_team_id=away_team_id,
                home_score=home_goals,
                away_score=away_goals,
                home_pk=pk_home,
                away_pk=pk_away,
                winner_side=winner_side,
                gameend_reason="NORMAL_END",
                match_category=match_category,
            )
            self._dispatch_mode_outcomes(
                matching_type=matching_type, is_quick=bool(rm.is_quick_match),
                home_pid=home_pid, away_pid=away_pid, home_goals=home_goals, away_goals=away_goals,
                pk_home=pk_home, pk_away=pk_away, winner_side=winner_side,
                home_team_id=home_team_id, away_team_id=away_team_id, elo_stats=elo_stats,
            )
        player_list = self._pack_verdict_players(rm, elo_stats)
        return {
            "player_count": len(player_list),
            "player_list": player_list,
            "winner_side": winner_side,
            "gameend_reason": "NORMAL_END",
        }

    def _dispatch_mode_outcomes(
        self,
        *,
        matching_type: str, is_quick: bool, home_pid: int, away_pid: int,
        home_goals: int, away_goals: int, pk_home: int, pk_away: int, winner_side: str,
        home_team_id: int, away_team_id: int, elo_stats: dict[int, dict[str, Any]],
    ) -> None:
        if not is_quick:
            return
        if matching_type in ("COMPE", "MYCLUB_COMPE"):
            self._record_compe_outcome(
                home_pid=home_pid, away_pid=away_pid, home_goals=home_goals, away_goals=away_goals,
                pk_home=pk_home, pk_away=pk_away, winner_side=winner_side,
                home_team_id=home_team_id, away_team_id=away_team_id,
            )
        elif matching_type == "PES_LEAGUE":
            self._record_pesleague_outcome(
                home_pid=home_pid, away_pid=away_pid, home_goals=home_goals, away_goals=away_goals
            )
        elif matching_type in ("MYCLUB_RANK", "MYCLUB_RANK_SIM"):
            self._record_myclub_division_outcome(
                home_pid=home_pid, away_pid=away_pid, is_coach=(matching_type == "MYCLUB_RANK_SIM"),
                home_goals=home_goals, away_goals=away_goals, winner_side=winner_side,
                home_team_id=home_team_id, away_team_id=away_team_id,
            )
        elif matching_type == "OC_RANK":
            self._record_division_outcome(
                home_pid=home_pid, away_pid=away_pid, home_goals=home_goals, away_goals=away_goals,
                winner_side=winner_side, home_team_id=home_team_id, away_team_id=away_team_id,
                elo_stats=elo_stats,
            )

    def _record_compe_outcome(
        self,
        *,
        home_pid: int,
        away_pid: int,
        home_goals: int,
        away_goals: int,
        pk_home: int,
        pk_away: int,
        winner_side: str,
        home_team_id: int,
        away_team_id: int,
    ) -> None:
        home_cid = self.db.get_player_competition_id(home_pid)
        away_cid = self.db.get_player_competition_id(away_pid)
        if home_cid <= 0 or home_cid != away_cid:
            return
        if self.db.is_competition_in_playoff(home_cid):
            self.on_playoff_match_completed(
                compe_id=home_cid,
                home_pid=home_pid,
                away_pid=away_pid,
                home_score=home_goals,
                away_score=away_goals,
                home_pk=pk_home,
                away_pk=pk_away,
                winner_side=winner_side,
            )
            return
        self.db.record_competition_match(
            compe_id=home_cid,
            home_pid=home_pid,
            away_pid=away_pid,
            home_score=home_goals,
            away_score=away_goals,
            home_pk=pk_home,
            away_pk=pk_away,
            winner_side=winner_side,
            gameend_reason="NORMAL_END",
            home_team_id=home_team_id,
            away_team_id=away_team_id,
        )

    def _record_division_outcome(
        self,
        *,
        home_pid: int,
        away_pid: int,
        home_goals: int,
        away_goals: int,
        winner_side: str,
        home_team_id: int,
        away_team_id: int,
        elo_stats: dict[int, dict[str, Any]],
    ) -> None:
        home_base_pts = get_team_info(home_team_id)[1]
        away_base_pts = get_team_info(away_team_id)[1]
        if winner_side == "WINNER_HOME":
            home_wl, away_wl = "WIN", "LOSE"
            home_div_pts, away_div_pts = home_base_pts, 0
        elif winner_side == "WINNER_AWAY":
            home_wl, away_wl = "LOSE", "WIN"
            home_div_pts, away_div_pts = 0, away_base_pts
        else:
            home_wl, away_wl = "DRAW", "DRAW"
            home_div_pts, away_div_pts = home_base_pts // 3, away_base_pts // 3
        home_name = str(elo_stats.get(home_pid, {}).get("name") or f"Player{home_pid}")
        away_name = str(elo_stats.get(away_pid, {}).get("name") or f"Player{away_pid}")
        self.db.record_division_match(
            pid=home_pid, enemy_name=away_name, enemy_team_id=away_team_id, enemy_side="AWAY",
            home_score=home_goals, away_score=away_goals, win_lose=home_wl, division_point=home_div_pts,
        )
        self.db.record_division_match(
            pid=away_pid, enemy_name=home_name, enemy_team_id=home_team_id, enemy_side="HOME",
            home_score=home_goals, away_score=away_goals, win_lose=away_wl, division_point=away_div_pts,
        )

    def _pack_verdict_players(self, rm: Any, elo_stats: dict[int, dict[str, Any]]) -> list[bytes]:
        player_list: list[bytes] = []
        for m_pid in rm.active_participants():
            st = elo_stats.get(m_pid)
            if st is not None:
                name = str(st["name"])
                old_rating = int(st["old_rating"])
                new_rating = int(st["new_rating"])
                cont_win = int(st["cont_win_num"])
            else:
                p = self.db.get_player_by_pid(m_pid)
                name = p.name if p else f"Player{m_pid}"
                old_rating = int(p.rating) if p else 400
                new_rating = old_rating
                cont_win = int(p.cont_win_num) if p else 0
            side = rm.side_for_player(m_pid)
            pes_pname = packb(
                {
                    "name": name,
                    "xuid_one": "",
                    "psn_user_id": packb({"account_id": m_pid, "online_id": "", "is_valid_cache": "YES"}),
                }
            )
            player_list.append(
                packb(
                    {
                        "pid": m_pid,
                        "pes_pname": pes_pname,
                        "rating_type": "RANKMATCH",
                        "rating": new_rating,
                        "oldrating": old_rating,
                        "rating_boost_type": "NONE",
                        "rating_boost_rate": 0,
                        "rating_compe": 0,
                        "team_id": int(rm.teams.get(m_pid, 0)),
                        "side": side,
                        "contWin_num": cont_win,
                    }
                )
            )
        return player_list

    def _cmd_add_score(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        side = str(req.get("goal_side") or "").upper()
        gtimer = int(req.get("gtimer") or 0)
        rm = (self.db.get_room_for_player(pid) or self.db.get_coop_room_for_player(pid)) if pid else None
        score_str = ""
        if rm is not None and side in ("HOME", "AWAY"):
            is_pk = rm.shootout_gtimer is not None and gtimer >= rm.shootout_gtimer
            bucket = rm.pk_goals if is_pk else rm.goals
            bucket.add((gtimer, side))
            h = sum(1 for _, s in rm.goals if s == "HOME")
            a = sum(1 for _, s in rm.goals if s == "AWAY")
            score_str = f" score={h}-{a}" + (f" pk={len(rm.pk_goals)}" if rm.pk_goals else "")
        log.info(
            "[%s] CMD_ADD_SCORE pid=%s side=%r scorer_pid=%r gtimer=%d%s",
            session.peer,
            pid,
            side,
            req.get("goal_player_pid"),
            gtimer,
            score_str,
        )
        return {}

    def _cmd_add_foul(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        log.info(
            "[%s] CMD_ADD_FOUL pid=%s card_side=%r card_kind=%r injury_side=%r gtimer=%r",
            session.peer,
            session.current_pid,
            req.get("card_side"),
            req.get("card_kind"),
            req.get("injury_side"),
            req.get("gtimer"),
        )
        return {}

    def _cmd_req_gameaddpoint(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        rm = (self.db.get_room_for_player(pid) or self.db.get_coop_room_for_player(pid)) if pid else None
        verdict = (
            rm.verdict_body
            if (rm is not None and rm.verdict_body is not None)
            else (getattr(rm, "abnormal_verdicts", {}).get(pid) if rm is not None else None)
        )
        if verdict is not None:
            self._push_to_pid(pid, "CMD_WATCH_GAMEADDPOINT", verdict)
            log.info("[%s] CMD_REQ_GAMEADDPOINT pid=%d -> re-pushed verdict", session.peer, pid)
        else:
            log.info("[%s] CMD_REQ_GAMEADDPOINT pid=%d (no finished-match verdict)", session.peer, pid)
        return {}

    def _cmd_send_abnormalend(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        reason = str(req.get("reason") or "")
        log.info(
            "[%s] CMD_SEND_ABNORMALEND pid=%s reason=%r error_code=%r",
            session.peer, pid, reason, req.get("error_code"),
        )
        rm = self.db.get_room_for_player(pid) if pid else None
        if rm is not None and getattr(rm, "is_multi_lobby", False):
            self._handle_teamplay_abnormalend(rm, pid, reason)
        return {}

    def _cmd_send_stats_data(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        log.info("[%s] CMD_SEND_STATS_DATA pid=%s match_id=%r", session.peer, session.current_pid, req.get("match_id"))
        return {}

    def _cmd_get_match_analyze(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in PES2018.exe sub_1418DEC20
        return {
            "analyze_data_size": 0,
            "analyze_data_list": [],
        }

    def _cmd_send_match_analyze(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response ctor in PES2018.exe sub_141973140 (expects only msgid, rqid, result)
        return {}

    def _cmd_send_game_result(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        log.info(
            "[%s] CMD_SEND_GAME_RESULT pid=%s reason=%r score=%r-%r phase=%r",
            session.peer,
            session.current_pid,
            req.get("gameend_reason"),
            req.get("home_score"),
            req.get("away_score"),
            req.get("game_phase"),
        )
        return {}

    def _cmd_get_gameresults(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in PES2018.exe sub_14197E810 (flat player fields, not nested pname)
        target_pid = int(req.get("pid") or session.current_pid or 0)
        res_type = str(req.get("game_res_type") or "ALL")
        if target_pid <= 0:
            return {"rlist_num": 0, "rlist": []}
        records = self.db.get_match_history(target_pid, game_res_type=res_type, limit=30)
        rlist: list[bytes] = []
        for m in records:
            has_pk = m.home_score == m.away_score and (m.home_pk > 0 or m.away_pk > 0)
            players = [
                packb(
                    {
                        "pid": pid,
                        "xuid": 0,
                        "xuid_one": "",
                        "psn_user_id": packb(
                            {"account_id": pid, "online_id": "", "is_valid_cache": "YES"}
                        ),
                        "name": pname,
                        "side": side,
                        "is_com": "YES" if pid == 0 else "NO",
                        "cpu_level": "NORMAL",
                        "is_beginner": "NO",
                        "is_follow": "NO",
                        "is_guest": "NO",
                    }
                )
                for pid, pname, side in (
                    (m.home_pid, m.home_name, "HOME"),
                    (m.away_pid, m.away_name, "AWAY"),
                )
            ]
            scores = [
                packb(
                    {
                        "score_1st": m.home_score,
                        "score_2nd": 0,
                        "score_ex1st": 0,
                        "score_ex2nd": 0,
                        "score_pk": m.home_pk if has_pk else 0,
                    }
                ),
                packb(
                    {
                        "score_1st": m.away_score,
                        "score_2nd": 0,
                        "score_ex1st": 0,
                        "score_ex2nd": 0,
                        "score_pk": m.away_pk if has_pk else 0,
                    }
                ),
            ]
            rlist.append(
                packb(
                    {
                        "date": m.played_at,
                        "ex_type": "",
                        "pk_flag": "YES" if has_pk else "NO",
                        "no_match": "NO",
                        "player": players,
                        "team": [m.home_team_id, m.away_team_id],
                        "score": scores,
                        "match_category": m.match_category,
                        "gameend_reason": m.gameend_reason,
                    }
                )
            )
        return {
            "rlist_num": len(rlist),
            "rlist": rlist,
        }
