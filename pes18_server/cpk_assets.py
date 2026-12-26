"""On-demand PES 2018 CPK club emblem & player portrait PNG extractor (pure Python stdlib).

Reads directly from a local PES 2018 installation configured via `server.pes_game_dir`
or the `PES18_GAME_DIR` environment variable, following PES2018.exe `DpFileList.bin`
overlay order (highest-priority patch CPKs -> DP4..DP1 -> Data/dt15_x64.cpk):
  - Club emblems: common/render/symbol/flag/emblem_{team_id:04d}_r[_l].png (or _f[_l].png)
  - Player portraits: nested common/render/symbol/player/player*.cpk -> player_{gpid}.dds
    (transparently handles raw PNG/DDS, WESYS zlib, CRILAYLA LZSS, and DXT1/DXT3/DXT5/BGRA)
"""

from __future__ import annotations

import logging
import os
import re
import struct
import zlib
from collections import OrderedDict
from pathlib import Path

from .cpk import parse_dpfilelist, parse_utf, read_cpk

log = logging.getLogger("pes18.cpk_assets")

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
WEB_ASSET_RE = re.compile(r"^/api/web/v1/assets/(club|player)/([1-9]\d{0,6})\.png$")
_EMBLEM_RE = re.compile(r"^common/render/symbol/flag/emblem_(\d{4,6})_(r|f)(_l|_ll)?\.png$", re.IGNORECASE)
_PLAYER_DDS_RE = re.compile(r"^common/render/symbol/player/player_(\d+)\.dds$", re.IGNORECASE)
_EMBLEM_VARIANT_RANK = {
    ("r", ""): 0,
    ("r", "_l"): 1,
    ("r", "_ll"): 2,
    ("f", ""): 3,
    ("f", "_l"): 4,
    ("f", "_ll"): 5,
}


def decompress_crilayla(buf: bytes) -> bytes:
    """Decompress CRIWARE CRILAYLA LZSS buffer (used for vanilla player*.cpk DDS portraits)."""
    if not buf.startswith(b"CRILAYLA") or len(buf) < 16:
        return buf
    uncomp_size, header_offset = struct.unpack_from("<II", buf, 8)
    raw_hdr = buf[16 + header_offset : 16 + header_offset + 0x100]
    stream = buf[16 : 16 + header_offset]
    out = bytearray(uncomp_size)
    bit_pos = len(stream) * 8

    def get_bits(n: int) -> int:
        nonlocal bit_pos
        val = 0
        for _ in range(n):
            bit_pos -= 1
            val = (val << 1) | ((stream[bit_pos >> 3] >> (bit_pos & 7)) & 1)
        return val

    dst = uncomp_size
    while dst > 0:
        if get_bits(1) == 0:
            dst -= 1
            out[dst] = get_bits(8)
        else:
            ref = dst + get_bits(13) + 3
            length = 3
            for bits in (2, 3, 5):
                v = get_bits(bits)
                length += v
                if v != (1 << bits) - 1:
                    break
            else:
                while True:
                    v = get_bits(8)
                    length += v
                    if v != 255:
                        break
            for _ in range(length):
                dst -= 1
                ref -= 1
                out[dst] = out[ref]
    return raw_hdr + bytes(out)


def _encode_rgba_png(width: int, height: int, rgba: bytes | bytearray) -> bytes:
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    stride = width * 4
    rows = b"".join(b"\x00" + bytes(rgba[y * stride : (y + 1) * stride]) for y in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return _PNG_MAGIC + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(rows, 6)) + _chunk(b"IEND", b"")


def _rgb565(c: int) -> tuple[int, int, int]:
    return (((c >> 11) & 31) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31)


def _dxt5_alpha_lut(a0: int, a1: int) -> tuple[int, ...]:
    if a0 > a1:
        return (
            a0, a1,
            (6 * a0 + a1) // 7, (5 * a0 + 2 * a1) // 7, (4 * a0 + 3 * a1) // 7,
            (3 * a0 + 4 * a1) // 7, (2 * a0 + 5 * a1) // 7, (a0 + 6 * a1) // 7,
        )
    return (
        a0, a1,
        (4 * a0 + a1) // 5, (3 * a0 + 2 * a1) // 5, (2 * a0 + 3 * a1) // 5,
        (a0 + 4 * a1) // 5, 0, 255,
    )


def _decode_dxt_block(
    dds: bytes, pos: int, fourcc: bytes, bx: int, by: int, w: int, h: int, rgba: bytearray
) -> int:
    alut: tuple[int, ...] = ()
    abits = 0
    a3_block = 0
    if fourcc == b"DXT5":
        alut = _dxt5_alpha_lut(dds[pos], dds[pos + 1])
        abits = int.from_bytes(dds[pos + 2 : pos + 8], "little")
        pos += 8
    elif fourcc == b"DXT3":
        a3_block = int.from_bytes(dds[pos : pos + 8], "little")
        pos += 8
    c0, c1, cbits = struct.unpack_from("<HHI", dds, pos)
    pos += 8
    r0, g0, b0 = _rgb565(c0)
    r1, g1, b1 = _rgb565(c1)
    if fourcc == b"DXT1" and c0 <= c1:
        clut = ((r0, g0, b0, 255), (r1, g1, b1, 255), ((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2, 255), (0, 0, 0, 0))
    else:
        clut = (
            (r0, g0, b0, 255), (r1, g1, b1, 255),
            ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3, 255),
            ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3, 255),
        )
    for py in range(4):
        yy = by + py
        if yy >= h:
            continue
        for px in range(4):
            xx = bx + px
            if xx >= w:
                continue
            i = py * 4 + px
            r, g, b, a = clut[(cbits >> (2 * i)) & 3]
            if fourcc == b"DXT5":
                a = alut[(abits >> (3 * i)) & 7]
            elif fourcc == b"DXT3":
                a = ((a3_block >> (4 * i)) & 0xF) * 17
            o = (yy * w + xx) * 4
            rgba[o : o + 4] = bytes((r, g, b, a))
    return pos


def dds_to_png(dds: bytes) -> bytes | None:
    """Decode DXT1/DXT3/DXT5 or 32-bit BGRA DDS texture to 32-bit RGBA PNG."""
    if len(dds) < 128 or dds[:4] != b"DDS ":
        return None
    h, w = struct.unpack_from("<II", dds, 12)
    if w <= 0 or h <= 0 or w > 1024 or h > 1024:
        return None
    pf_flags = struct.unpack_from("<I", dds, 80)[0]
    fourcc = dds[84:88]
    rgba = bytearray(w * h * 4)
    if not (pf_flags & 0x4):
        if len(dds) < 128 + w * h * 4:
            return None
        for i in range(0, w * h * 4, 4):
            b, g, r, a = dds[128 + i : 132 + i]
            rgba[i : i + 4] = bytes((r, g, b, a))
        return _encode_rgba_png(w, h, rgba)
    if fourcc not in (b"DXT1", b"DXT3", b"DXT5"):
        return None
    block_bytes = 8 if fourcc == b"DXT1" else 16
    need = 128 + ((w + 3) // 4) * ((h + 3) // 4) * block_bytes
    if len(dds) < need:
        return None
    pos = 128
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            pos = _decode_dxt_block(dds, pos, fourcc, bx, by, w, h, rgba)
    return _encode_rgba_png(w, h, rgba)


def _read_nested_cpk_toc(outer_cpk: Path, nested_off: int) -> list[tuple[str, int, int]]:
    """Read TOC of an embedded CPK directly from its offset inside `outer_cpk` without temp files."""
    with open(outer_cpk, "rb") as f:
        f.seek(nested_off)
        magic, _unk, hdr_size = struct.unpack("<4sIQ", f.read(16))
        if magic != b"CPK ":
            return []
        info = parse_utf(f.read(hdr_size))[0]
        toc_off = int(info.get("TocOffset") or 0)
        content_off = int(info.get("ContentOffset") or 0)
        if not toc_off:
            return []
        f.seek(nested_off + toc_off)
        tmagic, _tunk, tsize = struct.unpack("<4sIQ", f.read(16))
        if tmagic != b"TOC ":
            return []
        base_off = nested_off + (min(toc_off, content_off) if content_off else toc_off)
        out: list[tuple[str, int, int]] = []
        for row in parse_utf(f.read(tsize)):
            dname = str(row.get("DirName") or "")
            fname = str(row.get("FileName") or "")
            full = f"{dname}/{fname}" if dname else fname
            out.append((full, base_off + int(row.get("FileOffset") or 0), int(row.get("FileSize") or 0)))
        return out


def _resolve_pes_root(pes_game_dir: str | None = None) -> Path | None:
    """Resolve the local PES 2018 install directory strictly from config or PES18_GAME_DIR."""
    candidates: list[Path] = []
    if pes_game_dir and str(pes_game_dir).strip():
        candidates.append(Path(str(pes_game_dir).strip()))
    env_dir = os.environ.get("PES18_GAME_DIR", "").strip()
    if env_dir:
        cand = Path(env_dir)
        if cand not in candidates:
            candidates.append(cand)
    for root in candidates:
        if (root / "Data" / "dt15_x64.cpk").is_file() or (root / "download" / "DpFileList.bin").is_file():
            return root
    return None


def _build_asset_cpk_stack(root: Path) -> list[Path]:
    stack: list[Path] = []
    dl_dir = root / "download"
    dp_file = dl_dir / "DpFileList.bin"
    if dp_file.is_file():
        try:
            for name, _dp, _ex, enabled in reversed(parse_dpfilelist(dp_file.read_bytes())):
                if name and enabled != 0:
                    cand = dl_dir / name
                    if cand.is_file() and cand not in stack:
                        stack.append(cand)
        except Exception:
            pass
    for rel in (
        Path("download") / "dt80_400E_x64.cpk",
        Path("download") / "dt80_300E_x64.cpk",
        Path("download") / "dt80_200E_x64.cpk",
        Path("download") / "dt80_100E_x64.cpk",
        Path("Data") / "dt15_x64.cpk",
    ):
        cand = root / rel
        if cand.is_file() and cand not in stack:
            stack.append(cand)
    return stack


class CpkAssetStore:
    """Lazy-indexed, bounded-LRU extractor for local PES 2018 club crests & player portraits."""

    def __init__(self, pes_game_dir: str | None = None, cache_max: int = 512) -> None:
        self._pes_game_dir = pes_game_dir
        self._cache_max = max(32, int(cache_max))
        self._indexed = False
        self._club_index: dict[int, tuple[int, Path, int, int]] = {}
        self._player_index: dict[int, tuple[Path, int, int]] = {}
        self._png_cache: OrderedDict[tuple[str, int], bytes | None] = OrderedDict()

    def _index_single_cpk(self, cpk_priority: int, cpk_path: Path) -> None:
        try:
            entries = read_cpk(cpk_path)
        except Exception:
            return
        nested_player_cpks = []
        for e in entries:
            fp = e.full_path.lower()
            m = _EMBLEM_RE.match(fp)
            if m:
                tid = int(m.group(1))
                vrank = _EMBLEM_VARIANT_RANK.get((m.group(2), m.group(3) or ""), 9)
                score = cpk_priority * 10 + vrank
                prev = self._club_index.get(tid)
                if prev is None or score < prev[0]:
                    self._club_index[tid] = (score, cpk_path, e.abs_offset, e.file_size)
            elif fp.startswith("common/render/symbol/player/player") and fp.endswith(".cpk"):
                nested_player_cpks.append(e)
        for pe in sorted(nested_player_cpks, key=lambda x: x.full_path, reverse=True):
            try:
                for sub_fp, abs_off, fsize in _read_nested_cpk_toc(cpk_path, pe.abs_offset):
                    pm = _PLAYER_DDS_RE.match(sub_fp.lower())
                    if pm:
                        gpid = int(pm.group(1))
                        if gpid not in self._player_index:
                            self._player_index[gpid] = (cpk_path, abs_off, fsize)
            except Exception:
                continue

    def _ensure_index(self) -> None:
        if self._indexed:
            return
        self._indexed = True
        root = _resolve_pes_root(self._pes_game_dir)
        if root is None:
            return
        for cpk_priority, cpk_path in enumerate(_build_asset_cpk_stack(root)):
            self._index_single_cpk(cpk_priority, cpk_path)
        log.info(
            "Indexed %d club emblems and %d player portraits from local game dir",
            len(self._club_index),
            len(self._player_index),
        )

    def _cache_get(self, key: tuple[str, int]) -> tuple[bool, bytes | None]:
        if key in self._png_cache:
            self._png_cache.move_to_end(key)
            return True, self._png_cache[key]
        return False, None

    def _cache_put(self, key: tuple[str, int], val: bytes | None) -> bytes | None:
        self._png_cache[key] = val
        self._png_cache.move_to_end(key)
        while len(self._png_cache) > self._cache_max:
            self._png_cache.popitem(last=False)
        return val

    @staticmethod
    def _decode_slice(cpk_path: Path, offset: int, size: int) -> bytes | None:
        with open(cpk_path, "rb") as f:
            f.seek(offset)
            raw = f.read(size)
        if len(raw) > 16 and raw[:8].endswith(b"WESYS"):
            raw = zlib.decompress(raw[16:])
        if raw.startswith(b"CRILAYLA"):
            raw = decompress_crilayla(raw)
        if raw.startswith(_PNG_MAGIC):
            return raw
        if raw.startswith(b"DDS "):
            return dds_to_png(raw)
        return None

    def get_club_emblem_png(self, team_id: int) -> bytes | None:
        tid = int(team_id)
        if tid <= 0:
            return None
        key = ("club", tid)
        hit, cached = self._cache_get(key)
        if hit:
            return cached
        self._ensure_index()
        loc = self._club_index.get(tid)
        if loc is None:
            return self._cache_put(key, None)
        try:
            return self._cache_put(key, self._decode_slice(loc[1], loc[2], loc[3]))
        except Exception:
            log.debug("Failed decoding club emblem %d", tid, exc_info=True)
            return self._cache_put(key, None)

    def get_player_portrait_png(self, gameplayer_id: int) -> bytes | None:
        gpid = int(gameplayer_id)
        if gpid <= 0:
            return None
        key = ("player", gpid)
        hit, cached = self._cache_get(key)
        if hit:
            return cached
        self._ensure_index()
        loc = self._player_index.get(gpid)
        if loc is None:
            return self._cache_put(key, None)
        try:
            return self._cache_put(key, self._decode_slice(loc[0], loc[1], loc[2]))
        except Exception:
            log.debug("Failed decoding player portrait %d", gpid, exc_info=True)
            return self._cache_put(key, None)


def lookup_web_asset(store: CpkAssetStore, path: str) -> tuple[bool, bytes | None]:
    """Match `/api/web/v1/assets/(club|player)/<id>.png` and return `(matched, png_bytes)`."""
    m = WEB_ASSET_RE.match(path)
    if not m:
        return False, None
    kind, asset_id = m.group(1), int(m.group(2))
    png = store.get_club_emblem_png(asset_id) if kind == "club" else store.get_player_portrait_png(asset_id)
    return True, png
