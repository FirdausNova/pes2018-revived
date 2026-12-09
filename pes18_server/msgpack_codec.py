"""Pure-Python MessagePack encoder/decoder compatible with PES 2018's serializer.

Verified in PES2018.exe:
  - sub_140F2BB40: fixstr (0xA0..0xBF), str16 (0xDA), str32 (0xDB)
  - sub_140F2BC70: pos fixint (0x00..0x7F), uint8 (0xCC), uint16 (0xCD), uint32 (0xCE)
  - sub_1419EE2F0: map header + alternating key/value pairs
"""

from __future__ import annotations

import struct
from typing import Any


class MsgPackError(ValueError):
    pass


def packb(obj: Any) -> bytes:
    buf = bytearray()
    _pack_into(obj, buf)
    return bytes(buf)


def _pack_into(obj: Any, buf: bytearray) -> None:
    if obj is None:
        buf.append(0xC0)
    elif isinstance(obj, bool):
        buf.append(0xC3 if obj else 0xC2)
    elif isinstance(obj, int):
        if obj >= 0:
            if obj < 0x80:
                buf.append(obj)
            elif obj < 0x100:
                buf.append(0xCC)
                buf.append(obj)
            elif obj < 0x10000:
                buf.append(0xCD)
                buf.extend(struct.pack(">H", obj))
            elif obj < 0x100000000:
                buf.append(0xCE)
                buf.extend(struct.pack(">I", obj))
            elif obj < 0x10000000000000000:
                buf.append(0xCF)
                buf.extend(struct.pack(">Q", obj))
            else:
                raise MsgPackError(f"uint overflow: {obj}")
        else:
            if obj >= -32:
                buf.append(obj & 0xFF)
            elif obj >= -0x80:
                buf.append(0xD0)
                buf.extend(struct.pack(">b", obj))
            elif obj >= -0x8000:
                buf.append(0xD1)
                buf.extend(struct.pack(">h", obj))
            elif obj >= -0x80000000:
                buf.append(0xD2)
                buf.extend(struct.pack(">i", obj))
            elif obj >= -0x8000000000000000:
                buf.append(0xD3)
                buf.extend(struct.pack(">q", obj))
            else:
                raise MsgPackError(f"int overflow: {obj}")
    elif isinstance(obj, float):
        buf.append(0xCB)
        buf.extend(struct.pack(">d", obj))
    elif isinstance(obj, str):
        raw = obj.encode("utf-8")
        _pack_str_bytes(raw, buf)
    elif isinstance(obj, (bytes, bytearray)):
        # PES 2018 uses msgpack raw/str tags (0xA0/0xDA/0xDB) for raw payloads too
        _pack_str_bytes(bytes(obj), buf)
    elif isinstance(obj, (list, tuple)):
        n = len(obj)
        if n < 16:
            buf.append(0x90 | n)
        elif n < 0x10000:
            buf.append(0xDC)
            buf.extend(struct.pack(">H", n))
        else:
            buf.append(0xDD)
            buf.extend(struct.pack(">I", n))
        for item in obj:
            _pack_into(item, buf)
    elif isinstance(obj, dict):
        n = len(obj)
        if n < 16:
            buf.append(0x80 | n)
        elif n < 0x10000:
            buf.append(0xDE)
            buf.extend(struct.pack(">H", n))
        else:
            buf.append(0xDF)
            buf.extend(struct.pack(">I", n))
        for k, v in obj.items():
            _pack_into(k, buf)
            _pack_into(v, buf)
    else:
        raise MsgPackError(f"Unsupported type: {type(obj).__name__}")


def _pack_str_bytes(raw: bytes, buf: bytearray) -> None:
    n = len(raw)
    if n < 0x20:
        buf.append(0xA0 | n)
    elif n < 0x10000:
        buf.append(0xDA)
        buf.extend(struct.pack(">H", n))
    elif n < 0x100000000:
        buf.append(0xDB)
        buf.extend(struct.pack(">I", n))
    else:
        raise MsgPackError(f"raw length overflow: {n}")
    buf.extend(raw)


def unpackb(data: bytes, max_depth: int = 32) -> Any:
    val, pos = _unpack_from(memoryview(data), 0, max_depth)
    return val


def _unpack_from(view: memoryview, pos: int, depth: int) -> tuple[Any, int]:
    if depth <= 0:
        raise MsgPackError("Maximum nesting depth exceeded")
    if pos >= len(view):
        raise MsgPackError("Unexpected EOF in MessagePack stream")

    b = view[pos]
    pos += 1

    # Positive fixint
    if b <= 0x7F:
        return b, pos
    # Fixmap
    if 0x80 <= b <= 0x8F:
        return _read_map(view, pos, b & 0x0F, depth - 1)
    # Fixarray
    if 0x90 <= b <= 0x9F:
        return _read_array(view, pos, b & 0x0F, depth - 1)
    # Fixstr
    if 0xA0 <= b <= 0xBF:
        return _read_str(view, pos, b & 0x1F)
    # Negative fixint
    if b >= 0xE0:
        return b - 256, pos

    if b == 0xC0:
        return None, pos
    if b == 0xC2:
        return False, pos
    if b == 0xC3:
        return True, pos
    if b == 0xC4:
        n = _read_fmt(view, pos, ">B")[0]
        return _read_bin(view, pos + 1, n)
    if b == 0xC5:
        n = _read_fmt(view, pos, ">H")[0]
        return _read_bin(view, pos + 2, n)
    if b == 0xC6:
        n = _read_fmt(view, pos, ">I")[0]
        return _read_bin(view, pos + 4, n)
    if b == 0xCA:
        return _read_fmt(view, pos, ">f")[0], pos + 4
    if b == 0xCB:
        return _read_fmt(view, pos, ">d")[0], pos + 8
    if b == 0xCC:
        return _read_fmt(view, pos, ">B")[0], pos + 1
    if b == 0xCD:
        return _read_fmt(view, pos, ">H")[0], pos + 2
    if b == 0xCE:
        return _read_fmt(view, pos, ">I")[0], pos + 4
    if b == 0xCF:
        return _read_fmt(view, pos, ">Q")[0], pos + 8
    if b == 0xD0:
        return _read_fmt(view, pos, ">b")[0], pos + 1
    if b == 0xD1:
        return _read_fmt(view, pos, ">h")[0], pos + 2
    if b == 0xD2:
        return _read_fmt(view, pos, ">i")[0], pos + 4
    if b == 0xD3:
        return _read_fmt(view, pos, ">q")[0], pos + 8
    if b == 0xD9:
        n = _read_fmt(view, pos, ">B")[0]
        return _read_str(view, pos + 1, n)
    if b == 0xDA:
        n = _read_fmt(view, pos, ">H")[0]
        return _read_str(view, pos + 2, n)
    if b == 0xDB:
        n = _read_fmt(view, pos, ">I")[0]
        return _read_str(view, pos + 4, n)
    if b == 0xDC:
        n = _read_fmt(view, pos, ">H")[0]
        return _read_array(view, pos + 2, n, depth - 1)
    if b == 0xDD:
        n = _read_fmt(view, pos, ">I")[0]
        return _read_array(view, pos + 4, n, depth - 1)
    if b == 0xDE:
        n = _read_fmt(view, pos, ">H")[0]
        return _read_map(view, pos + 2, n, depth - 1)
    if b == 0xDF:
        n = _read_fmt(view, pos, ">I")[0]
        return _read_map(view, pos + 4, n, depth - 1)

    raise MsgPackError(f"Unsupported MessagePack tag: 0x{b:02x}")


def _read_fmt(view: memoryview, pos: int, fmt: str) -> tuple[Any, ...]:
    size = struct.calcsize(fmt)
    if pos + size > len(view):
        raise MsgPackError("Truncated MessagePack scalar")
    return struct.unpack_from(fmt, view, pos)


def _read_bin(view: memoryview, pos: int, n: int) -> tuple[bytes, int]:
    if pos + n > len(view):
        raise MsgPackError("Truncated MessagePack binary")
    return bytes(view[pos : pos + n]), pos + n


def _read_str(view: memoryview, pos: int, n: int) -> tuple[str | bytes, int]:
    if pos + n > len(view):
        raise MsgPackError("Truncated MessagePack string")
    raw = bytes(view[pos : pos + n])
    try:
        return raw.decode("utf-8"), pos + n
    except UnicodeDecodeError:
        return raw, pos + n


def _read_array(view: memoryview, pos: int, n: int, depth: int) -> tuple[list[Any], int]:
    if n > 65536:
        raise MsgPackError(f"Array count out of bounds: {n}")
    items = []
    for _ in range(n):
        val, pos = _unpack_from(view, pos, depth)
        items.append(val)
    return items, pos


def _read_map(view: memoryview, pos: int, n: int, depth: int) -> tuple[dict[Any, Any], int]:
    if n > 65536:
        raise MsgPackError(f"Map count out of bounds: {n}")
    result: dict[Any, Any] = {}
    for _ in range(n):
        k, pos = _unpack_from(view, pos, depth)
        v, pos = _unpack_from(view, pos, depth)
        result[k] = v
    return result, pos
