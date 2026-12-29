"""Configuration and binary-verified protocol constants for PES 2018 (PC, Patch 1.05.00).

All build-dependent constants below were verified directly against:
  Target: E:\\Pro Evolution Soccer 2018\\PES2018.exe (ImageBase 0x140000000, Patch 1.05.00)
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Binary-verified constants from PES2018.exe (ImageBase = 0x140000000)
# ---------------------------------------------------------------------------

BUILD_ID = "PES2018.exe (PC x64, Patch 1.05.00, 221529088 bytes)"

# VA 0x1422de4f8 (ptr at .sbss 0x142dc7980), read by sub_140F432A0
DEFAULT_GATE_HOST = "pes18-pc-gate.cs.konami.net"

# VA 0x140f43330 (mov eax, 0x2710)
DEFAULT_GATE_PORT = 10000

# VA 0x1422de548 (ptr at .sbss 0x142dc79a0)
DEFAULT_STUN_HOST = "pes18-pc-stun.cs.konami.net"

# VA 0x1424e3448 (ptr at .sbss 0x142de41d0), read by sub_140F28140
DEFAULT_NTL_GATEINFO_URL = "http://ntl.service.konami.net/ntl/api/GateInfo.php"

# VA 0x1422de518 (ptr at .sbss 0x142dc7998)
DEFAULT_INFO_BASE_URL = "http://info.service.konami.net/XME998-E1/info/"

# VA 0x142DE3B4C (4 bytes), used by fox::ncl::NclMio (sub_1415D9FC0, sub_1415DA5B0)
NCL_MIO_XOR_KEY = bytes([0x5B, 0x9F, 0x2E, 0x64])

# VA 0x142DC78F0 (56 bytes), passed to sub_1415D4F70 by sub_140F3FF00 -> NclCryptBlowfish
NCL_BLOWFISH_KEY = bytes.fromhex(
    "d8890af066c96b40d701aefc436ff9fe"
    "c98998167a74483d3914730c5c01c03c"
    "e28e86e589c4a185f8540651d2eca36b"
    "5c1a40eec5e9daae"
)

# Verified in sub_1415D9FC0 (NclMio) and sub_1415DB3B0 (NclEnhancedMio)
MIO_HEADER_LEN = 24          # 0x18
EMIO_HEADER_LEN = 56         # 0x38
MIO_MAX_BODY_LEN = 1040      # 0x410
MIO_SINGLE_LIMIT = 1015      # sub_1415D84C0
EMIO_SINGLE_LIMIT = 983      # sub_1415D84C0

# Verified in sub_1415DA5B0 (PeekMsgId)
MSGID_KEEPALIVE = 0x0010
MSGID_PLAIN_SINGLE = 0x0020
MSGID_PLAIN_START = 0x0021
MSGID_PLAIN_CONT = 0x0022
MSGID_BLOWFISH_SINGLE = 0x0060
MSGID_BLOWFISH_START = 0x0070
MSGID_BLOWFISH_CONT = 0x0071
MSGID_BLOWFISH_END = 0x0072

MSGID_AES_SINGLE = 0x1060
MSGID_AES_START = 0x1070
MSGID_AES_CONT = 0x1071
MSGID_AES_END = 0x1072

# Verified in .idata (0x1422df504, 0x1422e9024, etc.)
RESULT_OK = "NOERR"
# Verified in PES2018.exe 0x14254a3c8 (registered at 0x1402bfd5c)
RESULT_SERVICE_UNAVAILABLE = "ERR_SERVICE_UNAVAILABLE"


@dataclass
class LobbyConfig:
    lobby_id: int
    name: str
    lobby_type: str = "FREE"
    player_num_max: int = 100
    gamerelay_index: int = 0


@dataclass
class ServerEnvConfig:
    """Configurable CMD_GET_SERVER_ENV fields verified in PES2018.exe.

    Decoder: sub_141B0F0E0 (CmdGetServerEnvResult, ctor sub_141B0E640)
    Applier: sub_140FAD630 (CommandObjectCmdGetServerEnv::OnResponse)
    Consumers:
      - sub_141C6CDE0 (GameModeMatchListenerMatch.cpp:1387): load_timeout * FPS
      - sub_141DB1B60 (MatchOnline.cpp:984): long_outofplay / init_not_end / cmd_lack * 1000 ms
    """

    match_client_timeout_load_timeout: int = 300
    match_client_timeout_long_outofplay: int = 180
    match_client_timeout_init_not_end: int = 300
    match_client_timeout_cmd_lack: int = 180
    quality_check_wait_sec: int = 3600
    cheat_border_time: int = 20000
    trigger_keep_alive: int = 3
    matchrejectpid_max: int = 400
    matching_retry_max: int = 5
    max_division: str = "D12"
    teamlobby_game_rating_border_normal: int = 600
    teamlobby_game_rating_border_hard: int = 700
    ntl_allow_rtt_peak: int = 0
    ntl_allow_rtt_avg: int = 0
    proto_opt: str = ""
    manner_warning_at_login: str = "NO"
    manner_warning_at_result: str = "NO"
    is_revision_check: str = "NO"
    is_check_myclub_level: str = "NO"
    ps3_use_http_only: str = "NO"
    normalend_all_rate_level: int = 0
    normalend_10_rate_level: int = 0
    log_update_level: int = 0

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "ServerEnvConfig":
        if not raw:
            return cls()
        defaults = cls()

        def _sec(key: str, default: int) -> int:
            return max(10, int(raw.get(key, default)))

        return cls(
            match_client_timeout_load_timeout=_sec("match_client_timeout_load_timeout", defaults.match_client_timeout_load_timeout),
            match_client_timeout_long_outofplay=_sec("match_client_timeout_long_outofplay", defaults.match_client_timeout_long_outofplay),
            match_client_timeout_init_not_end=_sec("match_client_timeout_init_not_end", defaults.match_client_timeout_init_not_end),
            match_client_timeout_cmd_lack=_sec("match_client_timeout_cmd_lack", defaults.match_client_timeout_cmd_lack),
            quality_check_wait_sec=_sec("quality_check_wait_sec", defaults.quality_check_wait_sec),
            cheat_border_time=max(1000, int(raw.get("cheat_border_time", defaults.cheat_border_time))),
            trigger_keep_alive=max(1, int(raw.get("trigger_keep_alive", defaults.trigger_keep_alive))),
            matchrejectpid_max=max(0, int(raw.get("matchrejectpid_max", defaults.matchrejectpid_max))),
            matching_retry_max=max(1, int(raw.get("matching_retry_max", defaults.matching_retry_max))),
            max_division=str(raw.get("max_division", defaults.max_division)),
            teamlobby_game_rating_border_normal=int(raw.get("teamlobby_game_rating_border_normal", defaults.teamlobby_game_rating_border_normal)),
            teamlobby_game_rating_border_hard=int(raw.get("teamlobby_game_rating_border_hard", defaults.teamlobby_game_rating_border_hard)),
            ntl_allow_rtt_peak=int(raw.get("ntl_allow_rtt_peak", defaults.ntl_allow_rtt_peak)),
            ntl_allow_rtt_avg=int(raw.get("ntl_allow_rtt_avg", defaults.ntl_allow_rtt_avg)),
            proto_opt=str(raw.get("proto_opt", defaults.proto_opt)),
            manner_warning_at_login=str(raw.get("manner_warning_at_login", defaults.manner_warning_at_login)),
            manner_warning_at_result=str(raw.get("manner_warning_at_result", defaults.manner_warning_at_result)),
            is_revision_check=str(raw.get("is_revision_check", defaults.is_revision_check)),
            is_check_myclub_level=str(raw.get("is_check_myclub_level", defaults.is_check_myclub_level)),
            ps3_use_http_only=str(raw.get("ps3_use_http_only", defaults.ps3_use_http_only)),
            normalend_all_rate_level=int(raw.get("normalend_all_rate_level", defaults.normalend_all_rate_level)),
            normalend_10_rate_level=int(raw.get("normalend_10_rate_level", defaults.normalend_10_rate_level)),
            log_update_level=int(raw.get("log_update_level", defaults.log_update_level)),
        )

    def to_response(self) -> dict[str, Any]:
        return {
            "normalend_all_rate_level": self.normalend_all_rate_level,
            "normalend_10_rate_level": self.normalend_10_rate_level,
            "manner_warning_at_login": self.manner_warning_at_login,
            "manner_warning_at_result": self.manner_warning_at_result,
            "ntl_allow_rtt_peak": self.ntl_allow_rtt_peak,
            "ntl_allow_rtt_avg": self.ntl_allow_rtt_avg,
            "proto_opt": self.proto_opt,
            "max_division": self.max_division,
            "teamlobby_game_rating_border_normal": self.teamlobby_game_rating_border_normal,
            "teamlobby_game_rating_border_hard": self.teamlobby_game_rating_border_hard,
            "matching_retry_max": self.matching_retry_max,
            "ps3_use_http_only": self.ps3_use_http_only,
            "cheat_border_time": self.cheat_border_time,
            "is_revision_check": self.is_revision_check,
            "quality_check_wait_sec": self.quality_check_wait_sec,
            "trigger_keep_alive": self.trigger_keep_alive,
            "matchrejectpid_max": self.matchrejectpid_max,
            "match_client_timeout_load_timeout": self.match_client_timeout_load_timeout,
            "match_client_timeout_long_outofplay": self.match_client_timeout_long_outofplay,
            "match_client_timeout_init_not_end": self.match_client_timeout_init_not_end,
            "match_client_timeout_cmd_lack": self.match_client_timeout_cmd_lack,
            "is_check_myclub_level": self.is_check_myclub_level,
            "log_update_level": self.log_update_level,
        }


@dataclass
class ServerConfig:
    bind_host: str = "0.0.0.0"
    public_host: str = "127.0.0.1"
    gate_tcp_port: int = DEFAULT_GATE_PORT
    http_port: int = 8080
    stun_udp_port: int = 3478
    gamerelay_udp_port: int = 15000
    db_path: str = "pes18_revived.db"
    dlc_dir: str = "dlc"
    avatars_dir: str = "data/avatars"
    pes_game_dir: str = ""
    log_level: str = "INFO"
    admin_token: str = ""
    admin_localhost_only: bool = False
    http_rate_limit_rpm: int = 0
    max_tcp_connections_per_ip: int = 0
    web_auth_code_policy: str = "localhost_only"
    web_auth_ip_lease_sec: int = 900
    web_cors_origins: list[str] = field(default_factory=list)
    web_require_https: bool = False
    trusted_proxies: list[str] = field(default_factory=list)
    launcher_version_path: str = ""
    store_purchase_enabled: bool = False

    version: str = "1.05.00"
    patch_version: str = "1.05.00"
    dlc_version: str = "4.00"
    livedata_version: str = "0.00"
    eula_version: int = 1
    eula_myclub_version: int = 1
    maintenance_warn: int = 0
    maintenance_time: str = ""

    lobbies: list[LobbyConfig] = field(default_factory=list)
    server_env: ServerEnvConfig = field(default_factory=ServerEnvConfig)

    @classmethod
    def load(cls, path: str | Path) -> "ServerConfig":
        raw: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
        srv = raw.get("server", {})
        game = raw.get("game", {})
        lobbies = [LobbyConfig(**item) for item in raw.get("lobbies", [])]
        server_env = ServerEnvConfig.from_dict(raw.get("server_env"))
        return cls(
            bind_host=srv.get("bind_host", "0.0.0.0"),
            public_host=srv.get("public_host", "127.0.0.1"),
            gate_tcp_port=int(srv.get("gate_tcp_port", DEFAULT_GATE_PORT)),
            http_port=int(srv.get("http_port", 8080)),
            stun_udp_port=int(srv.get("stun_udp_port", 3478)),
            gamerelay_udp_port=int(srv.get("gamerelay_udp_port", 15000)),
            db_path=srv.get("db_path", "pes18_revived.db"),
            dlc_dir=srv.get("dlc_dir", "dlc"),
            avatars_dir=str(srv.get("avatars_dir", "data/avatars") or "data/avatars").strip(),
            pes_game_dir=str(os.environ.get("PES18_GAME_DIR") or srv.get("pes_game_dir", "") or "").strip(),
            log_level=srv.get("log_level", "INFO"),
            admin_token=str(os.environ.get("PES18_ADMIN_TOKEN") or srv.get("admin_token", "")),
            admin_localhost_only=bool(srv.get("admin_localhost_only", False)),
            http_rate_limit_rpm=max(0, int(srv.get("http_rate_limit_rpm", 0) or 0)),
            max_tcp_connections_per_ip=max(0, int(srv.get("max_tcp_connections_per_ip", 0) or 0)),
            web_auth_code_policy=str(srv.get("web_auth_code_policy", "localhost_only") or "localhost_only").strip().lower(),
            web_auth_ip_lease_sec=max(0, int(srv.get("web_auth_ip_lease_sec", 900) or 900)),
            web_cors_origins=[str(o).strip() for o in (srv.get("web_cors_origins") or []) if str(o).strip()],
            web_require_https=bool(srv.get("web_require_https", False)),
            trusted_proxies=[str(p).strip() for p in (srv.get("trusted_proxies") or []) if str(p).strip()],
            launcher_version_path=str(srv.get("launcher_version_path", "") or "").strip(),
            store_purchase_enabled=bool(srv.get("store_purchase_enabled", False)),
            version=str(game.get("version", "1.05.00")),
            patch_version=str(game.get("patch_version", "1.05.00")),
            dlc_version=str(game.get("dlc_version", "4.00")),
            livedata_version=str(game.get("livedata_version", "0.00")),
            eula_version=int(game.get("eula_version", 1)),
            eula_myclub_version=int(game.get("eula_myclub_version", 1)),
            maintenance_warn=int(game.get("maintenance_warn", 0)),
            maintenance_time=str(game.get("maintenance_time", "")),
            lobbies=lobbies,
            server_env=server_env,
        )
