"""Automatic weekly LiveUpdate scheduler (every Thursday 08:00 UTC / 15:00 WIB).

Reuses LiveFormStore.simulate(full_random=True, limit=MAX_PLAYER_WEEKLY) and
LiveFormStore.publish_liveupdate(dlc_store) off the event loop via asyncio.to_thread.
Persists state atomically in dlc/weekly_auto.json so a missed Thursday slot while
the server was offline runs exactly once upon restart, and failures preserve the
existing LIVE00000000.cpk and weekly_forms.json untouched.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .store.dlc_store import DlcStore
from .store.liveform_store import LiveFormStore
from .liveupdate_delta import MAX_PLAYER_WEEKLY

log = logging.getLogger("pes18.weekly_auto")

WEEKLY_WEEKDAY = 3  # Thursday (Mon=0 .. Sun=6)
WEEKLY_HOUR_UTC = 8
WEEKLY_MINUTE_UTC = 0
SECONDS_PER_WEEK = 7 * 86400
TZ_UTC = datetime.timezone.utc
TZ_WIB = datetime.timezone(datetime.timedelta(hours=7))


def latest_weekly_slot_utc(now_ts: float) -> int:
    """Return the UTC Unix timestamp of the most recent Thursday 08:00 UTC <= now_ts."""
    dt = datetime.datetime.fromtimestamp(float(now_ts), tz=TZ_UTC)
    days_since_thu = (dt.weekday() - WEEKLY_WEEKDAY) % 7
    candidate = (dt - datetime.timedelta(days=days_since_thu)).replace(
        hour=WEEKLY_HOUR_UTC, minute=WEEKLY_MINUTE_UTC, second=0, microsecond=0
    )
    if dt < candidate:
        candidate -= datetime.timedelta(days=7)
    return int(candidate.timestamp())


def next_weekly_slot_utc(now_ts: float) -> int:
    """Return the UTC Unix timestamp of the next upcoming Thursday 08:00 UTC > now_ts."""
    return latest_weekly_slot_utc(now_ts) + SECONDS_PER_WEEK


def format_utc_wib(ts: int) -> tuple[str, str]:
    """Format a Unix timestamp into (UTC string, WIB string)."""
    if int(ts or 0) <= 0:
        return "", ""
    dt_utc = datetime.datetime.fromtimestamp(int(ts), tz=TZ_UTC)
    dt_wib = dt_utc.astimezone(TZ_WIB)
    return dt_utc.strftime("%Y-%m-%d %H:%M UTC"), dt_wib.strftime("%Y-%m-%d %H.%M WIB")


class WeeklyLiveUpdateScheduler:
    """Non-blocking automatic Thursday 08:00 UTC LiveUpdate scheduler with catch-up."""

    def __init__(
        self,
        liveform_store: LiveFormStore,
        dlc_store: DlcStore,
        *,
        clock: Callable[[], float] | None = None,
        poll_interval_sec: float = 60.0,
    ) -> None:
        self.liveform_store = liveform_store
        self.dlc_store = dlc_store
        self.state_path: Path = self.dlc_store.dlc_dir / "weekly_auto.json"
        self._clock: Callable[[], float] = clock or time.time
        self.poll_interval_sec = max(1.0, float(poll_interval_sec))
        self._state_lock = threading.Lock()
        self._run_lock: asyncio.Lock | None = None
        self._stop_event: asyncio.Event | None = None
        self._task: asyncio.Task[None] | None = None

    def _get_run_lock(self) -> asyncio.Lock:
        if self._run_lock is None:
            self._run_lock = asyncio.Lock()
        return self._run_lock

    def _default_state(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "enabled_at": 0,
            "last_published_at": 0,
            "last_slot_ts": 0,
            "last_version": 0,
            "last_error": "",
        }

    def load_state(self) -> dict[str, Any]:
        with self._state_lock:
            return self._load_state_unlocked()

    def _load_state_unlocked(self) -> dict[str, Any]:
        base = self._default_state()
        if not self.state_path.is_file():
            return base
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                base["enabled"] = bool(raw.get("enabled", False))
                base["enabled_at"] = int(raw.get("enabled_at") or 0)
                base["last_published_at"] = int(raw.get("last_published_at") or 0)
                base["last_slot_ts"] = int(raw.get("last_slot_ts") or 0)
                base["last_version"] = int(raw.get("last_version") or 0)
                base["last_error"] = str(raw.get("last_error") or "")
        except Exception:
            pass
        return base

    def _save_state_unlocked(self, state: dict[str, Any]) -> None:
        self.dlc_store.dlc_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, self.state_path)

    def set_enabled(self, enabled: bool) -> dict[str, Any]:
        now = int(self._clock())
        with self._state_lock:
            state = self._load_state_unlocked()
            was_enabled = bool(state["enabled"])
            state["enabled"] = bool(enabled)
            if state["enabled"] and not was_enabled:
                state["enabled_at"] = now
            self._save_state_unlocked(state)
        return self.status()

    def status(self) -> dict[str, Any]:
        now = self._clock()
        state = self.load_state()
        next_ts = next_weekly_slot_utc(now)
        next_utc, next_wib = format_utc_wib(next_ts)
        last_ts = int(state.get("last_published_at") or 0)
        last_utc, last_wib = format_utc_wib(last_ts)
        return {
            **state,
            "next_run_ts": next_ts,
            "next_run_utc": next_utc,
            "next_run_wib": next_wib,
            "last_published_utc": last_utc,
            "last_published_wib": last_wib,
        }

    def is_due(self, now_ts: float | None = None) -> tuple[bool, int]:
        now = self._clock() if now_ts is None else float(now_ts)
        latest_slot = latest_weekly_slot_utc(now)
        state = self.load_state()
        if not state["enabled"]:
            return False, latest_slot
        armed_at = int(state.get("enabled_at") or 0)
        last_pub = int(state.get("last_published_at") or 0)
        last_slot = int(state.get("last_slot_ts") or 0)
        due = latest_slot >= armed_at and last_pub < latest_slot and last_slot < latest_slot
        return due, latest_slot

    def _execute_publish_sync(self, *, slot_ts: int, seed: int | None = None) -> tuple[bool, str, dict[str, Any]]:
        prev_snapshot = self.liveform_store.load()
        try:
            ok_sim, msg_sim = self.liveform_store.simulate(
                limit=MAX_PLAYER_WEEKLY, seed=seed, full_random=True
            )
            if not ok_sim:
                self._rollback_and_record_error(prev_snapshot, msg_sim)
                return False, msg_sim, {}
            ok_pub, msg_pub, meta = self.liveform_store.publish_liveupdate(self.dlc_store, version=None)
            if not ok_pub:
                self._rollback_and_record_error(prev_snapshot, msg_pub)
                return False, msg_pub, {}
        except Exception as exc:
            err = f"Auto weekly LiveUpdate failed: {exc}"
            log.exception(err)
            self._rollback_and_record_error(prev_snapshot, str(exc))
            return False, err, {}

        now = int(self._clock())
        with self._state_lock:
            state = self._load_state_unlocked()
            state["last_published_at"] = now
            state["last_slot_ts"] = max(int(state.get("last_slot_ts") or 0), int(slot_ts))
            state["last_version"] = int(meta.get("dlc_version") or 0)
            state["last_error"] = ""
            self._save_state_unlocked(state)
        log.info("Weekly LiveUpdate published automatically: %s", msg_pub)
        return True, msg_pub, meta

    def _rollback_and_record_error(self, prev_snapshot: dict[str, Any], error_text: str) -> None:
        try:
            self.liveform_store.restore(prev_snapshot)
        except Exception:
            log.exception("Failed to restore weekly_forms.json snapshot after publish error")
        with self._state_lock:
            state = self._load_state_unlocked()
            state["last_error"] = str(error_text)[:300]
            self._save_state_unlocked(state)

    async def check_and_run_due(self, *, seed: int | None = None) -> tuple[bool, str]:
        """Run one automatic randomize+publish if enabled and a Thursday 08:00 UTC slot is due."""
        async with self._get_run_lock():
            due, latest_slot = self.is_due()
            if not due:
                return False, ""
            ok, msg, _meta = await asyncio.to_thread(
                self._execute_publish_sync, slot_ts=latest_slot, seed=seed
            )
            return ok, msg

    async def run_now(self, *, seed: int | None = None) -> tuple[bool, str, dict[str, Any]]:
        """Immediately run full-random simulation and publish off the event loop."""
        async with self._get_run_lock():
            latest_slot = latest_weekly_slot_utc(self._clock())
            return await asyncio.to_thread(
                self._execute_publish_sync, slot_ts=latest_slot, seed=seed
            )

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="pes18-weekly-liveupdate")

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                await self.check_and_run_due()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Unexpected error in weekly LiveUpdate scheduler loop")
            now = self._clock()
            wait_sec = min(self.poll_interval_sec, max(1.0, float(next_weekly_slot_utc(now)) - now))
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=wait_sec)
            except asyncio.TimeoutError:
                pass
