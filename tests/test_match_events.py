"""Tests for match goal telemetry, minute estimation, SQLite migration, and /api/web/v1/results."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pes18_server.config import ServerConfig
from pes18_server.database import Database
from pes18_server.handlers import CommandDispatcher
from pes18_server.handlers.session import ClientSession
from pes18_server.match_events import (
    build_persisted_goal_events,
    estimate_goal_minute,
    record_room_goal,
    record_room_phase,
    resolve_footballer_name,
)
from pes18_server.models import RoomRecord
from pes18_server.msgpack_codec import packb
from pes18_server.webapi.web_api_feeds import build_results_payload


def _fake_player_summary(gameplayer_id: int) -> dict[str, object]:
    known = {
        8944: "K. BENZEMA",
        39777: "K. NAVAS",
        4522: "C. RONALDO",
        7511: "L. MESSI",
    }
    name = known.get(int(gameplayer_id), f"Player #{int(gameplayer_id)}")
    return {"id": int(gameplayer_id), "name": name}


class TestMatchEventsUnit(unittest.TestCase):
    def test_estimate_minute_matches_live_telemetry_and_clamps_halves(self) -> None:
        # Verified live 5-min match anchors: 1ST=240, 1ST_15MIN=3913
        live_phases = {"1ST": 240, "1ST_15MIN": 3913}
        self.assertEqual(estimate_goal_minute(1646, live_phases, gametime=5), 6)
        self.assertEqual(estimate_goal_minute(3006, live_phases, gametime=5), 11)

        # Full match with 1st/2nd half + ET1/ET2 and stoppage time in every half
        full_phases = {
            "1ST": 240,
            "1ST_15MIN": 3240,
            "1ST_30MIN": 6240,
            "BREAK1": 9840,     # 45+3' (18 mins after 1ST_30MIN at 200 ticks/min)
            "2ND": 10200,
            "2ND_15MIN": 13200,
            "2ND_30MIN": 16200,
            "BREAK2": 20000,    # 90+4'
            "EX1ST": 20400,
            "BREAK3": 23800,    # 105+2'
            "EX2ND": 24200,
            "BREAK4": 27600,    # 120+2'
            "PK": 28000,
        }
        self.assertEqual(estimate_goal_minute(240, full_phases, gametime=5), 1)
        self.assertEqual(estimate_goal_minute(7840, full_phases, gametime=5), 38)
        self.assertEqual(estimate_goal_minute(9640, full_phases, gametime=5), 45)    # 45+2' -> clamped 45
        self.assertEqual(estimate_goal_minute(10220, full_phases, gametime=5), 46)   # start of 2nd half >= 46
        self.assertEqual(estimate_goal_minute(14700, full_phases, gametime=5), 68)
        self.assertEqual(estimate_goal_minute(19800, full_phases, gametime=5), 90)   # 90+3' -> clamped 90
        self.assertEqual(estimate_goal_minute(21800, full_phases, gametime=5), 97)
        self.assertEqual(estimate_goal_minute(23700, full_phases, gametime=5), 105)  # 105+1' -> clamped 105
        self.assertEqual(estimate_goal_minute(25600, full_phases, gametime=5), 112)
        self.assertEqual(estimate_goal_minute(27500, full_phases, gametime=5), 120)  # 120+1' -> clamped 120

    def test_estimate_minute_early_interrupted_fallback_uses_gametime(self) -> None:
        phases = {"1ST": 240}
        # gametime=10 -> 400 ticks/min; 240 + 4000 = 10'
        self.assertEqual(estimate_goal_minute(4240, phases, gametime=10), 10)
        # Never exceeds 45 in 1st half
        self.assertEqual(estimate_goal_minute(30000, phases, gametime=10), 45)

    def test_fuzzy_dedupe_1_to_2_ticks_and_metadata_enrichment(self) -> None:
        rm = RoomRecord(room_id=1, lobby_id=1, owner_pid=10, name="R", match_type="OC_FREE", max_players=2, password="", members=[10, 20])
        record_room_phase(rm, "1ST", 240)
        # Client 1 sends gtimer=1646 without player IDs
        self.assertTrue(record_room_goal(rm, {"goal_side": "HOME", "gtimer": 1646, "goal_gameplayer_id": 0, "goal_player_side": "HOME"}))
        # Client 2 sends same goal 2 ticks later with full scorer & assist IDs -> deduped & enriched
        self.assertFalse(
            record_room_goal(
                rm,
                {
                    "goal_side": "HOME",
                    "gtimer": 1648,
                    "goal_gameplayer_id": 8944,
                    "goal_player_side": "HOME",
                    "assist_gameplayer_id": 4522,
                    "assist_player_side": "HOME",
                },
            )
        )
        # 3 ticks later is a distinct goal
        self.assertTrue(record_room_goal(rm, {"goal_side": "HOME", "gtimer": 1650, "goal_gameplayer_id": 4522, "goal_player_side": "HOME"}))
        # Opposite side within 1 tick is also distinct
        self.assertTrue(record_room_goal(rm, {"goal_side": "AWAY", "gtimer": 1647, "goal_gameplayer_id": 7511, "goal_player_side": "AWAY"}))
        self.assertEqual(len(rm.goals), 3)
        self.assertEqual(len(rm.goal_events), 3)
        self.assertEqual(rm.goal_events[0].goal_gameplayer_id, 8944)
        self.assertEqual(rm.goal_events[0].assist_gameplayer_id, 4522)

    @patch("pes18_server.match_events.get_player_summary", side_effect=_fake_player_summary)
    def test_own_goal_unknown_player_and_default_assist_side(self, _mock: object) -> None:
        self.assertEqual(resolve_footballer_name(8944, is_own_goal=False), "K. BENZEMA")
        self.assertEqual(resolve_footballer_name(39777, is_own_goal=True), "K. NAVAS (OG)")
        self.assertEqual(resolve_footballer_name(999999, is_own_goal=False), "")
        self.assertEqual(resolve_footballer_name(999999, is_own_goal=True), "")
        self.assertEqual(resolve_footballer_name(0, is_own_goal=False), "")

        rm = RoomRecord(room_id=2, lobby_id=1, owner_pid=10, name="R2", match_type="OC_FREE", max_players=2, password="", members=[10, 20])
        rm.gameenv_bytes = packb({"gametime": 5})
        record_room_phase(rm, "1ST", 240)
        record_room_phase(rm, "1ST_15MIN", 3913)
        # Live-captured own goal payload where assist_player_side='HOME' but assist_gameplayer_id=0
        record_room_goal(
            rm,
            {
                "goal_side": "AWAY",
                "goal_gameplayer_id": 39777,
                "goal_player_side": "HOME",
                "goal_player_pid": 10,
                "assist_side": "HOME",
                "assist_gameplayer_id": 0,
                "assist_player_side": "HOME",
                "assist_player_pid": 0,
                "gtimer": 3006,
            },
        )
        events = build_persisted_goal_events(rm)
        self.assertEqual(len(events), 1)
        ev = events[0]
        self.assertEqual(ev["side"], "AWAY")
        self.assertEqual(ev["minute"], 11)
        self.assertEqual(ev["is_own_goal"], 1)
        self.assertEqual(ev["player_name"], "K. NAVAS (OG)")
        self.assertEqual(ev["assist_gameplayer_id"], 0)
        self.assertEqual(ev["assist_player_side"], "")
        self.assertEqual(ev["assist_name"], "")


class TestMatchEventsPersistenceAndApi(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_safe_migration_preserves_legacy_matches_without_events(self) -> None:
        # Simulate pre-feature DB with only the old `matches` table
        conn = sqlite3.connect(self.db_path)
        conn.executescript(
            """
            CREATE TABLE matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id TEXT NOT NULL DEFAULT '',
                room_id INTEGER NOT NULL DEFAULT 0,
                played_at INTEGER NOT NULL,
                home_pid INTEGER NOT NULL,
                away_pid INTEGER NOT NULL,
                home_name TEXT NOT NULL DEFAULT '',
                away_name TEXT NOT NULL DEFAULT '',
                home_team_id INTEGER NOT NULL DEFAULT 0,
                away_team_id INTEGER NOT NULL DEFAULT 0,
                home_score INTEGER NOT NULL DEFAULT 0,
                away_score INTEGER NOT NULL DEFAULT 0,
                home_pk INTEGER NOT NULL DEFAULT 0,
                away_pk INTEGER NOT NULL DEFAULT 0,
                winner_side TEXT NOT NULL DEFAULT 'WINNER_NONE',
                gameend_reason TEXT NOT NULL DEFAULT 'NORMAL_END',
                match_category TEXT NOT NULL DEFAULT 'FREE_MATCH_1VS1',
                home_old_rating INTEGER NOT NULL DEFAULT 400,
                home_new_rating INTEGER NOT NULL DEFAULT 400,
                away_old_rating INTEGER NOT NULL DEFAULT 400,
                away_new_rating INTEGER NOT NULL DEFAULT 400
            );
            INSERT INTO matches (
                match_id, room_id, played_at, home_pid, away_pid, home_name, away_name,
                home_team_id, away_team_id, home_score, away_score, winner_side
            ) VALUES ('100101', 1, 1735000000, 1, 2, 'Alpha', 'Beta', 109, 102, 2, 1, 'WINNER_HOME');
            -- Also simulate an unrelated legacy match_goal_events table from older experiments
            CREATE TABLE match_goal_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id TEXT,
                mode_group TEXT,
                event_type TEXT,
                owner_pid INTEGER,
                club_name TEXT,
                team_id INTEGER,
                gameplayer_id INTEGER,
                gtimer INTEGER,
                played_at INTEGER
            );
            """
        )
        conn.commit()
        conn.close()

        db = Database(self.db_path)
        try:
            payload = build_results_payload(db, limit=10)
            self.assertTrue(payload["ok"])
            self.assertEqual(len(payload["items"]), 1)
            item = payload["items"][0]
            self.assertEqual(item["id"], "100101")
            self.assertEqual(item["score"], [2, 1])
            self.assertNotIn("events", item)
        finally:
            db.close()

    @patch("pes18_server.match_events.get_player_summary", side_effect=_fake_player_summary)
    def test_end_to_end_match_events_persistence_and_results_feed(self, _mock: object) -> None:
        cfg = ServerConfig(db_path=str(self.db_path))
        db = Database(self.db_path)
        dispatcher = CommandDispatcher(cfg, db)
        try:
            a1 = db.get_or_create_account("110000100000666")
            a2 = db.get_or_create_account("110000100000667")
            ok1, p1 = db.create_player(a1, "HomeUser")
            ok2, p2 = db.create_player(a2, "AwayUser")
            assert ok1 and ok2 and not isinstance(p1, str) and not isinstance(p2, str)
            s1 = ClientSession(peer="192.168.1.10:1111", account_id=a1, current_pid=p1.pid)
            s2 = ClientSession(peer="192.168.1.11:2222", account_id=a2, current_pid=p2.pid)

            rm = db.create_room(lobby_id=1, owner_pid=p1.pid, name="Friendly")
            db.join_room(rm.room_id, p2.pid)
            rm.gameenv_bytes = packb({"gametime": 5, "exGame": "YES", "pkOnOff": "YES"})
            rm.teams[p1.pid] = 109
            rm.teams[p2.pid] = 102
            rm.state = "SETENV"
            rm.game_no = 1

            def phase(name: str, t: int) -> None:
                dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 1, "phase": name, "gtimer": t})
                dispatcher.dispatch(s2, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 1, "phase": name, "gtimer": t})

            phase("1ST", 240)
            # Goal 1: Home normal goal with assist (1-tick drift between clients -> 1 goal)
            dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_ADD_SCORE", "rqid": 2,
                    "goal_side": "HOME", "goal_gameplayer_id": 8944, "goal_player_side": "HOME",
                    "goal_player_pid": p1.pid, "assist_side": "HOME", "assist_gameplayer_id": 4522,
                    "assist_player_side": "HOME", "assist_player_pid": p1.pid, "gtimer": 1646,
                },
            )
            dispatcher.dispatch(
                s2,
                {
                    "msgid": "CMD_ADD_SCORE", "rqid": 2,
                    "goal_side": "HOME", "goal_gameplayer_id": 8944, "goal_player_side": "HOME",
                    "goal_player_pid": p1.pid, "assist_side": "HOME", "assist_gameplayer_id": 4522,
                    "assist_player_side": "HOME", "assist_player_pid": p1.pid, "gtimer": 1647,
                },
            )
            # Goal 2: Away own goal by Home GK (2-tick drift -> 1 goal)
            dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_ADD_SCORE", "rqid": 3,
                    "goal_side": "AWAY", "goal_gameplayer_id": 39777, "goal_player_side": "HOME",
                    "goal_player_pid": p1.pid, "assist_side": "HOME", "assist_gameplayer_id": 0,
                    "assist_player_side": "HOME", "assist_player_pid": 0, "gtimer": 3006,
                },
            )
            dispatcher.dispatch(
                s2,
                {
                    "msgid": "CMD_ADD_SCORE", "rqid": 3,
                    "goal_side": "AWAY", "goal_gameplayer_id": 39777, "goal_player_side": "HOME",
                    "goal_player_pid": p1.pid, "assist_side": "HOME", "assist_gameplayer_id": 0,
                    "assist_player_side": "HOME", "assist_player_pid": 0, "gtimer": 3008,
                },
            )
            phase("1ST_15MIN", 3913)
            phase("1ST_30MIN", 7500)
            phase("BREAK1", 11400)
            phase("2ND", 11800)
            phase("2ND_15MIN", 14800)
            phase("2ND_30MIN", 17800)
            # Goal 3: Home injury time goal with unknown player ID -> clamped to 90, no player_name
            dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_ADD_SCORE", "rqid": 4,
                    "goal_side": "HOME", "goal_gameplayer_id": 999999, "goal_player_side": "HOME",
                    "goal_player_pid": p1.pid, "gtimer": 21600,
                },
            )
            phase("BREAK2", 21800)
            phase("EX1ST", 22200)
            phase("BREAK3", 25400)
            phase("EX2ND", 25800)
            # Goal 4: Away ET2 injury time goal -> clamped to 120
            dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_ADD_SCORE", "rqid": 5,
                    "goal_side": "AWAY", "goal_gameplayer_id": 7511, "goal_player_side": "AWAY",
                    "goal_player_pid": p2.pid, "gtimer": 29300,
                },
            )
            phase("BREAK4", 29400)
            phase("PK", 29800)
            # Penalty shootout goals (with 1-tick drift): MUST NOT enter events
            dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 6, "goal_side": "HOME", "goal_gameplayer_id": 8944, "gtimer": 30500})
            dispatcher.dispatch(s2, {"msgid": "CMD_ADD_SCORE", "rqid": 6, "goal_side": "HOME", "goal_gameplayer_id": 8944, "gtimer": 30501})
            dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 7, "goal_side": "AWAY", "goal_gameplayer_id": 7511, "gtimer": 31200})
            dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 8, "goal_side": "HOME", "goal_gameplayer_id": 4522, "gtimer": 31900})
            phase("END", 32500)

            # Check DB persisted assist data even though API hides it
            match_row = db._conn.execute("SELECT id FROM matches ORDER BY id DESC LIMIT 1").fetchone()
            self.assertIsNotNone(match_row)
            stored = db.get_match_goal_events([int(match_row["id"])])[int(match_row["id"])]
            self.assertEqual(len(stored), 4)
            self.assertEqual(stored[0]["assist_gameplayer_id"], 4522)
            self.assertEqual(stored[0]["assist_player_side"], "HOME")
            self.assertEqual(stored[0]["assist_name"], "C. RONALDO")
            self.assertEqual(stored[1]["is_own_goal"], True)
            self.assertEqual(stored[1]["assist_gameplayer_id"], 0)
            self.assertEqual(stored[1]["assist_player_side"], "")

            # Check /api/web/v1/results payload
            payload = build_results_payload(db, limit=10)
            self.assertTrue(payload["ok"])
            self.assertEqual(len(payload["items"]), 1)
            item = payload["items"][0]
            self.assertEqual(item["score"], [2, 2])
            self.assertEqual(item["penalties"], [2, 1])
            self.assertEqual(
                item["events"],
                [
                    {"type": "goal", "side": "home", "minute": 6, "player_name": "K. BENZEMA"},
                    {"type": "goal", "side": "away", "minute": 11, "player_name": "K. NAVAS (OG)"},
                    {"type": "goal", "side": "home", "minute": 90},
                    {"type": "goal", "side": "away", "minute": 120, "player_name": "L. MESSI"},
                ],
            )
            # Privacy & schema assertions: no added, no assist, no pid/account/ip/gtimer
            raw_json = str(item)
            for forbidden in ("added", "assist", "gtimer", "goal_gameplayer_id", "192.168", "110000100000"):
                self.assertNotIn(forbidden, raw_json)
        finally:
            dispatcher.close()
            db.close()


if __name__ == "__main__":
    unittest.main()
