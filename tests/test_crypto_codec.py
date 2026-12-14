"""Unit tests for MessagePack codec, Blowfish/AES crypto, and NclMio framing."""

from __future__ import annotations

import os
import unittest

from pes18_server.config import MSGID_AES_SINGLE, MSGID_BLOWFISH_SINGLE
from pes18_server.crypto import NclCryptAes, NclCryptBlowfish, pkcs7_pad, pkcs7_unpad
from pes18_server.mio import (
    MioMessageAssembler,
    encode_message_frames,
    parse_frame_from_buffer,
    peek_msg_id,
)
from pes18_server.msgpack_codec import packb, unpackb


class TestCryptoAndCodec(unittest.TestCase):
    def test_msgpack_roundtrip(self) -> None:
        sample = {
            "msgid": "CMD_GET_CHALLENGECODE",
            "rqid": 42,
            "svrtype": "GATE",
            "client": "WIN",
            "nested": [{"pid": 1, "name": "Ritmada", "rating": 999, "flag": True, "empty": None}],
            "neg": -123456,
            "big": 76561198000000000,
        }
        raw = packb(sample)
        self.assertEqual(unpackb(raw), sample)

    def test_blowfish_roundtrip_and_wordswap(self) -> None:
        bf = NclCryptBlowfish()
        pt = b"CMD_GET_CHALLENGECODE_TEST_BLOCK_1234567"
        ct = bf.encrypt(pt)
        self.assertEqual(len(ct) % 8, 0)
        self.assertNotEqual(ct, pt)
        dec = bf.decrypt(ct)
        self.assertEqual(dec[: len(pt)], pt)

    def test_aes_256_cbc_roundtrip(self) -> None:
        key = bytes(range(32))
        iv = bytes(range(16, 32))
        aes = NclCryptAes(key)
        pt = pkcs7_pad(b"PES2018_NclEnhancedMio_TestPayload!", 16)
        ct = aes.encrypt_cbc(pt, iv)
        self.assertNotEqual(ct, pt)
        dec = pkcs7_unpad(aes.decrypt_cbc(ct, iv), 16)
        self.assertEqual(dec, b"PES2018_NclEnhancedMio_TestPayload!")

    def test_mio_single_and_multichunk_roundtrip(self) -> None:
        bf = NclCryptBlowfish()
        # Single packet
        msg = {"msgid": "CMD_GET_CHALLENGECODE", "rqid": 1, "svrtype": "GATE", "client": "WIN"}
        frames, next_seq = encode_message_frames(msg, 1, bf, enhanced=False)
        self.assertEqual(len(frames), 1)
        self.assertEqual(next_seq, 2)
        self.assertEqual(peek_msg_id(frames[0]), MSGID_BLOWFISH_SINGLE)

        buf = bytearray(frames[0])
        parsed = parse_frame_from_buffer(buf, bf)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        asm = MioMessageAssembler()
        ok, decoded = asm.feed(parsed)
        self.assertTrue(ok)
        self.assertEqual(decoded, msg)

        # Multi-chunk packet (> 1015 bytes even after zlib -> random-like payload)
        big_msg = {"msgid": "CMD_TEST_BIG", "rqid": 99, "blob": os.urandom(2600).hex()}
        frames2, next_seq2 = encode_message_frames(big_msg, next_seq, bf, enhanced=False)
        self.assertGreater(len(frames2), 1)
        buf2 = bytearray(b"".join(frames2))
        asm2 = MioMessageAssembler()
        final = None
        while buf2:
            f = parse_frame_from_buffer(buf2, bf)
            self.assertIsNotNone(f)
            assert f is not None
            ok, out = asm2.feed(f)
            if ok:
                final = out
        self.assertEqual(final, big_msg)

    def test_enhanced_mio_roundtrip(self) -> None:
        bf = NclCryptBlowfish()
        aes = NclCryptAes(bytes(range(32)))
        msg = {"msgid": "CMD_LOGIN", "rqid": 2, "username": "Ritmada"}
        frames, _ = encode_message_frames(msg, 10, bf, aes=aes, enhanced=True)
        self.assertEqual(len(frames), 1)
        self.assertEqual(peek_msg_id(frames[0]), MSGID_AES_SINGLE)

        buf = bytearray(frames[0])
        parsed = parse_frame_from_buffer(buf, bf, aes=aes)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertTrue(parsed.enhanced)
        asm = MioMessageAssembler()
        ok, decoded = asm.feed(parsed)
        self.assertTrue(ok)
        self.assertEqual(decoded, msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
