"""Player profile, avatar, language, GP/achievements, and account player handlers."""

from __future__ import annotations

import base64
import hashlib
import logging
from typing import Any

from ..database import PlayerRecord
from ..gp_achievements import count_unlocked_bits, normalize_achievement_bits
from ..msgpack_codec import packb, unpackb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class PlayerHandlersMixin:
    """Player account, profile, avatar, and GP/achievement handlers.

    Expects on `self` (provided by CommandDispatcher):
      - `self.db`: Database
    Cross-mixin method dependencies: none (`_resolve_session_player` is internal).
    """

    def _cmd_get_playerlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_141A23050: player_data is a SINGLE msgpack-packed raw byte string (not an array)
        if session.account_id is None:
            session.account_id = self.db.get_or_create_account(f"guest_{session.peer}")
        players = self.db.get_players_for_account(session.account_id)
        if not players:
            return {
                "player_count": 0,
                "player_data": packb({}),
            }
        p = players[0]
        return {
            "player_count": 1,
            "player_data": packb(
                {
                    "pid": p.pid,
                    "date": p.created_at,
                    "point": p.point,
                    "name": p.name,
                    "match_num": p.match_num,
                    "division": p.division,
                    "rating": p.rating,
                }
            ),
        }

    def _cmd_create_player(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        if session.account_id is None:
            session.account_id = self.db.get_or_create_account(f"guest_{session.peer}")
        raw_name = req.get("name", "")
        ok, res = self.db.create_player(session.account_id, raw_name)
        if not ok:
            return {"result": str(res)}
        assert not isinstance(res, str)
        session.current_pid = res.pid
        return {"pid": res.pid}

    def _resolve_session_player(self, session: ClientSession, req: dict[str, Any]) -> PlayerRecord | None:
        req_pid = int(req.get("pid") or 0)
        if req_pid > 0:
            p = self.db.get_player_by_pid(req_pid)
            if p:
                return p
        if session.current_pid is not None:
            p = self.db.get_player_by_pid(session.current_pid)
            if p:
                return p
        if session.account_id is not None:
            players = self.db.get_players_for_account(session.account_id)
            if players:
                session.current_pid = players[0].pid
                return players[0]
        return None

    def _cmd_set_currentplayer(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_141A52010
        req_pid = int(req.get("pid") or 0)
        name = str(req.get("name", ""))
        if req_pid > 0:
            p = self.db.get_player_by_pid(req_pid)
            if p:
                session.current_pid = p.pid
        if session.current_pid is None and session.account_id is not None:
            players = self.db.get_players_for_account(session.account_id)
            for p in players:
                if not name or p.name == name:
                    session.current_pid = p.pid
                    break
            if session.current_pid is None and players:
                session.current_pid = players[0].pid
        return {
            "useable_team_size": 0,
            "useable_team_id": [],
            "mailcount": 0,
            "newmail": "0",
            "chat_probi": "0",
            "camera_probi": "0",
            "voice_probi": "0",
            "band_probi": "0",
            "green_ping": 50,
            "green_band": 0,
            "green_loss": 0,
            "yellow_ping": 100,
            "yellow_band": 0,
            "yellow_loss": 0,
            "red_ping": 150,
            "red_band": 0,
            "red_loss": 0,
            "green_delay": 0,
            "yellow_delay": 0,
            "red_delay": 0,
            "p2ptimeout": 15,
            "lossframe_match": 0,
            "invite_num": 0,
            "check_lobbygame_ping_diff": 0,
            "check_game_ping_max": 0,
            "delay_frame_2players": 0,
            "delay_frame_4players": 0,
            "max_input_delay_frames": 0,
            "key_size": 0,
        }

    def _cmd_get_playerinfo(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_141AFDDB0 (nested structs packed via msgpack)
        p = self._resolve_session_player(session, req)
        name = p.name if p else ""
        division_str = str(p.division if p else 12)
        rating = p.rating if p else 400
        manner = p.manner if p else "AAA"
        disconnect_rate = p.disconnect_rate if p else "0"
        return {
            "name": name,
            "manner": packb(
                {
                    "manner": manner,
                    "disconnect_rate": disconnect_rate,
                }
            ),
            "favoriteTeam": p.favorite_team if p else "",
            "favoritePlayer": p.favorite_player if p else "",
            "intro": p.intro if p else "",
            "rankmatch_stats": packb(
                {
                    "division": division_str,
                    "rating": rating,
                    "match_num": p.match_num if p else 0,
                    "win_num": p.win_num if p else 0,
                    "lose_num": p.lose_num if p else 0,
                    "draw_num": p.draw_num if p else 0,
                    "contWin_num": p.cont_win_num if p else 0,
                    "contWinMax_num": p.cont_win_max_num if p else 0,
                    "goal": p.goal if p else 0,
                    "lostGoal": p.lost_goal if p else 0,
                }
            ),
            "myclub_stats": packb(
                {
                    "division": division_str,
                    "rating": rating,
                    "match_num": 0,
                    "win_num": 0,
                    "lose_num": 0,
                    "lostGoal": 0,
                }
            ),
            "myclub_coach_stats": packb(
                {
                    "division": division_str,
                    "rating": rating,
                    "match_num": 0,
                    "win_num": 0,
                    "lose_num": 0,
                    "draw_num": 0,
                    "contWin_num": 0,
                    "contWinMax_num": 0,
                    "goal": 0,
                    "lostGoal": 0,
                }
            ),
            "list_num": 0,
            "compe_list": [],
            "position_rating": [],
            "total_position_rating": 0,
            "total_position_match_num": 0,
            "role_rating": [],
            "total_role_rating": 0,
            "total_role_match_num": 0,
            "coop_profile_data": packb(
                {
                    "is_coop_begginer": "1",
                    "is_follow": "0",
                    "coop_level": 1,
                    "coop_level_point": 0,
                    "follower": 0,
                    "coop_manner": manner,
                    "online_match": 0,
                    "vscom_match": 0,
                    "match_data_size": 0,
                    "match_data": "",
                }
            ),
        }

    def _cmd_set_playerprofile(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified request keys @ 0x141914470 and response schema in sub_141914D30
        p = self._resolve_session_player(session, req)
        raw_profile = req.get("profile")
        prof: dict[str, Any] = {}
        if isinstance(raw_profile, (bytes, bytearray)):
            try:
                unpacked = unpackb(bytes(raw_profile))
                if isinstance(unpacked, dict):
                    prof = unpacked
            except Exception:
                log.warning("[%s] Failed to unpack profile bytes (%dB)", session.peer, len(raw_profile))
        elif isinstance(raw_profile, dict):
            prof = raw_profile

        if p is not None and prof:
            self.db.update_player_profile(
                p.pid,
                favorite_team=prof.get("favorite_team"),
                favorite_player=prof.get("favorite_player"),
                intro=prof.get("intro"),
                is_enable_mypes=prof.get("is_enable_myPES"),
            )
            log.info(
                "[%s] Updated profile pid=%d team=%r player=%r intro=%r",
                session.peer,
                p.pid,
                prof.get("favorite_team", ""),
                prof.get("favorite_player", ""),
                prof.get("intro", ""),
            )
        return {
            "error_favorite_team": "",
            "error_favorite_player": "",
            "error_intro": "",
        }

    def _cmd_set_avatar(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response ctor sub_141958C20 (expects only msgid, rqid, result)
        # Verified HTTP decoder sub_1418D08F0 + sub_1415DCDC0: avatar_data is base64 of raw bytes,
        # and avatar_data_size MUST be the binary size (e.g. 12288), NOT len(base64_str).
        p = self._resolve_session_player(session, req)
        raw_data = req.get("avatar_data", "")
        if isinstance(raw_data, (bytes, bytearray)):
            raw_bytes = bytes(raw_data)
            avatar_str = base64.b64encode(raw_bytes).decode("ascii")
            binary_len = len(raw_bytes)
        else:
            avatar_str = str(raw_data or "")
            binary_len = len(avatar_str)
        req_size = int(req.get("avatar_data_size") or 0)
        avatar_data_size = req_size if req_size > 0 else binary_len
        avatar_md5 = str(req.get("avatar_md5") or "")
        if avatar_str and not avatar_md5:
            avatar_md5 = hashlib.md5(avatar_str.encode("utf-8")).hexdigest()
        if p is not None:
            self.db.update_player_avatar(p.pid, avatar_str, avatar_md5, avatar_data_size)
            log.info(
                "[%s] Saved avatar pid=%d b64_len=%d avatar_data_size=%d md5=%s",
                session.peer,
                p.pid,
                len(avatar_str),
                avatar_data_size,
                avatar_md5,
            )
        return {}

    def _cmd_check_string(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_141B10C10: expects only msgid, rqid, result
        return {}

    def _cmd_get_matchrejectlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_1418FE550
        return {
            "reject_list_num": 0,
            "reject_list": [],
        }

    def _cmd_set_language(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified request key 'lang' @ 0x141a595e0
        lang = str(req.get("lang", "en"))
        if session.account_id is not None:
            self.db.set_account_language(session.account_id, lang)
            log.info("[%s] Set language=%s account_id=%d", session.peer, lang, session.account_id)
        return {}

    def _cmd_get_gp_achievement(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_1419BD060 (all uints must be non-negative POSITIVE_INTEGER)
        p = self._resolve_session_player(session, req)
        bits = normalize_achievement_bits(p.achievement_bits if p else None)
        all_gp = max(0, int(p.gp)) if p else 10000
        pes_point = max(0, int(p.pes_point)) if p else 0
        if p is not None:
            log.info(
                "[%s] CMD_GET_GP_ACHIEVEMENT pid=%d all_gp=%d pes_point=%d unlocked=%d",
                session.peer,
                p.pid,
                all_gp,
                pes_point,
                count_unlocked_bits(bits),
            )
        return {
            "all_gp": all_gp,
            "all_achievement_bit_array": bits,
            "pes_point": pes_point,
        }

    def _cmd_set_gp_achievement(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified request key 'new_achievement_bit_array' @ 0x1418D14F3, response @ 0x1418D1570
        p = self._resolve_session_player(session, req)
        if p is not None:
            raw_bits = req.get("new_achievement_bit_array")
            if raw_bits is None:
                raw_bits = req.get("achievement_bit_array")
            if raw_bits is None:
                raw_bits = req.get("all_achievement_bit_array")
            bit_list = [int(x) & 0xFFFFFFFF for x in raw_bits] if isinstance(raw_bits, list) else None
            has_explicit_gp = any(k in req and req.get(k) is not None for k in ("gp", "add_gp", "all_gp"))
            if bit_list is not None and not has_explicit_gp:
                updated, unlocked, reward_gp = self.db.apply_gp_achievement_bits(p.pid, bit_list)
                if updated is not None:
                    p = updated
                log.info(
                    "[%s] CMD_SET_GP_ACHIEVEMENT pid=%d new_bits=%s +%d GP -> all_gp=%d unlocked=%d",
                    session.peer,
                    p.pid,
                    unlocked,
                    reward_gp,
                    p.gp,
                    count_unlocked_bits(p.achievement_bits),
                )
            else:
                gp_delta = int(req.get("gp") or req.get("add_gp") or 0)
                all_gp = req.get("all_gp")
                updated = self.db.update_player_gp_achievement(
                    p.pid,
                    gp_delta=gp_delta,
                    all_gp=int(all_gp) if all_gp is not None else None,
                    achievement_bits=bit_list,
                )
                if updated is not None:
                    p = updated
        return {
            "all_gp": max(0, int(p.gp)) if p else 10000,
            "all_achievement_bit_array": normalize_achievement_bits(p.achievement_bits if p else None),
        }

    def _cmd_set_gameplan(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141A55340 (expects only msgid, rqid, result)
        p = self._resolve_session_player(session, req)
        pid = int(req.get("pid") or (p.pid if p else 0) or session.current_pid or 0)
        mode = str(req.get("mode") or "DEFAULT")
        raw_data = req.get("gameplan_data", "")
        if isinstance(raw_data, (bytes, bytearray)):
            gp_str = bytes(raw_data).decode("ascii", errors="ignore")
        else:
            gp_str = str(raw_data or "")
        gp_size = int(req.get("gameplan_data_size") or 0)
        if pid > 0 and gp_str:
            self.db.set_player_gameplan(pid, mode, gp_size, gp_str)
            log.info(
                "[%s] CMD_SET_GAMEPLAN pid=%d mode=%s size=%d str_len=%d",
                session.peer,
                pid,
                mode,
                gp_size,
                len(gp_str),
            )
        return {}

    def _cmd_get_gameplan(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in PES2018.exe sub_141A1C040
        p = self._resolve_session_player(session, req)
        pid = int(req.get("pid") or (p.pid if p else 0) or session.current_pid or 0)
        mode = str(req.get("mode") or "DEFAULT")
        gp_size, gp_str = self.db.get_player_gameplan(pid, mode) if pid > 0 else (0, "")
        log.info(
            "[%s] CMD_GET_GAMEPLAN pid=%d mode=%s -> size=%d str_len=%d",
            session.peer,
            pid,
            mode,
            gp_size,
            len(gp_str),
        )
        return {
            "gameplan_data_size": gp_size,
            "gameplan_data": gp_str,
        }
