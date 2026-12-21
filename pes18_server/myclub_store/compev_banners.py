"""Pure-Python stylized PNG banner & logo generator for myClub VS COM Challenge Cups."""

from __future__ import annotations

import struct
import zlib

# Compact 5x7 uppercase bitmap font for clean banner typography
_FONT_5X7: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "01010", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "0": ("01110", "10011", "10101", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("01110", "10000", "11110", "10001", "10001", "10001", "01110"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ",": ("00000", "00000", "00000", "00000", "00100", "00100", "01000"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}

# (left_rgb, right_rgb, accent_rgb, title, subtitle, badge_text)
_CUP_THEMES: dict[int, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], str, str, str]] = {
    5001: (
        (10, 28, 56), (0, 128, 178), (0, 229, 255),
        "STEP-UP TRIAL", "VS COM CHALLENGE CUP  1 MATCH", "10,000 GP",
    ),
    5002: (
        (12, 18, 58), (34, 68, 152), (245, 197, 66),
        "EUROPEAN CHAMPIONS", "3-MATCH KNOCKOUT CUP", "25,000 GP",
    ),
    5003: (
        (34, 8, 20), (138, 20, 48), (255, 184, 48),
        "SUPERSTAR LEGENDS", "3-MATCH LEAGUE  6 PTS TO CLEAR", "40,000 GP",
    ),
    5101: (
        (8, 42, 34), (16, 134, 96), (72, 245, 168),
        "ONLINE STEP-UP", "ONLINE CHALLENGE CUP  1 MATCH", "15,000 GP",
    ),
    5102: (
        (28, 12, 54), (96, 36, 164), (255, 206, 72),
        "ONLINE CHAMPIONS", "3-MATCH LEAGUE  4 PTS TO CLEAR", "30,000 GP",
    ),
}

_ASSET_CACHE: dict[str, bytes] = {}


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)


def _encode_rgb_png(width: int, height: int, buf: bytearray) -> bytes:
    stride = width * 3
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        start = y * stride
        rows.extend(buf[start : start + stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 6)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _draw_text(
    buf: bytearray, width: int, height: int, x0: int, y0: int, text: str, scale: int, color: tuple[int, int, int]
) -> None:
    r, g, b = color
    cx = x0
    for ch in text.upper():
        glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit != "1":
                    continue
                for dy in range(scale):
                    py = y0 + gy * scale + dy
                    if not (0 <= py < height):
                        continue
                    row_off = py * width * 3
                    for dx in range(scale):
                        px = cx + gx * scale + dx
                        if 0 <= px < width:
                            off = row_off + px * 3
                            buf[off], buf[off + 1], buf[off + 2] = r, g, b
        cx += 6 * scale


def _render_banner_png(compe_id: int) -> bytes:
    w, h = 800, 100
    c_l, c_r, acc, title, sub, badge = _CUP_THEMES.get(compe_id, _CUP_THEMES[5001])
    buf = bytearray(w * h * 3)
    for y in range(h):
        row_off = y * w * 3
        v_glow = 1.0 - abs(y - h * 0.45) / (h * 0.65)
        for x in range(w):
            t = x / (w - 1)
            # Subtle PES diagonal stadium light slash
            diag = 1 if (470 <= x + y * 2 <= 525 or 545 <= x + y * 2 <= 565) else 0
            r = int(c_l[0] + (c_r[0] - c_l[0]) * t + 18 * v_glow + diag * 24)
            g = int(c_l[1] + (c_r[1] - c_l[1]) * t + 18 * v_glow + diag * 24)
            b = int(c_l[2] + (c_r[2] - c_l[2]) * t + 18 * v_glow + diag * 24)
            # Top/bottom accent strip & left ribbon
            if y < 4 or y >= h - 4 or x < 10:
                r, g, b = acc
            # Right reward pill box
            elif 615 <= x <= 778 and 24 <= y <= 74:
                border = x in (615, 616, 777, 778) or y in (24, 25, 73, 74)
                r, g, b = acc if border else (max(0, c_l[0] - 4), max(0, c_l[1] - 4), max(0, c_l[2] - 4))
            off = row_off + x * 3
            buf[off] = min(255, max(0, r))
            buf[off + 1] = min(255, max(0, g))
            buf[off + 2] = min(255, max(0, b))
    # Title with 2px drop shadow + subtitle + reward badge
    _draw_text(buf, w, h, 36, 22, title, 4, (8, 12, 20))
    _draw_text(buf, w, h, 34, 20, title, 4, (255, 255, 255))
    _draw_text(buf, w, h, 35, 64, sub, 2, acc)
    _draw_text(buf, w, h, 632, 41, badge, 2, (255, 255, 255))
    return _encode_rgb_png(w, h, buf)


def _render_logo_png(compe_id: int) -> bytes:
    w, h = 256, 256
    c_l, c_r, acc, _, _, badge = _CUP_THEMES.get(compe_id, _CUP_THEMES[5001])
    buf = bytearray(w * h * 3)
    cx, cy = w // 2, h // 2
    for y in range(h):
        row_off = y * w * 3
        for x in range(w):
            dx, dy = x - cx, y - cy
            d2 = dx * dx + dy * dy
            if d2 <= 108 * 108:
                t = y / (h - 1)
                r = int(c_l[0] + (c_r[0] - c_l[0]) * t)
                g = int(c_l[1] + (c_r[1] - c_l[1]) * t)
                b = int(c_l[2] + (c_r[2] - c_l[2]) * t)
                if 98 * 98 <= d2 <= 108 * 108:
                    r, g, b = acc
            else:
                r, g, b = c_l
            off = row_off + x * 3
            buf[off], buf[off + 1], buf[off + 2] = r, g, b
    top_label = "ONLINE" if compe_id >= 5100 else "VS COM"
    _draw_text(buf, w, h, 64, 88, top_label, 4, (255, 255, 255))
    _draw_text(buf, w, h, 78, 134, "CUP", 4, acc)
    _draw_text(buf, w, h, 72, 180, badge, 2, (255, 255, 255))
    return _encode_rgb_png(w, h, buf)


def get_compev_default_asset(filename: str) -> bytes | None:
    """Serve extensionless default PNG banners/logos for seeded VS COM Challenge Cups."""
    clean = str(filename or "").strip()
    if clean.endswith(".png"):
        clean = clean[:-4]
    if clean in _ASSET_CACHE:
        return _ASSET_CACHE[clean]
    if clean.startswith("compev_banner_"):
        try:
            cid = int(clean[len("compev_banner_") :])
        except ValueError:
            return None
        png = _render_banner_png(cid)
        _ASSET_CACHE[clean] = png
        return png
    if clean.startswith("compev_logo_"):
        try:
            cid = int(clean[len("compev_logo_") :])
        except ValueError:
            return None
        png = _render_logo_png(cid)
        _ASSET_CACHE[clean] = png
        return png
    return None
