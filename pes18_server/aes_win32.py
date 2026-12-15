"""Windows CNG bcrypt.dll AES-CBC backend (native fast path on Windows)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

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


def _open_aes_cbc_provider() -> tuple[ctypes.c_void_p, int]:
    h_alg = ctypes.c_void_p()
    status = _bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(h_alg), "AES", None, 0)
    if status != 0:
        raise OSError(f"BCryptOpenAlgorithmProvider failed: 0x{status & 0xFFFFFFFF:08x}")
    mode_buf = ctypes.create_unicode_buffer("ChainingModeCBC")
    status = _bcrypt.BCryptSetProperty(h_alg, "ChainingMode", mode_buf, ctypes.sizeof(mode_buf), 0)
    if status != 0:
        _bcrypt.BCryptCloseAlgorithmProvider(h_alg, 0)
        raise OSError(f"BCryptSetProperty(ChainingModeCBC) failed: 0x{status & 0xFFFFFFFF:08x}")
    obj_len = wintypes.DWORD(0)
    cb_res = wintypes.DWORD(0)
    status = _bcrypt.BCryptGetProperty(
        h_alg, "ObjectLength", ctypes.byref(obj_len), ctypes.sizeof(obj_len), ctypes.byref(cb_res), 0
    )
    if status != 0:
        _bcrypt.BCryptCloseAlgorithmProvider(h_alg, 0)
        raise OSError(f"BCryptGetProperty(ObjectLength) failed: 0x{status & 0xFFFFFFFF:08x}")
    return h_alg, int(obj_len.value)


def run_cbc(key: bytes, data: bytes, iv: bytes, encrypt: bool) -> bytes:
    h_alg, obj_len = _open_aes_cbc_provider()
    try:
        h_key = ctypes.c_void_p()
        key_obj = ctypes.create_string_buffer(obj_len)
        key_buf = ctypes.create_string_buffer(key, len(key))
        status = _bcrypt.BCryptGenerateSymmetricKey(
            h_alg, ctypes.byref(h_key), key_obj, obj_len, key_buf, len(key), 0
        )
        if status != 0:
            raise OSError(f"BCryptGenerateSymmetricKey failed: 0x{status & 0xFFFFFFFF:08x}")
        try:
            in_buf = ctypes.create_string_buffer(data, len(data))
            iv_buf = ctypes.create_string_buffer(iv, 16)
            out_buf = ctypes.create_string_buffer(len(data))
            out_len = wintypes.DWORD(0)
            fn = _bcrypt.BCryptEncrypt if encrypt else _bcrypt.BCryptDecrypt
            status = fn(h_key, in_buf, len(data), None, iv_buf, 16, out_buf, len(data), ctypes.byref(out_len), 0)
            if status != 0:
                raise OSError(f"BCrypt{'Encrypt' if encrypt else 'Decrypt'} failed: 0x{status & 0xFFFFFFFF:08x}")
            return out_buf.raw[: out_len.value]
        finally:
            _bcrypt.BCryptDestroyKey(h_key)
    finally:
        _bcrypt.BCryptCloseAlgorithmProvider(h_alg, 0)
