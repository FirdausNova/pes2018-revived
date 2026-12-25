"""RC4, RC4-CBC, RFC 1071 checksum, and outer envelope codecs for Lltcp UDP GameRelay.

Verified against PES2018.exe (PC x64, Patch 1.05.00):
  - rc4_crypt / rc4_cbc_encrypt / rc4_cbc_decrypt : sub_141CD89D0 / sub_141CD88A0 / sub_141CD8CA0
  - rfc1071_checksum                              : sub_141CDF1A0
  - unwrap_outer_packet / wrap_outer_packet       : sub_141CDEEF0 / sub_141CDF230
"""

from __future__ import annotations

import os
import struct
import zlib

from .constants import LLTCP_RC4_CBC_IV


def rc4_crypt(key: bytes, data: bytes) -> bytes:
    """Standard stateless RC4 (sub_141CD89D0 + sub_141CD8DA0)."""
    s = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + s[i] + key[i % klen]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = 0
    j = 0
    for idx, b in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out[idx] = b ^ s[(s[i] + s[j]) & 0xFF]
    return bytes(out)


def rc4_cbc_encrypt(key: bytes, data: bytes, iv: int = LLTCP_RC4_CBC_IV) -> bytes:
    """Per-packet RC4 with 1-byte ciphertext chaining (sub_141CD88A0)."""
    s = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + s[i] + key[i % klen]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = 0
    j = 0
    prev = iv & 0xFF
    for idx, b in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        c = (b ^ prev) ^ s[(s[i] + s[j]) & 0xFF]
        out[idx] = c
        prev = c
    return bytes(out)


def rc4_cbc_decrypt(key: bytes, data: bytes, iv: int = LLTCP_RC4_CBC_IV) -> bytes:
    """Inverse of rc4_cbc_encrypt (sub_141CD8CA0)."""
    s = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + s[i] + key[i % klen]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = 0
    j = 0
    prev = iv & 0xFF
    for idx, c in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out[idx] = (c ^ s[(s[i] + s[j]) & 0xFF]) ^ prev
        prev = c
    return bytes(out)


def rfc1071_checksum(data: bytes) -> int:
    """16-bit one's complement Internet checksum (sub_141CDF1A0)."""
    total = 0
    n = len(data)
    i = 0
    while i + 1 < n:
        total += (data[i] << 8) | data[i + 1]
        i += 2
    if i < n:
        total += data[i] << 8
    total = (total & 0xFFFF) + (total >> 16)
    total = (total & 0xFFFF) + (total >> 16)
    return (~total) & 0xFFFF


def unwrap_outer_packet(raw: bytes, key: bytes) -> tuple[bool, bytes] | None:
    """Decrypt and validate an outer Lltcp UDP datagram.

    Returns (is_handshake, payload) on valid RFC 1071 checksum, or None if invalid.
    """
    if len(raw) < 3:
        return None
    dec = rc4_cbc_decrypt(key, raw)
    flags = dec[0]
    is_handshake = bool(flags & 0x80)
    if flags & 0x40:
        try:
            body = zlib.decompress(dec[1:])
        except zlib.error:
            return None
        plain = bytes([flags & ~0x40]) + body
    else:
        plain = dec
    if len(plain) < 3:
        return None
    expected_cksum = (plain[1] << 8) | plain[2]
    check_buf = bytes([plain[0], 0, 0]) + plain[3:]
    if rfc1071_checksum(check_buf) != expected_cksum:
        return None
    return is_handshake, plain[3:]


def wrap_outer_packet(
    payload: bytes,
    key: bytes,
    *,
    is_handshake: bool = False,
    compress: bool = False,
) -> bytes:
    """Frame with RFC 1071 checksum, optional zlib, and encrypt with RC4-CBC."""
    salt = os.urandom(1)[0] & 0x3F
    flags = (0x80 if is_handshake else 0x00) | salt
    header_zero = bytes([flags, 0, 0]) + payload
    cksum = rfc1071_checksum(header_zero)
    body = struct.pack(">H", cksum) + payload
    if compress and len(body) >= 32:
        zbody = zlib.compress(body, level=6)
        if len(zbody) < len(body):
            plain = bytes([flags | 0x40]) + zbody
            return rc4_cbc_encrypt(key, plain)
    plain = bytes([flags]) + body
    return rc4_cbc_encrypt(key, plain)
