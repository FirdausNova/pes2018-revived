"""Peer registry, handshake, ch=5 roster broadcast, and packet delivery mixin for UDP GameRelay."""

from __future__ import annotations

import asyncio
import logging
import os
import time

from .constants import (
    CS_MAX_NODE_ID,
    LLTCP_CS_CONTROL_CHANNEL,
    LLTCP_CS_OUTER_KEY,
    LLTCP_CS_SESSION_KEY_LEN,
    LLTCP_HANDSHAKE_PSK,
    MAX_RELAY_PEERS,
    PEER_IDLE_TIMEOUT,
)
from .crypto import rc4_crypt, wrap_outer_packet
from .packets import (
    LltcpChunk,
    build_cs_member_list,
    build_middle_packet,
    merge_chunks_by_channel,
)
from .state import _RelayPeer, record_rel_send

log = logging.getLogger("pes18.gamerelay")


class _GameRelayPeersMixin:
    """Manages active UDP peers, handshakes, ch=5 member lists, and frame delivery."""

    transport: asyncio.DatagramTransport | None
    peers: dict[tuple[str, int], _RelayPeer]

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

    def _send_replies(self, peer: _RelayPeer, reply_chunks: list[LltcpChunk]) -> None:
        if reply_chunks:
            self._send_middle(peer, reply_chunks)
        elif peer.pending_rtt_echo is not None and self.transport:
            mid_out = build_middle_packet(
                peer.send_pkt_seq,
                [],
                rtt_ping=False,
                rtt_echo=(peer.pending_rtt_echo, 0),
            )
            peer.send_pkt_seq = (peer.send_pkt_seq + 1) & 0xFFFFFFFF
            peer.pending_rtt_echo = None
            self.transport.sendto(wrap_outer_packet(mid_out, peer.session_key, is_handshake=False), peer.addr)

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
            grp = record_rel_send(ch5, [payload], now)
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
            out_rel.append(record_rel_send(dst_ch, rel_msgs, now))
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
            log.info(
                "GameRelay HANDSHAKE RETRY %s:%d -> resending %dB session_key",
                addr[0],
                addr[1],
                len(peer.session_key),
            )
        enc_key = rc4_crypt(LLTCP_HANDSHAKE_PSK, peer.session_key)
        resp = wrap_outer_packet(enc_key, outer_key, is_handshake=True)
        if self.transport:
            self.transport.sendto(resp, addr)
