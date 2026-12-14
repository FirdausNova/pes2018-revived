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
      uint8  (channel << 4)                     # ch 5=control, ch 14=Msp reliable, ch 15=Msp unreliable
      uint8  (frame_type << 4) | (has_rel ? 2 : 0) | (has_imm ? 1 : 0)
      uint32_be ack_seq
      [if has_rel (0x02): uint8 (grp_cnt-1), per group: uint32_be base_seq, uint16_be (total_len-1),
                          repeated (uint8 msg_len, bytes[msg_len])]
      [if has_imm (0x01): uint8 dflags (0x80=q0, 0x40=q1), per present queue:
                          uint8 (item_cnt-1), repeated (uint16_be (item_len-1), bytes[item_len])]
  - Control Channel 5  (sub_141CC96D0 / sub_141CD8F40):
      1-byte bitfield: 0x80=SYN, 0x40=FIN, 0x20=RST, 0x10=ACK, 0x08=PING, 0x04=PONG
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
LLTCP_APP_MIN_CHANNEL = 5  # VA 0x141C84790: mov al, 5; ret (user app channels 5..15)
LLTCP_MSP_RELIABLE_CH = 14
LLTCP_MSP_UNRELIABLE_CH = 15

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


# ---------------------------------------------------------------------------
# Per-Peer Lltcp State & UDP GameRelay Server
# ---------------------------------------------------------------------------


@dataclass
class _ChannelState:
    next_send_seq: int = 0
    recv_ack_seq: int = 0
    has_recv_seq: bool = False
    sniffer: _MspStreamSniffer = field(default_factory=_MspStreamSniffer)


@dataclass
class _RelayPeer:
    addr: tuple[str, int]
    session_key: bytes
    seed: bytes
    created_at: float
    last_seen: float
    send_pkt_seq: int = 0
    recv_pkt_count: int = 0
    data_log_count: int = 0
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

    def _prune_idle_peers(self, now: float) -> None:
        stale = [addr for addr, p in self.peers.items() if now - p.last_seen > PEER_IDLE_TIMEOUT]
        for addr in stale:
            self.peers.pop(addr, None)
        while len(self.peers) > MAX_RELAY_PEERS:
            oldest = min(self.peers, key=lambda a: self.peers[a].last_seen)
            self.peers.pop(oldest, None)

    def _send_middle(self, peer: _RelayPeer, chunks: list[LltcpChunk]) -> None:
        if not self.transport or not chunks:
            return
        rtt_echo = (peer.pending_rtt_echo, 0) if peer.pending_rtt_echo is not None else None
        peer.pending_rtt_echo = None
        mid = build_middle_packet(peer.send_pkt_seq, chunks, rtt_ping=False, rtt_echo=rtt_echo)
        peer.send_pkt_seq = (peer.send_pkt_seq + 1) & 0xFFFFFFFF
        wire = wrap_outer_packet(mid, peer.session_key, is_handshake=False)
        self.transport.sendto(wire, peer.addr)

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
            session_key = os.urandom(session_key_len)
            peer = _RelayPeer(
                addr=addr,
                session_key=session_key,
                seed=seed_plain,
                created_at=now,
                last_seen=now,
            )
            self.peers[addr] = peer
            log.info(
                "GameRelay HANDSHAKE NEW %s:%d seed=%s -> session_key=%s... (%dB, peers=%d)",
                addr[0],
                addr[1],
                seed_plain.hex(),
                session_key[:8].hex(),
                len(session_key),
                len(self.peers),
            )
        else:
            assert peer is not None
            peer.last_seen = now
            log.info("GameRelay HANDSHAKE RETRY %s:%d -> resending %dB session_key", addr[0], addr[1], len(peer.session_key))
        enc_key = rc4_crypt(LLTCP_HANDSHAKE_PSK, peer.session_key)
        resp = wrap_outer_packet(enc_key, outer_key, is_handshake=True)
        if self.transport:
            self.transport.sendto(resp, addr)

    def _relay_to_others(self, sender: _RelayPeer, chunk: LltcpChunk) -> None:
        others = [p for a, p in self.peers.items() if a != sender.addr]
        if not others:
            return
        for dst in others:
            dst_ch = dst.ch(chunk.channel)
            out_rel: list[tuple[int, list[bytes]]] = []
            for _base_seq, msgs in chunk.reliable_groups:
                if msgs:
                    start_seq = dst_ch.next_send_seq
                    dst_ch.next_send_seq = (dst_ch.next_send_seq + len(msgs)) & 0xFFFFFFFF
                    out_rel.append((start_seq, list(msgs)))
            out_chunk = LltcpChunk(
                channel=chunk.channel,
                frame_type=chunk.frame_type,
                ack_seq=dst_ch.recv_ack_seq,
                reliable_groups=out_rel,
                imm_q0=list(chunk.imm_q0),
                imm_q1=list(chunk.imm_q1),
            )
            self._send_middle(dst, [out_chunk])

    def _handle_control_byte(self, peer: _RelayPeer, chunk: LltcpChunk, ctrl_byte: int, via_rel: bool) -> list[LltcpChunk]:
        ch_st = peer.ch(chunk.channel)
        reply_byte = 0
        if ctrl_byte & CTRL_SYN:
            reply_byte |= CTRL_SYN | CTRL_ACK
        if ctrl_byte & CTRL_FIN:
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
            seq = ch_st.next_send_seq
            ch_st.next_send_seq = (ch_st.next_send_seq + 1) & 0xFFFFFFFF
            return [
                LltcpChunk(
                    channel=chunk.channel,
                    frame_type=chunk.frame_type,
                    ack_seq=ch_st.recv_ack_seq,
                    reliable_groups=[(seq, [payload])],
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
        if peer.recv_pkt_count <= 5:
            log.info(
                "GameRelay SECURE %s:%d pkt_seq=%d rtt_ping=%s chunks=%s",
                addr[0],
                addr[1],
                mid.pkt_seq,
                mid.rtt_ping,
                [(c.channel, c.frame_type, c.ack_seq, len(c.reliable_groups), len(c.imm_q0), len(c.imm_q1)) for c in mid.chunks],
            )

        if mid.rtt_ping:
            peer.pending_rtt_echo = mid.pkt_seq

        reply_chunks: list[LltcpChunk] = []
        for ch in mid.chunks:
            ch_st = peer.ch(ch.channel)
            got_reliable = False
            for base_seq, msgs in ch.reliable_groups:
                if msgs:
                    got_reliable = True
                    end_seq = (base_seq + len(msgs)) & 0xFFFFFFFF
                    if not ch_st.has_recv_seq or end_seq > ch_st.recv_ack_seq:
                        ch_st.recv_ack_seq = end_seq
                        ch_st.has_recv_seq = True

            if ch.channel == LLTCP_CONTROL_CHANNEL:
                # Handle Lltcp connection control messages on channel 0 (SYN/FIN/RST/ACK/PING/PONG)
                handled_ctrl = False
                for _bseq, msgs in ch.reliable_groups:
                    for m in msgs:
                        if len(m) == 1:
                            reply_chunks.extend(self._handle_control_byte(peer, ch, m[0], via_rel=True))
                            handled_ctrl = True
                        else:
                            log.info("GameRelay ch=0 rel %s:%d (%dB): %s", addr[0], addr[1], len(m), m[:32].hex())
                for m in ch.imm_q0 + ch.imm_q1:
                    if len(m) == 1:
                        reply_chunks.extend(self._handle_control_byte(peer, ch, m[0], via_rel=False))
                        handled_ctrl = True
                    else:
                        log.info("GameRelay ch=0 imm %s:%d (%dB): %s", addr[0], addr[1], len(m), m[:32].hex())
                if got_reliable and not handled_ctrl:
                    reply_chunks.append(LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=ch_st.recv_ack_seq))
            elif ch.channel < LLTCP_APP_MIN_CHANNEL:
                # Internal transport channels 1..4 (e.g. ch=1 auxiliary ACK/keepalive): ACK locally, do not relay
                for _bseq, msgs in ch.reliable_groups:
                    for m in msgs:
                        log.info("GameRelay ch=%d rel %s:%d (%dB): %s", ch.channel, addr[0], addr[1], len(m), m[:32].hex())
                for m in ch.imm_q0 + ch.imm_q1:
                    log.info("GameRelay ch=%d imm %s:%d (%dB): %s", ch.channel, addr[0], addr[1], len(m), m[:32].hex())
                if got_reliable:
                    reply_chunks.append(LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=ch_st.recv_ack_seq))
            else:
                # Application channels 5..15 (e.g. ch=5 CS session, ch=14 Msp reliable, ch=15 Msp unreliable)
                for _bseq, msgs in ch.reliable_groups:
                    for m in msgs:
                        if peer.data_log_count < 20:
                            peer.data_log_count += 1
                            log.info("GameRelay APP ch=%d ft=%d rel %s:%d (%dB): %s", ch.channel, ch.frame_type, addr[0], addr[1], len(m), m[:48].hex())
                        if ch.channel in (LLTCP_APP_MIN_CHANNEL, LLTCP_MSP_RELIABLE_CH):
                            for cmd in ch_st.sniffer.feed(m):
                                log.info(
                                    "GameRelay Msp ch=%d %s:%d msgid=%r keys=%s",
                                    ch.channel,
                                    addr[0],
                                    addr[1],
                                    cmd.get("msgid"),
                                    list(cmd.keys())[:10],
                                )
                for m in ch.imm_q0 + ch.imm_q1:
                    if peer.data_log_count < 20:
                        peer.data_log_count += 1
                        log.info("GameRelay APP ch=%d ft=%d imm %s:%d (%dB): %s", ch.channel, ch.frame_type, addr[0], addr[1], len(m), m[:48].hex())
                if ch.reliable_groups or ch.imm_q0 or ch.imm_q1:
                    self._relay_to_others(peer, ch)
                if got_reliable:
                    reply_chunks.append(LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=ch_st.recv_ack_seq))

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
