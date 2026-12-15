"""Universal PES 2018 Revived License / DLC Patch Installer & Sync Tool.

Syncs custom/license CPK packs and generates a compatible 3,080-byte DpFileList.bin
without modifying PES2018.exe. Always backs up the original DpFileList.bin first.

Examples:
  # Install/sync patch from another local PES 2018 download folder (e.g. P1 -> P2):
  python tools/install_patch.py install --target "D:\\PES2018-Player2" --from-dir "E:\\Pro Evolution Soccer 2018\\download"

  # Same-drive zero-extra-space install via NTFS hardlinks:
  python tools/install_patch.py install --target "E:\\PES2018-Player2" --from-dir "E:\\Pro Evolution Soccer 2018\\download" --hardlink

  # Build a patch_manifest.json for HTTP distribution:
  python tools/install_patch.py make-manifest --download-dir "E:\\Pro Evolution Soccer 2018\\download" --out dlc/patch_manifest.json

  # Sync from an HTTP server hosting patch_manifest.json + CPKs:
  python tools/install_patch.py install --target "D:\\PES2018-Player2" --from-server "http://192.168.18.10/dlc"

  # Restore vanilla DP4 DpFileList.bin:
  python tools/install_patch.py uninstall --target "D:\\PES2018-Player2"
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pes18_server.cpk import build_dpfilelist, parse_dpfilelist

BASE_DP_PREFIX = "dt80_"
BACKUP_NAME = "DpFileList.bin.orig_dp4"
CHUNK_BYTES = 4 * 1024 * 1024


def _file_md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(CHUNK_BYTES)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _resolve_download_dir(target: Path) -> Path:
    if (target / "download").is_dir():
        return target / "download"
    if target.name.lower() == "download" and target.is_dir():
        return target
    dl = target / "download"
    dl.mkdir(parents=True, exist_ok=True)
    return dl


def _backup_dpfilelist(dl_dir: Path) -> None:
    cur = dl_dir / "DpFileList.bin"
    bak = dl_dir / BACKUP_NAME
    if cur.is_file() and not bak.is_file():
        shutil.copy2(cur, bak)
        print(f"Backed up original DpFileList.bin -> {bak}")


def _read_existing_base_dps(dl_dir: Path) -> list[tuple[str, int, int]]:
    base_slots: list[tuple[str, int, int]] = []
    known = (
        ("dt80_100E_x64.cpk", 100, 10200),
        ("dt80_200E_x64.cpk", 200, 10300),
        ("dt80_300E_x64.cpk", 300, 10400),
        ("dt80_400E_x64.cpk", 400, 10500),
    )
    for name, dp_ver, exe_ver in known:
        if (dl_dir / name).is_file():
            base_slots.append((name, dp_ver, exe_ver))
    return base_slots


def _list_patch_entries_from_dir(src_dir: Path) -> list[tuple[str, int, int]]:
    dp_path = src_dir / "DpFileList.bin"
    if dp_path.is_file():
        parsed = parse_dpfilelist(dp_path.read_bytes())
        return [
            (name, dp_ver, exe_ver)
            for name, dp_ver, exe_ver, enabled in parsed
            if enabled and not name.lower().startswith(BASE_DP_PREFIX) and (src_dir / name).is_file()
        ]
    out: list[tuple[str, int, int]] = []
    for p in sorted(src_dir.glob("*.cpk")):
        if not p.name.lower().startswith(BASE_DP_PREFIX):
            out.append((p.name, 400, 10500))
    return out


def install_from_dir(target_dir: Path, src_dir: Path, hardlink: bool = False) -> int:
    dl_dir = _resolve_download_dir(target_dir)
    _backup_dpfilelist(dl_dir)
    patch_entries = _list_patch_entries_from_dir(src_dir)
    if not patch_entries:
        raise ValueError(f"No patch CPKs found in {src_dir}")

    for name, _dp_ver, _exe_ver in patch_entries:
        src = src_dir / name
        dst = dl_dir / name
        if dst.is_file() and dst.stat().st_size == src.stat().st_size:
            print(f"  [skip] {name} (already up to date, {src.stat().st_size:,} bytes)")
            continue
        if dst.exists():
            dst.unlink()
        if hardlink:
            try:
                os.link(src, dst)
                print(f"  [link] {name} ({src.stat().st_size:,} bytes)")
                continue
            except OSError:
                pass
        shutil.copy2(src, dst)
        print(f"  [copy] {name} ({src.stat().st_size:,} bytes)")

    final_entries = _read_existing_base_dps(dl_dir) + patch_entries
    (dl_dir / "DpFileList.bin").write_bytes(build_dpfilelist(final_entries))
    print(f"Installed {len(patch_entries)} patch CPKs -> {dl_dir / 'DpFileList.bin'} ({len(final_entries)} total)")
    return len(patch_entries)


def make_manifest(download_dir: Path, out_path: Path) -> dict[str, Any]:
    entries = _list_patch_entries_from_dir(download_dir)
    files: list[dict[str, Any]] = []
    for name, dp_ver, exe_ver in entries:
        fp = download_dir / name
        files.append(
            {
                "name": name,
                "size": fp.stat().st_size,
                "md5": _file_md5(fp),
                "dp_ver": dp_ver,
                "exe_ver": exe_ver,
            }
        )
    manifest = {"format": 1, "files": files}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def install_from_server(target_dir: Path, base_url: str, manifest_name: str = "patch_manifest.json") -> int:
    dl_dir = _resolve_download_dir(target_dir)
    _backup_dpfilelist(dl_dir)
    base = base_url.rstrip("/")
    with urllib.request.urlopen(f"{base}/{manifest_name}", timeout=30) as resp:
        manifest = json.loads(resp.read().decode("utf-8"))
    files = manifest.get("files") or []
    patch_entries: list[tuple[str, int, int]] = []
    for item in files:
        name = Path(str(item["name"])).name
        expected_size = int(item["size"])
        expected_md5 = str(item.get("md5", "")).lower()
        dst = dl_dir / name
        if dst.is_file() and dst.stat().st_size == expected_size:
            if not expected_md5 or _file_md5(dst) == expected_md5:
                print(f"  [skip] {name} (verified)")
                patch_entries.append((name, int(item.get("dp_ver", 400)), int(item.get("exe_ver", 10500))))
                continue
        tmp = dst.with_suffix(dst.suffix + ".part")
        print(f"  [http] downloading {name} ({expected_size:,} bytes)...")
        with urllib.request.urlopen(f"{base}/{name}", timeout=120) as resp, open(tmp, "wb") as wf:
            shutil.copyfileobj(resp, wf, length=CHUNK_BYTES)
        if expected_md5 and _file_md5(tmp) != expected_md5:
            tmp.unlink(missing_ok=True)
            raise ValueError(f"MD5 mismatch for downloaded {name}")
        os.replace(tmp, dst)
        patch_entries.append((name, int(item.get("dp_ver", 400)), int(item.get("exe_ver", 10500))))

    final_entries = _read_existing_base_dps(dl_dir) + patch_entries
    (dl_dir / "DpFileList.bin").write_bytes(build_dpfilelist(final_entries))
    print(f"Synced {len(patch_entries)} patch CPKs from {base} -> {dl_dir / 'DpFileList.bin'}")
    return len(patch_entries)


def uninstall_patch(target_dir: Path) -> bool:
    dl_dir = _resolve_download_dir(target_dir)
    bak = dl_dir / BACKUP_NAME
    if not bak.is_file():
        print(f"No backup found at {bak}")
        return False
    shutil.copy2(bak, dl_dir / "DpFileList.bin")
    print(f"Restored original DpFileList.bin from {bak}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="PES 2018 Revived License/DLC Patch Installer")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_in = sub.add_parser("install", help="Install or sync patch CPKs into a PES 2018 folder")
    p_in.add_argument("--target", required=True, help="PES 2018 game folder (or its download/ subfolder)")
    p_in.add_argument("--from-dir", default="", help="Local source download/ folder containing patch CPKs")
    p_in.add_argument("--from-server", default="", help="HTTP base URL hosting patch_manifest.json + CPKs")
    p_in.add_argument("--hardlink", action="store_true", help="Use NTFS hardlinks on same drive (0 extra space)")

    p_mf = sub.add_parser("make-manifest", help="Generate patch_manifest.json for HTTP sync")
    p_mf.add_argument("--download-dir", required=True, help="Source download/ folder")
    p_mf.add_argument("--out", required=True, help="Output patch_manifest.json path")

    p_un = sub.add_parser("uninstall", help="Restore original DpFileList.bin backup")
    p_un.add_argument("--target", required=True, help="PES 2018 game folder")

    args = parser.parse_args()
    if args.cmd == "install":
        if args.from_dir:
            install_from_dir(Path(args.target), Path(args.from_dir), hardlink=args.hardlink)
            return 0
        if args.from_server:
            install_from_server(Path(args.target), args.from_server)
            return 0
        parser.error("Specify either --from-dir or --from-server")
    if args.cmd == "make-manifest":
        mf = make_manifest(Path(args.download_dir), Path(args.out))
        print(f"Wrote {args.out} ({len(mf['files'])} patch CPKs)")
        return 0
    if args.cmd == "uninstall":
        return 0 if uninstall_patch(Path(args.target)) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
