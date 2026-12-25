"""Public read-only payload builders for /api/web/v1/{status,launcher,modes,changelog}."""

from __future__ import annotations

import datetime
import json
import time
from pathlib import Path
from typing import Any


def iso_utc(ts: int | None) -> str | None:
    if ts is None or int(ts) <= 0:
        return None
    return datetime.datetime.fromtimestamp(int(ts), tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _count_unique_online_players(tcp_server: Any | None) -> int:
    if tcp_server is None:
        return 0
    seen: set[tuple[str, Any]] = set()
    for s in tcp_server.list_active_sessions():
        if s.get("current_pid"):
            seen.add(("pid", int(s["current_pid"])))
        elif s.get("username"):
            seen.add(("user", str(s["username"])))
        else:
            seen.add(("peer", str(s.get("peer") or "")))
    return len(seen)


def build_status_payload(cfg: Any, db: Any, dlc_store: Any, tcp_server: Any | None) -> dict[str, Any]:
    livedata = dlc_store.active_livedata_version_str() if dlc_store is not None else str(cfg.livedata_version)
    if livedata == "0.00" and str(cfg.livedata_version) != "0.00":
        livedata = str(cfg.livedata_version)
    rooms = list(getattr(db, "rooms", {}).values())
    coop_rooms = list(getattr(db, "coop_rooms", {}).values())
    active_lobbies = sum(1 for rm in rooms if not rm.is_quick_match) + len(coop_rooms)
    live_matches = (
        sum(1 for rm in rooms if rm.state != "WAITING" and not rm.verdict_pushed)
        + sum(1 for crm in coop_rooms if crm.is_game == "YES" and not crm.verdict_pushed)
    )
    maint_warn = int(getattr(cfg, "maintenance_warn", 0) or 0)
    return {
        "ok": True,
        "status": "maintenance" if maint_warn > 0 else "online",
        "checked_at": iso_utc(int(time.time())),
        "maintenance": {
            "active": maint_warn > 0,
            "warn_level": maint_warn,
            "time_text": str(getattr(cfg, "maintenance_time", "") or ""),
        },
        "versions": {
            "game": str(cfg.version),
            "patch": str(cfg.patch_version),
            "dlc": str(cfg.dlc_version),
            "livedata": livedata,
        },
        "counts": {
            "online_players": _count_unique_online_players(tcp_server),
            "active_lobbies": active_lobbies,
            "live_matches": live_matches,
        },
        "ports": {
            "gate_tcp": int(cfg.gate_tcp_port),
            "stun_udp": int(cfg.stun_udp_port),
            "gamerelay_udp": int(cfg.gamerelay_udp_port),
        },
    }


def load_launcher_release(cfg: Any, dlc_store: Any) -> dict[str, Any] | None:
    custom = str(getattr(cfg, "launcher_version_path", "") or "").strip()
    path = Path(custom) if custom else (Path(dlc_store.dlc_dir) / "launcher_version.json")
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    min_ver = str(raw.get("minimum_version") or "").strip()
    lat_ver = str(raw.get("latest_version") or "").strip()
    if not min_ver or not lat_ver:
        return None
    changelog_raw = raw.get("changelog")
    changelog = [str(item) for item in changelog_raw if str(item).strip()] if isinstance(changelog_raw, list) else []
    return {
        "minimum_version": min_ver,
        "latest_version": lat_ver,
        "download_url": str(raw.get("download_url") or ""),
        "size": max(0, int(raw.get("size") or 0)),
        "sha256": str(raw.get("sha256") or ""),
        "signature": str(raw.get("signature") or ""),
        "changelog": changelog,
    }


def build_launcher_payload(cfg: Any, dlc_store: Any) -> dict[str, Any] | None:
    release = load_launcher_release(cfg, dlc_store)
    if release is None:
        return None
    manifest = dlc_store.get_patch_manifest() if dlc_store is not None else None
    pkg_count = len(manifest.get("files", [])) if isinstance(manifest, dict) else 0
    return {
        "ok": True,
        "release": release,
        "patch_catalog": {"available": manifest is not None, "package_count": pkg_count},
    }


def build_modes_payload(cfg: Any, db: Any) -> dict[str, Any]:
    lobby_types = {int(lb.lobby_id): str(lb.lobby_type or "FREE").upper() for lb in getattr(cfg, "lobbies", [])}
    c = {
        "friendly_rooms": 0, "friendly_matches": 0,
        "qm_queued": 0, "qm_matches": 0,
        "div_queued": 0, "div_matches": 0,
        "coop_rooms": 0, "coop_matches": 0,
        "myclub_rooms": 0, "myclub_matches": 0,
        "tp_rooms": 0, "tp_matches": 0,
    }
    for rm in getattr(db, "rooms", {}).values():
        in_match = int(rm.state != "WAITING" and not rm.verdict_pushed)
        if rm.is_quick_match:
            mt = str(rm.matching_type or "").upper()
            key = "myclub_matches" if "MYCLUB" in mt else ("div_matches" if ("DIVISION" in mt or "RANK" in mt) else "qm_matches")
            c[key] += in_match
            continue
        ltype = lobby_types.get(int(rm.lobby_id), "FREE")
        prefix = "tp" if (rm.is_multi_lobby or ltype == "MULTI") else ("myclub" if ltype == "MYCLUB" else "friendly")
        c[f"{prefix}_rooms"] += 1
        c[f"{prefix}_matches"] += in_match

    for qkey, qlist in getattr(db, "matching_queues", {}).items():
        ku = str(qkey or "").upper()
        if "MYCLUB" not in ku:
            c["div_queued" if ("DIVISION" in ku or "RANK" in ku) else "qm_queued"] += len(qlist)

    for crm in getattr(db, "coop_rooms", {}).values():
        prefix = "myclub" if crm.is_myclub_mode else "coop"
        c[f"{prefix}_rooms"] += 1
        c[f"{prefix}_matches"] += int(crm.is_game == "YES" and not crm.verdict_pushed)

    comp_cnt = len(db.list_competitions(compe_mode=""))
    pesl_cnt = int(db.list_pesleague_competitions(0, mode="PESLEAGUE")[0])
    return {
        "ok": True,
        "modes": [
            {"id": "friendly-match-lobby", "name": "Friendly Match Lobby", "status": "live", "active_rooms": c["friendly_rooms"], "active_matches": c["friendly_matches"]},
            {"id": "quick-match", "name": "Quick Match", "status": "live", "queued_players": c["qm_queued"], "active_matches": c["qm_matches"]},
            {"id": "online-divisions", "name": "Online Divisions", "status": "live", "queued_players": c["div_queued"], "active_matches": c["div_matches"]},
            {"id": "online-competition", "name": "Online Competition", "status": "live", "active_competitions": comp_cnt},
            {"id": "pes-league", "name": "PES LEAGUE", "status": "live", "active_competitions": pesl_cnt},
            {"id": "online-co-op", "name": "Online Co-op", "status": "live", "active_rooms": c["coop_rooms"], "active_matches": c["coop_matches"]},
            {"id": "myclub", "name": "myClub", "status": "live", "active_rooms": c["myclub_rooms"], "active_matches": c["myclub_matches"]},
            {"id": "team-play-lobby", "name": "Team Play Lobby", "status": "live", "active_rooms": c["tp_rooms"], "active_matches": c["tp_matches"]},
        ],
    }


def _load_static_changelog_items(dlc_store: Any) -> list[dict[str, Any]]:
    path = Path(dlc_store.dlc_dir) / "changelog.json"
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    raw_items = raw.get("items") if isinstance(raw, dict) else raw
    if not isinstance(raw_items, list):
        return []
    items: list[dict[str, Any]] = []
    for idx, entry in enumerate(raw_items):
        if not isinstance(entry, dict):
            continue
        entries_raw = entry.get("entries")
        lines = [str(x) for x in entries_raw if str(x).strip()] if isinstance(entries_raw, list) else []
        pub = entry.get("published_at")
        pub_val = iso_utc(int(pub)) if isinstance(pub, int) else (str(pub) if isinstance(pub, str) and pub else None)
        items.append(
            {
                "id": str(entry.get("id") or f"item-{idx + 1}"),
                "component": str(entry.get("component") or "server"),
                "version": str(entry.get("version") or ""),
                "published_at": pub_val,
                "entries": lines,
            }
        )
    return items


def build_changelog_payload(cfg: Any, db: Any, dlc_store: Any, *, limit: int = 20) -> dict[str, Any]:
    items = _load_static_changelog_items(dlc_store)
    seen_ids = {item["id"] for item in items}
    rel = load_launcher_release(cfg, dlc_store)
    if rel and rel["changelog"]:
        lid = f"launcher-{rel['latest_version']}"
        if lid not in seen_ids:
            items.append(
                {
                    "id": lid,
                    "component": "launcher",
                    "version": rel["latest_version"],
                    "published_at": None,
                    "entries": rel["changelog"],
                }
            )
    ann_rows = db.list_announcements(enabled_only=True)[:limit]
    announcements = [
        {
            "id": f"info-{int(r['announce_id'])}",
            "title": str(r["title"]),
            "body": str(r["body_text"]),
            "published_at": iso_utc(int(r["published_at"])),
        }
        for r in ann_rows
    ]
    return {"ok": True, "items": items[:limit], "announcements": announcements}
