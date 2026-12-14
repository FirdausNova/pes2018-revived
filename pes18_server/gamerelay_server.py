"""Clean-room UDP GameRelay ("SC" / MODE_CS) server for PES 2018 Online Co-op.

Wire protocol reverse-engineered directly from PES2018.exe (PC x64, Patch 1.05.00):
  - Outer RC4-CBC key  (0x142643F58): 16-byte initial envelope key (IV = 0xEA, reset per UDP packet)
  - Handshake PSK      (0x1426469D0): 16-byte plain RC4 key protecting the 4B seed / 16B session key
  - Outer Envelope     (sub_141CDEEF0 / sub_141CDF230):
      byte[0]   : flags (0x80=handshake, 0x40=zlib on bytes[1:], low 6 bits=random salt)
      byte[1..2]: uint16_be RFC 1071 Internet checksum (sub_141CDF1A0) over [flags&~0x40, 0, 0] + payload
      byte[3..] : payload (handshake bytes or Middle Layer packet)
  - Middle Layer       (sub_141CC1040):
      uint32_be pkt_seq
      uint8     mflags (0x80=RTT ping request, 0x40=RTT echo present)
      [optional if 0x40: uint32_be echo_seq, uint8 delay_byte]
      concatenated Inner Layer Lltcp chunks
  - Inner Layer Lltcp  (sub_141CD4080 / sub_141CD29D0 / sub_141CDAA60 / sub_141CDB360):
      uint8  (channel << 4)                     # ch 0=conn ctrl, ch 1=sub-ch ctrl, ch 5=CS members, ch 6..15=data
      uint8  (frame_type << 4) | (has_rel ? 2 : 0) | (has_imm ? 1 : 0)   # frame_type == channel
      uint32_be ack_seq
      [if has_rel (0x02): uint8 (grp_cnt-1), per group: uint32_be base_seq, uint16_be (total_len-1),
                          repeated (uint8 msg_len, bytes[msg_len])]
      [if has_imm (0x01): uint8 dflags (0x80=q0, 0x40=q1), per present queue:
                          uint8 (item_cnt-1), repeated (uint16_be (item_len-1), bytes[item_len])]
  - Control Channel 0  (sub_141CC96D0 / sub_141CC9790):
      1-byte bitfield: 0x80=SYN, 0x40=FIN, 0x20=RST, 0x10=ACK, 0x08=PING, 0x04=PONG
  - Sub-Channel Control 1 (sub_141CD4F30 / sub_141CD5040 / sub_141CBDB55):
      2 bytes: byte[0] flags (0x80=SYN, 0x40=FIN, 0x20=RST, 0x10=ACK), byte[1] sub_channel_id
  - CS Member List Channel 5 (sub_141C796B0 / sub_141C85CE0):
      Server -> Client 1 byte per node: bit7=role (0=server, 1=client), bit6=is_self, bits4..0=node_id (0..31)
  - CS Relayed Data Channels 6..15 (sub_141C79F80 / sub_141C79D4C / sub_141C85960 / sub_141C857B0):
      2-byte big-endian header: bit15=has_dst, bit14=has_src, bits13..9=dst_node_id, bits8..4=src_node_id
      Client -> Server sets has_dst=1, dst=target; Server -> Client rewrites to has_src=1, src=sender.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
import os
import struct
import time
from typing import Any
import zlib

from .config import ServerConfig
from .msgpack_codec import unpackb

log = logging.getLogger("pes18.gamerelay")

# Binary-verified keys from PES2018.exe:
# - LLTCP_CS_OUTER_KEY     : 256-byte MODE_CS ("SC") override key built in sub_140F4B3E0 (a2==0, 0x140F4B7F1..0x140F4BA67)
# - LLTCP_DEFAULT_OUTER_KEY: 16-byte Dlcp default key at VA 0x142643F58 (sub_141CC80D0)
# - LLTCP_HANDSHAKE_PSK    : 16-byte SimpleExchangeKeyExchanger PSK at VA 0x1426469D0 (sub_141CDFB60)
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


# ---------------------------------------------------------------------------
# Crypto & Checksum Primitives (verified against sub_141CD89D0 / 88A0 / 8CA0 / CDF1A0)
# ---------------------------------------------------------------------------


def rc4_crypt(key: bytes, data: bytes) -> bytes:
    """Standard stateless RC4 (sub_141CD89D0 + sub_141CD8DA0)."""
    s = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + s[i] + key[i % klen]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = 0
    j = 0
    for idx, b in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out[idx] = b ^ s[(s[i] + s[j]) & 0xFF]
    return bytes(out)


def rc4_cbc_encrypt(key: bytes, data: bytes, iv: int = LLTCP_RC4_CBC_IV) -> bytes:
    """Per-packet RC4 with 1-byte ciphertext chaining (sub_141CD88A0)."""
    s = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + s[i] + key[i % klen]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = 0
    j = 0
    prev = iv & 0xFF
    for idx, b in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        c = (b ^ prev) ^ s[(s[i] + s[j]) & 0xFF]
        out[idx] = c
        prev = c
    return bytes(out)


def rc4_cbc_decrypt(key: bytes, data: bytes, iv: int = LLTCP_RC4_CBC_IV) -> bytes:
    """Inverse of rc4_cbc_encrypt (sub_141CD8CA0)."""
    s = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + s[i] + key[i % klen]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = 0
    j = 0
    prev = iv & 0xFF
    for idx, c in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out[idx] = (c ^ s[(s[i] + s[j]) & 0xFF]) ^ prev
        prev = c
    return bytes(out)


def rfc1071_checksum(data: bytes) -> int:
    """16-bit one's complement Internet checksum (sub_141CDF1A0)."""
    total = 0
    n = len(data)
    i = 0
    while i + 1 < n:
        total += (data[i] << 8) | data[i + 1]
        i += 2
    if i < n:
        total += data[i] << 8
    total = (total & 0xFFFF) + (total >> 16)
    total = (total & 0xFFFF) + (total >> 16)
    return (~total) & 0xFFFF


# ---------------------------------------------------------------------------
# Outer Envelope (sub_141CDEEF0 / sub_141CDF230)
# ---------------------------------------------------------------------------


def unwrap_outer_packet(raw: bytes, key: bytes) -> tuple[bool, bytes] | None:
    """Decrypt and validate an outer Lltcp UDP datagram.

    Returns (is_handshake, payload) on valid RFC 1071 checksum, or None if invalid.
    """
    if len(raw) < 3:
        return None
    dec = rc4_cbc_decrypt(key, raw)
    flags = dec[0]
    is_handshake = bool(flags & 0x80)
    if flags & 0x40:
        try:
            body = zlib.decompress(dec[1:])
        except zlib.error:
            return None
        plain = bytes([flags & ~0x40]) + body
    else:
        plain = dec
    if len(plain) < 3:
        return None
    expected_cksum = (plain[1] << 8) | plain[2]
    check_buf = bytes([plain[0], 0, 0]) + plain[3:]
    if rfc1071_checksum(check_buf) != expected_cksum:
        return None
    return is_handshake, plain[3:]


def wrap_outer_packet(payload: bytes, key: bytes, *, is_handshake: bool = False, compress: bool = False) -> bytes:
    """Frame with RFC 1071 checksum, optional zlib, and encrypt with RC4-CBC."""
    salt = os.urandom(1)[0] & 0x3F
    flags = (0x80 if is_handshake else 0x00) | salt
    header_zero = bytes([flags, 0, 0]) + payload
    cksum = rfc1071_checksum(header_zero)
    body = struct.pack(">H", cksum) + payload
    if compress and len(body) >= 32:
        zbody = zlib.compress(body, level=6)
        if len(zbody) < len(body):
            plain = bytes([flags | 0x40]) + zbody
            return rc4_cbc_encrypt(key, plain)
    plain = bytes([flags]) + body
    return rc4_cbc_encrypt(key, plain)


# ---------------------------------------------------------------------------
# Middle & Inner Layer Codecs (sub_141CC1040, sub_141CD4080, sub_141CD2740)
# ---------------------------------------------------------------------------


@dataclass
class LltcpChunk:
    channel: int
    frame_type: int
    ack_seq: int
    reliable_groups: list[tuple[int, list[bytes]]] = field(default_factory=list)
    imm_q0: list[bytes] = field(default_factory=list)
    imm_q1: list[bytes] = field(default_factory=list)


@dataclass
class MiddlePacket:
    pkt_seq: int
    rtt_ping: bool
    rtt_echo: tuple[int, int] | None
    chunks: list[LltcpChunk]


def parse_middle_packet(data: bytes) -> MiddlePacket | None:
    if len(data) < 5:
        return None
    pkt_seq, mflags = struct.unpack_from(">IB", data, 0)
    pos = 5
    rtt_ping = bool(mflags & 0x80)
    rtt_echo: tuple[int, int] | None = None
    if mflags & 0x40:
        if len(data) < pos + 5:
            return None
        echo_seq, delay_byte = struct.unpack_from(">IB", data, pos)
        rtt_echo = (echo_seq, delay_byte)
        pos += 5

    chunks: list[LltcpChunk] = []
    n = len(data)
    while pos < n:
        if pos + 6 > n:
            break
        ch = (data[pos] >> 4) & 0x0F
        hdr = data[pos + 1]
        frame_type = (hdr >> 4) & 0x0F
        has_rel = bool(hdr & 0x02)
        has_imm = bool(hdr & 0x01)
        ack_seq = struct.unpack_from(">I", data, pos + 2)[0]
        pos += 6

        rel_groups: list[tuple[int, list[bytes]]] = []
        if has_rel:
            if pos >= n:
                break
            grp_count = data[pos] + 1
            pos += 1
            ok = True
            for _ in range(grp_count):
                if pos + 6 > n:
                    ok = False
                    break
                base_seq, grp_len_m1 = struct.unpack_from(">IH", data, pos)
                pos += 6
                grp_len = grp_len_m1 + 1
                if pos + grp_len > n:
                    ok = False
                    break
                end = pos + grp_len
                msgs: list[bytes] = []
                cur = pos
                while cur < end:
                    mlen = data[cur]
                    cur += 1
                    if mlen == 0 or cur + mlen > end:
                        ok = False
                        break
                    msgs.append(data[cur : cur + mlen])
                    cur += mlen
                if not ok:
                    break
                rel_groups.append((base_seq, msgs))
                pos = end
            if not ok:
                break

        imm_q0: list[bytes] = []
        imm_q1: list[bytes] = []
        if has_imm:
            if pos >= n:
                break
            dflags = data[pos]
            pos += 1
            ok = True
            if dflags & 0x80:
                if pos >= n:
                    break
                cnt0 = data[pos] + 1
                pos += 1
                for _ in range(cnt0):
                    if pos + 2 > n:
                        ok = False
                        break
                    ilen = struct.unpack_from(">H", data, pos)[0] + 1
                    pos += 2
                    if pos + ilen > n:
                        ok = False
                        break
                    imm_q0.append(data[pos : pos + ilen])
                    pos += ilen
            if ok and (dflags & 0x40):
                if pos >= n:
                    break
                cnt1 = data[pos] + 1
                pos += 1
                for _ in range(cnt1):
                    if pos + 2 > n:
                        ok = False
                        break
                    ilen = struct.unpack_from(">H", data, pos)[0] + 1
                    pos += 2
                    if pos + ilen > n:
                        ok = False
                        break
                    imm_q1.append(data[pos : pos + ilen])
                    pos += ilen
            if not ok:
                break

        chunks.append(
            LltcpChunk(
                channel=ch,
                frame_type=frame_type,
                ack_seq=ack_seq,
                reliable_groups=rel_groups,
                imm_q0=imm_q0,
                imm_q1=imm_q1,
            )
        )

    return MiddlePacket(pkt_seq=pkt_seq, rtt_ping=rtt_ping, rtt_echo=rtt_echo, chunks=chunks)


def build_chunk_bytes(chunk: LltcpChunk) -> bytes:
    out = bytearray()
    out.append((chunk.channel & 0x0F) << 4)
    has_rel = bool(chunk.reliable_groups)
    has_imm = bool(chunk.imm_q0 or chunk.imm_q1)
    hdr = ((chunk.frame_type & 0x0F) << 4) | (0x02 if has_rel else 0) | (0x01 if has_imm else 0)
    out.append(hdr)
    out.extend(struct.pack(">I", chunk.ack_seq & 0xFFFFFFFF))

    if has_rel:
        out.append((len(chunk.reliable_groups) - 1) & 0xFF)
        for base_seq, msgs in chunk.reliable_groups:
            body = bytearray()
            for m in msgs:
                if not m or len(m) > 255:
                    raise ValueError(f"Invalid reliable segment length {len(m)}")
                body.append(len(m))
                body.extend(m)
            out.extend(struct.pack(">IH", base_seq & 0xFFFFFFFF, (len(body) - 1) & 0xFFFF))
            out.extend(body)

    if has_imm:
        dflags = (0x80 if chunk.imm_q0 else 0) | (0x40 if chunk.imm_q1 else 0)
        out.append(dflags)
        if chunk.imm_q0:
            out.append((len(chunk.imm_q0) - 1) & 0xFF)
            for item in chunk.imm_q0:
                out.extend(struct.pack(">H", (len(item) - 1) & 0xFFFF))
                out.extend(item)
        if chunk.imm_q1:
            out.append((len(chunk.imm_q1) - 1) & 0xFF)
            for item in chunk.imm_q1:
                out.extend(struct.pack(">H", (len(item) - 1) & 0xFFFF))
                out.extend(item)

    return bytes(out)


def merge_chunks_by_channel(chunks: list[LltcpChunk]) -> list[LltcpChunk]:
    """Merge chunks sharing the same channel ID into one chunk per channel.

    PES2018.exe (sub_141CD4AB5) inserts parsed chunks into a std::map keyed by
    channel ID and aborts the connection if the same channel appears twice in
    one Middle Packet.
    """
    by_ch: dict[int, LltcpChunk] = {}
    for ch in chunks:
        existing = by_ch.get(ch.channel)
        if existing is None:
            by_ch[ch.channel] = LltcpChunk(
                channel=ch.channel,
                frame_type=ch.frame_type,
                ack_seq=ch.ack_seq,
                reliable_groups=[(bseq, list(msgs)) for bseq, msgs in ch.reliable_groups if msgs],
                imm_q0=list(ch.imm_q0),
                imm_q1=list(ch.imm_q1),
            )
            continue
        existing.ack_seq = ch.ack_seq
        for bseq, msgs in ch.reliable_groups:
            if not msgs:
                continue
            if existing.reliable_groups:
                prev_bseq, prev_msgs = existing.reliable_groups[-1]
                if ((prev_bseq + len(prev_msgs)) & 0xFFFFFFFF) == (bseq & 0xFFFFFFFF):
                    prev_msgs.extend(msgs)
                    continue
            existing.reliable_groups.append((bseq, list(msgs)))
        existing.imm_q0.extend(ch.imm_q0)
        existing.imm_q1.extend(ch.imm_q1)
    return [by_ch[k] for k in sorted(by_ch)]


def build_middle_packet(
    pkt_seq: int,
    chunks: list[LltcpChunk],
    *,
    rtt_ping: bool = False,
    rtt_echo: tuple[int, int] | None = None,
) -> bytes:
    mflags = (0x80 if rtt_ping else 0) | (0x40 if rtt_echo is not None else 0)
    out = bytearray(struct.pack(">IB", pkt_seq & 0xFFFFFFFF, mflags))
    if rtt_echo is not None:
        out.extend(struct.pack(">IB", rtt_echo[0] & 0xFFFFFFFF, rtt_echo[1] & 0xFF))
    for ch in chunks:
        out.extend(build_chunk_bytes(ch))
    return bytes(out)


# ---------------------------------------------------------------------------
# Msp Channel 14 Diagnostic Reassembler (sub_140FC7700)
# ---------------------------------------------------------------------------


class _MspStreamSniffer:
    """Reassembles 16-byte framed zlib MsgPack commands on channel 14 for logging."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._expected = 0

    def feed(self, segment: bytes) -> list[dict[str, Any]]:
        decoded: list[dict[str, Any]] = []
        if not segment:
            return decoded
        b0 = segment[0]
        if (b0 & 0x80) == 0:
            if len(segment) < 2:
                return decoded
            self._expected = ((b0 & 0x7F) << 8) | segment[1]
            self._buf = bytearray(segment[2:])
        else:
            clen = b0 & 0x7F
            self._buf.extend(segment[1 : 1 + clen])
        if self._expected > 0 and len(self._buf) >= self._expected:
            raw_z = bytes(self._buf[: self._expected])
            self._buf.clear()
            self._expected = 0
            try:
                raw_mp = zlib.decompress(raw_z)
                obj = unpackb(raw_mp)
                if isinstance(obj, dict):
                    decoded.append(obj)
            except Exception:
                pass
        return decoded


def build_cs_member_list(
    self_node_id: int,
    other_node_ids: list[int],
    *,
    server_node_id: int = CS_SERVER_NODE_ID,
) -> bytes:
    """Build MODE_CS ch=5 node roster (sub_141C85CE0 / sub_141C796B0).

    Each byte encodes one unique node_id (0..31):
      bit 7 (0x80): 0 = server/relay node, 1 = client node
      bit 6 (0x40): 1 = receiving client itself, 0 = other peer
      bits 4..0   : node_id (0..31)
    """
    out = bytearray()
    out.append(server_node_id & 0x1F)
    out.append(0xC0 | (self_node_id & 0x1F))
    for nid in other_node_ids:
        if nid != self_node_id and nid != server_node_id:
            out.append(0x80 | (nid & 0x1F))
    return bytes(out)


def parse_cs_data_envelope(msg: bytes) -> tuple[bool, int, bool, int, bytes] | None:
    """Parse 2-byte MODE_CS ch=6..15 header (sub_141C857B0).

    Returns (has_dst, dst_node_id, has_src, src_node_id, payload) or None.
    """
    if len(msg) < 2:
        return None
    hdr = struct.unpack_from(">H", msg, 0)[0]
    if hdr & 0x000F:
        return None
    has_dst = bool(hdr & 0x8000)
    has_src = bool(hdr & 0x4000)
    dst_id = (hdr >> 9) & 0x1F if has_dst else 0
    src_id = (hdr >> 4) & 0x1F if has_src else 0
    return has_dst, dst_id, has_src, src_id, msg[2:]


def build_cs_data_envelope(
    payload: bytes,
    *,
    dst_node_id: int | None = None,
    src_node_id: int | None = None,
) -> bytes:
    """Build 2-byte MODE_CS ch=6..15 header + payload (sub_141C85960)."""
    hdr = 0
    if dst_node_id is not None:
        hdr |= (0x40 | (dst_node_id & 0x1F)) << 9
    if src_node_id is not None:
        hdr |= (0x400 | (src_node_id & 0x1F)) << 4
    return struct.pack(">H", hdr) + payload


# ---------------------------------------------------------------------------
# Per-Peer Lltcp State & UDP GameRelay Server
# ---------------------------------------------------------------------------


@dataclass
class _ChannelState:
    next_send_seq: int = 0
    recv_ack_seq: int = 0
    has_recv_seq: bool = False
    last_logged_client_ack: int = 0
    unacked_rel: list[tuple[int, bytes, float]] = field(default_factory=list)
    sniffer: _MspStreamSniffer = field(default_factory=_MspStreamSniffer)


@dataclass
class _RelayPeer:
    addr: tuple[str, int]
    session_key: bytes
    seed: bytes
    created_at: float
    last_seen: float
    node_id: int = 0
    ch5_open: bool = False
    ch5_ready: bool = False
    last_ch5_roster: bytes = b""
    open_channels: set[int] = field(default_factory=set)
    pending_relays: dict[int, list[tuple[list[bytes], list[bytes], list[bytes]]]] = field(default_factory=dict)
    send_pkt_seq: int = 0
    recv_pkt_count: int = 0
    data_log_count: int = 0
    retx_log_count: int = 0
    pending_rtt_echo: int | None = None
    channels: dict[int, _ChannelState] = field(default_factory=dict)

    def ch(self, channel_id: int) -> _ChannelState:
        st = self.channels.get(channel_id)
        if st is None:
            st = _ChannelState()
            self.channels[channel_id] = st
        return st


class _GameRelayProtocol(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.transport: asyncio.DatagramTransport | None = None
        self.peers: dict[tuple[str, int], _RelayPeer] = {}

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def _alloc_node_id(self) -> int:
        used = {p.node_id for p in self.peers.values() if p.node_id > 0}
        for nid in range(1, CS_MAX_NODE_ID + 1):
            if nid not in used:
                return nid
        return 1

    def _peer_by_node_id(self, node_id: int) -> _RelayPeer | None:
        for p in self.peers.values():
            if p.node_id == node_id and p.ch5_open:
                return p
        return None

    def _prune_idle_peers(self, now: float) -> None:
        stale = [addr for addr, p in self.peers.items() if now - p.last_seen > PEER_IDLE_TIMEOUT]
        changed = False
        for addr in stale:
            removed = self.peers.pop(addr, None)
            if removed and removed.ch5_open:
                changed = True
        while len(self.peers) > MAX_RELAY_PEERS:
            oldest = min(self.peers, key=lambda a: self.peers[a].last_seen)
            removed = self.peers.pop(oldest, None)
            if removed and removed.ch5_open:
                changed = True
        if changed:
            self._broadcast_ch5_members()

    def _send_middle(self, peer: _RelayPeer, chunks: list[LltcpChunk]) -> None:
        if not self.transport or not chunks:
            return
        merged = merge_chunks_by_channel(chunks)
        rtt_echo = (peer.pending_rtt_echo, 0) if peer.pending_rtt_echo is not None else None
        peer.pending_rtt_echo = None
        mid = build_middle_packet(peer.send_pkt_seq, merged, rtt_ping=False, rtt_echo=rtt_echo)
        peer.send_pkt_seq = (peer.send_pkt_seq + 1) & 0xFFFFFFFF
        wire = wrap_outer_packet(mid, peer.session_key, is_handshake=False)
        self.transport.sendto(wire, peer.addr)

    @staticmethod
    def _record_rel_send(ch_st: _ChannelState, msgs: list[bytes], now: float) -> tuple[int, list[bytes]]:
        start_seq = ch_st.next_send_seq
        for i, m in enumerate(msgs):
            seq = (start_seq + i) & 0xFFFFFFFF
            ch_st.unacked_rel.append((seq, m, now))
        if len(ch_st.unacked_rel) > 64:
            ch_st.unacked_rel = ch_st.unacked_rel[-64:]
        ch_st.next_send_seq = (start_seq + len(msgs)) & 0xFFFFFFFF
        return start_seq, list(msgs)

    @staticmethod
    def _prune_acked_rel(ch_st: _ChannelState, client_ack: int) -> None:
        if not ch_st.unacked_rel:
            return
        remaining: list[tuple[int, bytes, float]] = []
        for seq, m, ts in ch_st.unacked_rel:
            ahead = (client_ack - seq) & 0xFFFFFFFF
            if 0 < ahead < 0x80000000:
                continue
            remaining.append((seq, m, ts))
        ch_st.unacked_rel = remaining

    def _broadcast_ch5_members(self, now: float | None = None) -> None:
        if now is None:
            now = time.monotonic()
        open_peers = [p for p in self.peers.values() if p.ch5_open and p.node_id > 0]
        if not open_peers:
            return
        all_ids = sorted(p.node_id for p in open_peers)
        for p in open_peers:
            if not p.ch5_ready:
                continue
            payload = build_cs_member_list(p.node_id, all_ids)
            if payload == p.last_ch5_roster:
                continue
            p.last_ch5_roster = payload
            ch5 = p.ch(LLTCP_CS_CONTROL_CHANNEL)
            grp = self._record_rel_send(ch5, [payload], now)
            chunk = LltcpChunk(
                channel=LLTCP_CS_CONTROL_CHANNEL,
                frame_type=LLTCP_CS_CONTROL_CHANNEL,
                ack_seq=ch5.recv_ack_seq,
                reliable_groups=[grp],
            )
            log.info(
                "GameRelay CS ch=5 PUSH %s:%d node=%d seq=%d roster=%s hex=%s",
                p.addr[0],
                p.addr[1],
                p.node_id,
                grp[0],
                all_ids,
                payload.hex(),
            )
            self._send_middle(p, [chunk])

    def _deliver_to_peer(
        self,
        dst: _RelayPeer,
        channel: int,
        rel_msgs: list[bytes],
        imm_q0: list[bytes],
        imm_q1: list[bytes],
        now: float | None = None,
    ) -> None:
        if not (rel_msgs or imm_q0 or imm_q1):
            return
        if now is None:
            now = time.monotonic()
        if channel not in dst.open_channels:
            q = dst.pending_relays.setdefault(channel, [])
            if len(q) < 64:
                q.append((list(rel_msgs), list(imm_q0), list(imm_q1)))
            return
        dst_ch = dst.ch(channel)
        out_rel: list[tuple[int, list[bytes]]] = []
        if rel_msgs:
            out_rel.append(self._record_rel_send(dst_ch, rel_msgs, now))
        out_chunk = LltcpChunk(
            channel=channel,
            frame_type=channel,
            ack_seq=dst_ch.recv_ack_seq,
            reliable_groups=out_rel,
            imm_q0=list(imm_q0),
            imm_q1=list(imm_q1),
        )
        self._send_middle(dst, [out_chunk])

    def _flush_pending_relays(self, peer: _RelayPeer, channel: int) -> None:
        queued = peer.pending_relays.pop(channel, None)
        if not queued:
            return
        for rel_msgs, imm_q0, imm_q1 in queued:
            self._deliver_to_peer(peer, channel, rel_msgs, imm_q0, imm_q1)

    def _handle_handshake(
        self,
        addr: tuple[str, int],
        payload: bytes,
        now: float,
        *,
        outer_key: bytes = LLTCP_CS_OUTER_KEY,
        session_key_len: int = LLTCP_CS_SESSION_KEY_LEN,
    ) -> None:
        seed_plain = rc4_crypt(LLTCP_HANDSHAKE_PSK, payload)
        peer = self.peers.get(addr)
        is_same_retry = (
            peer is not None
            and peer.seed == seed_plain
            and len(peer.session_key) == session_key_len
            and peer.send_pkt_seq == 0
        )
        if not is_same_retry:
            old_was_open = peer is not None and peer.ch5_open
            if peer is not None:
                self.peers.pop(addr, None)
            session_key = os.urandom(session_key_len)
            nid = self._alloc_node_id()
            peer = _RelayPeer(
                addr=addr,
                session_key=session_key,
                seed=seed_plain,
                created_at=now,
                last_seen=now,
                node_id=nid,
            )
            self.peers[addr] = peer
            log.info(
                "GameRelay HANDSHAKE NEW %s:%d node=%d seed=%s -> session_key=%s... (%dB, peers=%d)",
                addr[0],
                addr[1],
                nid,
                seed_plain.hex(),
                session_key[:8].hex(),
                len(session_key),
                len(self.peers),
            )
            if old_was_open:
                self._broadcast_ch5_members()
        else:
            assert peer is not None
            peer.last_seen = now
            log.info("GameRelay HANDSHAKE RETRY %s:%d -> resending %dB session_key", addr[0], addr[1], len(peer.session_key))
        enc_key = rc4_crypt(LLTCP_HANDSHAKE_PSK, peer.session_key)
        resp = wrap_outer_packet(enc_key, outer_key, is_handshake=True)
        if self.transport:
            self.transport.sendto(resp, addr)

    def _relay_cs_message(
        self,
        sender: _RelayPeer,
        channel: int,
        msg: bytes,
        *,
        kind: str,
        by_target: dict[tuple[str, int], tuple[_RelayPeer, list[bytes], list[bytes], list[bytes]]],
    ) -> None:
        parsed = parse_cs_data_envelope(msg)
        if parsed is not None:
            has_dst, dst_id, has_src, src_id, inner_payload = parsed
            if has_dst and not has_src:
                dst = self._peer_by_node_id(dst_id)
                if dst is not None:
                    out_msg = build_cs_data_envelope(inner_payload, src_node_id=sender.node_id)
                    bucket = by_target.setdefault(dst.addr, (dst, [], [], []))
                    if kind == "rel":
                        bucket[1].append(out_msg)
                    elif kind == "q0":
                        bucket[2].append(out_msg)
                    else:
                        bucket[3].append(out_msg)
                else:
                    log.info(
                        "GameRelay CS ch=%d drop unknown dst=%d from node=%d (%dB)",
                        channel,
                        dst_id,
                        sender.node_id,
                        len(inner_payload),
                    )
                return
            if not has_dst and not has_src:
                log.info(
                    "GameRelay CS C->S ch=%d %s node=%d (%dB): %s",
                    channel,
                    kind,
                    sender.node_id,
                    len(inner_payload),
                    inner_payload[:48].hex(),
                )
                return
        # Fallback for direct-mode (non-envelope) messages: forward raw to other peers
        for dst in self.peers.values():
            if dst.addr == sender.addr:
                continue
            bucket = by_target.setdefault(dst.addr, (dst, [], [], []))
            if kind == "rel":
                bucket[1].append(msg)
            elif kind == "q0":
                bucket[2].append(msg)
            else:
                bucket[3].append(msg)

    def _handle_control_byte(
        self, peer: _RelayPeer, chunk: LltcpChunk, ctrl_byte: int, via_rel: bool, now: float
    ) -> list[LltcpChunk]:
        ch_st = peer.ch(chunk.channel)
        reply_byte = 0
        if (ctrl_byte & CTRL_SYN) and not (ctrl_byte & CTRL_ACK):
            reply_byte |= CTRL_SYN | CTRL_ACK
        if (ctrl_byte & CTRL_FIN) and not (ctrl_byte & CTRL_ACK):
            reply_byte |= CTRL_FIN | CTRL_ACK
        if ctrl_byte & CTRL_PING:
            reply_byte |= CTRL_PONG
        log.info(
            "GameRelay CTRL %s:%d ch=%d ft=%d byte=0x%02x (ack=%d) -> reply=0x%02x",
            peer.addr[0],
            peer.addr[1],
            chunk.channel,
            chunk.frame_type,
            ctrl_byte,
            chunk.ack_seq,
            reply_byte,
        )
        if reply_byte == 0:
            return []
        payload = bytes([reply_byte])
        if via_rel:
            grp = self._record_rel_send(ch_st, [payload], now)
            return [
                LltcpChunk(
                    channel=chunk.channel,
                    frame_type=chunk.frame_type,
                    ack_seq=ch_st.recv_ack_seq,
                    reliable_groups=[grp],
                )
            ]
        return [
            LltcpChunk(
                channel=chunk.channel,
                frame_type=chunk.frame_type,
                ack_seq=ch_st.recv_ack_seq,
                imm_q0=[payload] if chunk.imm_q0 else [],
                imm_q1=[payload] if (not chunk.imm_q0 and chunk.imm_q1) else [],
            )
        ]

    def _handle_subch_control(
        self,
        peer: _RelayPeer,
        chunk: LltcpChunk,
        msg: bytes,
        via_rel: bool,
        now: float,
    ) -> tuple[list[LltcpChunk], bool, list[int]]:
        """Handle 2-byte ch=1 sub-channel open/close control (sub_141CD4F30 / sub_141CBDB55).

        Returns (reply_chunks, roster_changed, newly_opened_channels).
        """
        if len(msg) < 2:
            log.info("GameRelay ch=1 short %s:%d (%dB): %s", peer.addr[0], peer.addr[1], len(msg), msg.hex())
            return [], False, []
        flags = msg[0]
        sub_ch = msg[1]
        reply_flags = 0
        roster_changed = False
        opened: list[int] = []

        if (flags & CTRL_SYN) and not (flags & CTRL_ACK):
            reply_flags = CTRL_SYN | CTRL_ACK
            if sub_ch not in peer.open_channels:
                peer.open_channels.add(sub_ch)
                opened.append(sub_ch)
            if sub_ch == LLTCP_CS_CONTROL_CHANNEL and not peer.ch5_open:
                peer.ch5_open = True
                roster_changed = True
        elif (flags & CTRL_FIN) and not (flags & CTRL_ACK):
            reply_flags = CTRL_FIN | CTRL_ACK
            peer.open_channels.discard(sub_ch)
            peer.pending_relays.pop(sub_ch, None)
            if sub_ch == LLTCP_CS_CONTROL_CHANNEL and peer.ch5_open:
                peer.ch5_open = False
                peer.ch5_ready = False
                peer.last_ch5_roster = b""
                roster_changed = True
        elif flags & CTRL_RST:
            peer.open_channels.discard(sub_ch)
            peer.pending_relays.pop(sub_ch, None)
            if sub_ch == LLTCP_CS_CONTROL_CHANNEL and peer.ch5_open:
                peer.ch5_open = False
                peer.ch5_ready = False
                peer.last_ch5_roster = b""
                roster_changed = True

        log.info(
            "GameRelay SUBCH %s:%d node=%d ch=1 flags=0x%02x sub_ch=%d -> reply=0x%02x (open=%s)",
            peer.addr[0],
            peer.addr[1],
            peer.node_id,
            flags,
            sub_ch,
            reply_flags,
            sorted(peer.open_channels),
        )
        if reply_flags == 0:
            return [], roster_changed, opened

        ch_st = peer.ch(chunk.channel)
        payload = bytes([reply_flags, sub_ch])
        if via_rel:
            grp = self._record_rel_send(ch_st, [payload], now)
            return (
                [
                    LltcpChunk(
                        channel=chunk.channel,
                        frame_type=chunk.frame_type,
                        ack_seq=ch_st.recv_ack_seq,
                        reliable_groups=[grp],
                    )
                ],
                roster_changed,
                opened,
            )
        return (
            [
                LltcpChunk(
                    channel=chunk.channel,
                    frame_type=chunk.frame_type,
                    ack_seq=ch_st.recv_ack_seq,
                    imm_q0=[payload] if chunk.imm_q0 else [],
                    imm_q1=[payload] if (not chunk.imm_q0 and chunk.imm_q1) else [],
                )
            ],
            roster_changed,
            opened,
        )

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if not data or len(data) > MAX_UDP_PACKET:
            return
        now = time.monotonic()
        self._prune_idle_peers(now)

        peer = self.peers.get(addr)
        # 1. Try session_key first if peer already completed handshake
        unwrapped: tuple[bool, bytes] | None = None
        if peer is not None:
            unwrapped = unwrap_outer_packet(data, peer.session_key)
        # 2. Fall back to MODE_CS 256B outer key (or 16B default outer key) for handshake
        if unwrapped is None:
            for cand_key, sk_len in (
                (LLTCP_CS_OUTER_KEY, LLTCP_CS_SESSION_KEY_LEN),
                (LLTCP_DEFAULT_OUTER_KEY, LLTCP_DEFAULT_SESSION_KEY_LEN),
            ):
                hs = unwrap_outer_packet(data, cand_key)
                if hs is not None and hs[0]:
                    self._handle_handshake(addr, hs[1], now, outer_key=cand_key, session_key_len=sk_len)
                    return
            log.info(
                "GameRelay unknown UDP %s:%d (%dB) raw=%s",
                addr[0],
                addr[1],
                len(data),
                data[:24].hex(),
            )
            return

        is_handshake, mid_bytes = unwrapped
        if peer is None:
            return
        peer.last_seen = now
        if is_handshake:
            sk_len = len(peer.session_key)
            okey = LLTCP_CS_OUTER_KEY if sk_len == LLTCP_CS_SESSION_KEY_LEN else LLTCP_DEFAULT_OUTER_KEY
            self._handle_handshake(addr, mid_bytes, now, outer_key=okey, session_key_len=sk_len)
            return

        mid = parse_middle_packet(mid_bytes)
        if mid is None:
            log.info("GameRelay %s:%d unparseable middle (%dB) hex=%s", addr[0], addr[1], len(mid_bytes), mid_bytes[:32].hex())
            return

        peer.recv_pkt_count += 1
        if peer.recv_pkt_count <= 8:
            log.info(
                "GameRelay SECURE %s:%d node=%d pkt_seq=%d rtt_ping=%s chunks=%s",
                addr[0],
                addr[1],
                peer.node_id,
                mid.pkt_seq,
                mid.rtt_ping,
                [(c.channel, c.frame_type, c.ack_seq, len(c.reliable_groups), len(c.imm_q0), len(c.imm_q1)) for c in mid.chunks],
            )

        if mid.rtt_ping:
            peer.pending_rtt_echo = mid.pkt_seq

        reply_chunks: list[LltcpChunk] = []
        roster_changed = False
        newly_opened_channels: list[int] = []
        peer_closed = False

        for ch in mid.chunks:
            ch_st = peer.ch(ch.channel)
            self._prune_acked_rel(ch_st, ch.ack_seq)
            if ch.channel == LLTCP_CS_CONTROL_CHANNEL:
                if ch.ack_seq > ch_st.last_logged_client_ack:
                    ch_st.last_logged_client_ack = ch.ack_seq
                    log.info(
                        "GameRelay CS ch=5 ACKED %s:%d node=%d client_ack=%d unacked=%d",
                        addr[0],
                        addr[1],
                        peer.node_id,
                        ch.ack_seq,
                        len(ch_st.unacked_rel),
                    )
                if peer.ch5_open and not peer.ch5_ready:
                    peer.ch5_ready = True
                    roster_changed = True

            prev_ack = ch_st.recv_ack_seq if ch_st.has_recv_seq else None
            got_reliable = False
            new_rel_msgs: list[bytes] = []
            for base_seq, msgs in ch.reliable_groups:
                if not msgs:
                    continue
                got_reliable = True
                for i, m in enumerate(msgs):
                    seg_seq = (base_seq + i) & 0xFFFFFFFF
                    if prev_ack is not None:
                        behind = (prev_ack - seg_seq) & 0xFFFFFFFF
                        if 0 < behind < 0x80000000:
                            continue
                    new_rel_msgs.append(m)
                end_seq = (base_seq + len(msgs)) & 0xFFFFFFFF
                if not ch_st.has_recv_seq or ((end_seq - ch_st.recv_ack_seq) & 0xFFFFFFFF) < 0x80000000:
                    ch_st.recv_ack_seq = end_seq
                    ch_st.has_recv_seq = True

            sent_reply_for_ch = False
            if ch.channel == LLTCP_CONTROL_CHANNEL:
                # Handle Lltcp connection control messages on channel 0 (SYN/FIN/RST/ACK/PING/PONG)
                for m in new_rel_msgs:
                    if len(m) == 1:
                        if m[0] & (CTRL_FIN | CTRL_RST):
                            peer_closed = True
                        out = self._handle_control_byte(peer, ch, m[0], via_rel=True, now=now)
                        if out:
                            reply_chunks.extend(out)
                            sent_reply_for_ch = True
                    else:
                        log.info("GameRelay ch=0 rel %s:%d (%dB): %s", addr[0], addr[1], len(m), m[:32].hex())
                for m in ch.imm_q0 + ch.imm_q1:
                    if len(m) == 1:
                        if m[0] & (CTRL_FIN | CTRL_RST):
                            peer_closed = True
                        out = self._handle_control_byte(peer, ch, m[0], via_rel=False, now=now)
                        if out:
                            reply_chunks.extend(out)
                            sent_reply_for_ch = True
                    else:
                        log.info("GameRelay ch=0 imm %s:%d (%dB): %s", addr[0], addr[1], len(m), m[:32].hex())
                if got_reliable and not sent_reply_for_ch:
                    reply_chunks.append(LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=ch_st.recv_ack_seq))
                    sent_reply_for_ch = True
            elif ch.channel == LLTCP_SUBCH_CONTROL_CHANNEL:
                # Handle Lltcp sub-channel open/close control on channel 1 (2B: flags, sub_ch)
                for m in new_rel_msgs:
                    out, chg, opened = self._handle_subch_control(peer, ch, m, via_rel=True, now=now)
                    if out:
                        reply_chunks.extend(out)
                        sent_reply_for_ch = True
                    if chg:
                        roster_changed = True
                    newly_opened_channels.extend(opened)
                for m in ch.imm_q0 + ch.imm_q1:
                    out, chg, opened = self._handle_subch_control(peer, ch, m, via_rel=False, now=now)
                    if out:
                        reply_chunks.extend(out)
                        sent_reply_for_ch = True
                    if chg:
                        roster_changed = True
                    newly_opened_channels.extend(opened)
                if got_reliable and not sent_reply_for_ch:
                    reply_chunks.append(LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=ch_st.recv_ack_seq))
                    sent_reply_for_ch = True
            elif ch.channel < LLTCP_APP_MIN_CHANNEL:
                # Internal transport channels 2..4: ACK locally, do not relay
                for m in new_rel_msgs:
                    log.info("GameRelay ch=%d rel %s:%d (%dB): %s", ch.channel, addr[0], addr[1], len(m), m[:32].hex())
                for m in ch.imm_q0 + ch.imm_q1:
                    log.info("GameRelay ch=%d imm %s:%d (%dB): %s", ch.channel, addr[0], addr[1], len(m), m[:32].hex())
                if got_reliable:
                    reply_chunks.append(LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=ch_st.recv_ack_seq))
                    sent_reply_for_ch = True
            elif ch.channel == LLTCP_CS_CONTROL_CHANNEL:
                # Channel 5 is CS server->client member list; ACK any client chunks locally
                for m in new_rel_msgs:
                    log.info("GameRelay ch=5 rel %s:%d (%dB): %s", addr[0], addr[1], len(m), m[:48].hex())
                for m in ch.imm_q0 + ch.imm_q1:
                    log.info("GameRelay ch=5 imm %s:%d (%dB): %s", addr[0], addr[1], len(m), m[:48].hex())
                if got_reliable:
                    reply_chunks.append(LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=ch_st.recv_ack_seq))
                    sent_reply_for_ch = True
            else:
                # MODE_CS data channels 6..15 (e.g. ch=14 Msp reliable, ch=15 Msp unreliable)
                by_target: dict[tuple[str, int], tuple[_RelayPeer, list[bytes], list[bytes], list[bytes]]] = {}
                for m in new_rel_msgs:
                    if peer.data_log_count < 30:
                        peer.data_log_count += 1
                        log.info(
                            "GameRelay APP ch=%d ft=%d rel %s:%d node=%d (%dB): %s",
                            ch.channel,
                            ch.frame_type,
                            addr[0],
                            addr[1],
                            peer.node_id,
                            len(m),
                            m[:48].hex(),
                        )
                    parsed = parse_cs_data_envelope(m)
                    sniff_bytes = parsed[4] if parsed is not None else m
                    if ch.channel == LLTCP_MSP_RELIABLE_CH:
                        for cmd in ch_st.sniffer.feed(sniff_bytes):
                            log.info(
                                "GameRelay Msp ch=%d %s:%d node=%d msgid=%r keys=%s",
                                ch.channel,
                                addr[0],
                                addr[1],
                                peer.node_id,
                                cmd.get("msgid"),
                                list(cmd.keys())[:10],
                            )
                    self._relay_cs_message(peer, ch.channel, m, kind="rel", by_target=by_target)
                for m in ch.imm_q0:
                    if peer.data_log_count < 30:
                        peer.data_log_count += 1
                        log.info(
                            "GameRelay APP ch=%d ft=%d q0 %s:%d node=%d (%dB): %s",
                            ch.channel,
                            ch.frame_type,
                            addr[0],
                            addr[1],
                            peer.node_id,
                            len(m),
                            m[:48].hex(),
                        )
                    self._relay_cs_message(peer, ch.channel, m, kind="q0", by_target=by_target)
                for m in ch.imm_q1:
                    if peer.data_log_count < 30:
                        peer.data_log_count += 1
                        log.info(
                            "GameRelay APP ch=%d ft=%d q1 %s:%d node=%d (%dB): %s",
                            ch.channel,
                            ch.frame_type,
                            addr[0],
                            addr[1],
                            peer.node_id,
                            len(m),
                            m[:48].hex(),
                        )
                    self._relay_cs_message(peer, ch.channel, m, kind="q1", by_target=by_target)
                for dst, r_msgs, q0_msgs, q1_msgs in by_target.values():
                    self._deliver_to_peer(dst, ch.channel, r_msgs, q0_msgs, q1_msgs, now=now)
                if got_reliable:
                    reply_chunks.append(LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=ch_st.recv_ack_seq))
                    sent_reply_for_ch = True

            # Retransmit unacked reliable messages on this channel if the client still reports an older ack_seq
            if not sent_reply_for_ch and ch_st.unacked_rel and (now - ch_st.unacked_rel[0][2]) >= 0.08:
                base_seq = ch_st.unacked_rel[0][0]
                retx_msgs: list[bytes] = []
                expected_seq = base_seq
                new_unacked: list[tuple[int, bytes, float]] = []
                for idx_u, (u_seq, u_msg, u_ts) in enumerate(ch_st.unacked_rel):
                    if u_seq == expected_seq and len(retx_msgs) < 8:
                        retx_msgs.append(u_msg)
                        expected_seq = (expected_seq + 1) & 0xFFFFFFFF
                        new_unacked.append((u_seq, u_msg, now))
                    else:
                        new_unacked.append((u_seq, u_msg, u_ts))
                ch_st.unacked_rel = new_unacked
                if retx_msgs:
                    if peer.retx_log_count < 10:
                        peer.retx_log_count += 1
                        log.info(
                            "GameRelay RETX %s:%d node=%d ch=%d base_seq=%d cnt=%d (client_ack=%d)",
                            addr[0],
                            addr[1],
                            peer.node_id,
                            ch.channel,
                            base_seq,
                            len(retx_msgs),
                            ch.ack_seq,
                        )
                    reply_chunks.append(
                        LltcpChunk(
                            channel=ch.channel,
                            frame_type=ch.channel,
                            ack_seq=ch_st.recv_ack_seq,
                            reliable_groups=[(base_seq, retx_msgs)],
                        )
                    )

        if reply_chunks or peer.pending_rtt_echo is not None:
            if not reply_chunks:
                # Pure RTT echo without data: send empty middle packet
                if self.transport:
                    mid_out = build_middle_packet(
                        peer.send_pkt_seq,
                        [],
                        rtt_ping=False,
                        rtt_echo=(peer.pending_rtt_echo or 0, 0),
                    )
                    peer.send_pkt_seq = (peer.send_pkt_seq + 1) & 0xFFFFFFFF
                    peer.pending_rtt_echo = None
                    self.transport.sendto(wrap_outer_packet(mid_out, peer.session_key, is_handshake=False), peer.addr)
            else:
                self._send_middle(peer, reply_chunks)

        if peer_closed and peer.ch5_open:
            peer.ch5_open = False
            peer.ch5_ready = False
            peer.last_ch5_roster = b""
            peer.open_channels.clear()
            peer.pending_relays.clear()
            roster_changed = True

        # Broadcast updated ch=5 member list to all peers whose ch=5 receiver is ready
        if roster_changed:
            self._broadcast_ch5_members(now=now)

        # Flush any relayed frames that arrived before this peer opened its data channel
        for opened_ch in newly_opened_channels:
            if opened_ch >= LLTCP_DATA_MIN_CHANNEL:
                self._flush_pending_relays(peer, opened_ch)


class Pes18GameRelayServer:
    """Asyncio UDP GameRelay server for MODE_CS ("SC") Online Co-op sessions."""

    def __init__(self, cfg: ServerConfig) -> None:
        self.cfg = cfg
        self._transport: asyncio.DatagramTransport | None = None
        self._protocol: _GameRelayProtocol | None = None

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        transport, protocol = await loop.create_datagram_endpoint(
            _GameRelayProtocol,
            local_addr=(self.cfg.bind_host, self.cfg.gamerelay_udp_port),
        )
        self._transport = transport
        self._protocol = protocol  # type: ignore[assignment]
        sockname = transport.get_extra_info("sockname")
        log.info("PES 2018 UDP GameRelay (SC/Lltcp) server listening on %s", sockname)

    @property
    def bound_port(self) -> int:
        if not self._transport:
            return self.cfg.gamerelay_udp_port
        return int(self._transport.get_extra_info("sockname")[1])

    async def stop(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None
            self._protocol = None
