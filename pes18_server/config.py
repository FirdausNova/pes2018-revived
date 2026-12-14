"""Configuration and binary-verified protocol constants for PES 2018 (PC, Patch 1.05.00).

All build-dependent constants below were verified directly against:
  Target: E:\\Pro Evolution Soccer 2018\\PES2018.exe (ImageBase 0x140000000, Patch 1.05.00)
"""

from __future__ import annotations

import json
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


@dataclass
class LobbyConfig:
    lobby_id: int
    name: str
    lobby_type: str = "FREE"
    player_num_max: int = 100
    gamerelay_index: int = 0


@dataclass
class ServerConfig:
    bind_host: str = "0.0.0.0"
    public_host: str = "127.0.0.1"
    gate_tcp_port: int = DEFAULT_GATE_PORT
    http_port: int = 8080
    stun_udp_port: int = 3478
    gamerelay_udp_port: int = 15000
    db_path: str = "pes18_revived.db"
    log_level: str = "INFO"

    version: str = "1.05.00"
    patch_version: str = "1.05.00"
    dlc_version: str = "4.00"
    livedata_version: str = "0.00"
    eula_version: int = 1
    eula_myclub_version: int = 1
    maintenance_warn: int = 0
    maintenance_time: str = ""

    lobbies: list[LobbyConfig] = field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path) -> "ServerConfig":
        raw: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
        srv = raw.get("server", {})
        game = raw.get("game", {})
        lobbies = [LobbyConfig(**item) for item in raw.get("lobbies", [])]
        return cls(
            bind_host=srv.get("bind_host", "0.0.0.0"),
            public_host=srv.get("public_host", "127.0.0.1"),
            gate_tcp_port=int(srv.get("gate_tcp_port", DEFAULT_GATE_PORT)),
            http_port=int(srv.get("http_port", 8080)),
            stun_udp_port=int(srv.get("stun_udp_port", 3478)),
            gamerelay_udp_port=int(srv.get("gamerelay_udp_port", 15000)),
            db_path=srv.get("db_path", "pes18_revived.db"),
            log_level=srv.get("log_level", "INFO"),
            version=str(game.get("version", "1.05.00")),
            patch_version=str(game.get("patch_version", "1.05.00")),
            dlc_version=str(game.get("dlc_version", "4.00")),
            livedata_version=str(game.get("livedata_version", "0.00")),
            eula_version=int(game.get("eula_version", 1)),
            eula_myclub_version=int(game.get("eula_myclub_version", 1)),
            maintenance_warn=int(game.get("maintenance_warn", 0)),
            maintenance_time=str(game.get("maintenance_time", "")),
            lobbies=lobbies,
        )
