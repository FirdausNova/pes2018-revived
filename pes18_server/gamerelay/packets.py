"""Middle-layer, inner Lltcp chunk, MODE_CS envelope, and Msp sniffer codecs.

Verified against PES2018.exe (PC x64, Patch 1.05.00):
  - Middle Layer         : sub_141CC1040
  - Inner Layer Lltcp    : sub_141CD4080 / sub_141CD29D0 / sub_141CDAA60 / sub_141CDB360
  - CS Member List ch=5  : sub_141C796B0 / sub_141C85CE0
  - CS Data Envelope     : sub_141C857B0 / sub_141C85960
  - Msp Framing ch=14/15 : sub_140FC7700
"""

from __future__ import annotations

from dataclasses import dataclass, field
import struct
from typing import Any
import zlib

from ..msgpack_codec import unpackb
from .constants import CS_SERVER_NODE_ID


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


def _parse_reliable_groups(
    data: bytes, pos: int, n: int
) -> tuple[list[tuple[int, list[bytes]]], int] | None:
    if pos >= n:
        return None
    grp_count = data[pos] + 1
    pos += 1
    rel_groups: list[tuple[int, list[bytes]]] = []
    for _ in range(grp_count):
        if pos + 6 > n:
            return None
        base_seq, grp_len_m1 = struct.unpack_from(">IH", data, pos)
        pos += 6
        grp_len = grp_len_m1 + 1
        if pos + grp_len > n:
            return None
        end = pos + grp_len
        msgs: list[bytes] = []
        cur = pos
        while cur < end:
            mlen = data[cur]
            cur += 1
            if mlen == 0 or cur + mlen > end:
                return None
            msgs.append(data[cur : cur + mlen])
            cur += mlen
        rel_groups.append((base_seq, msgs))
        pos = end
    return rel_groups, pos


def _parse_imm_queue(data: bytes, pos: int, n: int) -> tuple[list[bytes], int] | None:
    if pos >= n:
        return None
    cnt = data[pos] + 1
    pos += 1
    items: list[bytes] = []
    for _ in range(cnt):
        if pos + 2 > n:
            return None
        ilen = struct.unpack_from(">H", data, pos)[0] + 1
        pos += 2
        if pos + ilen > n:
            return None
        items.append(data[pos : pos + ilen])
        pos += ilen
    return items, pos


def _parse_imm_queues(data: bytes, pos: int, n: int) -> tuple[list[bytes], list[bytes], int] | None:
    if pos >= n:
        return None
    dflags = data[pos]
    pos += 1
    imm_q0: list[bytes] = []
    imm_q1: list[bytes] = []
    if dflags & 0x80:
        res0 = _parse_imm_queue(data, pos, n)
        if res0 is None:
            return None
        imm_q0, pos = res0
    if dflags & 0x40:
        res1 = _parse_imm_queue(data, pos, n)
        if res1 is None:
            return None
        imm_q1, pos = res1
    return imm_q0, imm_q1, pos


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
    while pos + 6 <= n:
        ch = (data[pos] >> 4) & 0x0F
        hdr = data[pos + 1]
        frame_type = (hdr >> 4) & 0x0F
        has_rel = bool(hdr & 0x02)
        has_imm = bool(hdr & 0x01)
        ack_seq = struct.unpack_from(">I", data, pos + 2)[0]
        pos += 6

        rel_groups: list[tuple[int, list[bytes]]] = []
        if has_rel:
            rel_res = _parse_reliable_groups(data, pos, n)
            if rel_res is None:
                break
            rel_groups, pos = rel_res

        imm_q0: list[bytes] = []
        imm_q1: list[bytes] = []
        if has_imm:
            imm_res = _parse_imm_queues(data, pos, n)
            if imm_res is None:
                break
            imm_q0, imm_q1, pos = imm_res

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


class _MspStreamSniffer:
    """Reassembles 16-byte framed zlib MsgPack commands on channel 14/15 for logging."""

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
