"""CLI tool to build PES 2018 LiveUpdate CPKs and DpFileList.bin files.

Usage:
  python tools/build_liveupdate_cpk.py liveupdate --source <db.cpk> --out dlc/LIVE00000000.cpk --version 100 --register-dir dlc
  python tools/build_liveupdate_cpk.py dpfilelist --out DpFileList.bin dt80_100E_x64.cpk ...
"""

from __future__ import annotations

import argparse
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pes18_server.cpk import build_dpfilelist, extract_cpk_files, read_cpk, write_cpk
from pes18_server.store.dlc_store import DlcStore

# Exact 14 LiveUpdate root .bin files opened by LiveDataSetFlow (sub_141D1E290 @ 0x14264A0D0)
# Tuple: (filename, record_size from sub_141D1E130, max_records in v123 sub_141D21BB0:L391-431)
LIVEUPDATE_14_SPECS: tuple[tuple[str, int, int], ...] = (
    ("PlayerWeekly.bin", 12, 19200),
    ("Tactics.bin", 12, 1200),
    ("TacticsFormation.bin", 12, 39600),
    ("PlayerAssignment.bin", 16, 19200),
    ("Player.bin", 192, 9600),
    ("PlayerAppearance.bin", 72, 9600),
    ("PlayerAppearanceSpike.bin", 8, 9600),
    ("PlayerDeleteList.bin", 4, 9600),
    ("CoachAssignment.bin", 12, 600),
    ("Coach.bin", 108, 600),
    ("CoachDeleteList.bin", 4, 600),
    ("TeamWeekly.bin", 8, 600),
    ("TeamWeeklyDiffList.bin", 4, 600),
    ("PlayerLoan.bin", 12, 9600),
)
LIVEUPDATE_14_FILES: tuple[str, ...] = tuple(spec[0] for spec in LIVEUPDATE_14_SPECS)
LIVEUPDATE_LIMITS: dict[str, tuple[int, int]] = {
    name: (rec_sz, max_rec) for name, rec_sz, max_rec in LIVEUPDATE_14_SPECS
}

# Source paths inside a standard PES 2018 / SmokePatch DB CPK (lowercase lookup)
_SOURCE_MAPPING: dict[str, tuple[str, ...]] = {
    "Player.bin": ("common/etc/pesdb/player.bin", "player.bin"),
    "PlayerAssignment.bin": ("common/etc/pesdb/playerassignment.bin", "playerassignment.bin"),
    "PlayerAppearance.bin": (
        "common/character0/model/character/appearance/playerappearance.bin",
        "playerappearance.bin",
    ),
    "Tactics.bin": ("common/etc/pesdb/tactics.bin", "tactics.bin"),
    "TacticsFormation.bin": ("common/etc/pesdb/tacticsformation.bin", "tacticsformation.bin"),
    "Coach.bin": ("common/etc/pesdb/coach.bin", "coach.bin"),
    "CoachAssignment.bin": ("common/etc/pesdb/coachassignment.bin", "coachassignment.bin"),
    "PlayerDeleteList.bin": ("common/etc/pesdb/playerdeletelist.bin", "playerdeletelist.bin"),
    "CoachDeleteList.bin": ("common/etc/pesdb/coachdeletelist.bin", "coachdeletelist.bin"),
}


def make_empty_wesys() -> bytes:
    """Create a valid minimal empty WESYS zlib container for optional LiveUpdate delta bins."""
    z = zlib.compress(b"", level=9)
    return b"\x04\x10\x81WESYS" + struct.pack("<II", len(z), 0) + z


def make_version_wu_bin(version_int: int) -> bytes:
    """Build 30-byte common/etc/version/version_wu.bin parsed by sub_141257890 + sub_141257600."""
    raw = str(int(version_int)).encode("ascii")[:9]
    return raw.ljust(30, b"\x00")


def _uncompressed_len(raw: bytes) -> int:
    if len(raw) >= 16 and raw[3:8] == b"WESYS":
        return int(struct.unpack_from("<I", raw, 12)[0])
    return len(raw)


def validate_delta_payload(fname: str, raw: bytes) -> tuple[bool, str]:
    """Validate that a LiveUpdate root .bin fits PES 2018 v123 fixed array limits."""
    rec_sz, max_rec = LIVEUPDATE_LIMITS[fname]
    raw_len = _uncompressed_len(raw)
    if raw_len == 0:
        return True, "0 records"
    if raw_len % rec_sz != 0:
        return False, f"{fname}: raw size {raw_len} is not a multiple of record size {rec_sz}"
    recs = raw_len // rec_sz
    if recs > max_rec:
        return (
            False,
            f"{fname}: {recs} records exceeds PES 2018 v123 cap of {max_rec} "
            f"(LiveUpdate files must be deltas, not full pesdb tables)",
        )
    return True, f"{recs}/{max_rec} records"


def build_liveupdate_files(
    source_cpk: Path | None,
    version_int: int,
    delta_dir: Path | None = None,
    include_pesdb: bool = False,
) -> dict[str, bytes]:
    out: dict[str, bytes] = {
        "common/etc/version/version_wu.bin": make_version_wu_bin(version_int),
    }
    empty_wesys = make_empty_wesys()

    delta_map: dict[str, bytes] = {}
    if delta_dir is not None and delta_dir.is_dir():
        for p in delta_dir.iterdir():
            if p.is_file():
                delta_map[p.name.lower()] = p.read_bytes()

    ext_lower: dict[str, bytes] = {}
    extracted: dict[str, bytes] = {}
    if source_cpk is not None:
        all_entries = read_cpk(source_cpk)
        by_lower = {e.full_path.lower(): e.full_path for e in all_entries}
        want: set[str] = set()
        if include_pesdb:
            for lp in by_lower:
                if lp.startswith("common/etc/pesdb/") and "/bkp/" not in lp:
                    want.add(lp)
        for candidates in _SOURCE_MAPPING.values():
            for cand in candidates:
                if cand in by_lower:
                    want.add(cand)
                    break
        extracted = extract_cpk_files(source_cpk, want_lower=want)
        ext_lower = {k.lower(): v for k, v in extracted.items()}

    for fname in LIVEUPDATE_14_FILES:
        payload: bytes | None = delta_map.get(fname.lower())
        if payload is not None:
            ok, reason = validate_delta_payload(fname, payload)
            if not ok:
                raise ValueError(reason)
        elif source_cpk is not None and not include_pesdb:
            # Only pull from source CPK when it actually fits PES 2018 v123 delta limits
            for cand in _SOURCE_MAPPING.get(fname, (fname.lower(),)):
                cand_raw = ext_lower.get(cand)
                if cand_raw:
                    ok, _ = validate_delta_payload(fname, cand_raw)
                    if ok:
                        payload = cand_raw
                    break
        out[fname] = payload if payload is not None else empty_wesys

    if include_pesdb:
        for orig_path, raw in extracted.items():
            if orig_path.lower().startswith("common/etc/pesdb/"):
                out[orig_path] = raw
    return out


def _cmd_liveupdate(args: argparse.Namespace) -> int:
    src = Path(args.source) if args.source else None
    ddir = Path(args.delta_dir) if args.delta_dir else None
    out_path = Path(args.out)
    files = build_liveupdate_files(
        src,
        args.version,
        delta_dir=ddir,
        include_pesdb=args.include_pesdb,
    )
    size = write_cpk(out_path, files)
    verified = read_cpk(out_path)
    print(f"Built LiveUpdate CPK: {out_path} ({size:,} bytes, {len(verified)} files, v{args.version})")
    if args.register_dir:
        store = DlcStore(args.register_dir)
        ok, msg = store.save_liveupdate(
            out_path.name,
            out_path.read_bytes(),
            dlc_version=args.version,
            enabled=True,
        )
        print(f"Register DlcStore ({args.register_dir}): ok={ok} -> {msg}")
        return 0 if ok else 1
    return 0


def _cmd_dpfilelist(args: argparse.Namespace) -> int:
    entries: list[tuple[str, int, int]] = []
    dp_ver = 100
    exe_ver = 10200
    for name in args.cpks:
        low = name.lower()
        if "dt80_100" in low:
            entries.append((name, 100, 10200))
        elif "dt80_200" in low:
            entries.append((name, 200, 10300))
        elif "dt80_300" in low:
            entries.append((name, 300, 10400))
        elif "dt80_400" in low:
            entries.append((name, 400, 10500))
        else:
            entries.append((name, dp_ver, exe_ver))
            dp_ver = min(400, dp_ver + 100)
            exe_ver = min(10500, exe_ver + 100)
    data = build_dpfilelist(entries)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"Wrote {out} ({len(data)} bytes, {len(entries)} CPKs)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="PES 2018 LiveUpdate CPK & DpFileList.bin builder")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_lu = sub.add_parser("liveupdate", help="Build a LiveUpdate CPK (LIVE00000000) within v123 delta caps")
    p_lu.add_argument("--source", default="", help="Optional source DB CPK (only used with --include-pesdb or small deltas)")
    p_lu.add_argument("--delta-dir", default="", help="Optional folder containing LiveUpdate delta .bin files")
    p_lu.add_argument("--out", required=True, help="Output LiveUpdate CPK path")
    p_lu.add_argument("--version", type=int, default=100, help="Integer LiveUpdate version (e.g. 100)")
    p_lu.add_argument("--include-pesdb", action="store_true", help="Also bundle common/etc/pesdb/* from --source")
    p_lu.add_argument("--register-dir", default="", help="Register built CPK in server dlc/ directory")
    p_lu.set_defaults(func=_cmd_liveupdate)

    p_dp = sub.add_parser("dpfilelist", help="Generate a 3,080-byte PES 2018 DpFileList.bin")
    p_dp.add_argument("--out", required=True, help="Output DpFileList.bin path")
    p_dp.add_argument("cpks", nargs="+", help="Ordered list of CPK filenames in download/")
    p_dp.set_defaults(func=_cmd_dpfilelist)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
