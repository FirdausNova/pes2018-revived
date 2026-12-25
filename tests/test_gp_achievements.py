"""Unit tests for global in-game GP achievements (CMD_GET/SET_GP_ACHIEVEMENT)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pes18_server.config import ServerConfig
from pes18_server.database import Database
from pes18_server.gp_achievements import (
    ACHIEVEMENT_WORD_COUNT,
    GP_ACHIEVEMENT_REWARDS,
    diff_new_achievements,
    normalize_achievement_bits,
    reward_for_achievement,
)
from pes18_server.handlers import CommandDispatcher
from pes18_server.handlers.session import ClientSession
from pes18_server.msgpack_codec import packb, unpackb


class GPAchievementTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "gp_ach.db"
        self.db = Database(self.db_path)
        self.cfg = ServerConfig()
        self.dispatcher = CommandDispatcher(self.cfg, self.db)
        acc_id = self.db.get_or_create_account("ritmada")
        ok, player = self.db.create_player(acc_id, "RitmadaFC")
        self.assertTrue(ok)
        self.assertIsNotNone(player)
        assert player is not None
        self.pid = player.pid
        self.session = ClientSession(
            peer="127.0.0.1:50000",
            account_id=acc_id,
            username="ritmada",
            current_pid=self.pid,
        )

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_reward_table_matches_binary_spot_checks(self) -> None:
        self.assertEqual(len(GP_ACHIEVEMENT_REWARDS), 502)
        self.assertEqual(reward_for_achievement(0), 80)
        self.assertEqual(reward_for_achievement(1), 280)
        self.assertEqual(reward_for_achievement(249), 160)
        self.assertEqual(reward_for_achievement(479), 600)
        self.assertEqual(reward_for_achievement(501), 600)
        self.assertEqual(reward_for_achievement(502), 0)
        self.assertEqual(reward_for_achievement(-1), 0)

    def test_set_and_get_new_achievement_bit_array_is_idempotent_and_persists(self) -> None:
        # Initial login fetch returns 16 zero words and starting GP
        r0 = self.dispatcher.dispatch(self.session, {"msgid": "CMD_GET_GP_ACHIEVEMENT", "rqid": 1})
        self.assertEqual(r0["result"], "NOERR")
        self.assertEqual(r0["all_gp"], 10000)
        self.assertEqual(r0["all_achievement_bit_array"], [0] * ACHIEVEMENT_WORD_COUNT)

        # PES2018.exe sends new_achievement_bit_array with bit 0 (+80 GP) & bit 1 (+280 GP)
        inc = [0] * ACHIEVEMENT_WORD_COUNT
        inc[0] = (1 << 0) | (1 << 1)
        r1 = self.dispatcher.dispatch(
            self.session,
            {
                "msgid": "CMD_SET_GP_ACHIEVEMENT",
                "rqid": 2,
                "pid": self.pid,
                "new_achievement_bit_array": inc,
            },
        )
        self.assertEqual(r1["result"], "NOERR")
        self.assertEqual(r1["all_gp"], 10000 + 80 + 280)
        self.assertEqual(r1["all_achievement_bit_array"][0], 0b11)
        self.assertEqual(len(r1["all_achievement_bit_array"]), ACHIEVEMENT_WORD_COUNT)

        # Duplicate submission must NOT grant GP a second time (idempotency)
        r2 = self.dispatcher.dispatch(
            self.session,
            {
                "msgid": "CMD_SET_GP_ACHIEVEMENT",
                "rqid": 3,
                "pid": self.pid,
                "new_achievement_bit_array": inc,
            },
        )
        self.assertEqual(r2["all_gp"], 10360)
        self.assertEqual(r2["all_achievement_bit_array"][0], 0b11)

        # Overlapping submission (bit 1 already set + new bit 23 = +160 GP) grants ONLY bit 23
        inc2 = [0] * ACHIEVEMENT_WORD_COUNT
        inc2[0] = (1 << 1) | (1 << 23)
        r3 = self.dispatcher.dispatch(
            self.session,
            {
                "msgid": "CMD_SET_GP_ACHIEVEMENT",
                "rqid": 4,
                "pid": self.pid,
                "new_achievement_bit_array": inc2,
            },
        )
        self.assertEqual(r3["all_gp"], 10360 + 160)
        self.assertEqual(r3["all_achievement_bit_array"][0], (1 << 0) | (1 << 1) | (1 << 23))

        # Reopen DB to verify persistence across server restart
        self.db.close()
        self.db = Database(self.db_path)
        self.dispatcher = CommandDispatcher(self.cfg, self.db)
        r4 = self.dispatcher.dispatch(self.session, {"msgid": "CMD_GET_GP_ACHIEVEMENT", "rqid": 5})
        self.assertEqual(r4["all_gp"], 10520)
        self.assertEqual(r4["all_achievement_bit_array"][0], (1 << 0) | (1 << 1) | (1 << 23))

    def test_high_bit_uint32_unsigned_msgpack_roundtrip(self) -> None:
        # Bit 31 sets MSB (0x80000000); bit 479 (word 14, bit 31) and bit 501 (word 15, bit 21)
        inc = [0] * ACHIEVEMENT_WORD_COUNT
        inc[0] = 1 << 31          # bit 31 -> 280 GP
        inc[14] = 1 << 31         # bit 479 -> 600 GP
        inc[15] = 1 << 21         # bit 501 -> 600 GP
        resp = self.dispatcher.dispatch(
            self.session,
            {
                "msgid": "CMD_SET_GP_ACHIEVEMENT",
                "rqid": 10,
                "pid": self.pid,
                "new_achievement_bit_array": inc,
            },
        )
        self.assertEqual(resp["all_gp"], 10000 + 280 + 600 + 600)
        arr = resp["all_achievement_bit_array"]
        self.assertEqual(len(arr), ACHIEVEMENT_WORD_COUNT)
        self.assertTrue(all(0 <= w <= 0xFFFFFFFF for w in arr))
        self.assertEqual(arr[0], 0x80000000)
        self.assertEqual(arr[14], 0x80000000)
        self.assertEqual(arr[15], 1 << 21)
        # MsgPack round-trip must preserve unsigned uint32 (POSITIVE_INTEGER)
        rt = unpackb(packb(resp))
        self.assertEqual(rt["all_achievement_bit_array"], arr)

    def test_gp_achievement_syncs_myclub_wallet_when_profile_exists(self) -> None:
        # Without myClub profile, unlocking achievements updates players.gp only
        inc0 = [0] * ACHIEVEMENT_WORD_COUNT
        inc0[0] = 1 << 0  # +80 GP
        self.dispatcher.dispatch(
            self.session,
            {"msgid": "CMD_SET_GP_ACHIEVEMENT", "rqid": 20, "new_achievement_bit_array": inc0},
        )
        p_row = self.db.get_player_by_pid(self.pid)
        assert p_row is not None
        self.assertEqual(p_row.gp, 10080)
        prof_before = self.db._conn.execute(
            "SELECT * FROM myclub_profiles WHERE pid = ?", (self.pid,)
        ).fetchone()
        self.assertIsNone(prof_before)

        # Now initialize myClub profile and unlock another achievement (bit 1 = +280 GP)
        self.db.ensure_myclub_profile(self.pid, "RitmadaFC")
        inc1 = [0] * ACHIEVEMENT_WORD_COUNT
        inc1[0] = 1 << 1
        resp = self.dispatcher.dispatch(
            self.session,
            {"msgid": "CMD_SET_GP_ACHIEVEMENT", "rqid": 21, "new_achievement_bit_array": inc1},
        )
        self.assertEqual(resp["all_gp"], 10080 + 280)
        prof = self.db.ensure_myclub_profile(self.pid)
        self.assertEqual(int(prof["gp"]), 10360)
        ledger = self.db._conn.execute(
            "SELECT delta_gp, reason FROM myclub_economy_ledger WHERE pid = ? AND reason = 'gp_achievement'",
            (self.pid,),
        ).fetchall()
        self.assertEqual(len(ledger), 1)
        self.assertEqual(int(ledger[0]["delta_gp"]), 280)

    def test_diff_helper_pads_short_arrays(self) -> None:
        merged, unlocked, gp = diff_new_achievements([0], [1])
        self.assertEqual(len(merged), ACHIEVEMENT_WORD_COUNT)
        self.assertEqual(unlocked, [0])
        self.assertEqual(gp, 80)
        self.assertEqual(len(normalize_achievement_bits([])), ACHIEVEMENT_WORD_COUNT)


if __name__ == "__main__":
    unittest.main()
