"""Unit and live UDP tests for the PES 2018 GameRelay ("SC" / Lltcp) server."""

from __future__ import annotations

import asyncio
import struct
import unittest
import zlib

from pes18_server.config import ServerConfig
from pes18_server.gamerelay_server import (
    CTRL_ACK,
    CTRL_FIN,
    CTRL_PING,
    CTRL_PONG,
    CTRL_SYN,
    LLTCP_CONTROL_CHANNEL,
    LLTCP_CS_CONTROL_CHANNEL,
    LLTCP_CS_OUTER_KEY,
    LLTCP_CS_SESSION_KEY_LEN,
    LLTCP_DEFAULT_OUTER_KEY,
    LLTCP_DEFAULT_SESSION_KEY_LEN,
    LLTCP_HANDSHAKE_PSK,
    LLTCP_MSP_RELIABLE_CH,
    LLTCP_MSP_UNRELIABLE_CH,
    LLTCP_OUTER_KEY,
    LLTCP_SUBCH_CONTROL_CHANNEL,
    LltcpChunk,
    Pes18GameRelayServer,
    build_cs_data_envelope,
    build_cs_member_list,
    build_middle_packet,
    parse_cs_data_envelope,
    parse_middle_packet,
    rc4_cbc_decrypt,
    rc4_cbc_encrypt,
    rc4_crypt,
    rfc1071_checksum,
    unwrap_outer_packet,
    wrap_outer_packet,
)
from pes18_server.msgpack_codec import packb


class _UdpClient(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.transport: asyncio.DatagramTransport | None = None
        self.inbox: asyncio.Queue[bytes] = asyncio.Queue()

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.inbox.put_nowait(data)


class TestGameRelayProtocol(unittest.IsolatedAsyncioTestCase):
    def test_crypto_checksum_and_envelope_roundtrip(self) -> None:
        key = b"\x01\x23\x45\x67\x89\xab\xcd\xef" * 2
        msg = b"PES2018-LLTCP-PAYLOAD-" * 6
        self.assertEqual(rc4_crypt(key, rc4_crypt(key, msg)), msg)

        ct = rc4_cbc_encrypt(key, msg)
        self.assertNotEqual(ct, msg)
        self.assertNotEqual(ct, rc4_crypt(key, msg))
        self.assertEqual(rc4_cbc_decrypt(key, ct), msg)

        # RFC 1071 checksum at even offset verifies to 0; at odd offset 1..2 matches PES2018 sub_141CDF1A0
        c_even = rfc1071_checksum(b"\x00\x00\x12\x34\x56\x78")
        self.assertEqual(rfc1071_checksum(struct.pack(">H", c_even) + b"\x12\x34\x56\x78"), 0)
        # Hand-calculated: 0x8000 + 0x0012 + 0x3456 + 0x7800 = 0x12C68 -> 0x2C69 -> ~0x2C69 = 0xD396
        self.assertEqual(rfc1071_checksum(b"\x80\x00\x00\x12\x34\x56\x78"), 0xD396)

        for compress in (False, True):
            wire = wrap_outer_packet(msg, key, is_handshake=False, compress=compress)
            res = unwrap_outer_packet(wire, key)
            self.assertIsNotNone(res)
            assert res is not None
            self.assertFalse(res[0])
            self.assertEqual(res[1], msg)

        # Corrupted byte must fail checksum
        bad = bytearray(wrap_outer_packet(msg, key))
        bad[-1] ^= 0xFF
        self.assertIsNone(unwrap_outer_packet(bytes(bad), key))

    def test_middle_and_inner_chunk_roundtrip(self) -> None:
        ch_ctrl = LltcpChunk(channel=0, frame_type=0, ack_seq=7, reliable_groups=[(3, [bytes([CTRL_SYN])])])
        ch_data = LltcpChunk(
            channel=14,
            frame_type=0,
            ack_seq=2,
            reliable_groups=[(10, [b"segA", b"segB"])],
            imm_q0=[b"imm0"],
            imm_q1=[b"imm1"],
        )
        raw = build_middle_packet(42, [ch_ctrl, ch_data], rtt_ping=True, rtt_echo=(41, 3))
        parsed = parse_middle_packet(raw)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.pkt_seq, 42)
        self.assertTrue(parsed.rtt_ping)
        self.assertEqual(parsed.rtt_echo, (41, 3))
        self.assertEqual(len(parsed.chunks), 2)
        self.assertEqual(parsed.chunks[0].channel, 0)
        self.assertEqual(parsed.chunks[0].reliable_groups, [(3, [bytes([CTRL_SYN])])])
        self.assertEqual(parsed.chunks[1].channel, 14)
        self.assertEqual(parsed.chunks[1].reliable_groups, [(10, [b"segA", b"segB"])])
        self.assertEqual(parsed.chunks[1].imm_q0, [b"imm0"])
        self.assertEqual(parsed.chunks[1].imm_q1, [b"imm1"])

    def test_real_pes2018_captured_handshake_packets(self) -> None:
        # Real 7-byte MODE_CS ("SC") UDP handshake packets captured live from two PES2018.exe Patch 1.05.00 clients
        c1_captures = [
            "0ef1e385047c58",
            "04c5d7b130486c",
            "37c1d3b5344c68",
            "39cddfb9384064",
            "10cddfb9384064",
        ]
        c2_captures = [
            "2b9996e6ebf626",
            "3cbdb2c2cfd202",
            "08959aeae7fa2a",
            "09959aeae7fa2a",
        ]
        for captures, expected_seed in ((c1_captures, 0x58405913), (c2_captures, 0x4ECC3CE7)):
            for hex_pkt in captures:
                res = unwrap_outer_packet(bytes.fromhex(hex_pkt), LLTCP_CS_OUTER_KEY)
                self.assertIsNotNone(res, f"failed to unwrap live packet {hex_pkt}")
                assert res is not None
                is_hs, payload = res
                self.assertTrue(is_hs)
                self.assertEqual(len(payload), 4)
                seed = struct.unpack(">I", rc4_crypt(LLTCP_HANDSHAKE_PSK, payload))[0]
                self.assertEqual(seed, expected_seed)

    async def test_udp_handshake_control_and_peer_relay(self) -> None:
        cfg = ServerConfig(bind_host="127.0.0.1", public_host="127.0.0.1", gamerelay_udp_port=0)
        srv = Pes18GameRelayServer(cfg)
        await srv.start()
        loop = asyncio.get_running_loop()
        t1, c1 = await loop.create_datagram_endpoint(_UdpClient, remote_addr=("127.0.0.1", srv.bound_port))
        t2, c2 = await loop.create_datagram_endpoint(_UdpClient, remote_addr=("127.0.0.1", srv.bound_port))
        try:
            async def handshake(transport: asyncio.DatagramTransport, client: _UdpClient, seed: int) -> bytes:
                inner = rc4_crypt(LLTCP_HANDSHAKE_PSK, struct.pack(">I", seed))
                transport.sendto(wrap_outer_packet(inner, LLTCP_OUTER_KEY, is_handshake=True))
                raw_resp = await asyncio.wait_for(client.inbox.get(), timeout=2.0)
                unw = unwrap_outer_packet(raw_resp, LLTCP_OUTER_KEY)
                self.assertIsNotNone(unw)
                assert unw is not None
                self.assertTrue(unw[0])
                self.assertEqual(len(unw[1]), LLTCP_CS_SESSION_KEY_LEN)
                return rc4_crypt(LLTCP_HANDSHAKE_PSK, unw[1])

            # Verify real captured PES2018.exe handshake packet also triggers 256-byte session key response
            t1.sendto(bytes.fromhex("0ef1e385047c58"))
            live_resp = await asyncio.wait_for(c1.inbox.get(), timeout=2.0)
            live_unw = unwrap_outer_packet(live_resp, LLTCP_CS_OUTER_KEY)
            self.assertIsNotNone(live_unw)
            assert live_unw is not None
            self.assertTrue(live_unw[0])
            self.assertEqual(len(live_unw[1]), LLTCP_CS_SESSION_KEY_LEN)
            k1 = rc4_crypt(LLTCP_HANDSHAKE_PSK, live_unw[1])
            k2 = await handshake(t2, c2, 0x55667788)
            self.assertNotEqual(k1, k2)
            self.assertEqual(len(k1), LLTCP_CS_SESSION_KEY_LEN)
            self.assertEqual(len(k2), LLTCP_CS_SESSION_KEY_LEN)

            # Control channel 0 SYN -> SYN|ACK (plus ch=1 empty ACK chunk like real PES2018.exe)
            syn_pkt = build_middle_packet(
                0,
                [
                    LltcpChunk(channel=LLTCP_CONTROL_CHANNEL, frame_type=0, ack_seq=0, reliable_groups=[(0, [bytes([CTRL_SYN])])]),
                    LltcpChunk(channel=LLTCP_SUBCH_CONTROL_CHANNEL, frame_type=1, ack_seq=0),
                ],
                rtt_ping=True,
            )
            t1.sendto(wrap_outer_packet(syn_pkt, k1))
            r1 = await asyncio.wait_for(c1.inbox.get(), timeout=2.0)
            m1 = parse_middle_packet(unwrap_outer_packet(r1, k1)[1])  # type: ignore[index]
            assert m1 is not None
            self.assertEqual(m1.rtt_echo, (0, 0))
            self.assertEqual(m1.chunks[0].channel, LLTCP_CONTROL_CHANNEL)
            self.assertEqual(m1.chunks[0].ack_seq, 1)
            self.assertEqual(m1.chunks[0].reliable_groups[0][1][0][0], CTRL_SYN | CTRL_ACK)

            # C1 sends ch=0 ACK (0x10) + ch=1 SYN for ch=5 (80 05) -> exact real PES2018.exe pkt_seq=1!
            pkt1_c1 = build_middle_packet(
                1,
                [
                    LltcpChunk(channel=LLTCP_CONTROL_CHANNEL, frame_type=0, ack_seq=1, reliable_groups=[(1, [bytes([CTRL_ACK])])]),
                    LltcpChunk(
                        channel=LLTCP_SUBCH_CONTROL_CHANNEL,
                        frame_type=1,
                        ack_seq=0,
                        reliable_groups=[(0, [bytes([CTRL_SYN, LLTCP_CS_CONTROL_CHANNEL])])],
                    ),
                ],
            )
            t1.sendto(wrap_outer_packet(pkt1_c1, k1))
            # Packet A: ch=0 ACK(ack_seq=2) + ch=1 SYN|ACK(90 05)
            m1_ack = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert m1_ack is not None
            by_ch = {c.channel: c for c in m1_ack.chunks}
            self.assertEqual(by_ch[LLTCP_CONTROL_CHANNEL].ack_seq, 2)
            self.assertEqual(by_ch[LLTCP_SUBCH_CONTROL_CHANNEL].ack_seq, 1)
            self.assertEqual(by_ch[LLTCP_SUBCH_CONTROL_CHANNEL].reliable_groups, [(0, [bytes([CTRL_SYN | CTRL_ACK, 5])])])
            # C1 now instantiates ch=5 and reports (5, 5, ack=0) just like real PES2018.exe pkt_seq=2!
            t1.sendto(
                wrap_outer_packet(
                    build_middle_packet(
                        2,
                        [
                            LltcpChunk(channel=LLTCP_CONTROL_CHANNEL, frame_type=0, ack_seq=1),
                            LltcpChunk(channel=LLTCP_SUBCH_CONTROL_CHANNEL, frame_type=1, ack_seq=1),
                            LltcpChunk(channel=LLTCP_CS_CONTROL_CHANNEL, frame_type=5, ack_seq=0),
                        ],
                    ),
                    k1,
                )
            )
            # Server immediately pushes ch=5 CS member list [0x00 (server), 0xC1 (self=1)]
            m1_ch5 = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert m1_ch5 is not None
            self.assertEqual(m1_ch5.chunks[0].channel, LLTCP_CS_CONTROL_CHANNEL)
            self.assertEqual(m1_ch5.chunks[0].frame_type, LLTCP_CS_CONTROL_CHANNEL)
            self.assertEqual(m1_ch5.chunks[0].reliable_groups, [(0, [build_cs_member_list(1, [1])])])

            # If C1 still reports ch=5 ack=0 after >=80ms (simulating drop), server retransmits seq=0!
            await asyncio.sleep(0.15)
            t1.sendto(
                wrap_outer_packet(
                    build_middle_packet(3, [LltcpChunk(channel=LLTCP_CS_CONTROL_CHANNEL, frame_type=5, ack_seq=0)]),
                    k1,
                )
            )
            m1_retx = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert m1_retx is not None
            self.assertEqual(m1_retx.chunks[0].channel, LLTCP_CS_CONTROL_CHANNEL)
            self.assertEqual(m1_retx.chunks[0].reliable_groups, [(0, [build_cs_member_list(1, [1])])])

            # Duplicate retransmit of ch=1 80 05 (base_seq=0) is ACKed without re-sending SYN|ACK or ch=5
            dup_pkt = build_middle_packet(
                4,
                [
                    LltcpChunk(
                        channel=LLTCP_SUBCH_CONTROL_CHANNEL,
                        frame_type=1,
                        ack_seq=1,
                        reliable_groups=[(0, [bytes([CTRL_SYN, LLTCP_CS_CONTROL_CHANNEL])])],
                    ),
                    LltcpChunk(channel=LLTCP_CS_CONTROL_CHANNEL, frame_type=5, ack_seq=1),
                ],
            )
            t1.sendto(wrap_outer_packet(dup_pkt, k1))
            m1_dup = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert m1_dup is not None
            self.assertEqual(m1_dup.chunks[0].channel, LLTCP_SUBCH_CONTROL_CHANNEL)
            self.assertEqual(m1_dup.chunks[0].ack_seq, 1)
            self.assertEqual(m1_dup.chunks[0].reliable_groups, [])

            # C2 opens ch=5 and reports (5, 5, ack=0) -> both C1 and C2 receive updated ch=5 roster!
            t2.sendto(
                wrap_outer_packet(
                    build_middle_packet(
                        0,
                        [
                            LltcpChunk(
                                channel=LLTCP_SUBCH_CONTROL_CHANNEL,
                                frame_type=1,
                                ack_seq=0,
                                reliable_groups=[(0, [bytes([CTRL_SYN, LLTCP_CS_CONTROL_CHANNEL])])],
                            )
                        ],
                    ),
                    k2,
                )
            )
            m2_sub = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c2.inbox.get(), timeout=2.0), k2)[1])  # type: ignore[index]
            assert m2_sub is not None
            self.assertEqual(m2_sub.chunks[0].reliable_groups, [(0, [bytes([CTRL_SYN | CTRL_ACK, 5])])])
            # C1 is already ch5_ready so it immediately receives updated [1, 2] roster
            m1_ch5_2 = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert m1_ch5_2 is not None
            self.assertEqual(m1_ch5_2.chunks[0].reliable_groups, [(1, [bytes([0x00, 0xC1, 0x82])])])
            # Now C2 sends its first (5, 5, ack=0) chunk -> C2 receives [0x00, 0xC2, 0x81]
            t2.sendto(
                wrap_outer_packet(
                    build_middle_packet(1, [LltcpChunk(channel=LLTCP_CS_CONTROL_CHANNEL, frame_type=5, ack_seq=0)]),
                    k2,
                )
            )
            m2_ch5 = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c2.inbox.get(), timeout=2.0), k2)[1])  # type: ignore[index]
            assert m2_ch5 is not None
            self.assertEqual(m2_ch5.chunks[0].reliable_groups, [(0, [bytes([0x00, 0xC2, 0x81])])])

            # PING -> PONG on ch=0
            ping_pkt = build_middle_packet(
                3,
                [LltcpChunk(channel=LLTCP_CONTROL_CHANNEL, frame_type=0, ack_seq=1, imm_q0=[bytes([CTRL_PING])])],
            )
            t1.sendto(wrap_outer_packet(ping_pkt, k1))
            m_pong = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            self.assertEqual(m_pong.chunks[0].imm_q0[0][0], CTRL_PONG)  # type: ignore[union-attr]

            # C1 opens BOTH ch=14 and ch=15 in ONE ch=1 reliable group (exact real PES2018.exe pkt_seq=5!).
            # Server MUST reply with ONE merged ch=1 chunk (duplicate channel IDs abort PES2018 sub_141CD4AB5).
            t1.sendto(
                wrap_outer_packet(
                    build_middle_packet(
                        5,
                        [
                            LltcpChunk(
                                channel=LLTCP_SUBCH_CONTROL_CHANNEL,
                                frame_type=1,
                                ack_seq=1,
                                reliable_groups=[
                                    (
                                        1,
                                        [
                                            bytes([CTRL_SYN, LLTCP_MSP_RELIABLE_CH]),
                                            bytes([CTRL_SYN, LLTCP_MSP_UNRELIABLE_CH]),
                                        ],
                                    )
                                ],
                            )
                        ],
                    ),
                    k1,
                )
            )
            m1_o14 = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert m1_o14 is not None
            self.assertEqual(len(m1_o14.chunks), 1)
            self.assertEqual(m1_o14.chunks[0].channel, LLTCP_SUBCH_CONTROL_CHANNEL)
            self.assertEqual(m1_o14.chunks[0].ack_seq, 3)
            self.assertEqual(
                m1_o14.chunks[0].reliable_groups,
                [(1, [bytes([CTRL_SYN | CTRL_ACK, 14]), bytes([CTRL_SYN | CTRL_ACK, 15])])],
            )

            zpayload = zlib.compress(packb({"msgid": "CMD_REVISION_CHECK", "rqid": 1}))
            framed = struct.pack(">H", len(zpayload) & 0x7FFF) + zpayload[:14]
            raw_segs = [framed]
            off = 14
            while off < len(zpayload):
                part = zpayload[off : off + 15]
                raw_segs.append(bytes([0x80 | len(part)]) + part)
                off += len(part)
            env_segs_c1_to_c2 = [build_cs_data_envelope(s, dst_node_id=2) for s in raw_segs]
            expected_segs_at_c2 = [build_cs_data_envelope(s, src_node_id=1) for s in raw_segs]
            # Sanity-check CS data envelope bit layout (sub_141C85960 / sub_141C857B0)
            self.assertEqual(parse_cs_data_envelope(env_segs_c1_to_c2[0]), (True, 2, False, 0, raw_segs[0]))
            self.assertEqual(parse_cs_data_envelope(expected_segs_at_c2[0]), (False, 0, True, 1, raw_segs[0]))

            data_pkt = build_middle_packet(
                5,
                [LltcpChunk(channel=LLTCP_MSP_RELIABLE_CH, frame_type=14, ack_seq=0, reliable_groups=[(0, env_segs_c1_to_c2)])],
            )
            t1.sendto(wrap_outer_packet(data_pkt, k1))

            # C1 receives ACK immediately
            ack_mid = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert ack_mid is not None
            self.assertEqual(ack_mid.chunks[0].channel, LLTCP_MSP_RELIABLE_CH)
            self.assertEqual(ack_mid.chunks[0].ack_seq, len(env_segs_c1_to_c2))

            # C2 opens BOTH ch=14 and ch=15 in one packet -> gets ONE merged ch=1 SYN|ACK + queued relayed segments!
            t2.sendto(
                wrap_outer_packet(
                    build_middle_packet(
                        2,
                        [
                            LltcpChunk(
                                channel=LLTCP_SUBCH_CONTROL_CHANNEL,
                                frame_type=1,
                                ack_seq=1,
                                reliable_groups=[
                                    (
                                        1,
                                        [
                                            bytes([CTRL_SYN, LLTCP_MSP_RELIABLE_CH]),
                                            bytes([CTRL_SYN, LLTCP_MSP_UNRELIABLE_CH]),
                                        ],
                                    )
                                ],
                            )
                        ],
                    ),
                    k2,
                )
            )
            m2_o14 = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c2.inbox.get(), timeout=2.0), k2)[1])  # type: ignore[index]
            assert m2_o14 is not None
            self.assertEqual(len(m2_o14.chunks), 1)
            self.assertEqual(
                m2_o14.chunks[0].reliable_groups,
                [(1, [bytes([CTRL_SYN | CTRL_ACK, 14]), bytes([CTRL_SYN | CTRL_ACK, 15])])],
            )
            rel_mid = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c2.inbox.get(), timeout=2.0), k2)[1])  # type: ignore[index]
            assert rel_mid is not None
            self.assertEqual(rel_mid.chunks[0].channel, LLTCP_MSP_RELIABLE_CH)
            self.assertEqual(rel_mid.chunks[0].frame_type, LLTCP_MSP_RELIABLE_CH)
            self.assertEqual(rel_mid.chunks[0].reliable_groups, [(0, expected_segs_at_c2)])

            # C2 closes ch=5 (FIN 40 05) -> gets FIN|ACK 50 05 and C1 receives updated roster [0x00, 0xC1]
            t2.sendto(
                wrap_outer_packet(
                    build_middle_packet(
                        3,
                        [
                            LltcpChunk(
                                channel=LLTCP_SUBCH_CONTROL_CHANNEL,
                                frame_type=1,
                                ack_seq=3,
                                reliable_groups=[(3, [bytes([CTRL_FIN, LLTCP_CS_CONTROL_CHANNEL])])],
                            )
                        ],
                    ),
                    k2,
                )
            )
            m2_fin = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c2.inbox.get(), timeout=2.0), k2)[1])  # type: ignore[index]
            assert m2_fin is not None
            self.assertEqual(m2_fin.chunks[0].reliable_groups, [(3, [bytes([CTRL_FIN | CTRL_ACK, 5])])])
            m1_ch5_3 = parse_middle_packet(unwrap_outer_packet(await asyncio.wait_for(c1.inbox.get(), timeout=2.0), k1)[1])  # type: ignore[index]
            assert m1_ch5_3 is not None
            self.assertEqual(m1_ch5_3.chunks[0].reliable_groups, [(2, [bytes([0x00, 0xC1])])])

            # Reconnect with a fresh seed from the same UDP port resets session key and seq counters
            k1_new = await handshake(t1, c1, 0x99AABBCC)
            self.assertNotEqual(k1_new, k1)
            self.assertEqual(len(k1_new), LLTCP_CS_SESSION_KEY_LEN)
        finally:
            t1.close()
            t2.close()
            await srv.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
