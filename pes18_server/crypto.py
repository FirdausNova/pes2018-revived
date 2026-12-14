"""Cryptography primitives verified directly against PES2018.exe.

1. NclMio 4-byte repeating XOR key:
   VA 0x142DE3B4C -> {0x5B, 0x9F, 0x2E, 0x64} (sub_1415D9FC0, sub_1415DA5B0)
2. NclCryptBlowfish:
   56-byte key at VA 0x142DC78F0 (sub_140F3FF00 -> sub_1415D4F70)
   ECB 8-byte blocks with 32-bit word byte-swap (sub_1415D98B0 / sub_1415D99F0):
     input [b0,b1,b2,b3,b4,b5,b6,b7] -> L=LE32(b0..b3), R=LE32(b4..b7) -> Blowfish -> LE32 out
3. NclCryptAes:
   AES-256-CBC via Windows CNG bcrypt.dll (sub_1415D9100 / sub_1415D9350 / sub_1415D95F0)
"""

from __future__ import annotations

import ctypes
import struct
from ctypes import wintypes

from .config import NCL_BLOWFISH_KEY, NCL_MIO_XOR_KEY


# ---------------------------------------------------------------------------
# 1. NclMio repeating 4-byte XOR (VA 0x142DE3B4C)
# ---------------------------------------------------------------------------

def mio_xor(data: bytes, offset: int = 0, key: bytes = NCL_MIO_XOR_KEY) -> bytes:
    klen = len(key)
    return bytes(b ^ key[(i + offset) % klen] for i, b in enumerate(data))


# ---------------------------------------------------------------------------
# 2. Blowfish ECB with PES 2018's 32-bit word byte-swap (sub_1415D98B0/9F0)
# ---------------------------------------------------------------------------

# Standard Blowfish P-array and S-boxes (digits of pi)
_ORIG_P = (
    0x243F6A88, 0x85A308D3, 0x13198A2E, 0x03707344, 0xA4093822, 0x299F31D0,
    0x082EFA98, 0xEC4E6C89, 0x452821E6, 0x38D01377, 0xBE5466CF, 0x34E90C6C,
    0xC0AC29B7, 0xC97C50DD, 0x3F84D5B5, 0xB5470917, 0x9216D5D9, 0x8979FB1B,
)

# Generate standard pi-based S-boxes deterministically via Spigot/Chudnovsky or embedded hex
# Using exact standard Blowfish S-boxes (Schneier 1993) computed from pi hex digits:
def _compute_pi_hex_words(count: int) -> list[int]:
    """Compute hex digits of pi - 3 using Bailey-Borwein-Plouffe (BBP) formula?
    Faster & exact: Machin-like integer arithmetic for 1042 32-bit words (~4168 bytes).
    """
    # 1042 * 8 = 8336 hex digits -> ~34000 bits -> 10500 decimal digits equivalent
    # Machin's formula in integer fixed-point: pi/4 = 4*atan(1/5) - atan(1/239)
    nwords = count
    # Add 16 guard words
    shift_bits = (nwords + 16) * 32

    def arccot(x: int) -> int:
        unity = 1 << shift_bits
        total = unity // x
        term = total
        x2 = x * x
        k = 3
        sign = -1
        while True:
            term //= x2
            if term == 0:
                break
            delta = term // k
            if delta == 0:
                break
            total += sign * delta
            sign = -sign
            k += 2
        return total

    pi_fixed = 4 * (4 * arccot(5) - arccot(239))
    frac = pi_fixed - (3 << shift_bits)
    frac >>= (16 * 32)
    words = []
    for _ in range(nwords):
        words.append(frac & 0xFFFFFFFF)
        frac >>= 32
    words.reverse()
    return words


_PI_WORDS = _compute_pi_hex_words(18 + 1024)
assert tuple(_PI_WORDS[:18]) == _ORIG_P, "Blowfish pi P-array self-check failed"
_ORIG_S = (
    tuple(_PI_WORDS[18 : 18 + 256]),
    tuple(_PI_WORDS[18 + 256 : 18 + 512]),
    tuple(_PI_WORDS[18 + 512 : 18 + 768]),
    tuple(_PI_WORDS[18 + 768 : 18 + 1024]),
)


class NclCryptBlowfish:
    """Exact match for fox::ncl::NclCryptBlowfish (sub_1415D98B0 / sub_1415D99F0)."""

    def __init__(self, key: bytes = NCL_BLOWFISH_KEY) -> None:
        if not (1 <= len(key) <= 56):
            raise ValueError(f"Blowfish key length must be 1..56, got {len(key)}")
        self.P = list(_ORIG_P)
        self.S = [list(box) for box in _ORIG_S]

        klen = len(key)
        j = 0
        for i in range(18):
            val = 0
            for _ in range(4):
                val = ((val << 8) | key[j]) & 0xFFFFFFFF
                j = (j + 1) % klen
            self.P[i] ^= val

        xl, xr = 0, 0
        for i in range(0, 18, 2):
            xl, xr = self._encrypt_block(xl, xr)
            self.P[i] = xl
            self.P[i + 1] = xr

        for box in range(4):
            for i in range(0, 256, 2):
                xl, xr = self._encrypt_block(xl, xr)
                self.S[box][i] = xl
                self.S[box][i + 1] = xr

    def _f(self, x: int) -> int:
        a = (x >> 24) & 0xFF
        b = (x >> 16) & 0xFF
        c = (x >> 8) & 0xFF
        d = x & 0xFF
        y = (self.S[0][a] + self.S[1][b]) & 0xFFFFFFFF
        y ^= self.S[2][c]
        y = (y + self.S[3][d]) & 0xFFFFFFFF
        return y

    def _encrypt_block(self, xl: int, xr: int) -> tuple[int, int]:
        P = self.P
        for i in range(16):
            xl ^= P[i]
            xr ^= self._f(xl)
            xl, xr = xr, xl
        xl, xr = xr, xl
        xr ^= P[16]
        xl ^= P[17]
        return xl, xr

    def _decrypt_block(self, xl: int, xr: int) -> tuple[int, int]:
        P = self.P
        for i in range(17, 1, -1):
            xl ^= P[i]
            xr ^= self._f(xl)
            xl, xr = xr, xl
        xl, xr = xr, xl
        xr ^= P[1]
        xl ^= P[0]
        return xl, xr

    def encrypt(self, data: bytes) -> bytes:
        """Matches sub_1415D99F0: zero-pads to 8-byte blocks, swaps each 32-bit word."""
        if not data:
            return b""
        rem = len(data) % 8
        if rem:
            data = data + b"\x00" * (8 - rem)
        out = bytearray(len(data))
        for off in range(0, len(data), 8):
            # sub_1415D99F0 swaps [3,2,1,0] and [7,6,5,4] before LE32 CBlowFish -> equivalent to BE32 (>II)
            xl, xr = struct.unpack_from(">II", data, off)
            el, er = self._encrypt_block(xl, xr)
            struct.pack_into(">II", out, off, el, er)
        return bytes(out)

    def decrypt(self, data: bytes) -> bytes:
        """Matches sub_1415D98B0: 8-byte blocks with 32-bit word byte-swap."""
        if not data:
            return b""
        if len(data) % 8 != 0:
            raise ValueError(f"Blowfish ciphertext length must be multiple of 8, got {len(data)}")
        out = bytearray(len(data))
        for off in range(0, len(data), 8):
            xl, xr = struct.unpack_from(">II", data, off)
            dl, dr = self._decrypt_block(xl, xr)
            struct.pack_into(">II", out, off, dl, dr)
        return bytes(out)


# ---------------------------------------------------------------------------
# 3. AES-256-CBC via Windows CNG bcrypt.dll (exact match for NclCryptAes)
# ---------------------------------------------------------------------------

_bcrypt = ctypes.WinDLL("bcrypt")
_NTSTATUS = ctypes.c_long
_BCRYPT_HANDLE = ctypes.c_void_p

# Explicit x64-safe prototypes so 64-bit CNG handles are never truncated on Destroy/Close.
_bcrypt.BCryptOpenAlgorithmProvider.argtypes = [
    ctypes.POINTER(_BCRYPT_HANDLE),
    ctypes.c_wchar_p,
    ctypes.c_wchar_p,
    wintypes.ULONG,
]
_bcrypt.BCryptOpenAlgorithmProvider.restype = _NTSTATUS

_bcrypt.BCryptSetProperty.argtypes = [
    _BCRYPT_HANDLE,
    ctypes.c_wchar_p,
    ctypes.c_void_p,
    wintypes.ULONG,
    wintypes.ULONG,
]
_bcrypt.BCryptSetProperty.restype = _NTSTATUS

_bcrypt.BCryptGetProperty.argtypes = [
    _BCRYPT_HANDLE,
    ctypes.c_wchar_p,
    ctypes.c_void_p,
    wintypes.ULONG,
    ctypes.POINTER(wintypes.ULONG),
    wintypes.ULONG,
]
_bcrypt.BCryptGetProperty.restype = _NTSTATUS

_bcrypt.BCryptGenerateSymmetricKey.argtypes = [
    _BCRYPT_HANDLE,
    ctypes.POINTER(_BCRYPT_HANDLE),
    ctypes.c_void_p,
    wintypes.ULONG,
    ctypes.c_void_p,
    wintypes.ULONG,
    wintypes.ULONG,
]
_bcrypt.BCryptGenerateSymmetricKey.restype = _NTSTATUS

_bcrypt.BCryptEncrypt.argtypes = [
    _BCRYPT_HANDLE,
    ctypes.c_void_p,
    wintypes.ULONG,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.ULONG,
    ctypes.c_void_p,
    wintypes.ULONG,
    ctypes.POINTER(wintypes.ULONG),
    wintypes.ULONG,
]
_bcrypt.BCryptEncrypt.restype = _NTSTATUS

_bcrypt.BCryptDecrypt.argtypes = list(_bcrypt.BCryptEncrypt.argtypes)
_bcrypt.BCryptDecrypt.restype = _NTSTATUS

_bcrypt.BCryptDestroyKey.argtypes = [_BCRYPT_HANDLE]
_bcrypt.BCryptDestroyKey.restype = _NTSTATUS

_bcrypt.BCryptCloseAlgorithmProvider.argtypes = [_BCRYPT_HANDLE, wintypes.ULONG]
_bcrypt.BCryptCloseAlgorithmProvider.restype = _NTSTATUS

_BCRYPT_AES_ALGORITHM = "AES"
_BCRYPT_CHAINING_MODE = "ChainingMode"
_BCRYPT_CHAIN_MODE_CBC = "ChainingModeCBC"
_BCRYPT_OBJECT_LENGTH = "ObjectLength"


class NclCryptAes:
    """AES-256-CBC using Windows bcrypt.dll, matching fox::ncl::NclCryptAes (0x1415D9100)."""

    def __init__(self, key: bytes) -> None:
        if len(key) not in (16, 24, 32):
            raise ValueError(f"AES key must be 16, 24, or 32 bytes, got {len(key)}")
        self._key = key

    def _run_cbc(self, data: bytes, iv: bytes, encrypt: bool) -> bytes:
        if len(iv) != 16:
            raise ValueError(f"AES-CBC IV must be 16 bytes, got {len(iv)}")
        if len(data) % 16 != 0:
            raise ValueError(f"AES-CBC input must be multiple of 16 bytes, got {len(data)}")
        if not data:
            return b""

        h_alg = ctypes.c_void_p()
        h_key = ctypes.c_void_p()
        status = _bcrypt.BCryptOpenAlgorithmProvider(
            ctypes.byref(h_alg),
            ctypes.c_wchar_p(_BCRYPT_AES_ALGORITHM),
            None,
            0,
        )
        if status != 0:
            raise OSError(f"BCryptOpenAlgorithmProvider failed: 0x{status & 0xFFFFFFFF:08x}")

        try:
            mode_buf = ctypes.create_unicode_buffer(_BCRYPT_CHAIN_MODE_CBC)
            status = _bcrypt.BCryptSetProperty(
                h_alg,
                ctypes.c_wchar_p(_BCRYPT_CHAINING_MODE),
                mode_buf,
                ctypes.sizeof(mode_buf),
                0,
            )
            if status != 0:
                raise OSError(f"BCryptSetProperty(ChainingModeCBC) failed: 0x{status & 0xFFFFFFFF:08x}")

            obj_len = wintypes.DWORD(0)
            cb_res = wintypes.DWORD(0)
            status = _bcrypt.BCryptGetProperty(
                h_alg,
                ctypes.c_wchar_p(_BCRYPT_OBJECT_LENGTH),
                ctypes.byref(obj_len),
                ctypes.sizeof(obj_len),
                ctypes.byref(cb_res),
                0,
            )
            if status != 0:
                raise OSError(f"BCryptGetProperty(ObjectLength) failed: 0x{status & 0xFFFFFFFF:08x}")

            key_obj = ctypes.create_string_buffer(obj_len.value)
            key_buf = ctypes.create_string_buffer(self._key, len(self._key))
            status = _bcrypt.BCryptGenerateSymmetricKey(
                h_alg,
                ctypes.byref(h_key),
                key_obj,
                obj_len.value,
                key_buf,
                len(self._key),
                0,
            )
            if status != 0:
                raise OSError(f"BCryptGenerateSymmetricKey failed: 0x{status & 0xFFFFFFFF:08x}")

            try:
                in_buf = ctypes.create_string_buffer(data, len(data))
                iv_buf = ctypes.create_string_buffer(iv, 16)
                out_buf = ctypes.create_string_buffer(len(data))
                out_len = wintypes.DWORD(0)
                fn = _bcrypt.BCryptEncrypt if encrypt else _bcrypt.BCryptDecrypt
                status = fn(
                    h_key,
                    in_buf,
                    len(data),
                    None,
                    iv_buf,
                    16,
                    out_buf,
                    len(data),
                    ctypes.byref(out_len),
                    0,
                )
                if status != 0:
                    raise OSError(f"BCrypt{'Encrypt' if encrypt else 'Decrypt'} failed: 0x{status & 0xFFFFFFFF:08x}")
                return out_buf.raw[: out_len.value]
            finally:
                _bcrypt.BCryptDestroyKey(h_key)
        finally:
            _bcrypt.BCryptCloseAlgorithmProvider(h_alg, 0)

    def encrypt_cbc(self, plaintext: bytes, iv: bytes) -> bytes:
        return self._run_cbc(plaintext, iv, encrypt=True)

    def decrypt_cbc(self, ciphertext: bytes, iv: bytes) -> bytes:
        return self._run_cbc(ciphertext, iv, encrypt=False)


def pkcs7_pad(data: bytes, block_size: int = 16) -> bytes:
    pad_len = block_size - (len(data) % block_size)
    return data + bytes([pad_len]) * pad_len


def pkcs7_unpad(data: bytes, block_size: int = 16) -> bytes:
    """Matches sub_1415DB3B0 PKCS#7 unpadding."""
    if not data:
        return data
    pad_len = data[-1]
    if 1 <= pad_len <= block_size and len(data) >= pad_len:
        if all(b == pad_len for b in data[-pad_len:]):
            return data[:-pad_len]
    return data
