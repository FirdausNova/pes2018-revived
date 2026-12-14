"""Unit and live UDP tests for the PES 2018 GameRelay ("SC" / Lltcp) server."""

from __future__ import annotations

import asyncio
import struct
import unittest
import zlib

from pes18_server.config import ServerConfig
from pes18_server.gamerelay_server import (
    CTRL_ACK,
    CTRL_PING,
    CTRL_PONG,
    CTRL_SYN,
    LLTCP_CONTROL_CHANNEL,
    LLTCP_CS_OUTER_KEY,
    LLTCP_CS_SESSION_KEY_LEN,
    LLTCP_DEFAULT_OUTER_KEY,
    LLTCP_DEFAULT_SESSION_KEY_LEN,
    LLTCP_HANDSHAKE_PSK,
    LLTCP_MSP_RELIABLE_CH,
    LLTCP_OUTER_KEY,
    LltcpChunk,
    Pes18GameRelayServer,
    build_middle_packet,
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

            # Control channel 0 SYN -> SYN|ACK and PING -> PONG (plus ch=1 empty ACK chunk like real PES2018.exe)
            syn_pkt = build_middle_packet(
                1,
                [
                    LltcpChunk(channel=LLTCP_CONTROL_CHANNEL, frame_type=0, ack_seq=0, reliable_groups=[(0, [bytes([CTRL_SYN])])]),
                    LltcpChunk(channel=1, frame_type=1, ack_seq=0),
                ],
                rtt_ping=True,
            )
            t1.sendto(wrap_outer_packet(syn_pkt, k1))
            r1 = await asyncio.wait_for(c1.inbox.get(), timeout=2.0)
            unw1 = unwrap_outer_packet(r1, k1)
            self.assertIsNotNone(unw1)
            assert unw1 is not None
            m1 = parse_middle_packet(unw1[1])
            self.assertIsNotNone(m1)
            assert m1 is not None
            self.assertEqual(m1.rtt_echo, (1, 0))
            self.assertEqual(m1.chunks[0].channel, LLTCP_CONTROL_CHANNEL)
            self.assertEqual(m1.chunks[0].ack_seq, 1)
            self.assertEqual(m1.chunks[0].reliable_groups[0][1][0][0], CTRL_SYN | CTRL_ACK)

            ping_pkt = build_middle_packet(
                2,
                [LltcpChunk(channel=LLTCP_CONTROL_CHANNEL, frame_type=0, ack_seq=1, imm_q0=[bytes([CTRL_PING])])],
            )
            t1.sendto(wrap_outer_packet(ping_pkt, k1))
            r_pong = await asyncio.wait_for(c1.inbox.get(), timeout=2.0)
            m_pong = parse_middle_packet(unwrap_outer_packet(r_pong, k1)[1])  # type: ignore[index]
            self.assertEqual(m_pong.chunks[0].imm_q0[0][0], CTRL_PONG)  # type: ignore[union-attr]

            # Channel 14 framed zlib Msp payload from C1 -> ACK to C1 + relayed to C2 under k2
            zpayload = zlib.compress(packb({"msgid": "CMD_REVISION_CHECK", "rqid": 1}))
            framed = struct.pack(">H", len(zpayload) & 0x7FFF) + zpayload[:14]
            segs = [framed]
            off = 14
            while off < len(zpayload):
                part = zpayload[off : off + 15]
                segs.append(bytes([0x80 | len(part)]) + part)
                off += len(part)
            data_pkt = build_middle_packet(
                3,
                [LltcpChunk(channel=LLTCP_MSP_RELIABLE_CH, frame_type=0, ack_seq=0, reliable_groups=[(0, segs)])],
            )
            t1.sendto(wrap_outer_packet(data_pkt, k1))

            # C1 receives ACK
            ack_raw = await asyncio.wait_for(c1.inbox.get(), timeout=2.0)
            ack_mid = parse_middle_packet(unwrap_outer_packet(ack_raw, k1)[1])  # type: ignore[index]
            self.assertEqual(ack_mid.chunks[0].channel, LLTCP_MSP_RELIABLE_CH)  # type: ignore[union-attr]
            self.assertEqual(ack_mid.chunks[0].ack_seq, len(segs))  # type: ignore[union-attr]

            # C2 receives relayed segments under its own session key k2
            rel_raw = await asyncio.wait_for(c2.inbox.get(), timeout=2.0)
            rel_mid = parse_middle_packet(unwrap_outer_packet(rel_raw, k2)[1])  # type: ignore[index]
            self.assertEqual(rel_mid.chunks[0].channel, LLTCP_MSP_RELIABLE_CH)  # type: ignore[union-attr]
            self.assertEqual(rel_mid.chunks[0].reliable_groups, [(0, segs)])  # type: ignore[union-attr]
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
