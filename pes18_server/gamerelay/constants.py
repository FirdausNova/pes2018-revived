"""Binary-verified constants for PES 2018 UDP GameRelay ("SC" / MODE_CS / Lltcp).

Extracted from PES2018.exe (PC x64, Patch 1.05.00, IDA Pro Hex-Rays):
  - LLTCP_CS_OUTER_KEY     : 256-byte MODE_CS ("SC") override key built in sub_140F4B3E0 (0x140F4B7F1..0x140F4BA67)
  - LLTCP_DEFAULT_OUTER_KEY: 16-byte Dlcp default key at VA 0x142643F58 (sub_141CC80D0)
  - LLTCP_HANDSHAKE_PSK    : 16-byte SimpleExchangeKeyExchanger PSK at VA 0x1426469D0 (sub_141CDFB60)
"""

from __future__ import annotations

LLTCP_CS_OUTER_KEY = bytes.fromhex(
    "c03ba3fcf2b1988afcc6d2aa69180880563ef6020015cf73bec5cb694b5b6f9c"
    "d24b88778222c8fffb9129e749296bbc60a87fa37e42d4b5c859f6bb555306cb"
    "2e377b75f700077d4adf7dae97c89c43903492cb428e6aad23df9cbb616c0118"
    "3d1315e7931052c5301496aa8b24ac6c47c90bfe8983b1e6c0aad3a0ae422cae"
    "6fd12d565a1f3edfcdecfa30644171b85a5be37cd775c946d472ab06cf427283"
    "6c1ebf0e9fcdc37dd4a8d3e5a1479810427aeea3660f36e8593eef038ae32d8e"
    "8599b97f7565316bdb1946d6866dd1ee3b01519717b72bad633acced934b78ac"
    "9e3ab13ea9eebf127c453f934d0ac7f20a561be06346f45464face6d6f358b22"
)
LLTCP_DEFAULT_OUTER_KEY = bytes.fromhex("90fed75b368f7d5c5969fa7100b49c11")  # VA 0x142643F58
LLTCP_OUTER_KEY = LLTCP_CS_OUTER_KEY
LLTCP_CS_SESSION_KEY_LEN = 256  # sub_140F4B3E0: v38 = 256 (verified in sub_141CE0270)
LLTCP_DEFAULT_SESSION_KEY_LEN = 16  # sub_141CC80A0: *(a1 + 64) = 16
LLTCP_HANDSHAKE_PSK = bytes.fromhex("a977d392db0e55b99d1641c2d4f82739")  # VA 0x1426469D0
LLTCP_RC4_CBC_IV = 0xEA  # sub_141CD8BC0: *(_WORD *)(a1 + 9) = 0xEAEA

LLTCP_CONTROL_CHANNEL = 0  # Internal Lltcp connection control channel (SYN/FIN/RST/ACK/PING/PONG)
LLTCP_SUBCH_CONTROL_CHANNEL = 1  # Internal Lltcp sub-channel open/close channel (2B: flags, sub_ch)
LLTCP_APP_MIN_CHANNEL = 5  # VA 0x141C84790: mov al, 5; ret (user app channels 5..15)
LLTCP_CS_CONTROL_CHANNEL = 5  # VA 0x141C76D70: MODE_CS server->client member list channel
LLTCP_DATA_MIN_CHANNEL = 6  # VA 0x141C76D80: MODE_CS relayed/direct data channels 6..15
LLTCP_MSP_RELIABLE_CH = 14
LLTCP_MSP_UNRELIABLE_CH = 15

CS_SERVER_NODE_ID = 0
CS_MAX_NODE_ID = 31

CTRL_SYN = 0x80
CTRL_FIN = 0x40
CTRL_RST = 0x20
CTRL_ACK = 0x10
CTRL_PING = 0x08
CTRL_PONG = 0x04

MAX_RELAY_PEERS = 256
PEER_IDLE_TIMEOUT = 120.0
MAX_UDP_PACKET = 4096
