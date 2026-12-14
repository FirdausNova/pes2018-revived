"""NCL MIO / Enhanced MIO framing and NclMioMessage codec verified from PES2018.exe.

Verified functions:
  - sub_1415DA5B0: PeekMsgId (detects NclMio XORed msgId vs NclEnhancedMio 0x1060/0x1070..72)
  - sub_1415D9FC0: NclMio::Deserialize (24B header, XOR 5B 9F 2E 64, MD5)
  - sub_1415DB3B0: NclEnhancedMio::Deserialize (56B header, IV[4..19], AES-256-CBC, SHA-256, PKCS#7)
  - sub_1415DC3E0: NclMioMessage::BuildSingle ([BE32 msgLen][BE32 origLen][u8 compressed][payload])
  - sub_1415D7B60: zlib compress if compressed size < original size
"""

from __future__ import annotations

import hashlib
import os
import struct
import zlib
from dataclasses import dataclass
from typing import Any

from .config import (
    EMIO_HEADER_LEN,
    EMIO_SINGLE_LIMIT,
    MIO_HEADER_LEN,
    MIO_MAX_BODY_LEN,
    MIO_SINGLE_LIMIT,
    MSGID_AES_CONT,
    MSGID_AES_END,
    MSGID_AES_SINGLE,
    MSGID_AES_START,
    MSGID_BLOWFISH_CONT,
    MSGID_BLOWFISH_END,
    MSGID_BLOWFISH_SINGLE,
    MSGID_BLOWFISH_START,
    MSGID_KEEPALIVE,
    MSGID_PLAIN_CONT,
    MSGID_PLAIN_SINGLE,
    MSGID_PLAIN_START,
)
from .crypto import NclCryptAes, NclCryptBlowfish, mio_xor, pkcs7_pad, pkcs7_unpad
from .msgpack_codec import packb, unpackb


VALID_MIO_MSGIDS = {
    MSGID_KEEPALIVE,
    MSGID_PLAIN_SINGLE,
    MSGID_PLAIN_START,
    MSGID_PLAIN_CONT,
    MSGID_BLOWFISH_SINGLE,
    MSGID_BLOWFISH_START,
    MSGID_BLOWFISH_CONT,
    MSGID_BLOWFISH_END,
}

VALID_EMIO_MSGIDS = {
    MSGID_AES_SINGLE,
    MSGID_AES_START,
    MSGID_AES_CONT,
    MSGID_AES_END,
}


class MioProtocolError(ValueError):
    pass


@dataclass
class MioFrame:
    msg_id: int
    sequence: int
    body: bytes
    enhanced: bool = False


def peek_msg_id(buf: bytes | memoryview) -> int:
    """Exact match for sub_1415DA5B0 (PeekMsgId). Returns -1 if invalid."""
    if len(buf) < 2:
        return -1
    raw_id = (buf[0] << 8) | buf[1]
    xored = mio_xor(bytes(buf[:2]), offset=0)
    mio_id = (xored[0] << 8) | xored[1]
    if mio_id in VALID_MIO_MSGIDS:
        return mio_id
    if raw_id in VALID_EMIO_MSGIDS:
        return raw_id
    return -1


def parse_frame_from_buffer(
    buf: bytearray,
    blowfish: NclCryptBlowfish,
    aes: NclCryptAes | None = None,
) -> MioFrame | None:
    """Try to parse one complete MioFrame from `buf`, consuming its bytes if complete.

    Returns None if more bytes are needed. Raises MioProtocolError on invalid frame/hash.
    """
    if len(buf) < 2:
        return None

    msg_id = peek_msg_id(buf)
    if msg_id < 0:
        raise MioProtocolError(f"Invalid MIO msgId prefix: {bytes(buf[:4]).hex()}")

    if (msg_id & 0x1000) == 0:
        # Standard NclMio (24-byte header, XORed)
        if len(buf) < MIO_HEADER_LEN:
            return None
        hdr = mio_xor(bytes(buf[:MIO_HEADER_LEN]), offset=0)
        parsed_id, body_len, seq = struct.unpack_from(">HHI", hdr, 0)
        expected_md5 = hdr[8:24]
        if body_len > MIO_MAX_BODY_LEN:
            raise MioProtocolError(f"NclMio body_len {body_len} exceeds max {MIO_MAX_BODY_LEN}")
        total_len = MIO_HEADER_LEN + body_len
        if len(buf) < total_len:
            return None

        raw_body = mio_xor(bytes(buf[MIO_HEADER_LEN:total_len]), offset=MIO_HEADER_LEN)
        del buf[:total_len]

        if body_len > 0:
            calc_md5 = hashlib.md5(hdr[:8] + raw_body).digest()
            if calc_md5 != expected_md5:
                raise MioProtocolError(
                    f"NclMio MD5 mismatch (msgId=0x{parsed_id:04x}, seq={seq})"
                )

        body = raw_body
        if parsed_id in (MSGID_BLOWFISH_SINGLE, MSGID_BLOWFISH_START, MSGID_BLOWFISH_CONT, MSGID_BLOWFISH_END):
            if body_len > 0:
                body = blowfish.decrypt(raw_body)
        return MioFrame(msg_id=parsed_id, sequence=seq, body=body, enhanced=False)

    # NclEnhancedMio (56-byte header, AES-256-CBC + SHA-256)
    if len(buf) < EMIO_HEADER_LEN:
        return None
    parsed_id, body_len = struct.unpack_from(">HH", buf, 0)
    if body_len > MIO_MAX_BODY_LEN:
        raise MioProtocolError(f"NclEnhancedMio body_len {body_len} exceeds max {MIO_MAX_BODY_LEN}")
    total_len = EMIO_HEADER_LEN + body_len
    if len(buf) < total_len:
        return None

    iv = bytes(buf[4:20])
    enc_region = bytes(buf[20:total_len])
    del buf[:total_len]

    if aes is None:
        raise MioProtocolError("Received NclEnhancedMio frame without AES session key configured")

    dec_region = aes.decrypt_cbc(enc_region, iv)
    seq = struct.unpack_from(">I", dec_region, 0)[0]
    expected_sha = dec_region[4:36]
    padded_body = dec_region[36 : 36 + body_len]

    # sub_1415DB3B0 hashes header[0..23] (unencrypted id/len/iv + decrypted seq) || padded_body
    hash_input = struct.pack(">HH", parsed_id, body_len) + iv + dec_region[:4] + padded_body
    calc_sha = hashlib.sha256(hash_input).digest()
    if calc_sha != expected_sha:
        raise MioProtocolError(
            f"NclEnhancedMio SHA-256 mismatch (msgId=0x{parsed_id:04x}, seq={seq})"
        )

    body = pkcs7_unpad(padded_body, 16)
    return MioFrame(msg_id=parsed_id, sequence=seq, body=body, enhanced=True)


def serialize_frame(
    msg_id: int,
    sequence: int,
    body: bytes,
    blowfish: NclCryptBlowfish,
    aes: NclCryptAes | None = None,
) -> bytes:
    """Serialize one MioFrame into wire bytes matching PES2018.exe."""
    if (msg_id & 0x1000) == 0:
        wire_body = body
        if msg_id in (MSGID_BLOWFISH_SINGLE, MSGID_BLOWFISH_START, MSGID_BLOWFISH_CONT, MSGID_BLOWFISH_END):
            if body:
                wire_body = blowfish.encrypt(body)
        if len(wire_body) > MIO_MAX_BODY_LEN:
            raise MioProtocolError(f"Encoded NclMio body too large: {len(wire_body)}")
        prefix = struct.pack(">HHI", msg_id, len(wire_body), sequence & 0xFFFFFFFF)
        digest = hashlib.md5(prefix + wire_body).digest() if wire_body else b"\x00" * 16
        plain_frame = prefix + digest + wire_body
        return mio_xor(plain_frame, offset=0)

    if aes is None:
        raise MioProtocolError("Cannot serialize NclEnhancedMio without AES key")
    iv = os.urandom(16)
    if body:
        # sub_1415DB3B0 calls Decrypt(buf + 20, bodyLen + 36); total (36 + bodyLen) must be multiple of 16
        pad_len = 16 - ((36 + len(body)) % 16)
        padded_body = body + bytes([pad_len]) * pad_len
    else:
        padded_body = b""
    if len(padded_body) > MIO_MAX_BODY_LEN:
        raise MioProtocolError(f"Encoded NclEnhancedMio body too large: {len(padded_body)}")
    seq_bytes = struct.pack(">I", sequence & 0xFFFFFFFF)
    hdr_prefix = struct.pack(">HH", msg_id, len(padded_body)) + iv
    digest = hashlib.sha256(hdr_prefix + seq_bytes + padded_body).digest()
    enc_region = aes.encrypt_cbc(seq_bytes + digest + padded_body, iv)
    return hdr_prefix + enc_region


class MioMessageAssembler:
    """Reassembles single and multi-chunk NclMioMessage payloads."""

    MAX_ASSEMBLED_MSG = 1024 * 1024
    MAX_DECOMPRESSED_MSG = 4 * 1024 * 1024

    def __init__(self) -> None:
        self._buf = bytearray()
        self._expected_total: int = 0
        self._original_size: int = 0
        self._is_compressed: bool = False
        self._in_progress: bool = False

    def feed(self, frame: MioFrame) -> tuple[bool, Any | None]:
        """Feed a MioFrame. Returns (has_message, decoded_payload_dict_or_None)."""
        if frame.msg_id == MSGID_KEEPALIVE:
            return False, None

        if frame.msg_id in (MSGID_PLAIN_SINGLE, MSGID_BLOWFISH_SINGLE, MSGID_AES_SINGLE):
            return True, self._decode_single(frame.body)

        if frame.msg_id in (MSGID_PLAIN_START, MSGID_BLOWFISH_START, MSGID_AES_START):
            # Verified in sub_1415DCA80: [BE32 total_len][BE32 chunk_len][BE32 orig_len][u8 is_comp][chunk_data]
            if len(frame.body) < 13:
                raise MioProtocolError("Chunk start body shorter than 13 bytes")
            total_len, chunk_len, orig_size, is_comp = struct.unpack_from(">IIIB", frame.body, 0)
            if total_len > self.MAX_ASSEMBLED_MSG or chunk_len > self.MAX_ASSEMBLED_MSG:
                self._reset()
                raise MioProtocolError(f"Multi-chunk payload exceeds max {self.MAX_ASSEMBLED_MSG} bytes")
            self._buf = bytearray(frame.body[13 : 13 + chunk_len])
            self._expected_total = total_len
            self._original_size = orig_size
            self._is_compressed = is_comp != 0
            self._in_progress = True
            return False, None

        if frame.msg_id in (MSGID_PLAIN_CONT, MSGID_BLOWFISH_CONT, MSGID_AES_CONT):
            if not self._in_progress:
                raise MioProtocolError("Received continuation chunk without start")
            if len(frame.body) < 4:
                raise MioProtocolError("Continuation chunk shorter than 4 bytes")
            chunk_len = struct.unpack_from(">I", frame.body, 0)[0]
            if len(self._buf) + chunk_len > self.MAX_ASSEMBLED_MSG:
                self._reset()
                raise MioProtocolError(f"Assembled payload exceeded max {self.MAX_ASSEMBLED_MSG} bytes")
            self._buf.extend(frame.body[4 : 4 + chunk_len])
            return False, None

        if frame.msg_id in (MSGID_BLOWFISH_END, MSGID_AES_END):
            if not self._in_progress:
                raise MioProtocolError("Received end chunk without start")
            if len(frame.body) < 4:
                raise MioProtocolError("End chunk shorter than 4 bytes")
            chunk_len = struct.unpack_from(">I", frame.body, 0)[0]
            if len(self._buf) + chunk_len > self.MAX_ASSEMBLED_MSG:
                self._reset()
                raise MioProtocolError(f"Assembled payload exceeded max {self.MAX_ASSEMBLED_MSG} bytes")
            self._buf.extend(frame.body[4 : 4 + chunk_len])
            raw = bytes(self._buf[: self._expected_total])
            is_comp = self._is_compressed
            self._reset()
            return True, self._decompress_and_unpack(raw, is_comp)

        raise MioProtocolError(f"Unhandled msgId: 0x{frame.msg_id:04x}")

    def _reset(self) -> None:
        self._buf = bytearray()
        self._expected_total = 0
        self._original_size = 0
        self._is_compressed = False
        self._in_progress = False

    def _decode_single(self, body: bytes) -> Any:
        if len(body) < 9:
            raise MioProtocolError(f"Single NclMioMessage body too short: {len(body)}")
        msg_len, orig_size, is_comp = struct.unpack_from(">IIB", body, 0)
        if 9 + msg_len > len(body):
            raise MioProtocolError(
                f"Single NclMioMessage truncated: need {9 + msg_len}, have {len(body)}"
            )
        payload = body[9 : 9 + msg_len]
        return self._decompress_and_unpack(payload, is_comp != 0)

    def _decompress_and_unpack(self, payload: bytes, is_compressed: bool) -> Any:
        if is_compressed:
            decomp = zlib.decompressobj()
            out = decomp.decompress(payload, self.MAX_DECOMPRESSED_MSG + 1)
            if len(out) > self.MAX_DECOMPRESSED_MSG or decomp.unconsumed_tail:
                raise MioProtocolError(f"Decompressed payload exceeded max {self.MAX_DECOMPRESSED_MSG} bytes")
            payload = out + decomp.flush()
        return unpackb(payload)


def encode_message_frames(
    obj: dict[str, Any],
    seq_start: int,
    blowfish: NclCryptBlowfish,
    aes: NclCryptAes | None = None,
    enhanced: bool = False,
) -> tuple[list[bytes], int]:
    """Encode a MessagePack dict into one or more wire frames.

    Returns (list_of_wire_frames, next_sequence_number).
    """
    raw = packb(obj)
    orig_len = len(raw)
    comp = zlib.compress(raw)
    if len(comp) < orig_len:
        payload = comp
        is_comp = 1
    else:
        payload = raw
        is_comp = 0

    limit = EMIO_SINGLE_LIMIT if enhanced else MIO_SINGLE_LIMIT
    seq = seq_start

    if len(payload) <= limit:
        body = struct.pack(">IIB", len(payload), orig_len, is_comp) + payload
        msg_id = MSGID_AES_SINGLE if enhanced else MSGID_BLOWFISH_SINGLE
        frame = serialize_frame(msg_id, seq, body, blowfish, aes)
        return [frame], seq + 1

    # Multi-chunk fragmentation verified in sub_1415D84C0 / sub_1415DCA80 / sub_1415DC640 / sub_1415DC860:
    #   START: [BE32 total_len][BE32 chunk_len][BE32 orig_len][u8 is_comp][chunk] (1011B Blowfish / 979B AES)
    #   CONT/END: [BE32 chunk_len][chunk]                                         (1020B Blowfish / 988B AES)
    frames: list[bytes] = []
    first_chunk_size = 979 if enhanced else 1011
    cont_chunk_size = 988 if enhanced else 1020
    offset = 0

    first_slice = payload[offset : offset + first_chunk_size]
    offset += len(first_slice)
    start_body = struct.pack(">IIIB", len(payload), len(first_slice), orig_len, is_comp) + first_slice
    start_id = MSGID_AES_START if enhanced else MSGID_BLOWFISH_START
    frames.append(serialize_frame(start_id, seq, start_body, blowfish, aes))
    seq += 1

    while offset < len(payload):
        chunk = payload[offset : offset + cont_chunk_size]
        offset += len(chunk)
        is_last = offset >= len(payload)
        if is_last:
            cid = MSGID_AES_END if enhanced else MSGID_BLOWFISH_END
        else:
            cid = MSGID_AES_CONT if enhanced else MSGID_BLOWFISH_CONT
        cbody = struct.pack(">I", len(chunk)) + chunk
        frames.append(serialize_frame(cid, seq, cbody, blowfish, aes))
        seq += 1

    return frames, seq
