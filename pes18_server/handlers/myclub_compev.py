"""PES 2018 myClub Phase 4c handlers: VS COM Challenge Cup (10 COMPEV commands)."""

from __future__ import annotations

import logging
import time
from typing import Any

from ..msgpack_codec import packb
from ..myclub_store.serializers import pack_myclub_present
from .session import ClientSession

log = logging.getLogger("pes18.myclub.compev")


def _pack_compev_info(cup: dict[str, Any], now: int) -> bytes:
    """Serialize compe_info struct matching CMD_GET_COMPEV_LIST (0x141941E50) & CMD_GET_COMPEV_INFO (0x141934E40)."""
    return packb(
        {
            "compe_kind": str(cup["compe_kind"]),
            "compe_license": str(cup["compe_license"]),
            "compe_id": int(cup["compe_id"]),
            "compe_start_time": now - 3600,
            "compe_end_time": now + 7 * 86400,
            "compe_name": str(cup["compe_name"]),
            "status": "STARTED",
            "entry_type": "NONE",
            "entry_national_id": 0,
            "entry_team_id": 0,
            "entry_player_num": 0,
            "entry_teamspirit_min": 0,
            "entry_teamspirit_max": 99,
            "entry_teamstrength_min": 0,
            "entry_teamstrength_max": 9999,
            "entry_coach_id": 0,
            "player_num": int(cup.get("player_num") or 0),
            "banner_file_name": f"compev_banner_{int(cup['compe_id'])}",
            "compe_cpu_level": str(cup["cpu_level"]),
            "add_limit_vscom_win_rate": 0,
            "add_limit_rating_min": 0,
            "add_limit_rating_max": 9999,
            "is_squad_bonus": "NO",
            "add_limit_match_num_min": 0,
            # Verified in PES2018.exe sub_140E84DD0 & sub_140E84D50:
            # 0xFFFFFFFF (-1 as int32) disables max-match-count lock; 0 blocks players with >=1 match!
            "add_limit_match_num_max": 0xFFFFFFFF,
            "is_cleared": str(cup.get("is_cleared") or "NO"),
            "is_coop_match": "NO",
            "entry_base_team_list": [],
        }
    )


def _pack_compev_rewards(cup: dict[str, Any], now: int) -> list[bytes]:
    out: list[bytes] = []
    cid = int(cup["compe_id"])
    first_gp = int(cup.get("first_reward_gp") or 0)
    repeat_gp = int(cup.get("repeat_reward_gp") or 0)
    if first_gp > 0:
        out.append(
            packb(
                {
                    "cleared_count": 1,
                    "compe_reward": pack_myclub_present(
                        {
                            "present_id": cid * 10 + 1,
                            "title": "First-Time Reward",
                            "item_type": "GP",
                            "amount": first_gp,
                            "created_at": now,
                        }
                    ),
                }
            )
        )
    if repeat_gp > 0:
        out.append(
            packb(
                {
                    "cleared_count": 2,
                    "compe_reward": pack_myclub_present(
                        {
                            "present_id": cid * 10 + 2,
                            "title": "Repeat Clear Reward",
                            "item_type": "GP",
                            "amount": repeat_gp,
                            "created_at": now,
                        }
                    ),
                }
            )
        )
    return out


class MyClubCompevHandlersMixin:
    """myClub Phase 4c VS COM Challenge Cup (COMPEV) handlers mixed into CommandDispatcher."""

    def _myclub_compev_routes(self) -> dict[str, Any]:
        return {
            "CMD_JOIN_COMPEV_MODE": self._cmd_join_compev_mode,
            "CMD_LEAVE_COMPEV_MODE": self._cmd_leave_compev_mode,
            "CMD_GET_COMPEV_MYENTRY_COMPEID": self._cmd_get_compev_myentry_compeid,
            "CMD_GET_COMPEV_LIST": self._cmd_get_compev_list,
            "CMD_GET_COMPEV_INFO": self._cmd_get_compev_info,
            "CMD_JOIN_COMPEV": self._cmd_join_compev,
            "CMD_LEAVE_COMPEV": self._cmd_leave_compev,
            "CMD_REENTRY_COMPEV": self._cmd_reentry_compev,
            "CMD_GET_COMPEV_MAINMENU_INFO": self._cmd_get_compev_mainmenu_info,
            "CMD_SYNC_COMPEV_PROGRESS": self._cmd_sync_compev_progress,
        }

    def _compev_pid(self, session: ClientSession, req: dict[str, Any]) -> int:
        p = self._resolve_session_player(session, req)
        return p.pid if p else int(req.get("pid") or 0)

    def _cmd_join_compev_mode(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142562908: req compe_mode; resp {}
        mode = str(req.get("compe_mode") or "EVENT_COM_COMPE")
        session.extra["compev_mode"] = mode
        log.info("[%s] CMD_JOIN_COMPEV_MODE compe_mode=%s", session.peer, mode)
        return {}

    def _cmd_leave_compev_mode(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142572BA8: resp {}
        session.extra.pop("compev_mode", None)
        return {}

    def _cmd_get_compev_myentry_compeid(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141968120 / OnResponse sub_140E93030
        pid = self._compev_pid(session, req)
        mode = str(req.get("compe_mode") or session.extra.get("compev_mode") or "EVENT_COM_COMPE")
        return self.db.get_myclub_compev_myentry(pid, mode)

    def _cmd_get_compev_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141941E50 (0x142561F88..0x1425621F0)
        pid = self._compev_pid(session, req)
        kind = str(req.get("compe_list_kind") or "NOW_PLAY")
        mode = str(req.get("compe_mode") or session.extra.get("compev_mode") or "EVENT_COM_COMPE")
        now = int(time.time())
        cups = (
            []
            if kind.strip().upper() in ("OLD_ALL", "OLD_MY", "SCHEDULE")
            else self.db.list_myclub_compev_cups(pid, mode)
        )
        packed = [_pack_compev_info(c, now) for c in cups]
        log.info(
            "[%s] CMD_GET_COMPEV_LIST pid=%d kind=%s mode=%s -> %d cups",
            session.peer, pid, kind, mode, len(packed),
        )
        return {"compe_list_kind": kind, "compe_num": len(packed), "compe_list": packed}

    def _cmd_get_compev_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141934E40 / OnResponse sub_140E80E00
        pid = self._compev_pid(session, req)
        cid = int(req.get("compe_id") or 0)
        cup = self.db.get_myclub_compev_info(pid, cid)
        if cup is None:
            cups = self.db.list_myclub_compev_cups(pid, str(req.get("compe_mode") or "EVENT_COM_COMPE"))
            cup = cups[0] if cups else {
                "compe_id": cid or 5001, "compe_kind": "ONEMATCH", "compe_license": "NO_LICENSE",
                "compe_name": "Challenge Cup", "cpu_level": "NORMAL", "clear_match_num": 1,
                "clear_win_point": 3, "first_reward_gp": 10000, "repeat_reward_gp": 2000,
                "is_cleared": "NO", "player_num": 0,
            }
        now = int(time.time())
        return {
            "compe_data": packb(
                {
                    "compe_info": _pack_compev_info(cup, now),
                    "clear_match_num": int(cup["clear_match_num"]),
                    "clear_win_point": int(cup["clear_win_point"]),
                    "ad_file_name": "",
                    "logo_file_name": f"compev_logo_{int(cup['compe_id'])}",
                    "event_compe_reward_list": _pack_compev_rewards(cup, now),
                    "event_compe_reward_info": "",
                    "usable_ball_id": 0,
                }
            )
        }

    def _cmd_join_compev(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142560D58: req compe_mode, compe_id, compe_cpu_level; resp {}
        pid = self._compev_pid(session, req)
        cid = int(req.get("compe_id") or 0)
        lvl = str(req.get("compe_cpu_level") or "")
        if pid > 0 and cid > 0:
            self.db.join_myclub_compev(pid, cid, lvl)
        return {}

    def _cmd_leave_compev(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142570F18: req compe_mode; resp {}
        pid = self._compev_pid(session, req)
        mode = str(req.get("compe_mode") or "")
        if pid > 0:
            self.db.leave_myclub_compev(pid, mode)
        return {}

    def _cmd_reentry_compev(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142576ED8: req compe_id; resp {}
        pid = self._compev_pid(session, req)
        cid = int(req.get("compe_id") or 0)
        if pid > 0 and cid > 0:
            self.db.reentry_myclub_compev(pid, cid)
        return {}

    def _cmd_get_compev_mainmenu_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_1419665E0 / OnResponse sub_140E92600
        pid = int(req.get("target_pid") or 0) or self._compev_pid(session, req)
        cid = int(req.get("compe_id") or 0)
        entry_log = self.db.get_myclub_compev_mainmenu_log(pid, cid)
        packed_hist = [
            packb(
                {
                    "division_point": int(h.get("division_point") or 0),
                    "enemy_team_id": int(h.get("enemy_team_id") or 101),
                    "home_score": int(h.get("home_score") or 0),
                    "away_score": int(h.get("away_score") or 0),
                    "enemy_side": str(h.get("enemy_side") or "AWAY"),
                    "enemy_name": str(h.get("enemy_name") or "COM"),
                    "is_finished_match": str(h.get("is_finished_match") or "YES"),
                    "win_lose": str(h.get("win_lose") or "WIN"),
                    "enemy_cpu_level": str(h.get("enemy_cpu_level") or "NORMAL"),
                }
            )
            for h in entry_log["match_history"]
        ]
        return {
            "compe_log": packb(
                {
                    "status": str(entry_log["status"]),
                    "result": str(entry_log["result"]),
                    "match_history": packed_hist,
                    "cleared_count": int(entry_log["cleared_count"]),
                }
            )
        }

    def _cmd_sync_compev_progress(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142579448: req target_pid, room_id; resp {}
        return {}
