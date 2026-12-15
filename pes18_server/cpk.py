"""Pure-Python CRIWARE CPK reader/writer and PES 2018 DpFileList.bin codec.

Verified against PES2018.exe:
  - sub_141254AA0: DpFileList.bin (3,080 bytes: 8-byte header + 64 x 48-byte slots)
  - sub_1411AEC00 + sub_140001868: criFsBinder_BindCpk (standard CRIWARE CPK v7.14)
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DPFILELIST_SIZE = 3080
DPFILELIST_MAX_SLOTS = 64
DPFILELIST_SLOT_SIZE = 48
CPK_ALIGN = 512
CPK_HEADER_AREA = 2048

_UTF_FMT = {
    0: ">B",
    1: ">b",
    2: ">H",
    3: ">h",
    4: ">I",
    5: ">i",
    6: ">Q",
    7: ">q",
    8: ">f",
}

_CPK_HEADER_COLS: list[tuple[str, int, int]] = [
    ("UpdateDateTime", 0x50, 6), ("FileSize", 0x10, 6), ("ContentOffset", 0x50, 6), ("ContentSize", 0x50, 6),
    ("TocOffset", 0x50, 6), ("TocSize", 0x50, 6), ("TocCrc", 0x10, 4), ("HtocOffset", 0x10, 6),
    ("HtocSize", 0x10, 6), ("EtocOffset", 0x50, 6), ("EtocSize", 0x50, 6), ("ItocOffset", 0x10, 6),
    ("ItocSize", 0x10, 6), ("ItocCrc", 0x10, 4), ("GtocOffset", 0x10, 6), ("GtocSize", 0x10, 6),
    ("GtocCrc", 0x10, 4), ("HgtocOffset", 0x10, 6), ("HgtocSize", 0x10, 6), ("EnabledPackedSize", 0x50, 6),
    ("EnabledDataSize", 0x50, 6), ("TotalDataSize", 0x10, 6), ("Tocs", 0x10, 4), ("Files", 0x50, 4),
    ("Groups", 0x50, 4), ("Attrs", 0x50, 4), ("TotalFiles", 0x10, 4), ("Directories", 0x10, 4),
    ("Updates", 0x10, 4), ("Version", 0x50, 2), ("Revision", 0x50, 2), ("Align", 0x50, 2),
    ("Sorted", 0x50, 2), ("EnableFileName", 0x50, 2), ("EID", 0x10, 2), ("CpkMode", 0x50, 4),
    ("Tvers", 0x50, 10), ("Comment", 0x50, 10), ("Codec", 0x50, 4), ("DpkItoc", 0x50, 4),
    ("EnableTocCrc", 0x50, 2), ("EnableFileCrc", 0x50, 2), ("CrcMode", 0x50, 4), ("CrcTable", 0x50, 11),
]

_TOC_COLS: list[tuple[str, int, int]] = [
    ("DirName", 0x50, 10),
    ("FileName", 0x50, 10),
    ("FileSize", 0x50, 4),
    ("ExtractSize", 0x50, 4),
    ("FileOffset", 0x50, 6),
    ("ID", 0x50, 4),
    ("UserString", 0x10, 10),
]

_ETOC_COLS: list[tuple[str, int, int]] = [
    ("UpdateDateTime", 0x50, 6),
    ("LocalDir", 0x50, 10),
]


@dataclass(frozen=True)
class CpkEntry:
    dir_name: str
    file_name: str
    file_size: int
    extract_size: int
    abs_offset: int
    entry_id: int

    @property
    def full_path(self) -> str:
        return f"{self.dir_name}/{self.file_name}" if self.dir_name else self.file_name


def _align_up(val: int, align: int) -> int:
    return (val + align - 1) // align * align


def decrypt_utf(data: bytes) -> bytes:
    if data[:4] == b"@UTF":
        return data
    out = bytearray(len(data))
    m, t = 0x0000655F, 0x00004115
    for i, b in enumerate(data):
        out[i] = b ^ (m & 0xFF)
        m = (m * t) & 0xFFFFFFFF
    return bytes(out)


def _read_utf_val(ctype: int, buf: bytes, pos: int, strings_off: int, data_off: int) -> tuple[Any, int]:
    if ctype in _UTF_FMT:
        fmt = _UTF_FMT[ctype]
        return struct.unpack_from(fmt, buf, pos)[0], pos + struct.calcsize(fmt)
    if ctype == 10:
        (soff,) = struct.unpack_from(">I", buf, pos)
        end = buf.index(b"\x00", strings_off + soff)
        return buf[strings_off + soff : end].decode("utf-8", errors="replace"), pos + 4
    if ctype == 11:
        doff, dlen = struct.unpack_from(">II", buf, pos)
        return buf[data_off + doff : data_off + doff + dlen], pos + 8
    raise ValueError(f"Unsupported @UTF column type {ctype}")


def parse_utf(raw: bytes) -> list[dict[str, Any]]:
    data = decrypt_utf(raw)
    if data[:4] != b"@UTF":
        raise ValueError(f"Expected @UTF table, got {data[:4]!r}")
    rows_off, strings_off, data_off, _name_off, num_cols, row_len, num_rows = struct.unpack_from(
        ">IIIIHHI", data, 8
    )
    rows_off += 8
    strings_off += 8
    data_off += 8

    pos = 32
    cols: list[tuple[str, int, int, Any]] = []
    for _ in range(num_cols):
        flags = data[pos]
        pos += 1
        storage, ctype = flags & 0xF0, flags & 0x0F
        name = ""
        if flags & 0x10:
            (noff,) = struct.unpack_from(">I", data, pos)
            pos += 4
            end = data.index(b"\x00", strings_off + noff)
            name = data[strings_off + noff : end].decode("utf-8", errors="replace")
        const_val = None
        if storage == 0x30:
            const_val, pos = _read_utf_val(ctype, data, pos, strings_off, data_off)
        cols.append((name, storage, ctype, const_val))

    rows: list[dict[str, Any]] = []
    for r in range(num_rows):
        rpos = rows_off + r * row_len
        row: dict[str, Any] = {}
        for name, storage, ctype, const_val in cols:
            if storage == 0x50:
                row[name], rpos = _read_utf_val(ctype, data, rpos, strings_off, data_off)
            elif storage == 0x30:
                row[name] = const_val
            else:
                row[name] = None
        rows.append(row)
    return rows


def pack_utf(table_name: str, cols: list[tuple[str, int, int]], rows: list[dict[str, Any]]) -> bytes:
    strings = bytearray(b"<NULL>\x00")
    str_map: dict[str, int] = {"<NULL>": 0}
    data_pool = bytearray()

    def add_str(s: str) -> int:
        if s in str_map:
            return str_map[s]
        off = len(strings)
        strings.extend(s.encode("utf-8") + b"\x00")
        str_map[s] = off
        return off

    name_off = add_str(table_name)
    col_buf = bytearray()
    for col_name, storage, ctype in cols:
        col_buf.append(storage | ctype)
        col_buf.extend(struct.pack(">I", add_str(col_name)))

    row_buf = bytearray()
    row_len = 0
    for idx, row in enumerate(rows):
        start = len(row_buf)
        for col_name, storage, ctype in cols:
            if storage != 0x50:
                continue
            val = row[col_name]
            if ctype in _UTF_FMT:
                row_buf.extend(struct.pack(_UTF_FMT[ctype], val))
            elif ctype == 10:
                row_buf.extend(struct.pack(">I", add_str(str(val))))
            elif ctype == 11:
                blob = bytes(val)
                doff = len(data_pool)
                data_pool.extend(blob)
                row_buf.extend(struct.pack(">II", doff, len(blob)))
            else:
                raise ValueError(f"Unsupported @UTF column type {ctype}")
        if idx == 0:
            row_len = len(row_buf) - start

    rows_off = 24 + len(col_buf)
    strings_off = rows_off + len(row_buf)
    data_off = strings_off + len(strings)
    body = col_buf + row_buf + strings + data_pool
    pad = (-len(body)) % 8
    body.extend(b"\x00" * pad)
    hdr = struct.pack(
        ">4sIIIIIHHI",
        b"@UTF",
        24 + len(body),
        rows_off,
        strings_off,
        data_off,
        name_off,
        len(cols),
        row_len,
        len(rows),
    )
    return hdr + bytes(body)


def read_cpk(path: str | Path) -> list[CpkEntry]:
    with open(path, "rb") as f:
        magic, _unk, hdr_size = struct.unpack("<4sIQ", f.read(16))
        if magic != b"CPK ":
            raise ValueError(f"Invalid CPK header: {magic!r}")
        info = parse_utf(f.read(hdr_size))[0]
        toc_off = int(info.get("TocOffset") or 0)
        content_off = int(info.get("ContentOffset") or 0)
        if not toc_off:
            return []
        f.seek(toc_off)
        tmagic, _tunk, tsize = struct.unpack("<4sIQ", f.read(16))
        if tmagic != b"TOC ":
            raise ValueError(f"Invalid TOC header: {tmagic!r}")
        base_off = min(toc_off, content_off) if content_off else toc_off
        entries: list[CpkEntry] = []
        for idx, row in enumerate(parse_utf(f.read(tsize))):
            entries.append(
                CpkEntry(
                    dir_name=str(row.get("DirName") or ""),
                    file_name=str(row.get("FileName") or ""),
                    file_size=int(row.get("FileSize") or 0),
                    extract_size=int(row.get("ExtractSize") or 0),
                    abs_offset=base_off + int(row.get("FileOffset") or 0),
                    entry_id=int(row.get("ID") if row.get("ID") is not None else idx),
                )
            )
        return entries


def extract_cpk_files(path: str | Path, want_lower: set[str] | None = None) -> dict[str, bytes]:
    entries = read_cpk(path)
    out: dict[str, bytes] = {}
    with open(path, "rb") as f:
        for e in entries:
            fp = e.full_path
            if want_lower is not None and fp.lower() not in want_lower:
                continue
            f.seek(e.abs_offset)
            out[fp] = f.read(e.file_size)
    return out


def _split_cpk_path(path: str) -> tuple[str, str]:
    clean = path.replace("\\", "/").strip("/")
    if "/" in clean:
        d, n = clean.rsplit("/", 1)
        return d, n
    return "", clean


def _build_cpk_header_block(
    *,
    content_size: int,
    toc_off: int,
    toc_size: int,
    etoc_off: int,
    etoc_size: int,
    total_bytes: int,
    file_count: int,
    align: int,
) -> bytes:
    hdr_row = {
        "UpdateDateTime": 1,
        "ContentOffset": CPK_HEADER_AREA,
        "ContentSize": content_size,
        "TocOffset": toc_off,
        "TocSize": toc_size,
        "EtocOffset": etoc_off,
        "EtocSize": etoc_size,
        "EnabledPackedSize": total_bytes,
        "EnabledDataSize": total_bytes,
        "Files": file_count,
        "Groups": 0,
        "Attrs": 0,
        "Version": 7,
        "Revision": 14,
        "Align": align,
        "Sorted": 1,
        "EnableFileName": 1,
        "CpkMode": 1,
        "Tvers": "CPKMG2.40.13, DLL3.24.00",
        "Comment": "",
        "Codec": 0,
        "DpkItoc": 0,
        "EnableTocCrc": 0,
        "EnableFileCrc": 0,
        "CrcMode": 0,
        "CrcTable": b"",
    }
    hdr_utf = pack_utf("CpkHeader", _CPK_HEADER_COLS, [hdr_row])
    hdr_chunk = struct.pack("<4sIQ", b"CPK ", 0xFF, len(hdr_utf)) + hdr_utf
    if len(hdr_chunk) > CPK_HEADER_AREA - 6:
        raise ValueError("CPK header exceeds 2048-byte header block")
    block = bytearray(CPK_HEADER_AREA)
    block[: len(hdr_chunk)] = hdr_chunk
    block[CPK_HEADER_AREA - 6 : CPK_HEADER_AREA] = b"(c)CRI"
    return bytes(block)


def write_cpk(out_path: str | Path, files: dict[str, bytes], align: int = CPK_ALIGN) -> int:
    """Write a CRIWARE CPK v7.14 archive readable by PES 2018 criFsBinder_BindCpk."""
    # CRIWARE Sorted=1 binary search compares uppercase full paths (verified on dt80_400E_x64.cpk)
    items = sorted(
        ((*_split_cpk_path(k), v) for k, v in files.items()),
        key=lambda x: (f"{x[0]}/{x[1]}" if x[0] else x[1]).upper(),
    )
    payload = bytearray()
    toc_rows: list[dict[str, Any]] = []
    total_bytes = 0
    for idx, (dname, fname, data) in enumerate(items):
        off = len(payload)
        payload.extend(data)
        payload.extend(b"\x00" * (_align_up(len(payload), align) - len(payload)))
        total_bytes += len(data)
        toc_rows.append(
            {
                "DirName": dname,
                "FileName": fname,
                "FileSize": len(data),
                "ExtractSize": len(data),
                "FileOffset": off,
                "ID": idx,
            }
        )

    toc_off = CPK_HEADER_AREA + len(payload)
    toc_utf = pack_utf("CpkTocInfo", _TOC_COLS, toc_rows)
    toc_chunk = struct.pack("<4sIQ", b"TOC ", 0xFF, len(toc_utf)) + toc_utf
    toc_padded = _align_up(len(toc_chunk), align)

    etoc_off = toc_off + toc_padded
    etoc_rows = [{"UpdateDateTime": 1, "LocalDir": ""} for _ in range(len(items) + 1)]
    etoc_utf = pack_utf("CpkEtocInfo", _ETOC_COLS, etoc_rows)
    etoc_chunk = struct.pack("<4sIQ", b"ETOC", 0xFF, len(etoc_utf)) + etoc_utf

    header_block = _build_cpk_header_block(
        content_size=len(payload),
        toc_off=toc_off,
        toc_size=len(toc_chunk),
        etoc_off=etoc_off,
        etoc_size=len(etoc_chunk),
        total_bytes=total_bytes,
        file_count=len(items),
        align=align,
    )
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "wb") as f:
        f.write(header_block)
        f.write(payload)
        f.write(toc_chunk)
        f.write(b"\x00" * (toc_padded - len(toc_chunk)))
        f.write(etoc_chunk)
    return out.stat().st_size


def build_dpfilelist(entries: list[tuple[str, int, int]]) -> bytes:
    """Build a 3,080-byte PES 2018 DpFileList.bin (verified in sub_141254AA0).

    Each tuple is (cpk_filename, dp_version, required_exe_version).
    """
    if len(entries) > DPFILELIST_MAX_SLOTS:
        raise ValueError(f"DpFileList.bin supports at most {DPFILELIST_MAX_SLOTS} CPK entries")
    buf = bytearray(DPFILELIST_SIZE)
    struct.pack_into("<II", buf, 0, 100, len(entries))
    for i, (name, dp_ver, exe_ver) in enumerate(entries):
        raw_name = name.encode("ascii")
        if len(raw_name) >= 36:
            raise ValueError(f"CPK filename too long for 36-byte DpFileList slot: {name}")
        off = 8 + i * DPFILELIST_SLOT_SIZE
        struct.pack_into("<II", buf, off, int(dp_ver), int(exe_ver))
        buf[off + 8 : off + 8 + len(raw_name)] = raw_name
        struct.pack_into("<I", buf, off + 44, 1)
    return bytes(buf)


def parse_dpfilelist(data: bytes) -> list[tuple[str, int, int, int]]:
    if len(data) < DPFILELIST_SIZE:
        raise ValueError(f"DpFileList.bin must be {DPFILELIST_SIZE} bytes, got {len(data)}")
    _ver, count = struct.unpack_from("<II", data, 0)
    out: list[tuple[str, int, int, int]] = []
    for i in range(min(count, DPFILELIST_MAX_SLOTS)):
        off = 8 + i * DPFILELIST_SLOT_SIZE
        dp_ver, exe_ver = struct.unpack_from("<II", data, off)
        name = data[off + 8 : off + 44].split(b"\x00", 1)[0].decode("ascii", errors="replace")
        enabled = struct.unpack_from("<I", data, off + 44)[0]
        out.append((name, dp_ver, exe_ver, enabled))
    return out
