"""Live UDP tests for PES 2018 MODE_CS ("SC") channel-mode routing (Mode 0/1/2/3)."""

from __future__ import annotations

import asyncio
import struct
import unittest

from pes18_server.config import ServerConfig
from pes18_server.gamerelay_cs import build_cs_ch9_envelope, parse_cs_ch9_envelope
from pes18_server.gamerelay_server import (
    CTRL_FIN,
    CTRL_SYN,
    LLTCP_CS_CONTROL_CHANNEL,
    LLTCP_HANDSHAKE_PSK,
    LLTCP_MSP_RELIABLE_CH,
    LLTCP_MSP_UNRELIABLE_CH,
    LLTCP_OUTER_KEY,
    LLTCP_SUBCH_CONTROL_CHANNEL,
    LltcpChunk,
    Pes18GameRelayServer,
    build_cs_data_envelope,
    build_middle_packet,
    parse_cs_data_envelope,
    parse_middle_packet,
    rc4_crypt,
    unwrap_outer_packet,
    wrap_outer_packet,
)


class _UdpClient(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.transport: asyncio.DatagramTransport | None = None
        self.inbox: asyncio.Queue[bytes] = asyncio.Queue()

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.inbox.put_nowait(data)


async def _open_cs_peer(
    transport: asyncio.DatagramTransport,
    client: _UdpClient,
    seed: int,
    channels: list[int],
) -> bytes:
    inner = rc4_crypt(LLTCP_HANDSHAKE_PSK, struct.pack(">I", seed))
    transport.sendto(wrap_outer_packet(inner, LLTCP_OUTER_KEY, is_handshake=True))
    unw = unwrap_outer_packet(await asyncio.wait_for(client.inbox.get(), timeout=2.0), LLTCP_OUTER_KEY)
    assert unw is not None
    key = rc4_crypt(LLTCP_HANDSHAKE_PSK, unw[1])
    sub_msgs = [bytes([CTRL_SYN, ch]) for ch in channels]
    transport.sendto(
        wrap_outer_packet(
            build_middle_packet(
                0,
                [
                    LltcpChunk(
                        channel=LLTCP_SUBCH_CONTROL_CHANNEL,
                        frame_type=1,
                        ack_seq=0,
                        reliable_groups=[(0, sub_msgs)],
                    )
                ],
            ),
            key,
        )
    )
    await asyncio.wait_for(client.inbox.get(), timeout=2.0)  # ch=1 SYN|ACK
    return key


class TestGameRelayModeCsRouting(unittest.IsolatedAsyncioTestCase):
    async def test_mode_cs_broadcast_and_direct_channels(self) -> None:
        """Verify PES2018.exe MODE_CS channel modes: Mode 2/3 broadcast (ch=7,10,15), Mode 0 direct (ch=6)."""
        cfg = ServerConfig(bind_host="127.0.0.1", public_host="127.0.0.1", gamerelay_udp_port=0)
        srv = Pes18GameRelayServer(cfg)
        await srv.start()
        loop = asyncio.get_running_loop()
        t1, c1 = await loop.create_datagram_endpoint(_UdpClient, remote_addr=("127.0.0.1", srv.bound_port))
        t2, c2 = await loop.create_datagram_endpoint(_UdpClient, remote_addr=("127.0.0.1", srv.bound_port))
        try:
            chs = [LLTCP_CS_CONTROL_CHANNEL, 6, 7, 10, LLTCP_MSP_UNRELIABLE_CH]
            k1 = await _open_cs_peer(t1, c1, 0x11223344, chs)
            k2 = await _open_cs_peer(t2, c2, 0x55667799, chs)

            # Mode 2 (ch=15 Msp broadcast): C1 sends RAW payload starting with 0x0010 (looks like has_dst=0, has_src=0!)
            # Server MUST NOT drop it as C->S and MUST wrap S->C with src_node_id=1 for C2 (sub_141C79C10).
            raw_msp_msg16 = b"\x00\x10\x00\x00\xde\xad\xbe\xef"
            t1.sendto(
                wrap_outer_packet(
                    build_middle_packet(
                        1,
                        [
                            LltcpChunk(
                                channel=LLTCP_MSP_UNRELIABLE_CH,
                                frame_type=15,
                                ack_seq=0,
                                reliable_groups=[(0, [raw_msp_msg16])],
                                imm_q0=[raw_msp_msg16],
                            )
                        ],
                    ),
                    k1,
                )
            )
            await asyncio.wait_for(c1.inbox.get(), timeout=2.0)  # ACK to C1
            m2_ch15 = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c2.inbox.get(), timeout=2.0), k2)[1])  # type: ignore[index]
            assert m2_ch15 is not None
            expected_env = build_cs_data_envelope(raw_msp_msg16, src_node_id=1)
            self.assertEqual(m2_ch15.chunks[0].channel, LLTCP_MSP_UNRELIABLE_CH)
            self.assertEqual(m2_ch15.chunks[0].reliable_groups, [(0, [expected_env])])
            self.assertEqual(m2_ch15.chunks[0].imm_q0, [expected_env])
            self.assertEqual(parse_cs_data_envelope(expected_env), (False, 0, True, 1, raw_msp_msg16))

            # Mode 3 (ch=7) & Mode 2 (ch=10) also wrap raw C->S into src_node_id=1 S->C
            for bcast_ch in (7, 10):
                payload = bytes([0x00, 0x20, bcast_ch, 0xAA])
                t1.sendto(
                    wrap_outer_packet(
                        build_middle_packet(
                            2 + bcast_ch,
                            [LltcpChunk(channel=bcast_ch, frame_type=bcast_ch, ack_seq=0, imm_q0=[payload])],
                        ),
                        k1,
                    )
                )
                m2_b = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c2.inbox.get(), timeout=2.0), k2)[1])  # type: ignore[index]
                assert m2_b is not None
                self.assertEqual(m2_b.chunks[0].channel, bcast_ch)
                self.assertEqual(m2_b.chunks[0].imm_q0, [build_cs_data_envelope(payload, src_node_id=1)])

            # Mode 0 (ch=6 direct): C1 sends raw -> C2 receives exact raw bytes WITHOUT 2-byte CS envelope
            raw_direct = b"\x00\x30\xca\xfe"
            t1.sendto(
                wrap_outer_packet(
                    build_middle_packet(20, [LltcpChunk(channel=6, frame_type=6, ack_seq=0, imm_q0=[raw_direct])]),
                    k1,
                )
            )
            m2_d = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c2.inbox.get(), timeout=2.0), k2)[1])  # type: ignore[index]
            assert m2_d is not None
            self.assertEqual(m2_d.chunks[0].channel, 6)
            self.assertEqual(m2_d.chunks[0].imm_q0, [raw_direct])
        finally:
            t1.close()
            t2.close()
            await srv.stop()

    async def test_lltcp_data_channel_tx_unlock_ack_and_reopen(self) -> None:
        """Verify PES2018.exe sub_141CC68E0/sub_141CCA570 TX-unlock empty ACK on ch=14/15."""
        cfg = ServerConfig(bind_host="127.0.0.1", public_host="127.0.0.1", gamerelay_udp_port=0)
        srv = Pes18GameRelayServer(cfg)
        await srv.start()
        loop = asyncio.get_running_loop()
        t1, c1 = await loop.create_datagram_endpoint(_UdpClient, remote_addr=("127.0.0.1", srv.bound_port))
        try:
            k1 = await _open_cs_peer(t1, c1, 0xAABB1122, [LLTCP_CS_CONTROL_CHANNEL, LLTCP_MSP_RELIABLE_CH, LLTCP_MSP_UNRELIABLE_CH])

            # Client sends empty (14,14,ack=0) and (15,15,ack=0) chunks right after ch=1 SYN|ACK
            empty_pkt = build_middle_packet(
                1,
                [
                    LltcpChunk(channel=LLTCP_MSP_RELIABLE_CH, frame_type=14, ack_seq=0),
                    LltcpChunk(channel=LLTCP_MSP_UNRELIABLE_CH, frame_type=15, ack_seq=0),
                ],
            )
            t1.sendto(wrap_outer_packet(empty_pkt, k1))
            m_unlock = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert m_unlock is not None
            self.assertEqual([(c.channel, c.frame_type, c.ack_seq) for c in m_unlock.chunks], [(14, 14, 0), (15, 15, 0)])

            # Immediate duplicate empty chunk (<250ms) must NOT be spammed
            t1.sendto(wrap_outer_packet(build_middle_packet(2, [LltcpChunk(channel=14, frame_type=14, ack_seq=0)]), k1))
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(c1.inbox.get(), timeout=0.08)

            # After >=250ms with still no data (simulating dropped unlock UDP), server retries TX-unlock ACK
            await asyncio.sleep(0.28)
            t1.sendto(wrap_outer_packet(build_middle_packet(3, [LltcpChunk(channel=14, frame_type=14, ack_seq=0)]), k1))
            m_retry = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert m_retry is not None
            self.assertEqual([(c.channel, c.ack_seq) for c in m_retry.chunks], [(14, 0)])

            # Closing ch=14 (FIN) resets channel state so re-opening ch=14 cleanly re-arms TX-unlock & seq=0
            t1.sendto(
                wrap_outer_packet(
                    build_middle_packet(
                        4,
                        [
                            LltcpChunk(
                                channel=LLTCP_SUBCH_CONTROL_CHANNEL,
                                frame_type=1,
                                ack_seq=3,
                                reliable_groups=[(3, [bytes([CTRL_FIN, LLTCP_MSP_RELIABLE_CH])])],
                            )
                        ],
                    ),
                    k1,
                )
            )
            await asyncio.wait_for(c1.inbox.get(), timeout=2.0)  # FIN|ACK
            t1.sendto(
                wrap_outer_packet(
                    build_middle_packet(
                        5,
                        [
                            LltcpChunk(
                                channel=LLTCP_SUBCH_CONTROL_CHANNEL,
                                frame_type=1,
                                ack_seq=4,
                                reliable_groups=[(4, [bytes([CTRL_SYN, LLTCP_MSP_RELIABLE_CH])])],
                            )
                        ],
                    ),
                    k1,
                )
            )
            await asyncio.wait_for(c1.inbox.get(), timeout=2.0)  # SYN|ACK
            t1.sendto(wrap_outer_packet(build_middle_packet(6, [LltcpChunk(channel=14, frame_type=14, ack_seq=0)]), k1))
            m_rearm = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert m_rearm is not None
            self.assertEqual([(c.channel, c.frame_type, c.ack_seq) for c in m_rearm.chunks], [(14, 14, 0)])
        finally:
            t1.close()
            await srv.stop()

    async def test_mode_cs_ch9_lockstep_self_echo_and_ch11_ch13_sinks(self) -> None:
        """Verify ch=9 wraps 1-byte (src_node_id<<3) header and echoes to ALL peers incl. sender; ch=11/13 do not forward."""
        cfg = ServerConfig(bind_host="127.0.0.1", public_host="127.0.0.1", gamerelay_udp_port=0)
        srv = Pes18GameRelayServer(cfg)
        await srv.start()
        loop = asyncio.get_running_loop()
        t1, c1 = await loop.create_datagram_endpoint(_UdpClient, remote_addr=("127.0.0.1", srv.bound_port))
        t2, c2 = await loop.create_datagram_endpoint(_UdpClient, remote_addr=("127.0.0.1", srv.bound_port))
        try:
            chs = [LLTCP_CS_CONTROL_CHANNEL, 9, 10, 11, 12, 13]
            k1 = await _open_cs_peer(t1, c1, 0x10203040, chs)
            k2 = await _open_cs_peer(t2, c2, 0x50607080, chs)

            # C1 sends raw lockstep payload on ch=9 -> BOTH C1 (self-loopback) AND C2 receive bytes([1<<3]) + payload!
            lockstep_p1 = b"\x01\x02\x03\x04\x05\x06"
            t1.sendto(
                wrap_outer_packet(
                    build_middle_packet(1, [LltcpChunk(channel=9, frame_type=9, ack_seq=0, imm_q0=[lockstep_p1])]),
                    k1,
                )
            )
            expected_p1 = build_cs_ch9_envelope(lockstep_p1, src_node_id=1)
            self.assertEqual(parse_cs_ch9_envelope(expected_p1), (1, 0, lockstep_p1))
            # C1 receives self-loopback (and possibly its one-time TX-unlock empty chunk)
            got_self = []
            for _ in range(2):
                pkt = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
                assert pkt is not None
                got_self.extend(pkt.chunks[0].imm_q0)
            self.assertEqual(got_self, [expected_p1])
            m2_ch9 = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c2.inbox.get(), timeout=2.0), k2)[1])  # type: ignore[index]
            assert m2_ch9 is not None
            self.assertEqual(m2_ch9.chunks[0].channel, 9)
            self.assertEqual(m2_ch9.chunks[0].imm_q0, [expected_p1])

            # C1 sends on ch=11 (telemetry) and ch=13 (3B RTT/delay) -> ACKed locally to C1, NEVER forwarded to C2
            t1.sendto(
                wrap_outer_packet(
                    build_middle_packet(
                        2,
                        [
                            LltcpChunk(channel=11, frame_type=11, ack_seq=0, reliable_groups=[(0, [b"log"])]),
                            LltcpChunk(channel=13, frame_type=13, ack_seq=0, reliable_groups=[(0, [b"\x00\x10\x02"])]),
                        ],
                    ),
                    k1,
                )
            )
            m1_sink_ack = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert m1_sink_ack is not None
            self.assertEqual([(c.channel, c.ack_seq) for c in m1_sink_ack.chunks], [(11, 1), (13, 1)])
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(c2.inbox.get(), timeout=0.08)
        finally:
            t1.close()
            t2.close()
            await srv.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
