"""Lltcp control-plane channel handlers (ch=0 connection control, ch=1 sub-channel open/close).

Verified against PES2018.exe (PC x64, Patch 1.05.00):
  - Control Channel 0     : sub_141CC96D0 / sub_141CC9790 (1B bitfield: SYN/FIN/RST/ACK/PING/PONG)
  - Sub-Channel Control 1 : sub_141CD4F30 / sub_141CD5040 / sub_141CBDB55 (2B: flags, sub_ch)
"""

from __future__ import annotations

import logging

from .constants import (
    CTRL_ACK,
    CTRL_FIN,
    CTRL_PING,
    CTRL_PONG,
    CTRL_RST,
    CTRL_SYN,
    LLTCP_CS_CONTROL_CHANNEL,
)
from .packets import LltcpChunk
from .state import _RelayPeer, record_rel_send

log = logging.getLogger("pes18.gamerelay")


def _build_ctrl_reply_chunk(
    peer: _RelayPeer,
    chunk: LltcpChunk,
    payload: bytes,
    via_rel: bool,
    now: float,
) -> LltcpChunk:
    ch_st = peer.ch(chunk.channel)
    if via_rel:
        grp = record_rel_send(ch_st, [payload], now)
        return LltcpChunk(
            channel=chunk.channel,
            frame_type=chunk.frame_type,
            ack_seq=ch_st.recv_ack_seq,
            reliable_groups=[grp],
        )
    return LltcpChunk(
        channel=chunk.channel,
        frame_type=chunk.frame_type,
        ack_seq=ch_st.recv_ack_seq,
        imm_q0=[payload] if chunk.imm_q0 else [],
        imm_q1=[payload] if (not chunk.imm_q0 and chunk.imm_q1) else [],
    )


def handle_control_byte(
    peer: _RelayPeer,
    chunk: LltcpChunk,
    ctrl_byte: int,
    via_rel: bool,
    now: float,
) -> list[LltcpChunk]:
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
    return [_build_ctrl_reply_chunk(peer, chunk, bytes([reply_byte]), via_rel, now)]


def handle_subch_control(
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
    elif ((flags & CTRL_FIN) and not (flags & CTRL_ACK)) or (flags & CTRL_RST):
        if (flags & CTRL_FIN) and not (flags & CTRL_ACK):
            reply_flags = CTRL_FIN | CTRL_ACK
        peer.open_channels.discard(sub_ch)
        peer.pending_relays.pop(sub_ch, None)
        peer.channels.pop(sub_ch, None)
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
    reply = _build_ctrl_reply_chunk(peer, chunk, bytes([reply_flags, sub_ch]), via_rel, now)
    return [reply], roster_changed, opened


def handle_control_chunk(
    peer: _RelayPeer,
    ch: LltcpChunk,
    new_rel_msgs: list[bytes],
    got_reliable: bool,
    now: float,
) -> tuple[list[LltcpChunk], bool]:
    """Process all reliable & immediate messages on channel 0."""
    replies: list[LltcpChunk] = []
    peer_closed = False
    addr = peer.addr
    for via_rel, msgs in ((True, new_rel_msgs), (False, ch.imm_q0 + ch.imm_q1)):
        label = "rel" if via_rel else "imm"
        for m in msgs:
            if len(m) == 1:
                if m[0] & (CTRL_FIN | CTRL_RST):
                    peer_closed = True
                replies.extend(handle_control_byte(peer, ch, m[0], via_rel=via_rel, now=now))
            else:
                log.info("GameRelay ch=0 %s %s:%d (%dB): %s", label, addr[0], addr[1], len(m), m[:32].hex())
    if got_reliable and not replies:
        replies.append(LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=peer.ch(ch.channel).recv_ack_seq))
    return replies, peer_closed


def handle_subch_chunk(
    peer: _RelayPeer,
    ch: LltcpChunk,
    new_rel_msgs: list[bytes],
    got_reliable: bool,
    now: float,
) -> tuple[list[LltcpChunk], bool, list[int]]:
    """Process all reliable & immediate sub-channel open/close messages on channel 1."""
    replies: list[LltcpChunk] = []
    roster_changed = False
    opened_all: list[int] = []
    for via_rel, msgs in ((True, new_rel_msgs), (False, ch.imm_q0 + ch.imm_q1)):
        for m in msgs:
            out, chg, opened = handle_subch_control(peer, ch, m, via_rel=via_rel, now=now)
            replies.extend(out)
            if chg:
                roster_changed = True
            opened_all.extend(opened)
    if got_reliable and not replies:
        replies.append(LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=peer.ch(ch.channel).recv_ack_seq))
    return replies, roster_changed, opened_all
