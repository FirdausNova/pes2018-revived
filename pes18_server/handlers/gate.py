"""Gate, auth/login, server info, news, heartbeat, and session lifecycle handlers."""

from __future__ import annotations

import logging
import secrets
import time
from typing import Any

from ..msgpack_codec import packb
from ..steam_id import LoginIpLeaseTracker
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class GateHandlersMixin:
    """Gate, auth, announcements, DLC list, heartbeat, and disconnect handlers.

    Expects on `self` (provided by CommandDispatcher):
      - `self.cfg`: ServerConfig
      - `self.db`: Database
      - `self._active_sessions`: dict[str, ClientSession]
      - `self._ip_slots`: dict[tuple[str, str], int]
      - `self._pending_menu_leases`: dict[tuple[str, str], list[tuple[int, int, str, float]]]
      - `self.cleanup_session(session)`: session teardown callback
    """

    ACCOUNT_HANDOFF_TTL = 5.0
    MAX_IP_SLOTS = 256

    def _login_ip_tracker(self) -> LoginIpLeaseTracker:
        tracker = getattr(self, "_login_ip_leases", None)
        if tracker is None:
            tracker = LoginIpLeaseTracker()
            self._login_ip_leases = tracker
        return tracker

    def has_recent_login_ip(self, account_id: int, client_ip: str, lease_sec: int) -> bool:
        return self._login_ip_tracker().has_recent(account_id, client_ip, lease_sec)

    def _pin_ip_slot(self, ip_key: tuple[str, str], slot: int) -> None:
        self._ip_slots[ip_key] = slot
        self._ip_slots.move_to_end(ip_key)
        if len(self._ip_slots) <= self.MAX_IP_SLOTS:
            return
        active_ips = {
            peer.rsplit(":", 1)[0] if ":" in peer else peer
            for peer in self._active_sessions
        }
        protected_ips = {"127.0.0.1", self.cfg.public_host} | active_ips
        for old_key in list(self._ip_slots):
            if len(self._ip_slots) <= self.MAX_IP_SLOTS:
                break
            if old_key == ip_key or old_key in self._pending_menu_leases or old_key[1] in protected_ips:
                continue
            self._ip_slots.pop(old_key, None)

    def clear_login_leases(self) -> None:
        self._pending_menu_leases.clear()
        leases = getattr(self, "_login_ip_leases", None)
        if leases is not None:
            leases.clear()

    def _prune_login_leases(self, now: float) -> set[int]:
        reserved: set[int] = set()
        for key in list(self._pending_menu_leases):
            kept = [entry for entry in self._pending_menu_leases[key] if entry[3] > now]
            if kept:
                self._pending_menu_leases[key] = kept
                reserved.update(entry[0] for entry in kept)
            else:
                self._pending_menu_leases.pop(key, None)
        return reserved

    def _cmd_get_svrlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_141A2A270: each element of svrlist is a msgpack-packed raw byte string
        host, port = self.cfg.public_host, self.cfg.gate_tcp_port
        svr_types = (
            "ACCOUNT", "MENU", "P2PMATCH", "LOBBY", "MATCH",
            "COMPOUND", "GAME", "MYCLUB", "CLAN", "COOP", "VDPCHAT",
        )
        packed_list = [
            packb(
                {
                    "svrtype": st,
                    "svrport": port,
                    "svraddr": host,
                    "max_player_num": 1000,
                    "player_num": 0,
                    "svrgid": idx + 1,
                }
            )
            for idx, st in enumerate(svr_types)
        ]
        return {"server_num": len(packed_list), "svrlist": packed_list}

    def _cmd_get_svrversion(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_141A2C7D0: all 6 version fields are strings ("0.00" skips EULA fetch)
        dlc_store = getattr(self, "dlc_store", None)
        livedata_ver = (
            dlc_store.active_livedata_version_str()
            if dlc_store is not None
            else self.cfg.livedata_version
        )
        if livedata_ver == "0.00" and self.cfg.livedata_version != "0.00":
            livedata_ver = self.cfg.livedata_version
        return {
            "version": self.cfg.version,
            "patch_version": self.cfg.patch_version,
            "dlc_version": self.cfg.dlc_version,
            "eula_version": "0.00",
            "eula_myclub_version": "0.00",
            "livedata_version": livedata_ver,
        }

    def _cmd_get_svrtime(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "date": int(time.time()),
        }

    def _cmd_get_urllist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_141A2E1A0: each element of ulist is a msgpack-packed raw byte string
        base = f"http://{self.cfg.public_host}:{self.cfg.http_port}"
        ulist = [
            packb({"type": "AUTH_STEAM", "url": f"{base}/pes18/auth_steam"}),
            packb({"type": "AVATAR", "url": f"{base}/pes18/avatar"}),
            packb({"type": "INFO", "url": f"{base}/XME998-E1/info/"}),
            packb({"type": "GATEINFO", "url": f"{base}/ntl/api/GateInfo.php"}),
            packb({"type": "LIVE_UPDATE", "url": f"{base}/pes18/live_update"}),
            packb({"type": "LIVEDATA", "url": f"{base}/pes18/livedata"}),
            packb({"type": "FLOW", "url": f"{base}/pes18/flow"}),
            packb({"type": "DIVISION_RANK", "url": f"{base}/pes18/division_rank"}),
            packb({"type": "DIVISION_RANK_BYID", "url": f"{base}/pes18/division_rank_byid"}),
            packb({"type": "RANK", "url": f"{base}/pes18/rank"}),
            packb({"type": "RANK_BYID", "url": f"{base}/pes18/rank_byid"}),
            packb({"type": "MYCLUB_RANKING", "url": f"{base}/pes18/myclub_rank"}),
            packb({"type": "MYCLUB_RANKING_BYID", "url": f"{base}/pes18/myclub_rank_byid"}),
            packb({"type": "CLAN_RANKING", "url": f"{base}/pes18/clan_rank"}),
            packb({"type": "CLAN_RANKING_BYID", "url": f"{base}/pes18/clan_rank_byid"}),
            packb({"type": "BANNER", "url": f"{base}/pes18/banner"}),
            packb({"type": "LOGO", "url": f"{base}/pes18/logo"}),
            packb({"type": "ADFILE", "url": f"{base}/pes18/adfile"}),
            packb({"type": "ONLINE_AD", "url": f"{base}/pes18/adfile"}),
            packb({"type": "PES_LEAGUE_BANNER", "url": f"{base}/pes18/banner"}),
            packb({"type": "TOPINFO", "url": f"{base}/pes18/banner"}),
            packb({"type": "DMM_TOP", "url": f"{base}/pes18/banner"}),
            packb({"type": "DMM_BODY", "url": f"{base}/pes18/banner"}),
            # EULA / Privacy Policy URLs verified in PES2018.exe sub_1418C82F0 (UrlType 9/49/55/60/71)
            packb({"type": "EULA_PES", "url": f"{base}/pes18/eula?type=pes"}),
            packb({"type": "EULA_MYCLUB", "url": f"{base}/pes18/eula?type=myclub"}),
            packb({"type": "EULA_STORE", "url": f"{base}/pes18/eula?type=store"}),
            packb({"type": "EULA_PES_LEAGUE", "url": f"{base}/pes18/eula?type=pes_league"}),
            packb({"type": "EULA_KONAMIID", "url": f"{base}/pes18/eula?type=konamiid"}),
            # Steam Store / myClub Coins URLs verified in PES2018.exe sub_1402BEB20 (0x1402BEB3D..0x1402BECED)
            packb({"type": "STEAM_ITEM_LIST", "url": f"{base}/pes18/steam_item_list"}),
            packb({"type": "STEAM_STORE_START", "url": f"{base}/pes18/steam_store_start"}),
            packb({"type": "STEAM_STORE_END", "url": f"{base}/pes18/steam_store_end"}),
            packb({"type": "STEAM_STORE_STATE", "url": f"{base}/pes18/steam_store_state"}),
            packb({"type": "STORELINK", "url": f"{base}/pes18/storelink"}),
        ]
        return {
            "url_num": len(ulist),
            "ulist": ulist,
        }

    def _cmd_get_server_env(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Schema verified in PES2018.exe sub_141B0F0E0 + sub_140FAD630
        return self.cfg.server_env.to_response()

    def _cmd_get_challengecode(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        session.challenge_code = secrets.token_hex(16)
        return {
            "challenge_code": session.challenge_code,
        }

    def _cmd_login(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        base_username = str(req.get("username") or req.get("np_account_id") or f"player_{session.peer}")
        svrtype = str(req.get("svrtype") or "").upper()
        client_ip = session.peer.rsplit(":", 1)[0] if ":" in session.peer else session.peer
        ip_key = (base_username, client_ip)
        now = time.monotonic()
        reserved_account_ids = self._prune_login_leases(now)
        active_account_ids = {
            s.account_id
            for peer, s in self._active_sessions.items()
            if peer != session.peer and s.account_id is not None
        }

        # When a client transitions from its short-lived ACCOUNT connection to its
        # persistent MENU connection, claim the matching ACCOUNT handoff lease FIFO
        # so two simultaneous instances on the same PC never collide or swap slots.
        claimed: tuple[int, int, str, float] | None = None
        if svrtype == "MENU":
            queue = self._pending_menu_leases.get(ip_key)
            if queue:
                for idx, entry in enumerate(queue):
                    if entry[0] not in active_account_ids:
                        claimed = queue.pop(idx)
                        if not queue:
                            self._pending_menu_leases.pop(ip_key, None)
                        break

        if claimed is not None:
            account_id, slot, username, _ = claimed
        else:
            busy_account_ids = active_account_ids | reserved_account_ids
            is_local_host = client_ip in ("127.0.0.1", self.cfg.public_host)
            pinned_slot = self._ip_slots.get(ip_key)
            if pinned_slot is not None:
                self._ip_slots.move_to_end(ip_key)
            if pinned_slot is None and is_local_host:
                # Always reserve slot=1 for the local Windows host PC (127.0.0.1 / public_host)
                pinned_slot = 1
                self._pin_ip_slot(ip_key, 1)
            if pinned_slot is not None:
                slot = pinned_slot
                username = base_username if slot == 1 else f"{base_username}_p{slot}"
                account_id = self.db.resolve_login_account(username)
                while account_id in busy_account_ids:
                    slot += 1
                    username = f"{base_username}_p{slot}"
                    account_id = self.db.resolve_login_account(username)
            else:
                # Non-local LAN clients start from slot=2 so slot=1 stays reserved for local PC
                used_slots = {1} | {sl for (bu, _), sl in self._ip_slots.items() if bu == base_username}
                slot = 2
                while True:
                    username = f"{base_username}_p{slot}"
                    account_id = self.db.resolve_login_account(username)
                    if slot not in used_slots and account_id not in busy_account_ids:
                        break
                    slot += 1
                self._pin_ip_slot(ip_key, slot)

            if svrtype == "ACCOUNT":
                self._pending_menu_leases.setdefault(ip_key, []).append(
                    (account_id, slot, username, now + self.ACCOUNT_HANDOFF_TTL)
                )

        session.account_id = account_id
        session.username = username
        self._active_sessions[session.peer] = session
        # Unauthenticated direct CMD_LOGIN.username SteamID64 linkage (LAN / trusted players only).
        self.db.link_account_steam_id_if_unclaimed(account_id, base_username)
        self._login_ip_tracker().record(account_id, client_ip, now)
        log.info(
            "[%s] Logged in svrtype=%s username=%s account_id=%d (slot=%d)",
            session.peer,
            svrtype or "?",
            username,
            account_id,
            slot,
        )
        return {}

    def _cmd_get_maintenance_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "maintenance_warn": self.cfg.maintenance_warn,
            "maintenance_time": self.cfg.maintenance_time,
        }

    def _cmd_get_globalinfotitlelist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_1419B3DA0, sub_140EAAAB0 & sub_1418C7CF0 (0x142FE3198):
        # valid announce_type values are NO_BANNER_INFO, BANNER_INFO, COMPE_INFO, PERSONAL_INFO
        rows = self.db.list_announcements(enabled_only=True)
        items = [
            packb(
                {
                    "announce_type": str(r["announce_type"]),
                    "title": str(r["title"]),
                    "announce_id": int(r["announce_id"]),
                    "date": int(r["published_at"]),
                }
            )
            for r in rows
        ]
        # Note: PES2018.exe @ 0x142578b88 literally expects "annnounce_info_list_num" (3 n's)
        return {
            "announce_info_list": items,
            "annnounce_info_list_num": len(items),
        }

    def _cmd_get_privateinfotitlelist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "announce_info_list": [],
            "annnounce_info_list_num": 0,
        }

    def _cmd_get_infobody(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_1419C6060 + sub_140EB3870:
        # double-nested packb (announce_info -> announce_basic_info + text_1/text_2 + int param_1/param_2)
        announce_id = int(req.get("announce_id") or 0)
        row = self.db.get_announcement(announce_id) if announce_id > 0 else None
        if row is None:
            active = self.db.list_announcements(enabled_only=True)
            row = active[0] if active else None
        if row is None:
            row = {
                "announce_id": announce_id or 1,
                "announce_type": "NO_BANNER_INFO",
                "title": "PES 2018 Revived",
                "published_at": int(time.time()),
                "body_text": "No announcements available.",
                "footer_text": "",
                "link_url": "",
            }
        return {
            "announce_info": packb(
                {
                    "announce_basic_info": packb(
                        {
                            "announce_type": str(row["announce_type"]),
                            "title": str(row["title"]),
                            "announce_id": int(row["announce_id"]),
                            "date": int(row["published_at"]),
                        }
                    ),
                    "text_1": str(row["body_text"]),
                    "text_2": str(row["footer_text"]),
                    "param_1": 0,
                    "param_2": 0,
                    "link_url": str(row["link_url"]),
                }
            )
        }

    def _cmd_get_dlc_filelist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "file_num": 0,
            "file_list": [],
        }

    def _cmd_get_gamerelay_qualitychecklist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in PES2018.exe sub_141A1D260
        return {
            "quality_check_data_num": 0,
            "quality_check_data_list": [],
            "quality_threshold_1": 0,
            "quality_threshold_2": 0,
            "quality_list_num": 0,
            "quality_list": [],
        }

    def _cmd_send_log(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        log.info(
            "[%s] Client LOG title=%r log=%r",
            session.peer,
            req.get("title", ""),
            str(req.get("log", ""))[:300],
        )
        return {}

    def _cmd_send_heartbeat(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {}

    def _cmd_send_psid(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified request keys @ 0x141a4b690: psid_high, psid_low, xb1_device_id
        if session.account_id is not None:
            self.db.set_account_psid(
                session.account_id,
                psid_high=int(req.get("psid_high") or 0),
                psid_low=int(req.get("psid_low") or 0),
                xb1_device_id=str(req.get("xb1_device_id") or ""),
            )
        return {}

    def _cmd_get_dmm_notification(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14192D490 (ctor sub_14192C100)
        return {"info_list": [], "info_list_num": 0}

    def _cmd_get_dmm_online_news(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14195A9B0 (ctor sub_141959BD0)
        return {"news_info": []}

    def _cmd_get_manner_warn(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141A212C0 (ctor sub_141A20AD0)
        return {"warn_kind": "NONE"}

    def _cmd_get_match_analyze_env(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418F91D0 (ctor sub_1418F8870)
        return {
            "posession": [40, 50, 60],
            "passtype": [40, 50, 60],
            "deffence": [40, 50, 60],
            "match_up": [40, 50, 60],
            "favorite_play": [30, 50, 70],
            "favorite_play_rate": 10,
        }

    def _cmd_noop_ok(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {}

    def _cmd_disconnect(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        self.cleanup_session(session)
        return {}
