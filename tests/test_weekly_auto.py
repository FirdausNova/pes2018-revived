"""Tests for automatic Thursday 08:00 UTC LiveUpdate weekly form scheduler & admin controls."""

from __future__ import annotations

import asyncio
import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pes18_server.config import ServerConfig
from pes18_server.database import Database
from pes18_server.store.dlc_store import DlcStore, MAX_LIVEUPDATE_BYTES
from pes18_server.httpd.http_server import Pes18HttpServer
from pes18_server.store.liveform_store import LiveFormStore
from pes18_server.liveupdate_delta import (
    MAX_PLAYER_WEEKLY,
    MAX_TEAM_WEEKLY,
    build_weekly_liveupdate_cpk_bytes,
    simulate_weekly_forms,
)
from pes18_server.weekly_scheduler import (
    WeeklyLiveUpdateScheduler,
    format_utc_wib,
    latest_weekly_slot_utc,
    next_weekly_slot_utc,
)


def _utc_ts(year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0) -> float:
    return datetime.datetime(year, month, day, hour, minute, second, tzinfo=datetime.timezone.utc).timestamp()


async def _http_req(
    port: int, method: str, path: str, body: bytes = b"", headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        hdrs = {"Host": f"127.0.0.1:{port}", "Content-Length": str(len(body)), "Connection": "close", **(headers or {})}
        raw_req = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
        writer.write(raw_req.encode("latin1") + body)
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(), timeout=10.0)
    finally:
        writer.close()
        await writer.wait_closed()
    head, _, payload = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin1").split("\r\n")
    status = int(lines[0].split(" ")[1])
    resp_hdrs = {k.strip().lower(): v.strip() for ln in lines[1:] if ":" in ln for k, v in [ln.split(":", 1)]}
    return status, resp_hdrs, payload


class TestWeeklyScheduleAndRandomizer(unittest.TestCase):
    def test_thursday_0800_utc_schedule_and_wib_formatting(self) -> None:
        # 2026-12-31 is Thursday
        thu_prev = int(_utc_ts(2026, 12, 24, 8, 0, 0))
        thu_now = int(_utc_ts(2026, 12, 31, 8, 0, 0))
        thu_next = int(_utc_ts(2027, 1, 7, 8, 0, 0))

        before_slot = _utc_ts(2026, 12, 31, 7, 59, 59)
        self.assertEqual(latest_weekly_slot_utc(before_slot), thu_prev)
        self.assertEqual(next_weekly_slot_utc(before_slot), thu_now)

        exact_slot = _utc_ts(2026, 12, 31, 8, 0, 0)
        self.assertEqual(latest_weekly_slot_utc(exact_slot), thu_now)
        self.assertEqual(next_weekly_slot_utc(exact_slot), thu_next)

        friday = _utc_ts(2027, 1, 1, 12, 30, 0)
        self.assertEqual(latest_weekly_slot_utc(friday), thu_now)
        self.assertEqual(next_weekly_slot_utc(friday), thu_next)

        utc_str, wib_str = format_utc_wib(thu_now)
        self.assertEqual(utc_str, "2026-12-31 08:00 UTC")
        self.assertEqual(wib_str, "2026-12-31 15.00 WIB")

    def test_full_random_uniform_distribution_excludes_legends_and_max_cpk_size(self) -> None:
        pool = [
            {"player_id": i, "ovr": 50 + (i % 45), "team_id": 100 + (i % 650), "is_legend": False}
            for i in range(1, 22001)
        ] + [
            {"player_id": 90000 + j, "ovr": 95, "team_id": 108, "is_legend": True}
            for j in range(1, 301)
        ]
        p1, t1 = simulate_weekly_forms(pool, limit=MAX_PLAYER_WEEKLY, seed=101, full_random=True)
        p2, _t2 = simulate_weekly_forms(pool, limit=MAX_PLAYER_WEEKLY, seed=202, full_random=True)

        self.assertEqual(len(p1), MAX_PLAYER_WEEKLY)
        self.assertEqual(len(t1), MAX_TEAM_WEEKLY)
        # Zero Legends included
        self.assertTrue(all(pid < 90000 for pid in p1))
        # Players chosen are genuinely random across weeks
        self.assertNotEqual(set(p1.keys()), set(p2.keys()))
        # Uniform 20% distribution across 0..4 (E..A)
        counts = {c: 0 for c in range(5)}
        for c in p1.values():
            counts[c] += 1
        for c, n in counts.items():
            share = n / MAX_PLAYER_WEEKLY
            self.assertGreater(share, 0.185, msg=f"code {c} share {share:.4f}")
            self.assertLess(share, 0.215, msg=f"code {c} share {share:.4f}")

        # Max-size CPK must stay well below 32 MB LiveUpdate RAM limit
        cpk_bytes = build_weekly_liveupdate_cpk_bytes(p1, t1, version_int=100)
        self.assertTrue(cpk_bytes.startswith(b"CPK "))
        self.assertLess(len(cpk_bytes), MAX_LIVEUPDATE_BYTES)


class TestWeeklySchedulerFakeClock(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_by_default_scheduled_run_and_offline_catchup_once(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dlc = DlcStore(td)
            lf = LiveFormStore(td)
            now = [_utc_ts(2026, 12, 29, 10, 0, 0)]  # Tuesday before Thu Dec 31 08:00 UTC

            sched = WeeklyLiveUpdateScheduler(lf, dlc, clock=lambda: now[0])
            self.assertFalse(sched.status()["enabled"])

            # Passing Thursday while disabled does nothing
            now[0] = _utc_ts(2026, 12, 31, 8, 5, 0)
            ran, _ = await sched.check_and_run_due(seed=1)
            self.assertFalse(ran)
            self.assertIsNone(dlc.get_liveupdate_meta())

            # Rewind to Tuesday and enable -> waits for upcoming Thursday (does not run Tuesday)
            now[0] = _utc_ts(2026, 12, 29, 10, 0, 0)
            sched.set_enabled(True)
            ran_tue, _ = await sched.check_and_run_due(seed=1)
            self.assertFalse(ran_tue)

            # Server was offline during Thu Dec 31 08:00 UTC, restarts Friday Jan 1 09:00 UTC
            now[0] = _utc_ts(2027, 1, 1, 9, 0, 0)
            restarted = WeeklyLiveUpdateScheduler(lf, dlc, clock=lambda: now[0])
            ran_fri, msg = await restarted.check_and_run_due(seed=11)
            self.assertTrue(ran_fri, msg=msg)
            meta1 = dlc.get_liveupdate_meta()
            self.assertIsNotNone(meta1)
            assert meta1 is not None
            self.assertEqual(meta1["dlc_version"], 100)
            self.assertEqual(restarted.status()["last_published_at"], int(now[0]))

            # Running again Friday or restarting Saturday must NOT republish
            ran_fri_2, _ = await restarted.check_and_run_due(seed=12)
            self.assertFalse(ran_fri_2)
            now[0] = _utc_ts(2027, 1, 2, 12, 0, 0)
            restarted_sat = WeeklyLiveUpdateScheduler(lf, dlc, clock=lambda: now[0])
            ran_sat, _ = await restarted_sat.check_and_run_due(seed=13)
            self.assertFalse(ran_sat)
            self.assertEqual(dlc.get_liveupdate_meta()["dlc_version"], 100)

            # Next Thursday 08:00 UTC -> publishes once & auto-increments version to 101
            now[0] = _utc_ts(2027, 1, 7, 8, 0, 0)
            ran_next, _ = await restarted_sat.check_and_run_due(seed=14)
            self.assertTrue(ran_next)
            self.assertEqual(dlc.get_liveupdate_meta()["dlc_version"], 101)
            ran_next_again, _ = await restarted_sat.check_and_run_due(seed=15)
            self.assertFalse(ran_next_again)

    async def test_failure_keeps_previous_liveupdate_and_forms_intact(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dlc = DlcStore(td)
            lf = LiveFormStore(td)
            lf.set_player_form(7511, "A")
            ok_init, _, _ = lf.publish_liveupdate(dlc, version=105)
            self.assertTrue(ok_init)
            orig_cpk = dlc.read_dlc_file("LIVE00000000.cpk")
            assert orig_cpk is not None

            now = [_utc_ts(2026, 12, 29, 10, 0, 0)]
            sched = WeeklyLiveUpdateScheduler(lf, dlc, clock=lambda: now[0])
            sched.set_enabled(True)
            now[0] = _utc_ts(2026, 12, 31, 8, 1, 0)

            with patch.object(dlc, "save_liveupdate", side_effect=OSError("disk full")):
                ok, err = await sched.check_and_run_due(seed=99)
            self.assertFalse(ok)
            self.assertIn("disk full", err)

            # Old LiveUpdate CPK, version, and manual weekly_forms.json remain intact
            self.assertEqual(dlc.get_liveupdate_meta()["dlc_version"], 105)
            self.assertEqual(dlc.read_dlc_file("LIVE00000000.cpk"), orig_cpk)
            self.assertEqual(lf.load()["players"], {"7511": "A"})
            st = sched.status()
            self.assertEqual(st["last_published_at"], 0)
            self.assertIn("disk full", st["last_error"])


class TestWeeklyAutoAdminHttp(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.db = Database(root / "weekly_http.db")
        self.cfg = ServerConfig(
            bind_host="127.0.0.1",
            public_host="127.0.0.1",
            http_port=0,
            dlc_dir=str(root / "dlc"),
            admin_token="",
            admin_localhost_only=True,
        )
        self.dlc = DlcStore(root / "dlc")
        self.http = Pes18HttpServer(self.cfg, self.db, tcp_server=None, dlc_store=self.dlc)
        await self.http.start()

    async def asyncTearDown(self) -> None:
        await self.http.weekly_scheduler.stop()
        await self.http.stop()
        self.db.close()
        self._tmp.cleanup()

    async def test_admin_ui_toggle_run_now_and_origin_protection(self) -> None:
        port = self.http.bound_port

        # 1. Admin HTML shows auto-weekly panel (disabled by default, UTC + WIB, confirmation)
        st, _, raw = await _http_req(port, "GET", "/admin")
        self.assertEqual(st, 200)
        page = raw.decode("utf-8")
        self.assertIn("LiveUpdate Mingguan Otomatis", page)
        self.assertIn("NONAKTIF", page)
        self.assertIn("08:00 UTC", page)
        self.assertIn("15.00 WIB", page)
        self.assertIn("Acak sekarang", page)
        self.assertIn("MENIMPA", page)

        # 2. Cross-origin POST rejected 403
        for route in ("/admin/liveform/auto/toggle", "/admin/liveform/auto/run_now"):
            st_bad, _, _ = await _http_req(
                port,
                "POST",
                route,
                b"enabled=1",
                headers={"Origin": "https://evil.example", "Content-Type": "application/x-www-form-urlencoded"},
            )
            self.assertEqual(st_bad, 403)

        # 3. Same-origin toggle enables scheduler
        st_en, hdrs_en, _ = await _http_req(
            port,
            "POST",
            "/admin/liveform/auto/toggle",
            b"enabled=1",
            headers={"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st_en, 303)
        self.assertIn("msg=", hdrs_en.get("location", ""))
        self.assertTrue(self.http.weekly_scheduler.status()["enabled"])

        # 4. Same-origin "Acak sekarang" publishes asynchronously & increments version
        st_run, hdrs_run, _ = await _http_req(
            port,
            "POST",
            "/admin/liveform/auto/run_now",
            b"",
            headers={"Origin": f"http://127.0.0.1:{port}"},
        )
        self.assertEqual(st_run, 303)
        self.assertIn("msg=", hdrs_run.get("location", ""))
        meta = self.dlc.get_liveupdate_meta()
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta["dlc_version"], 100)
        self.assertGreater(self.http.weekly_scheduler.status()["last_published_at"], 0)


if __name__ == "__main__":
    unittest.main()
