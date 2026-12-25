"""Asyncio UDP GameRelay ("SC" / MODE_CS / Lltcp) protocol and server wrapper."""

from __future__ import annotations

import asyncio
import logging
import time

from ..config import ServerConfig
from .constants import (
    LLTCP_APP_MIN_CHANNEL,
    LLTCP_CONTROL_CHANNEL,
    LLTCP_CS_CONTROL_CHANNEL,
    LLTCP_CS_OUTER_KEY,
    LLTCP_CS_SESSION_KEY_LEN,
    LLTCP_DATA_MIN_CHANNEL,
    LLTCP_DEFAULT_OUTER_KEY,
    LLTCP_DEFAULT_SESSION_KEY_LEN,
    LLTCP_MSP_RELIABLE_CH,
    LLTCP_MSP_UNRELIABLE_CH,
    LLTCP_SUBCH_CONTROL_CHANNEL,
    MAX_UDP_PACKET,
)
from .control import handle_control_chunk, handle_subch_chunk
from .crypto import unwrap_outer_packet
from .cs_routing import (
    extract_msp_sniff_bytes,
    route_cs_channel_message,
    should_send_tx_unlock_ack,
)
from .packets import (
    LltcpChunk,
    build_cs_data_envelope,
    parse_cs_data_envelope,
    parse_middle_packet,
)
from .peers import _GameRelayPeersMixin
from .state import (
    _ChannelState,
    _RelayPeer,
    collect_retx_chunk,
    extract_new_reliable_msgs,
    prune_acked_rel,
)

log = logging.getLogger("pes18.gamerelay")


class _GameRelayProtocol(_GameRelayPeersMixin, asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.transport: asyncio.DatagramTransport | None = None
        self.peers: dict[tuple[str, int], _RelayPeer] = {}

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def _relay_cs_message(
        self,
        sender: _RelayPeer,
        channel: int,
        msg: bytes,
        *,
        kind: str,
        by_target: dict[tuple[str, int], tuple[_RelayPeer, list[bytes], list[bytes], list[bytes]]],
    ) -> None:
        route_cs_channel_message(
            sender,
            channel,
            msg,
            kind=kind,
            peers=self.peers,
            peer_by_node_id=self._peer_by_node_id,
            parse_envelope=parse_cs_data_envelope,
            build_envelope=build_cs_data_envelope,
            by_target=by_target,
        )

    def _handle_data_channel(
        self,
        peer: _RelayPeer,
        ch: LltcpChunk,
        ch_st: _ChannelState,
        new_rel_msgs: list[bytes],
        got_reliable: bool,
        now: float,
    ) -> LltcpChunk | None:
        """Route MODE_CS data channels 6..15 and emit ACK / Lltcp TX-unlock chunk."""
        by_target: dict[tuple[str, int], tuple[_RelayPeer, list[bytes], list[bytes], list[bytes]]] = {}
        addr = peer.addr
        for m in new_rel_msgs:
            if ch_st.log_count < 6:
                ch_st.log_count += 1
                log.info(
                    "GameRelay APP ch=%d ft=%d rel %s:%d node=%d (%dB): %s",
                    ch.channel, ch.frame_type, addr[0], addr[1], peer.node_id, len(m), m[:48].hex(),
                )
            if ch.channel in (LLTCP_MSP_RELIABLE_CH, LLTCP_MSP_UNRELIABLE_CH):
                sniff_bytes = extract_msp_sniff_bytes(ch.channel, m, parse_cs_data_envelope)
                for cmd in ch_st.sniffer.feed(sniff_bytes):
                    log.info(
                        "GameRelay Msp ch=%d %s:%d node=%d msgid=%r keys=%s",
                        ch.channel, addr[0], addr[1], peer.node_id, cmd.get("msgid"), list(cmd.keys())[:10],
                    )
            self._relay_cs_message(peer, ch.channel, m, kind="rel", by_target=by_target)
        for kind, items in (("q0", ch.imm_q0), ("q1", ch.imm_q1)):
            for m in items:
                if ch_st.log_count < 6:
                    ch_st.log_count += 1
                    log.info(
                        "GameRelay APP ch=%d ft=%d %s %s:%d node=%d (%dB): %s",
                        ch.channel, ch.frame_type, kind, addr[0], addr[1], peer.node_id, len(m), m[:48].hex(),
                    )
                self._relay_cs_message(peer, ch.channel, m, kind=kind, by_target=by_target)
        for dst, r_msgs, q0_msgs, q1_msgs in by_target.values():
            self._deliver_to_peer(dst, ch.channel, r_msgs, q0_msgs, q1_msgs, now=now)
        has_payload = got_reliable or bool(ch.imm_q0) or bool(ch.imm_q1)
        if has_payload:
            ch_st.seen_data = True
        if got_reliable:
            ch_st.tx_ack_sent = True
            ch_st.last_tx_ack_ts = now
            return LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=ch_st.recv_ack_seq)
        if ch.channel in peer.open_channels and should_send_tx_unlock_ack(ch_st, now, has_payload=has_payload):
            if not ch_st.tx_ack_sent:
                log.info(
                    "GameRelay CS TX-UNLOCK %s:%d node=%d ch=%d ack=%d",
                    addr[0], addr[1], peer.node_id, ch.channel, ch_st.recv_ack_seq,
                )
            ch_st.tx_ack_sent = True
            ch_st.last_tx_ack_ts = now
            return LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=ch_st.recv_ack_seq)
        return None

    def _unwrap_or_handshake(self, data: bytes, addr: tuple[str, int], now: float) -> tuple[_RelayPeer, bytes] | None:
        peer = self.peers.get(addr)
        unwrapped = unwrap_outer_packet(data, peer.session_key) if peer is not None else None
        if unwrapped is None:
            for cand_key, sk_len in (
                (LLTCP_CS_OUTER_KEY, LLTCP_CS_SESSION_KEY_LEN),
                (LLTCP_DEFAULT_OUTER_KEY, LLTCP_DEFAULT_SESSION_KEY_LEN),
            ):
                hs = unwrap_outer_packet(data, cand_key)
                if hs is not None and hs[0]:
                    self._handle_handshake(addr, hs[1], now, outer_key=cand_key, session_key_len=sk_len)
                    return None
            log.info("GameRelay unknown UDP %s:%d (%dB) raw=%s", addr[0], addr[1], len(data), data[:24].hex())
            return None
        is_handshake, mid_bytes = unwrapped
        if peer is None:
            return None
        peer.last_seen = now
        if is_handshake:
            sk_len = len(peer.session_key)
            okey = LLTCP_CS_OUTER_KEY if sk_len == LLTCP_CS_SESSION_KEY_LEN else LLTCP_DEFAULT_OUTER_KEY
            self._handle_handshake(addr, mid_bytes, now, outer_key=okey, session_key_len=sk_len)
            return None
        return peer, mid_bytes

    def _dispatch_chunk(
        self,
        peer: _RelayPeer,
        ch: LltcpChunk,
        now: float,
    ) -> tuple[list[LltcpChunk], bool, list[int], bool]:
        addr = peer.addr
        ch_st = peer.ch(ch.channel)
        prune_acked_rel(ch_st, ch.ack_seq)
        roster_changed = False
        if ch.channel == LLTCP_CS_CONTROL_CHANNEL:
            if ch.ack_seq > ch_st.last_logged_client_ack:
                ch_st.last_logged_client_ack = ch.ack_seq
                log.info(
                    "GameRelay CS ch=5 ACKED %s:%d node=%d client_ack=%d unacked=%d",
                    addr[0], addr[1], peer.node_id, ch.ack_seq, len(ch_st.unacked_rel),
                )
            if peer.ch5_open and not peer.ch5_ready:
                peer.ch5_ready = True
                roster_changed = True

        new_rel_msgs, got_reliable = extract_new_reliable_msgs(ch, ch_st)
        replies: list[LltcpChunk] = []
        opened: list[int] = []
        peer_closed = False

        if ch.channel == LLTCP_CONTROL_CHANNEL:
            replies, peer_closed = handle_control_chunk(peer, ch, new_rel_msgs, got_reliable, now)
        elif ch.channel == LLTCP_SUBCH_CONTROL_CHANNEL:
            replies, chg, opened = handle_subch_chunk(peer, ch, new_rel_msgs, got_reliable, now)
            roster_changed = roster_changed or chg
        elif ch.channel < LLTCP_APP_MIN_CHANNEL or ch.channel == LLTCP_CS_CONTROL_CHANNEL:
            limit = 48 if ch.channel == LLTCP_CS_CONTROL_CHANNEL else 32
            for m in new_rel_msgs:
                log.info("GameRelay ch=%d rel %s:%d (%dB): %s", ch.channel, addr[0], addr[1], len(m), m[:limit].hex())
            for m in ch.imm_q0 + ch.imm_q1:
                log.info("GameRelay ch=%d imm %s:%d (%dB): %s", ch.channel, addr[0], addr[1], len(m), m[:limit].hex())
            if got_reliable:
                replies.append(LltcpChunk(channel=ch.channel, frame_type=ch.frame_type, ack_seq=ch_st.recv_ack_seq))
        else:
            out_chunk = self._handle_data_channel(peer, ch, ch_st, new_rel_msgs, got_reliable, now)
            if out_chunk is not None:
                replies.append(out_chunk)

        if not replies:
            retx = collect_retx_chunk(peer, ch, ch_st, now)
            if retx is not None:
                replies.append(retx)
        return replies, roster_changed, opened, peer_closed

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if not data or len(data) > MAX_UDP_PACKET:
            return
        now = time.monotonic()
        self._prune_idle_peers(now)
        res = self._unwrap_or_handshake(data, addr, now)
        if res is None:
            return
        peer, mid_bytes = res
        mid = parse_middle_packet(mid_bytes)
        if mid is None:
            log.info("GameRelay %s:%d unparseable middle (%dB) hex=%s", addr[0], addr[1], len(mid_bytes), mid_bytes[:32].hex())
            return

        peer.recv_pkt_count += 1
        if peer.recv_pkt_count <= 8:
            log.info(
                "GameRelay SECURE %s:%d node=%d pkt_seq=%d rtt_ping=%s chunks=%s",
                addr[0], addr[1], peer.node_id, mid.pkt_seq, mid.rtt_ping,
                [(c.channel, c.frame_type, c.ack_seq, len(c.reliable_groups), len(c.imm_q0), len(c.imm_q1)) for c in mid.chunks],
            )
        if mid.rtt_ping:
            peer.pending_rtt_echo = mid.pkt_seq

        reply_chunks: list[LltcpChunk] = []
        roster_changed = False
        newly_opened: list[int] = []
        peer_closed = False
        for ch in mid.chunks:
            ch_replies, chg, opened, closed = self._dispatch_chunk(peer, ch, now)
            reply_chunks.extend(ch_replies)
            roster_changed = roster_changed or chg
            newly_opened.extend(opened)
            peer_closed = peer_closed or closed

        self._send_replies(peer, reply_chunks)
        if peer_closed and peer.ch5_open:
            peer.ch5_open = False
            peer.ch5_ready = False
            peer.last_ch5_roster = b""
            peer.open_channels.clear()
            peer.pending_relays.clear()
            peer.channels.clear()
            roster_changed = True
        if roster_changed:
            self._broadcast_ch5_members(now=now)
        for opened_ch in newly_opened:
            if opened_ch >= LLTCP_DATA_MIN_CHANNEL:
                self._flush_pending_relays(peer, opened_ch)


class Pes18GameRelayServer:
    """Asyncio UDP GameRelay server for MODE_CS ("SC") Online Co-op & Team Play sessions."""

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
