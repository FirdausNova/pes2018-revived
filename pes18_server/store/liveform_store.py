"""JSON-backed LiveUpdate Weekly Condition (A-E Form) store alongside DlcStore."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .dlc_store import DlcStore
from ..liveupdate_delta import (
    CODE_TO_CONDITION,
    MAX_PLAYER_WEEKLY,
    MAX_TEAM_WEEKLY,
    build_weekly_liveupdate_cpk_bytes,
    normalize_condition,
    simulate_weekly_forms,
)
from ..myclub_store.recruit_catalog import (
    get_active_recruit_players,
    get_player_summary,
    get_team_name,
)


class LiveFormStore:
    """Persists player & club LiveUpdate weekly condition ratings (A..E) in dlc/weekly_forms.json."""

    def __init__(self, dlc_dir: str | Path = "dlc") -> None:
        self.dlc_dir = Path(dlc_dir)
        self.path = self.dlc_dir / "weekly_forms.json"

    def load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"players": {}, "teams": {}, "updated_at": 0}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {
                    "players": {str(k): str(v).upper() for k, v in (raw.get("players") or {}).items()},
                    "teams": {str(k): str(v).upper() for k, v in (raw.get("teams") or {}).items()},
                    "updated_at": int(raw.get("updated_at") or 0),
                }
        except Exception:
            pass
        return {"players": {}, "teams": {}, "updated_at": 0}

    def _save(self, data: dict[str, Any]) -> None:
        self.dlc_dir.mkdir(parents=True, exist_ok=True)
        data["updated_at"] = int(time.time())
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def set_player_form(self, player_id: int, condition: str | int) -> tuple[bool, str]:
        pid = int(player_id)
        if pid <= 0:
            return False, "player_id must be > 0"
        try:
            letter, _ = normalize_condition(condition)
        except ValueError as exc:
            return False, str(exc)
        data = self.load()
        if str(pid) not in data["players"] and len(data["players"]) >= MAX_PLAYER_WEEKLY:
            return False, f"PlayerWeekly cap ({MAX_PLAYER_WEEKLY}) reached"
        data["players"][str(pid)] = letter
        self._save(data)
        p = get_player_summary(pid)
        return True, f"Set {p['name']} (#{pid}) Live Form -> {letter}"

    def remove_player_form(self, player_id: int) -> bool:
        data = self.load()
        removed = data["players"].pop(str(int(player_id)), None) is not None
        if removed:
            self._save(data)
        return removed

    def set_club_form(self, team_id: int, condition: str | int, *, include_players: bool = True) -> tuple[bool, str]:
        tid = int(team_id)
        if tid <= 0:
            return False, "team_id must be > 0"
        try:
            letter, _ = normalize_condition(condition)
        except ValueError as exc:
            return False, str(exc)
        data = self.load()
        if str(tid) not in data["teams"] and len(data["teams"]) >= MAX_TEAM_WEEKLY:
            return False, f"TeamWeekly cap ({MAX_TEAM_WEEKLY}) reached"
        data["teams"][str(tid)] = letter
        count = 0
        if include_players:
            for p in get_active_recruit_players():
                if int(p.team_id) == tid and not p.is_legend:
                    pid_s = str(int(p.gameplayer_id))
                    if pid_s in data["players"] or len(data["players"]) < MAX_PLAYER_WEEKLY:
                        data["players"][pid_s] = letter
                        count += 1
        self._save(data)
        tname = get_team_name(tid)
        return True, f"Set {tname} (#{tid}) & {count} players Live Form -> {letter}"

    def simulate(
        self,
        *,
        limit: int = 200,
        seed: int | None = None,
        full_random: bool = False,
    ) -> tuple[bool, str]:
        pool = [
            {"player_id": p.gameplayer_id, "ovr": p.ovr, "team_id": p.team_id, "is_legend": p.is_legend}
            for p in get_active_recruit_players()
        ]
        p_codes, t_codes = simulate_weekly_forms(pool, limit=limit, seed=seed, full_random=full_random)
        data = {
            "players": {str(pid): CODE_TO_CONDITION[c] for pid, c in p_codes.items()},
            "teams": {str(tid): CODE_TO_CONDITION[c] for tid, c in t_codes.items()},
        }
        self._save(data)
        return True, f"Simulated weekly A-E condition for {len(p_codes)} players across {len(t_codes)} clubs"

    def restore(self, snapshot: dict[str, Any]) -> None:
        """Atomically restore a previously loaded weekly_forms snapshot (used on rollback)."""
        self._save(
            {
                "players": dict(snapshot.get("players") or {}),
                "teams": dict(snapshot.get("teams") or {}),
            }
        )

    def clear(self) -> None:
        self._save({"players": {}, "teams": {}})

    def summary(self) -> dict[str, Any]:
        data = self.load()
        counts = {k: 0 for k in ("A", "B", "C", "D", "E")}
        rows: list[dict[str, Any]] = []
        for pid_s, letter in data["players"].items():
            if letter in counts:
                counts[letter] += 1
            pid = int(pid_s)
            p = get_player_summary(pid)
            rows.append(
                {
                    "player_id": pid,
                    "name": p["name"],
                    "ovr": int(p["ovr"]),
                    "team_name": p["team_name"],
                    "condition": letter,
                }
            )
        order = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4}
        rows.sort(key=lambda r: (order.get(r["condition"], 9), -r["ovr"], r["player_id"]))
        return {
            "counts": counts,
            "player_count": len(rows),
            "team_count": len(data["teams"]),
            "players": rows,
            "teams": data["teams"],
            "updated_at": data["updated_at"],
        }

    def publish_liveupdate(self, dlc_store: DlcStore, *, version: int | None = None) -> tuple[bool, str, dict[str, Any]]:
        data = self.load()
        p_codes: dict[int, int] = {}
        for pid_s, letter in data["players"].items():
            try:
                _, code = normalize_condition(letter)
                p_codes[int(pid_s)] = code
            except ValueError:
                continue
        t_codes: dict[int, int] = {}
        for tid_s, letter in data["teams"].items():
            try:
                _, code = normalize_condition(letter)
                t_codes[int(tid_s)] = code
            except ValueError:
                continue
        cur_meta = dlc_store.get_liveupdate_meta()
        ver = int(version) if version and int(version) > 0 else (int(cur_meta["dlc_version"]) + 1 if cur_meta else 100)
        cpk_bytes = build_weekly_liveupdate_cpk_bytes(p_codes, t_codes, version_int=ver)
        ok, msg = dlc_store.save_liveupdate("LIVE00000000.cpk", cpk_bytes, dlc_version=ver, enabled=True)
        meta = dlc_store.get_liveupdate_meta() or {}
        if ok:
            msg = (
                f"Published LIVE00000000.cpk v{ver} "
                f"({len(p_codes)} players, {len(t_codes)} clubs, {len(cpk_bytes):,} bytes)"
            )
        return ok, msg, meta
