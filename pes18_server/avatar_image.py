"""Stdlib-only profile picture content validation and metadata stripping (PNG, JPEG, GIF).

Validates images strictly from binary content (never file extensions or client Content-Type):
  - PNG / JPEG: max 1 MiB, 16x16..1024x1024 px, strips all metadata/ancillary chunks/segments & trailing bytes.
  - GIF (admin only): max 2 MiB, 16x16..512x512 px, max 60 frames, strips comments/XMP/plaintext & trailing bytes.
  - SVG and all other formats are rejected.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

MAX_STATIC_AVATAR_BYTES = 1 * 1024 * 1024
MAX_GIF_AVATAR_BYTES = 2 * 1024 * 1024
MIN_AVATAR_DIM = 16
MAX_STATIC_AVATAR_DIM = 1024
MAX_GIF_AVATAR_DIM = 512
MAX_GIF_FRAMES = 60
MAX_PNG_UNCOMPRESSED_BYTES = 16 * 1024 * 1024

AVATAR_EXT_TO_MIME: dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "gif": "image/gif",
}

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_PNG_KEEP_CHUNKS = frozenset({b"IHDR", b"PLTE", b"tRNS", b"sRGB", b"gAMA", b"IDAT", b"IEND"})
_PNG_VALID_DEPTHS: dict[int, frozenset[int]] = {
    0: frozenset({1, 2, 4, 8, 16}),
    2: frozenset({8, 16}),
    3: frozenset({1, 2, 4, 8}),
    4: frozenset({8, 16}),
    6: frozenset({8, 16}),
}
_JPEG_KEEP_MARKERS = frozenset({0xDB, 0xC4, 0xDD, 0xC0, 0xC1, 0xC2})
_JPEG_SOF_MARKERS = frozenset({0xC0, 0xC1, 0xC2})
_JPEG_UNSUPPORTED_SOF = frozenset({0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF})


@dataclass(frozen=True)
class SanitizedAvatar:
    data: bytes
    ext: str
    mime_type: str
    width: int
    height: int
    frame_count: int = 1


class AvatarValidationError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _check_dims(width: int, height: int, max_dim: int, label: str) -> None:
    if width < MIN_AVATAR_DIM or height < MIN_AVATAR_DIM or width > max_dim or height > max_dim:
        raise AvatarValidationError(
            "INVALID_DIMENSIONS",
            f"{label} dimensions {width}x{height} out of allowed range ({MIN_AVATAR_DIM}..{max_dim}px).",
            400,
        )


def _verify_png_idat_stream(idat_parts: list[bytes]) -> None:
    if not idat_parts:
        raise AvatarValidationError("INVALID_IMAGE", "PNG image is missing IDAT data.", 400)
    dec = zlib.decompressobj()
    total = 0
    try:
        for chunk in idat_parts:
            out = dec.decompress(chunk, MAX_PNG_UNCOMPRESSED_BYTES - total + 1)
            total += len(out)
            if total > MAX_PNG_UNCOMPRESSED_BYTES or dec.unconsumed_tail:
                raise AvatarValidationError("INVALID_IMAGE", "PNG image exceeds decompressed size limit.", 400)
        tail = dec.flush()
        total += len(tail)
        if total > MAX_PNG_UNCOMPRESSED_BYTES or not dec.eof:
            raise AvatarValidationError("INVALID_IMAGE", "PNG image has corrupt or truncated compressed data.", 400)
    except zlib.error as exc:
        raise AvatarValidationError("INVALID_IMAGE", "PNG image has corrupt IDAT compression.", 400) from exc


def _sanitize_png(raw: bytes) -> SanitizedAvatar:
    pos, total_len = 8, len(raw)
    kept: list[bytes] = [_PNG_MAGIC]
    idat_parts: list[bytes] = []
    width = height = 0
    seen_ihdr = seen_iend = False

    while pos + 12 <= total_len:
        clen = struct.unpack_from(">I", raw, pos)[0]
        ctype = raw[pos + 4 : pos + 8]
        end = pos + 12 + clen
        if end > total_len:
            raise AvatarValidationError("INVALID_IMAGE", "Truncated PNG chunk.", 400)
        cdata = raw[pos + 8 : pos + 8 + clen]
        crc = struct.unpack_from(">I", raw, pos + 8 + clen)[0]
        if (zlib.crc32(ctype + cdata) & 0xFFFFFFFF) != crc:
            raise AvatarValidationError("INVALID_IMAGE", "Corrupt PNG chunk CRC.", 400)
        if not seen_ihdr:
            if ctype != b"IHDR" or clen != 13:
                raise AvatarValidationError("INVALID_IMAGE", "PNG must start with a valid 13-byte IHDR chunk.", 400)
            width, height, depth, ctype_id, comp, filt, interlace = struct.unpack(">IIBBBBB", cdata)
            if comp != 0 or filt != 0 or interlace not in (0, 1) or depth not in _PNG_VALID_DEPTHS.get(ctype_id, frozenset()):
                raise AvatarValidationError("INVALID_IMAGE", "Unsupported PNG header parameters.", 400)
            _check_dims(width, height, MAX_STATIC_AVATAR_DIM, "PNG")
            seen_ihdr = True
        elif ctype == b"IHDR":
            raise AvatarValidationError("INVALID_IMAGE", "Duplicate PNG IHDR chunk.", 400)
        if ctype == b"IDAT":
            idat_parts.append(cdata)
        if ctype in _PNG_KEEP_CHUNKS:
            kept.append(raw[pos:end])
        pos = end
        if ctype == b"IEND":
            if clen != 0:
                raise AvatarValidationError("INVALID_IMAGE", "Invalid PNG IEND chunk.", 400)
            seen_iend = True
            break

    if not seen_ihdr or not seen_iend:
        raise AvatarValidationError("INVALID_IMAGE", "Incomplete PNG file.", 400)
    _verify_png_idat_stream(idat_parts)
    clean = b"".join(kept)
    return SanitizedAvatar(clean, "png", "image/png", width, height, 1)


def _scan_jpeg_entropy(raw: bytes, pos: int) -> tuple[bytes, int]:
    start, n = pos, len(raw)
    while pos < n:
        ff = raw.find(0xFF, pos)
        if ff == -1 or ff + 1 >= n:
            raise AvatarValidationError("INVALID_IMAGE", "Truncated JPEG entropy stream.", 400)
        nxt = raw[ff + 1]
        if nxt == 0x00 or (0xD0 <= nxt <= 0xD7):
            pos = ff + 2
            continue
        if nxt == 0xFF:
            pos = ff + 1
            continue
        return raw[start:ff], ff
    raise AvatarValidationError("INVALID_IMAGE", "Truncated JPEG entropy stream.", 400)


def _clean_jfif_app0(cdata: bytes) -> bytes | None:
    if len(cdata) >= 14 and cdata[:5] == b"JFIF\x00":
        minimal = cdata[:12] + b"\x00\x00"
        return b"\xFF\xE0" + struct.pack(">H", len(minimal) + 2) + minimal
    return None


def _sanitize_jpeg(raw: bytes) -> SanitizedAvatar:
    pos, n = 2, len(raw)
    out: list[bytes] = [b"\xFF\xD8"]
    width = height = 0
    seen_sof = seen_sos = seen_eoi = False

    while pos < n:
        if raw[pos] != 0xFF:
            raise AvatarValidationError("INVALID_IMAGE", "Invalid JPEG marker alignment.", 400)
        while pos < n and raw[pos] == 0xFF:
            pos += 1
        if pos >= n:
            raise AvatarValidationError("INVALID_IMAGE", "Truncated JPEG marker.", 400)
        marker = raw[pos]
        pos += 1
        if marker == 0xD9:
            out.append(b"\xFF\xD9")
            seen_eoi = True
            break
        if marker in (0x00, 0x01, 0xD8) or (0xD0 <= marker <= 0xD7):
            raise AvatarValidationError("INVALID_IMAGE", "Unexpected JPEG marker outside scan.", 400)
        if pos + 2 > n:
            raise AvatarValidationError("INVALID_IMAGE", "Truncated JPEG segment length.", 400)
        seg_len = struct.unpack_from(">H", raw, pos)[0]
        if seg_len < 2 or pos + seg_len > n:
            raise AvatarValidationError("INVALID_IMAGE", "Invalid JPEG segment length.", 400)
        cdata = raw[pos + 2 : pos + seg_len]
        seg_full = bytes((0xFF, marker)) + raw[pos : pos + seg_len]
        pos += seg_len

        if marker in _JPEG_UNSUPPORTED_SOF:
            raise AvatarValidationError("INVALID_IMAGE", "Unsupported JPEG encoding mode.", 400)
        if marker in _JPEG_SOF_MARKERS:
            if len(cdata) < 6:
                raise AvatarValidationError("INVALID_IMAGE", "Invalid JPEG SOF segment.", 400)
            prec, height, width, ncomp = struct.unpack_from(">BHHB", cdata, 0)
            if prec != 8 or ncomp not in (1, 3):
                raise AvatarValidationError("INVALID_IMAGE", "Unsupported JPEG color precision or channels.", 400)
            _check_dims(width, height, MAX_STATIC_AVATAR_DIM, "JPEG")
            seen_sof = True
            out.append(seg_full)
        elif marker == 0xE0:
            cleaned_app0 = _clean_jfif_app0(cdata)
            if cleaned_app0 is not None:
                out.append(cleaned_app0)
        elif marker in _JPEG_KEEP_MARKERS:
            out.append(seg_full)
        elif marker == 0xDA:
            if not seen_sof:
                raise AvatarValidationError("INVALID_IMAGE", "JPEG SOS appeared before SOF.", 400)
            seen_sos = True
            out.append(seg_full)
            scan_bytes, pos = _scan_jpeg_entropy(raw, pos)
            out.append(scan_bytes)

    if not seen_sof or not seen_sos or not seen_eoi:
        raise AvatarValidationError("INVALID_IMAGE", "Incomplete JPEG file.", 400)
    clean = b"".join(out)
    return SanitizedAvatar(clean, "jpg", "image/jpeg", width, height, 1)


def _skip_gif_subblocks(raw: bytes, pos: int) -> int:
    n = len(raw)
    while True:
        if pos >= n:
            raise AvatarValidationError("INVALID_IMAGE", "Truncated GIF sub-block.", 400)
        blen = raw[pos]
        pos += 1
        if blen == 0:
            return pos
        if pos + blen > n:
            raise AvatarValidationError("INVALID_IMAGE", "Truncated GIF sub-block payload.", 400)
        pos += blen


def _sanitize_gif(raw: bytes) -> SanitizedAvatar:
    if len(raw) < 14:
        raise AvatarValidationError("INVALID_IMAGE", "Truncated GIF header.", 400)
    width, height, packed, _bg, _aspect = struct.unpack_from("<HHBBB", raw, 6)
    _check_dims(width, height, MAX_GIF_AVATAR_DIM, "GIF")
    pos = 13
    if packed & 0x80:
        gct_len = 3 * (1 << ((packed & 0x07) + 1))
        if pos + gct_len > len(raw):
            raise AvatarValidationError("INVALID_IMAGE", "Truncated GIF global color table.", 400)
        pos += gct_len
    out: list[bytes] = [raw[:pos]]
    frames = 0
    seen_trailer = False

    while pos < len(raw):
        intro = raw[pos]
        pos += 1
        if intro == 0x3B:
            out.append(b"\x3B")
            seen_trailer = True
            break
        if intro == 0x2C:
            if pos + 9 > len(raw):
                raise AvatarValidationError("INVALID_IMAGE", "Truncated GIF image descriptor.", 400)
            start = pos - 1
            _left, _top, fw, fh, ipacked = struct.unpack_from("<HHHHB", raw, pos)
            if fw < 1 or fh < 1 or fw > MAX_GIF_AVATAR_DIM or fh > MAX_GIF_AVATAR_DIM:
                raise AvatarValidationError("INVALID_DIMENSIONS", "GIF frame dimensions out of allowed range.", 400)
            frames += 1
            if frames > MAX_GIF_FRAMES:
                raise AvatarValidationError("TOO_MANY_FRAMES", f"GIF exceeds {MAX_GIF_FRAMES}-frame limit.", 400)
            pos += 9
            if ipacked & 0x80:
                lct_len = 3 * (1 << ((ipacked & 0x07) + 1))
                if pos + lct_len > len(raw):
                    raise AvatarValidationError("INVALID_IMAGE", "Truncated GIF local color table.", 400)
                pos += lct_len
            if pos >= len(raw) or not (2 <= raw[pos] <= 8):
                raise AvatarValidationError("INVALID_IMAGE", "Invalid GIF LZW minimum code size.", 400)
            pos = _skip_gif_subblocks(raw, pos + 1)
            out.append(raw[start:pos])
        elif intro == 0x21:
            if pos >= len(raw):
                raise AvatarValidationError("INVALID_IMAGE", "Truncated GIF extension.", 400)
            start = pos - 1
            label = raw[pos]
            pos += 1
            if label == 0xF9:
                if pos + 6 > len(raw) or raw[pos] != 4 or raw[pos + 5] != 0:
                    raise AvatarValidationError("INVALID_IMAGE", "Invalid GIF graphic control extension.", 400)
                pos += 6
                out.append(raw[start:pos])
            elif label == 0xFF:
                if pos >= len(raw):
                    raise AvatarValidationError("INVALID_IMAGE", "Truncated GIF application extension.", 400)
                app_len = raw[pos]
                if pos + 1 + app_len > len(raw):
                    raise AvatarValidationError("INVALID_IMAGE", "Truncated GIF application identifier.", 400)
                app_id = raw[pos + 1 : pos + 1 + app_len]
                end_pos = _skip_gif_subblocks(raw, pos + 1 + app_len)
                if app_len == 11 and app_id in (b"NETSCAPE2.0", b"ANIMEXTS1.0") and (end_pos - start) <= 32:
                    out.append(raw[start:end_pos])
                pos = end_pos
            else:
                pos = _skip_gif_subblocks(raw, pos)
        else:
            raise AvatarValidationError("INVALID_IMAGE", "Unexpected GIF block marker.", 400)

    if not seen_trailer or frames < 1:
        raise AvatarValidationError("INVALID_IMAGE", "Incomplete or empty GIF file.", 400)
    clean = b"".join(out)
    return SanitizedAvatar(clean, "gif", "image/gif", width, height, frames)


def sanitize_avatar_bytes(raw: bytes, *, allow_gif: bool) -> SanitizedAvatar:
    """Detect format from file content, enforce role/size/dimension/frame limits, and strip metadata."""
    if not raw or len(raw) < 24:
        raise AvatarValidationError("INVALID_IMAGE", "Image payload is empty or too small.", 400)
    if raw.startswith(_PNG_MAGIC):
        if len(raw) > MAX_STATIC_AVATAR_BYTES:
            raise AvatarValidationError("PAYLOAD_TOO_LARGE", "PNG image exceeds 1 MB limit.", 413)
        return _sanitize_png(raw)
    if raw.startswith(b"\xFF\xD8"):
        if len(raw) > MAX_STATIC_AVATAR_BYTES:
            raise AvatarValidationError("PAYLOAD_TOO_LARGE", "JPEG image exceeds 1 MB limit.", 413)
        return _sanitize_jpeg(raw)
    if raw.startswith((b"GIF87a", b"GIF89a")):
        if not allow_gif:
            raise AvatarValidationError(
                "GIF_REQUIRES_ADMIN",
                "GIF profile pictures are only available to admin accounts.",
                403,
            )
        if len(raw) > MAX_GIF_AVATAR_BYTES:
            raise AvatarValidationError("PAYLOAD_TOO_LARGE", "GIF image exceeds 2 MB limit.", 413)
        return _sanitize_gif(raw)
    raise AvatarValidationError(
        "UNSUPPORTED_MEDIA_TYPE",
        "Unsupported image format. Allowed: PNG, JPEG (and GIF for admins).",
        415,
    )
