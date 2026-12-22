"""MODE_CS ("SC") channel-mode routing helpers for PES 2018 UDP GameRelay.

Channel modes verified directly from PES2018.exe (Patch 1.05.00, IDA Pro Hex-Rays):
  - sub_141C79C10 (CS Recv): mode == 0 reads raw bytes (src = server_node_id 0);
                             mode != 0 parses 2-byte CS header requiring has_dst=0, has_src=1.
  - sub_141C79F80 (CS Send): mode == 0 sends raw bytes to server;
                             mode == 1 wraps 2-byte CS header (has_dst=1, dst=peer_id).
  - sub_141C7A1B0 (CS Bcast): mode in (2, 3) sends RAW payload with NO 2-byte CS header.

PES2018.exe MODE_CS channel assignments (all 4 callers of sub_140F590D0):
  - ch=6  (sub_140FCC740) : mode 0 (Direct raw)
  - ch=7  (sub_140FC3C50) : mode 3 (Broadcast: raw C->S, src-enveloped S->C)
  - ch=8  (sub_140FC3C50) : mode 3 (Broadcast: raw C->S, src-enveloped S->C)
  - ch=9  (sub_140FCCE80) : mode 0 (Lockstep input relay: raw C->S -> 1B (node<<3) header S->ALL incl. self!)
  - ch=10 (sub_140FCCE80) : mode 2 (Broadcast: raw C->S, src-enveloped S->C)
  - ch=11 (sub_140FCCE80) : mode 0 (C->S telemetry sink; no RecvCh11 in PES2018.exe)
  - ch=12 (sub_140FCCE80) : mode 2 (Broadcast: raw C->S, src-enveloped S->C)
  - ch=13 (sub_140FCCE80) : mode 0 (C->S 3B RTT/delay monitor; S->C is 4-bit quality nibble map)
  - ch=14 (sub_140F9FD90) : mode 1 (Unicast Msp: dst-enveloped C->S, src-enveloped S->C)
  - ch=15 (sub_140F9FD90) : mode 2 (Broadcast Msp: raw C->S, src-enveloped S->C)
"""

from __future__ import annotations

import logging
from typing import Any, Callable

log = logging.getLogger("pes18.gamerelay")

MODE_CS_DIRECT_CHANNELS: frozenset[int] = frozenset({6})
MODE_CS_LOCKSTEP_CHANNELS: frozenset[int] = frozenset({9})
MODE_CS_SERVER_SINK_CHANNELS: frozenset[int] = frozenset({11, 13})
MODE_CS_UNICAST_CHANNELS: frozenset[int] = frozenset({14})
MODE_CS_BROADCAST_CHANNELS: frozenset[int] = frozenset({7, 8, 10, 12, 15})
CS_TX_UNLOCK_RETRY_INTERVAL = 0.25


def build_cs_ch9_envelope(payload: bytes, *, src_node_id: int, extra_bits: int = 0) -> bytes:
    """Build 1-byte ch=9 S->C header + payload (PES2018.exe 0x140FD5210 / 0x140FD5050).

    byte[0] = ((src_node_id & 0x1F) << 3) | (extra_bits & 0x07).
    """
    return bytes([((src_node_id & 0x1F) << 3) | (extra_bits & 0x07)]) + payload


def parse_cs_ch9_envelope(data: bytes) -> tuple[int, int, bytes] | None:
    """Parse 1-byte ch=9 S->C header (0x140FD5050) -> (src_node_id, extra_byte, payload)."""
    if len(data) < 2:
        return None
    b0 = data[0]
    return (b0 >> 3) & 0x1F, (b0 << 5) & 0xFF, data[1:]


def should_send_tx_unlock_ack(ch_st: Any, now: float, *, has_payload: bool) -> bool:
    """Return True if an empty Lltcp chunk (ack_seq) is needed to unlock client TX.

    Binary-verified in PES2018.exe (sub_141CC68E0 -> sub_141CB65B0): outgoing
    frames on Lltcp sub-channels (ch=6..15) stay blocked until *(ch_obj + 760)
    becomes non-zero inside sub_141CCA570 when the client receives a chunk for
    that channel. Replying with an empty (ch, ch, ack=0) chunk unlocks TX, and
    throttled retries recover if the initial UDP reply was dropped.
    """
    if ch_st.unacked_rel and (now - ch_st.unacked_rel[0][2]) >= 0.08:
        return False  # RETX will emit a chunk carrying both ack_seq and reliable_groups
    if not ch_st.tx_ack_sent:
        return True
    if (
        not has_payload
        and not ch_st.seen_data
        and ch_st.recv_ack_seq == 0
        and ch_st.next_send_seq == 0
        and (now - ch_st.last_tx_ack_ts) >= CS_TX_UNLOCK_RETRY_INTERVAL
    ):
        return True
    return False


def _append_target(
    by_target: dict[tuple[str, int], tuple[Any, list[bytes], list[bytes], list[bytes]]],
    dst: Any,
    kind: str,
    out_msg: bytes,
) -> None:
    bucket = by_target.setdefault(dst.addr, (dst, [], [], []))
    if kind == "rel":
        bucket[1].append(out_msg)
    elif kind == "q0":
        bucket[2].append(out_msg)
    else:
        bucket[3].append(out_msg)


def extract_msp_sniff_bytes(
    channel: int,
    msg: bytes,
    parse_envelope: Callable[[bytes], tuple[bool, int, bool, int, bytes] | None],
) -> bytes:
    """Return raw Msp payload bytes for diagnostic sniffing on ch=14 (mode 1) or ch=15 (mode 2)."""
    if channel in MODE_CS_UNICAST_CHANNELS:
        parsed = parse_envelope(msg)
        if parsed is not None:
            return parsed[4]
    return msg


def route_cs_channel_message(
    sender: Any,
    channel: int,
    msg: bytes,
    *,
    kind: str,
    peers: dict[tuple[str, int], Any],
    peer_by_node_id: Callable[[int], Any | None],
    parse_envelope: Callable[[bytes], tuple[bool, int, bool, int, bytes] | None],
    build_envelope: Callable[..., bytes],
    by_target: dict[tuple[str, int], tuple[Any, list[bytes], list[bytes], list[bytes]]],
) -> None:
    """Route a MODE_CS data-channel frame according to its PES2018.exe channel mode."""
    if channel in MODE_CS_BROADCAST_CHANNELS:
        # Mode 2/3 (ch=7,8,10,12,15): C->S is raw payload; S->C MUST wrap with has_src=1.
        out_msg = build_envelope(msg, src_node_id=sender.node_id)
        for dst in peers.values():
            if dst.addr != sender.addr and dst.ch5_open:
                _append_target(by_target, dst, kind, out_msg)
        return

    if channel in MODE_CS_UNICAST_CHANNELS:
        # Mode 1 (ch=14): C->S carries 2B CS header (has_dst=1 -> peer, or 0/0 -> server).
        parsed = parse_envelope(msg)
        if parsed is not None:
            has_dst, dst_id, has_src, _src_id, inner_payload = parsed
            if has_dst and not has_src:
                dst = peer_by_node_id(dst_id)
                if dst is not None:
                    out_msg = build_envelope(inner_payload, src_node_id=sender.node_id)
                    _append_target(by_target, dst, kind, out_msg)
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
        # Defensive fallback: wrap with sender node_id so mode-1 receivers accept it
        out_msg = build_envelope(msg, src_node_id=sender.node_id)
        for dst in peers.values():
            if dst.addr != sender.addr and dst.ch5_open:
                _append_target(by_target, dst, kind, out_msg)
        return

    if channel in MODE_CS_LOCKSTEP_CHANNELS:
        # Mode 0 (ch=9 lockstep input relay): in MODE_CS, client skips local loopback
        # (*(a1+0xB0)==0 in sub_140FCE2F0) and RecvCh9 (sub_140FCDDA0 -> 0x140FD5050)
        # unconditionally strips 1-byte header (src_node_id<<3 | extra>>5) and checks
        # src_node_id == self_node_id (0x141DCCE0E). Server MUST wrap and broadcast to ALL
        # session peers INCLUDING sender!
        out_msg = build_cs_ch9_envelope(msg, src_node_id=sender.node_id)
        for dst in peers.values():
            if dst.ch5_open:
                _append_target(by_target, dst, kind, out_msg)
        return

    if channel in MODE_CS_SERVER_SINK_CHANNELS:
        # Mode 0 C->S server-only channels (ch=11 telemetry, ch=13 3B RTT/delay monitor):
        # ACK locally; never forward raw C->S bytes to peers (0x140FCC0C0 rejects 3B C->S).
        return

    # Mode 0 (ch=6) or other direct channels: forward raw bytes without 2B header.
    for dst in peers.values():
        if dst.addr != sender.addr and dst.ch5_open:
            _append_target(by_target, dst, kind, msg)
