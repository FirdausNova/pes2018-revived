"""DMM asset delivery and authenticated, atomic editor submissions."""

import base64
import json
import struct
import zlib
from functools import partial

from .. import dmm
from .http_security import validate_png_image


def _validate_png(raw: bytes, size: tuple[int, int]) -> None:
    width, height = size
    if len(raw) > dmm.MAX_BYTES:
        raise dmm.EditorError("size", "PNG maksimal 250 KB per gambar.")
    valid, _ = validate_png_image(raw, max_bytes=dmm.MAX_BYTES)
    if not valid or struct.unpack_from(">II", raw, 16) != size:
        raise dmm.EditorError("dimensions", f"Gunakan PNG {width} × {height} px.", width=width, height=height)
    if raw[8:12] != b"\x00\x00\x00\r" or raw[24:29] not in (
        b"\x08\x02\0\0\0", b"\x08\x06\0\0\0",
    ):
        raise dmm.EditorError("format", "Gunakan PNG RGB/RGBA 8-bit tanpa interlace.")
    # Verify chunks, bounded decompression, row count and filter bytes.
    pos = 8
    compressed = bytearray()
    invalid = "Data PNG rusak atau tidak lengkap."
    while pos + 12 <= len(raw):
        length, tag = struct.unpack_from(">I4s", raw, pos)
        end = pos + 12 + length
        if end > len(raw) or zlib.crc32(raw[pos+4:end-4]) != struct.unpack_from(">I", raw, end-4)[0]:
            raise dmm.EditorError("corrupt", invalid)
        if tag == b"IDAT":
            compressed.extend(raw[pos+8:end-4])
        elif tag == b"IEND":
            if length or end != len(raw):
                raise dmm.EditorError("corrupt", invalid)
            break
        elif tag == b"IHDR":
            if pos != 8:
                raise dmm.EditorError("corrupt", invalid)
        elif tag == b"PLTE":
            if compressed or not 0 < length <= 768 or length % 3:
                raise dmm.EditorError("corrupt", invalid)
        elif not tag[0] & 32 or tag == b"acTL":
            raise dmm.EditorError("corrupt", invalid)
        pos = end
    else:
        raise dmm.EditorError("corrupt", invalid)
    stride = 1 + width * (3 if raw[25] == 2 else 4)
    decoder = zlib.decompressobj()
    try:
        pixels = decoder.decompress(compressed, stride * height + 1)
    except zlib.error as exc:
        raise dmm.EditorError("corrupt", invalid) from exc
    if (not decoder.eof or decoder.unused_data or len(pixels) != stride * height
            or any(f > 4 for f in pixels[::stride])):
        raise dmm.EditorError("corrupt", invalid)


def _editor_values(params: dict) -> dict:
    values = {}
    if type(params.get("revision")) is not int or not 0 < params["revision"] <= 2**63 - 1:
        raise dmm.EditorError("invalid", "Versi tidak valid.")
    if type(params.get("active")) is not bool:
        raise dmm.EditorError("invalid", "Status tidak valid.")
    values["active"] = params["active"]
    for key, limit in dmm.TEXT_LIMITS.items():
        text = params.get(key)
        if not isinstance(text, str) or not text.strip() or len(text) > limit or "\x00" in text:
            raise dmm.EditorError("text", f"Periksa {key} (1–{limit} karakter).", field=key, limit=limit)
        text.encode("utf-8")
        values[key] = text.strip()
    for key, size in dmm.SIZES.items():
        if key not in params:
            continue
        if not isinstance(params[key], str) or len(params[key]) > 4 * ((dmm.MAX_BYTES + 2) // 3):
            raise dmm.EditorError("size", "PNG maksimal 250 KB per gambar.")
        try:
            raw = base64.b64decode(params[key], validate=True)
        except ValueError as exc:
            raise dmm.EditorError("image", "Data gambar tidak valid.") from exc
        _validate_png(raw, size)
        values[key] = raw
    return values


def save(db, body: bytes) -> tuple[int, str, bytes]:
    mime = "application/json; charset=utf-8"
    try:
        params = json.loads(body)
        if not isinstance(params, dict):
            raise dmm.EditorError("invalid", "Data tidak valid.")
        values = _editor_values(params)
        nid = db.save_dmm(params["revision"], values)
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        return 400, mime, b'{"code":"invalid","error":"Invalid JSON or text encoding"}'
    except dmm.EditorError as exc:
        return 400, mime, json.dumps({"error": str(exc), "code": exc.code, "args": exc.params}).encode()
    except ValueError:
        return 400, mime, b'{"code":"invalid","error":"Invalid notification data"}'
    return 200, mime, json.dumps({"ok": True, "id": nid, "revision": params["revision"] + 1}).encode()


def _serve(db, key, preview, params):
    item = db.get_dmm(images=True)
    if not preview and (not item["active"] or params.get("fname") != str(item["id"])):
        return 404, "text/plain", b"Notification Not Found"
    return 200, "image/png", item[key]


def image_routes(db):
    return {
        ("GET", dmm.TOP_PATH): partial(_serve, db, "top", False),
        ("GET", dmm.BODY_PATH): partial(_serve, db, "body_image", False),
        ("GET", "/admin/dmm/top"): partial(_serve, db, "top", True),
        ("GET", "/admin/dmm/body"): partial(_serve, db, "body_image", True),
    }
