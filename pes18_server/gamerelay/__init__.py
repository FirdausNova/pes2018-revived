"""Modular UDP GameRelay ("SC" / MODE_CS / Lltcp) package for PES 2018.

Reverse-engineered directly from PES2018.exe (PC x64, Patch 1.05.00, IDA Pro Hex-Rays):
  - constants.py  : binary-verified outer keys, PSK, channel IDs, flags & limits
  - crypto.py     : RC4, RC4-CBC, RFC 1071 checksum, and outer envelope codecs
  - packets.py    : Middle/Inner Lltcp chunk codecs, ch=5 roster, 2B CS envelopes, Msp sniffer
  - cs_routing.py : MODE_CS channel-mode routing (Mode 0/1/2/3, ch=9 lockstep, TX-unlock)
  - state.py      : per-peer & per-channel reliable sequence / retransmission state
  - control.py    : ch=0 connection control and ch=1 sub-channel open/close handlers
  - peers.py      : peer registry, handshake, ch=5 roster push & frame delivery mixin
  - protocol.py   : asyncio DatagramProtocol & Pes18GameRelayServer
"""

from .constants import (
    CS_MAX_NODE_ID,
    CS_SERVER_NODE_ID,
    CTRL_ACK,
    CTRL_FIN,
    CTRL_PING,
    CTRL_PONG,
    CTRL_RST,
    CTRL_SYN,
    LLTCP_APP_MIN_CHANNEL,
    LLTCP_CONTROL_CHANNEL,
    LLTCP_CS_CONTROL_CHANNEL,
    LLTCP_CS_OUTER_KEY,
    LLTCP_CS_SESSION_KEY_LEN,
    LLTCP_DATA_MIN_CHANNEL,
    LLTCP_DEFAULT_OUTER_KEY,
    LLTCP_DEFAULT_SESSION_KEY_LEN,
    LLTCP_HANDSHAKE_PSK,
    LLTCP_MSP_RELIABLE_CH,
    LLTCP_MSP_UNRELIABLE_CH,
    LLTCP_OUTER_KEY,
    LLTCP_RC4_CBC_IV,
    LLTCP_SUBCH_CONTROL_CHANNEL,
    MAX_RELAY_PEERS,
    MAX_UDP_PACKET,
    PEER_IDLE_TIMEOUT,
)
from .crypto import (
    rc4_cbc_decrypt,
    rc4_cbc_encrypt,
    rc4_crypt,
    rfc1071_checksum,
    unwrap_outer_packet,
    wrap_outer_packet,
)
from .cs_routing import (
    CS_TX_UNLOCK_RETRY_INTERVAL,
    MODE_CS_BROADCAST_CHANNELS,
    MODE_CS_DIRECT_CHANNELS,
    MODE_CS_LOCKSTEP_CHANNELS,
    MODE_CS_SERVER_SINK_CHANNELS,
    MODE_CS_UNICAST_CHANNELS,
    build_cs_ch9_envelope,
    extract_msp_sniff_bytes,
    parse_cs_ch9_envelope,
    route_cs_channel_message,
    should_send_tx_unlock_ack,
)
from .packets import (
    LltcpChunk,
    MiddlePacket,
    _MspStreamSniffer,
    build_chunk_bytes,
    build_cs_data_envelope,
    build_cs_member_list,
    build_middle_packet,
    merge_chunks_by_channel,
    parse_cs_data_envelope,
    parse_middle_packet,
)
from .protocol import Pes18GameRelayServer, _GameRelayProtocol
from .state import _ChannelState, _RelayPeer

__all__ = [
    "CS_MAX_NODE_ID",
    "CS_SERVER_NODE_ID",
    "CS_TX_UNLOCK_RETRY_INTERVAL",
    "CTRL_ACK",
    "CTRL_FIN",
    "CTRL_PING",
    "CTRL_PONG",
    "CTRL_RST",
    "CTRL_SYN",
    "LLTCP_APP_MIN_CHANNEL",
    "LLTCP_CONTROL_CHANNEL",
    "LLTCP_CS_CONTROL_CHANNEL",
    "LLTCP_CS_OUTER_KEY",
    "LLTCP_CS_SESSION_KEY_LEN",
    "LLTCP_DATA_MIN_CHANNEL",
    "LLTCP_DEFAULT_OUTER_KEY",
    "LLTCP_DEFAULT_SESSION_KEY_LEN",
    "LLTCP_HANDSHAKE_PSK",
    "LLTCP_MSP_RELIABLE_CH",
    "LLTCP_MSP_UNRELIABLE_CH",
    "LLTCP_OUTER_KEY",
    "LLTCP_RC4_CBC_IV",
    "LLTCP_SUBCH_CONTROL_CHANNEL",
    "MAX_RELAY_PEERS",
    "MAX_UDP_PACKET",
    "MODE_CS_BROADCAST_CHANNELS",
    "MODE_CS_DIRECT_CHANNELS",
    "MODE_CS_LOCKSTEP_CHANNELS",
    "MODE_CS_SERVER_SINK_CHANNELS",
    "MODE_CS_UNICAST_CHANNELS",
    "PEER_IDLE_TIMEOUT",
    "LltcpChunk",
    "MiddlePacket",
    "Pes18GameRelayServer",
    "_ChannelState",
    "_GameRelayProtocol",
    "_MspStreamSniffer",
    "_RelayPeer",
    "build_chunk_bytes",
    "build_cs_ch9_envelope",
    "build_cs_data_envelope",
    "build_cs_member_list",
    "build_middle_packet",
    "extract_msp_sniff_bytes",
    "merge_chunks_by_channel",
    "parse_cs_ch9_envelope",
    "parse_cs_data_envelope",
    "parse_middle_packet",
    "rc4_cbc_decrypt",
    "rc4_cbc_encrypt",
    "rc4_crypt",
    "rfc1071_checksum",
    "route_cs_channel_message",
    "should_send_tx_unlock_ack",
    "unwrap_outer_packet",
    "wrap_outer_packet",
]
