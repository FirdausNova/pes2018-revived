"""Knockout / Playoff handlers and server pushes for Online Competitions (COMPLG).

Verified PES 2018 protocol schemas (IDA Pro Hex-Rays):
  - CMD_GET_COMPLG_TOURNAMENT        : sub_141A0E4C0, OnResponse sub_140EC3680 / sub_140EC3960
  - CMD_GET_COMPLG_PLAYOFF_RESULTS   : sub_141A02EA0
  - CMD_GET_COMPLG_COMMENDATION_DATA : sub_1419F1CF0
  - CMD_GET_COMPLG_PLAYOFF_MATCH_NTL : sub_1419FDB90, OnResponse sub_140EC0AA0
  - CMD_GET_COMPLG_PLAYOFF_PLAY_OK   : sub_141A00BF0 / sub_141A013E0
  - CMD_WATCH_COMPLG_END_PRE         : sub_1480A4B20  (is_pre_end="YES")
  - CMD_WATCH_COMPLG_MATCH_START_TIME: sub_1480B1450  (is_waiting_time="TRUE", match_start_time)
  - CMD_WATCH_COMPLG_MATCH_START     : sub_1480AB830  (is_match_start="YES", time_limit)
  - CMD_WATCH_COMPLG_END_MATCH       : sub_140EDAC30  (win_pid, end_kind="NORMAL_END", is_pk, is_draw, is_degradeNum="NO")
  - CMD_WATCH_COMPLG_END             : sub_140EDA810  (end_kind=SECOND_ROUND_EXIT|FINAL_ADVANCEMENT|END_PLAYOFF, is_disqualified, my_last_result)
"""

from __future__ import annotations

import logging
from typing import Any

from ..competition_store.playoff import CHAMPION_REWARD_GP, RUNNER_UP_REWARD_GP
from ..msgpack_codec import packb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


def _pack_psn_user_id(pid: int) -> bytes:
    return packb({"account_id": int(pid), "online_id": "", "is_valid_cache": "YES"})


def _pack_npid() -> bytes:
    return packb(
        {
            "handler": packb({"data": "", "term": 0, "dummy": []}),
            "opt": [],
            "reserved": [],
        }
    )


def _pack_score_struct(total: int, pk: int = 0) -> bytes:
    return packb(
        {
            "score_1st": int(total),
            "score_2nd": 0,
            "score_ex1st": 0,
            "score_ex2nd": 0,
            "score_pk": int(pk),
        }
    )


def _pack_playoff_player(slot: dict[str, Any]) -> bytes:
    pid = int(slot.get("pid") or 0)
    return packb(
        {
            "name": str(slot.get("name") or slot.get("player_name") or f"Player{pid}"),
            "pid": pid,
            "npid": _pack_npid(),
            "xuid": 0,
            "xuid_one": "",
            "psn_user_id": _pack_psn_user_id(pid),
            "rating": int(slot.get("rating") or slot.get("player_rating") or 400),
            "team_id": int(slot.get("team_id") or 0),
            "team_name": str(slot.get("team_name") or ""),
            # Verified in sub_141A0E4C0: msgpack integer (type 2/3), not a string.
            "last_result": 0,
            "nickname_id": 0,
        }
    )


def _pack_playoff_game_result(m: dict[str, Any]) -> bytes:
    return packb(
        {
            "is_end": "TRUE" if str(m.get("is_end")) == "TRUE" else "FALSE",
            "home_score": _pack_score_struct(int(m.get("home_score") or 0), int(m.get("home_pk") or 0)),
            "away_score": _pack_score_struct(int(m.get("away_score") or 0), int(m.get("away_pk") or 0)),
            "home_pid": int(m.get("home_pid") or 0),
            "away_pid": int(m.get("away_pid") or 0),
            "win_pid": int(m.get("win_pid") or 0),
        }
    )


def _build_tournament_payload(
    state: dict[str, Any], qualifiers: list[dict[str, Any]]
) -> dict[str, Any]:
    if state["phase"] == "QUALIFIER":
        plist = [_pack_playoff_player(r) for r in qualifiers[:16]]
        return {
            "match_count": "MATCH_1",
            "player_list_num": len(plist),
            "player_list": plist,
            "game_result_1": [],
            "game_result_2": [],
            "game_result_3": [],
            "game_result_4": [],
        }
    bracket = state.get("bracket") or {}
    slots = [s for s in bracket.get("slots", []) if int(s.get("pid") or 0) > 0]
    plist = [_pack_playoff_player(s) for s in slots]
    rounds = bracket.get("rounds") or {}
    return {
        "match_count": str(state.get("match_count") or "MATCH_1"),
        "player_list_num": len(plist),
        "player_list": plist,
        "game_result_1": [_pack_playoff_game_result(m) for m in rounds.get("1", [])],
        "game_result_2": [_pack_playoff_game_result(m) for m in rounds.get("2", [])],
        "game_result_3": [_pack_playoff_game_result(m) for m in rounds.get("3", [])],
        "game_result_4": [_pack_playoff_game_result(m) for m in rounds.get("4", [])],
    }


class CompetitionPlayoffHandlersMixin:
    """Handles Online Competition knockout bracket queries, ready-up, and pushes.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database)
      - From CompetitionHandlersMixin: `_resolve_complg_id(session, req)`
      - From RoomHandlersMixin: `_push_to_pid(pid, msgid, body)`
      - From QuickMatchHandlersMixin:
        - `_pack_matching_member(...)`
        - `_build_watch_matching_payload(...)`
    """

    def _pack_playoff_side(self, pid: int, compe_id: int) -> bytes:
        p = self.db.get_player_by_pid(pid)
        entry = self.db.get_competition_entry(compe_id, pid)
        ntl = self.db.player_ntl_endpoints.get(pid, {})
        empty_addr = packb({"address_family": 0, "sa_data": ""})
        return packb(
            {
                "name": p.name if p else f"Player{pid}",
                "pid": int(pid),
                "xuid": 0,
                "xuid_one": "",
                "psn_user_id": _pack_psn_user_id(pid),
                "team_id": int(entry["team_id"]) if entry else 0,
                "team_name": str(entry["team_name"]) if entry else "",
                "host_addr": ntl.get("host_addr") if ntl.get("host_addr") is not None else empty_addr,
                "reflexive_addr": (
                    ntl.get("reflexive_addr") if ntl.get("reflexive_addr") is not None else empty_addr
                ),
                "relayed_addr": ntl.get("relayed_addr") if ntl.get("relayed_addr") is not None else empty_addr,
                "ntl_nat_type": int(ntl.get("ntl_nat_type") or 0),
                "has_guestplayer": "NO",
                "ml_team_type": "NONE",
            }
        )

    def _get_compe_audience_pids(self, compe_id: int) -> set[int]:
        _, _, rows = self.db.get_competition_pre_results(compe_id, start_rank=1, get_count=200)
        pids = {int(r["pid"]) for r in rows}
        pids.update(self.db.comp_watchers.get(int(compe_id), set()))
        return pids

    def _cmd_get_complg_tournament(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        state = self.db.get_playoff_state(compe_id)
        _, _, rows = self.db.get_competition_pre_results(compe_id, start_rank=1, get_count=16)
        return _build_tournament_payload(state, rows)

    def _cmd_get_complg_playoff_results(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        pid = int(req.get("pid") or session.current_pid or 0)
        comp = self.db.get_competition(compe_id)
        t = self._cmd_get_complg_tournament(session, req)
        my_rank, entry, _ = (
            self.db.get_competition_my_results(compe_id, pid) if pid > 0 else (0, None, [])
        )
        return {
            "compe_name": str(comp["compe_name"]) if comp else f"Competition {compe_id}",
            "banner_file_name": str(comp["banner_file_name"]) if comp else "",
            "entry_count": self.db.get_competition_player_count(compe_id),
            "player_list_num": t["player_list_num"],
            "player_list": t["player_list"],
            "game_result_1": t["game_result_1"],
            "game_result_2": t["game_result_2"],
            "game_result_3": t["game_result_3"],
            "game_result_4": t["game_result_4"],
            "my_result": self.db.get_player_playoff_result(compe_id, pid) if pid > 0 else "NON",
            "my_pre_rank": int(my_rank),
            "my_team_id": int(entry["team_id"]) if entry else 0,
            "team_name": str(entry["team_name"]) if entry else "",
        }

    def _cmd_get_complg_commendation_data(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        comp = self.db.get_competition(compe_id)
        state = self.db.get_playoff_state(compe_id)
        champ_pid = int(state.get("bracket", {}).get("champion_pid") or 0)
        if champ_pid > 0:
            p = self.db.get_player_by_pid(champ_pid)
            entry = self.db.get_competition_entry(compe_id, champ_pid)
            top_name = p.name if p else f"Player{champ_pid}"
            team_id = int(entry["team_id"]) if entry else 0
            team_name = str(entry["team_name"]) if entry else ""
        else:
            _, _, rows = self.db.get_competition_pre_results(compe_id, start_rank=1, get_count=1)
            top = rows[0] if rows else None
            champ_pid = int(top["pid"]) if top else 0
            top_name = str(top["player_name"]) if top else ""
            team_id = int(top["team_id"]) if top else 0
            team_name = str(top["team_name"]) if top else ""
        return {
            "compe_name": str(comp["compe_name"]) if comp else f"Competition {compe_id}",
            "name": top_name,
            "pid": champ_pid,
            "npid": _pack_npid(),
            "xuid": 0,
            "xuid_one": "",
            "psn_user_id": _pack_psn_user_id(champ_pid),
            "team_id": team_id,
            "team_name": team_name,
        }

    def _cmd_get_complg_playoff_match_ntl(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        state = self.db.get_playoff_state(compe_id)
        active = self.db.get_active_playoff_matches(compe_id)
        table = [
            packb(
                {
                    "home": self._pack_playoff_side(int(m["home_pid"]), compe_id),
                    "away": self._pack_playoff_side(int(m["away_pid"]), compe_id),
                }
            )
            for m in active
            if m.get("is_end") != "TRUE"
        ]
        return {
            "match_count": str(state.get("match_count") or "MATCH_1"),
            "match_table_num": len(table),
            "match_table": table,
        }

    def _cmd_get_complg_playoff_play_ok(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        pid = int(req.get("pid") or session.current_pid or 0)
        if pid <= 0:
            return {}
        both_ready, match = self.db.mark_playoff_player_ready(compe_id, pid)
        if not both_ready or match is None:
            log.info("[%s] CMD_GET_COMPLG_PLAYOFF_PLAY_OK compe_id=%d pid=%d ready", session.peer, compe_id, pid)
            return {}
        # Pre-create the COMPE P2P room so CMD_GET_GAMERELAY / CMD_ENTRY_GAME / verdict work once
        # the round countdown finishes and CMD_WATCH_COMPLG_MATCH_START launches PLAYOFF_MATCH_NTL.
        h_pid, a_pid = int(match["home_pid"]), int(match["away_pid"])
        for mp in (h_pid, a_pid):
            old_rm = self.db.get_room_for_player(mp)
            if old_rm is not None and old_rm.is_quick_match:
                self.db.quickmatch_relay_checks.pop(old_rm.room_id, None)
                self.db.leave_room(mp)
        rm = self.db.create_quickmatch_room(h_pid, a_pid, "COMPE")
        self.db.quickmatch_relay_checks[rm.room_id] = {}
        for mp in (h_pid, a_pid):
            entry = self.db.get_competition_entry(compe_id, mp)
            if entry and int(entry.get("team_id") or 0) > 0:
                rm.teams[mp] = int(entry["team_id"])
        log.info(
            "[%s] Playoff pair ready compe_id=%d room_id=%d home=%d away=%d (awaiting round start)",
            session.peer, compe_id, rm.room_id, h_pid, a_pid,
        )
        return {}

    def broadcast_playoff_started(self, compe_id: int) -> int:
        """Push match start time, qualifier end, and FINAL_ADVANCEMENT/exit to all players."""
        state = self.db.get_playoff_state(compe_id)
        if state["phase"] != "PLAYOFF":
            return 0
        pids = self._get_compe_audience_pids(compe_id)
        qualified = set(state.get("bracket", {}).get("qualified_pids") or [])
        start_payload = {"is_waiting_time": "TRUE", "match_start_time": int(state["round_start_time"])}
        for pid in pids:
            # Order verified in OnlineModeTaskCompeWatching.cpp (sub_140F1BA70 + sub_140F1C2C0):
            # MATCH_START_TIME sets *(v3+88) before END(FINAL_ADVANCEMENT) so transition to Playoff is immediate.
            self._push_to_pid(pid, "CMD_WATCH_COMPLG_MATCH_START_TIME", start_payload)
            self._push_to_pid(pid, "CMD_WATCH_COMPLG_END_PRE", {"is_pre_end": "YES"})
            end_kind = "FINAL_ADVANCEMENT" if pid in qualified else "SECOND_ROUND_EXIT"
            self._push_to_pid(
                pid,
                "CMD_WATCH_COMPLG_END",
                {"end_kind": end_kind, "is_disqualified": "NO", "my_last_result": end_kind},
            )
        log.info("Playoff started for compe_id=%d round=%s notified=%d", compe_id, state["match_count"], len(pids))
        return len(pids)

    def broadcast_playoff_menu_sync(self, compe_id: int) -> int:
        """Re-push FINAL_ADVANCEMENT once clients are in state=6 so MenuMode updates to 3 (PLAYOFF)."""
        state = self.db.get_playoff_state(compe_id)
        if state["phase"] != "PLAYOFF":
            return 0
        payload = {"end_kind": "FINAL_ADVANCEMENT", "is_disqualified": "NO", "my_last_result": "FINAL_ADVANCEMENT"}
        notified = 0
        for m in self.db.get_active_playoff_matches(compe_id):
            if m.get("is_end") == "TRUE":
                continue
            for mp in (int(m["home_pid"]), int(m["away_pid"])):
                self._push_to_pid(mp, "CMD_WATCH_COMPLG_END", payload)
                notified += 1
        log.info("Playoff menu sync pushed compe_id=%d round=%s players=%d", compe_id, state["match_count"], notified)
        return notified

    def broadcast_playoff_match_start(self, compe_id: int, *, time_limit: int = 1800) -> int:
        """Push CMD_WATCH_COMPLG_MATCH_START to active players in the current playoff round.

        Note: PES2018.exe OnlineModeTaskCompeWatching.cpp:493 (`ILXL493_0x0`) uses `time_limit`
        (seconds) as the full match wall-clock deadline (including pre-match, 2 halves, ET & PK).
        """
        state = self.db.get_playoff_state(compe_id)
        if state["phase"] != "PLAYOFF":
            return 0
        payload = {"is_match_start": "YES", "time_limit": int(time_limit)}
        notified = 0
        for m in self.db.get_active_playoff_matches(compe_id):
            if m.get("is_end") == "TRUE":
                continue
            for mp in (int(m["home_pid"]), int(m["away_pid"])):
                self._push_to_pid(mp, "CMD_WATCH_COMPLG_MATCH_START", payload)
                notified += 1
        log.info("Playoff round match start pushed compe_id=%d round=%s players=%d", compe_id, state["match_count"], notified)
        return notified

    def on_playoff_match_completed(
        self,
        *,
        compe_id: int,
        home_pid: int,
        away_pid: int,
        home_score: int,
        away_score: int,
        home_pk: int = 0,
        away_pk: int = 0,
        winner_side: str = "WINNER_NONE",
    ) -> dict[str, Any]:
        """Advance playoff bracket after a finished COMPE match and push round/final notices."""
        res = self.db.record_playoff_match_result(
            compe_id=compe_id,
            home_pid=home_pid,
            away_pid=away_pid,
            home_score=home_score,
            away_score=away_score,
            home_pk=home_pk,
            away_pk=away_pk,
            winner_side=winner_side,
        )
        if not res.get("matched"):
            return res
        has_pk = home_pk > 0 or away_pk > 0
        end_match = {
            "win_pid": int(res["win_pid"]),
            "end_kind": "NORMAL_END",
            "is_pk": "YES" if has_pk else "NO",
            "is_draw": "NO",
            "is_degradeNum": "NO",
        }
        for mp in (home_pid, away_pid):
            self._push_to_pid(mp, "CMD_WATCH_COMPLG_END_MATCH", end_match)
        if res["phase"] == "PLAYOFF" and res["round_advanced"]:
            start_payload = {"is_waiting_time": "TRUE", "match_start_time": int(res["round_start_time"])}
            for m in self.db.get_active_playoff_matches(compe_id):
                for mp in (int(m["home_pid"]), int(m["away_pid"])):
                    self._push_to_pid(mp, "CMD_WATCH_COMPLG_MATCH_START_TIME", start_payload)
        elif res["phase"] == "FINISHED":
            champ_pid = int(res.get("champion_pid") or 0)
            runner_pid = int(res.get("runner_up_pid") or 0)
            if champ_pid > 0:
                self.db.update_player_gp_achievement(champ_pid, gp_delta=CHAMPION_REWARD_GP)
            if runner_pid > 0 and runner_pid != champ_pid:
                self.db.update_player_gp_achievement(runner_pid, gp_delta=RUNNER_UP_REWARD_GP)
            for pid in self._get_compe_audience_pids(compe_id):
                self._push_to_pid(
                    pid,
                    "CMD_WATCH_COMPLG_END",
                    {
                        "end_kind": "END_PLAYOFF",
                        "is_disqualified": "NO",
                        "my_last_result": self.db.get_player_playoff_result(compe_id, pid),
                    },
                )
        return res
