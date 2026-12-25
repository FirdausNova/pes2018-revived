"""Per-peer Lltcp channel state and reliable sequence / retransmission helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging

from .packets import LltcpChunk, _MspStreamSniffer

log = logging.getLogger("pes18.gamerelay")


@dataclass
class _ChannelState:
    next_send_seq: int = 0
    recv_ack_seq: int = 0
    has_recv_seq: bool = False
    tx_ack_sent: bool = False
    last_tx_ack_ts: float = 0.0
    seen_data: bool = False
    log_count: int = 0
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


def record_rel_send(ch_st: _ChannelState, msgs: list[bytes], now: float) -> tuple[int, list[bytes]]:
    start_seq = ch_st.next_send_seq
    for i, m in enumerate(msgs):
        seq = (start_seq + i) & 0xFFFFFFFF
        ch_st.unacked_rel.append((seq, m, now))
    if len(ch_st.unacked_rel) > 64:
        ch_st.unacked_rel = ch_st.unacked_rel[-64:]
    ch_st.next_send_seq = (start_seq + len(msgs)) & 0xFFFFFFFF
    return start_seq, list(msgs)


def prune_acked_rel(ch_st: _ChannelState, client_ack: int) -> None:
    if not ch_st.unacked_rel:
        return
    remaining: list[tuple[int, bytes, float]] = []
    for seq, m, ts in ch_st.unacked_rel:
        ahead = (client_ack - seq) & 0xFFFFFFFF
        if 0 < ahead < 0x80000000:
            continue
        remaining.append((seq, m, ts))
    ch_st.unacked_rel = remaining


def extract_new_reliable_msgs(ch: LltcpChunk, ch_st: _ChannelState) -> tuple[list[bytes], bool]:
    """Deduplicate incoming reliable segments and advance ch_st.recv_ack_seq."""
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
    return new_rel_msgs, got_reliable


def collect_retx_chunk(
    peer: _RelayPeer,
    ch: LltcpChunk,
    ch_st: _ChannelState,
    now: float,
) -> LltcpChunk | None:
    """Build a retransmission chunk if unacked reliable segments have aged >= 80 ms."""
    if not ch_st.unacked_rel or (now - ch_st.unacked_rel[0][2]) < 0.08:
        return None
    base_seq = ch_st.unacked_rel[0][0]
    retx_msgs: list[bytes] = []
    expected_seq = base_seq
    new_unacked: list[tuple[int, bytes, float]] = []
    for u_seq, u_msg, u_ts in ch_st.unacked_rel:
        if u_seq == expected_seq and len(retx_msgs) < 8:
            retx_msgs.append(u_msg)
            expected_seq = (expected_seq + 1) & 0xFFFFFFFF
            new_unacked.append((u_seq, u_msg, now))
        else:
            new_unacked.append((u_seq, u_msg, u_ts))
    ch_st.unacked_rel = new_unacked
    if not retx_msgs:
        return None
    if peer.retx_log_count < 10:
        peer.retx_log_count += 1
        log.info(
            "GameRelay RETX %s:%d node=%d ch=%d base_seq=%d cnt=%d (client_ack=%d)",
            peer.addr[0],
            peer.addr[1],
            peer.node_id,
            ch.channel,
            base_seq,
            len(retx_msgs),
            ch.ack_seq,
        )
    ch_st.tx_ack_sent = True
    ch_st.last_tx_ack_ts = now
    return LltcpChunk(
        channel=ch.channel,
        frame_type=ch.channel,
        ack_seq=ch_st.recv_ack_seq,
        reliable_groups=[(base_seq, retx_msgs)],
    )
