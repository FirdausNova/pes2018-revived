"""Test-first unit tests for myClub Phase 4b post-match progression, idempotency & atomicity."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest

from pes18_server.config import RESULT_OK, ServerConfig
from pes18_server.database import Database
from pes18_server.handlers import ClientSession, CommandDispatcher
from pes18_server.msgpack_codec import packb, unpackb
from pes18_server.myclub_store import DEFAULT_LEVEL_NEED_EXP, DEFAULT_LEVEL_STEP_EXP, MYCLUB_SCHEMA_VERSION


def _score_blob(s1: int, s2: int = 0) -> bytes:
    return packb({"score_1st": s1, "score_2nd": s2, "score_ex1st": 0, "score_ex2nd": 0, "score_pk": 0})


class MyClubProgressionPhase4bTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.db_path = self._tmp.name
        self.db = Database(self.db_path)
        self.cfg = ServerConfig(db_path=self.db_path)
        self.disp = CommandDispatcher(self.cfg, self.db)
        self.sess = ClientSession(peer="127.0.0.1:50041")
        acct = self.db.get_or_create_account("p4b_user")
        _ok, p = self.db.create_player(acct, "ProgUser")
        assert not isinstance(p, str)
        self.pid = p.pid
        self.sess.current_pid = self.pid
        self.db.ensure_myclub_profile(self.pid, "ProgUser")

    def tearDown(self) -> None:
        self.disp.close()
        self.db.close()
        try:
            os.unlink(self.db_path)
        except OSError:
            pass

    def _call(self, msgid: str, extra: dict | None = None) -> dict:
        req = {"msgid": msgid, "rqid": 1, "pid": self.pid}
        if extra:
            req.update(extra)
        resp = self.disp.dispatch(self.sess, req)
        self.assertEqual(resp["result"], RESULT_OK)
        return resp

    def _build_match_req(
        self,
        opp_team_id: int,
        starters: list[int],
        *,
        winner: str = "WINNER_HOME",
        home_g: int = 2,
        away_g: int = 0,
        goal_ids: list[int] | None = None,
        assist_ids: list[int] | None = None,
    ) -> dict:
        user_tid = int(self.db.ensure_myclub_profile(self.pid)["base_team_id"])
        played = [
            packb({"gameplayer_id": gid, "play_time": 90, "position": "CMF"})
            for gid in starters
        ]
        return {
            "cpu_level": "NORMAL",
            "gameend_reason": "NORMAL_END",
            "winner_side": winner,
            "team": [user_tid, opp_team_id],
            "score": [_score_blob(home_g), _score_blob(away_g)],
            "goal_player_list": list(goal_ids or []),
            "assist_player_list": list(assist_ids or []),
            "gameplayer_played_info_list": played,
            "past_game_played_pid": self.pid,
            "is_interrupt": "NO",
        }

    def test_postmatch_exp_stamina_contract_spirit_and_coach_norma(self) -> None:
        self.assertEqual(MYCLUB_SCHEMA_VERSION, 11)
        self.assertEqual(self.db.get_myclub_schema_version(), 11)
        squad = self.db.list_myclub_squads(self.pid)[0]
        starters = [int(x) for x in squad["member_ids"][:11]]
        bench_id = int(squad["member_ids"][11])
        scorer_id, assister_id, plain_id = starters[10], starters[9], starters[0]
        coach_uid = int(squad["coach_unique_id_list"][0])
        # Give bench player initial tiredness to verify passive recovery on rest
        with self.db._conn:
            self.db._conn.execute(
                "UPDATE myclub_players SET tiredness = 40 WHERE pid = ? AND gameplayer_id = ?",
                (self.pid, bench_id),
            )

        opp = self._call("CMD_GET_MYCLUB_VSCOM_OPPONENT", {"is_coach_mode": "NO", "is_team_power_lv": "NO"})
        req = self._build_match_req(
            int(opp["base_team_id"]),
            starters,
            home_g=2,
            away_g=0,
            goal_ids=[scorer_id, scorer_id],
            assist_ids=[assister_id],
        )
        self._call("CMD_SET_MYCLUB_VSCOM_GAMERESULT", req)

        # Verify CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE payload & idempotent reads
        exp_resp = self._call("CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE")
        self.assertEqual(exp_resp["exp_list_num"], 11)
        exp_by_id = {unpackb(e)["gameplayer_id"]: unpackb(e) for e in exp_resp["exp_list"]}
        self.assertGreater(exp_by_id[scorer_id]["exp_match"], exp_by_id[plain_id]["exp_match"])
        pre_s = unpackb(exp_by_id[scorer_id]["exp_info_prematch"])
        post_s = unpackb(exp_by_id[scorer_id]["exp_info_postmatch"])
        self.assertEqual(post_s["exp_total"], pre_s["exp_total"] + exp_by_id[scorer_id]["exp_match"])
        self.assertEqual(self._call("CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE")["exp_list_num"], 11)

        # Verify player DB updates: contract -90, stamina +20, affinity +3, bench rested -25
        by_id = {int(r["gameplayer_id"]): r for r in self.db.list_myclub_players(self.pid)}
        self.assertEqual(by_id[scorer_id]["games"], 1)
        self.assertEqual(by_id[scorer_id]["goals"], 2)
        self.assertEqual(by_id[assister_id]["assists"], 1)
        self.assertEqual(by_id[scorer_id]["contract_term"], 810)
        self.assertEqual(by_id[scorer_id]["tiredness"], 20)
        self.assertEqual(by_id[scorer_id]["affinity"], 83)
        self.assertEqual(by_id[bench_id]["contract_term"], 900)
        self.assertEqual(by_id[bench_id]["tiredness"], 15)

        # Verify serialized concept reflects updated affinity (Team Spirit growth)
        plist = [unpackb(p) for p in self._call("CMD_GET_MYCLUB_GAMEPLAYERLIST")["gameplayer_list"]]
        scorer_wire = next(p for p in plist if p["gameplayer_id"] == scorer_id)
        self.assertEqual(unpackb(scorer_wire["concept"])["transition_counter"], 83)

        # Verify manager contract -1 & VS COM norma points +3
        norma = self._call("CMD_GET_MYCLUB_COACH_CONTRACT_NORMA", {"coach_unique_id": coach_uid})
        self.assertEqual(norma["current_point_vscom"], 3)
        self.assertEqual(norma["norma_point_vscom"], 15)
        self.assertEqual(norma["is_contract_end"], "NO")
        coaches = [unpackb(c) for c in self._call("CMD_GET_MYCLUB_COACHLIST")["coach_list"]]
        c0 = next(c for c in coaches if c["coach_unique_id"] == coach_uid)
        self.assertEqual(c0["contract_term"], 24)
        self.assertEqual(c0["current_point_vscom"], 3)

    def test_duplicate_match_result_is_strictly_idempotent(self) -> None:
        squad = self.db.list_myclub_squads(self.pid)[0]
        starters = [int(x) for x in squad["member_ids"][:11]]
        coach_uid = int(squad["coach_unique_id_list"][0])
        opp = self._call("CMD_GET_MYCLUB_VSCOM_OPPONENT", {"is_coach_mode": "NO", "is_team_power_lv": "NO"})
        req = self._build_match_req(int(opp["base_team_id"]), starters, goal_ids=[starters[10]])

        # First submission applies all rewards & deductions once
        self._call("CMD_SET_MYCLUB_VSCOM_GAMERESULT", req)
        gp1 = self.db.ensure_myclub_profile(self.pid)["gp"]
        scouts1 = self.db.count_myclub_owned_scouts(self.pid)
        p1 = {int(r["gameplayer_id"]): r for r in self.db.list_myclub_players(self.pid)}[starters[10]]
        c1 = self.db.get_myclub_coach_contract_norma(self.pid, coach_uid)
        ledger1 = self.db._conn.execute(
            "SELECT COUNT(*) FROM myclub_economy_ledger WHERE pid = ?", (self.pid,)
        ).fetchone()[0]

        # Exact replay of the same match result on the same session MUST NOT mutate anything
        self._call("CMD_SET_MYCLUB_VSCOM_GAMERESULT", req)
        # Direct store replay with explicit same match_key MUST ALSO be a no-op
        dup_key = "match_replay_key_fixed"
        self.db.record_myclub_vscom_result(self.pid, req, match_key=dup_key)
        gp2 = self.db.ensure_myclub_profile(self.pid)["gp"]
        p2 = {int(r["gameplayer_id"]): r for r in self.db.list_myclub_players(self.pid)}[starters[10]]
        self.db.record_myclub_vscom_result(self.pid, req, match_key=dup_key)

        self.assertEqual(self.db.ensure_myclub_profile(self.pid)["gp"], gp2)
        p2_after = {int(r["gameplayer_id"]): r for r in self.db.list_myclub_players(self.pid)}[starters[10]]
        self.assertEqual(p2_after["exp_total"], p2["exp_total"])
        self.assertEqual(p2_after["contract_term"], p2["contract_term"])
        self.assertEqual(p2_after["tiredness"], p2["tiredness"])
        self.assertEqual(p2_after["games"], p2["games"])
        self.assertGreater(gp2, gp1)
        self.assertEqual(c1["current_point_vscom"], 3)
        # Confirm first replay added zero ledger rows before dup_key ran
        self.assertEqual(
            self.db._conn.execute(
                "SELECT COUNT(*) FROM myclub_economy_ledger WHERE pid = ?", (self.pid,)
            ).fetchone()[0],
            ledger1 + 1,
        )
        self.assertEqual(self.db.count_myclub_owned_scouts(self.pid), scouts1 + 1)

    def test_atomic_rollback_on_mid_transaction_failure(self) -> None:
        squad = self.db.list_myclub_squads(self.pid)[0]
        starters = [int(x) for x in squad["member_ids"][:11]]
        gp0 = self.db.ensure_myclub_profile(self.pid)["gp"]
        scouts0 = self.db.count_myclub_owned_scouts(self.pid)
        p0 = {int(r["gameplayer_id"]): r for r in self.db.list_myclub_players(self.pid)}[starters[0]]
        req = self._build_match_req(101, starters)

        # Force failure at the very last write (myclub_coaches update) inside the transaction
        self.db._conn.execute(
            "CREATE TRIGGER fail_coach_update BEFORE UPDATE ON myclub_coaches "
            "BEGIN SELECT RAISE(ABORT, 'simulated_mid_tx_crash'); END;"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.record_myclub_vscom_result(self.pid, req, match_key="tx_rollback_test")
        self.db._conn.execute("DROP TRIGGER fail_coach_update")

        # Everything (GP, scouts, VS COM stats, player EXP/contract/stamina, dedup) rolled back!
        self.assertEqual(self.db.ensure_myclub_profile(self.pid)["gp"], gp0)
        self.assertEqual(self.db.count_myclub_owned_scouts(self.pid), scouts0)
        self.assertEqual(self.db.ensure_myclub_vscom_state(self.pid)["match_num"], 0)
        p_after = {int(r["gameplayer_id"]): r for r in self.db.list_myclub_players(self.pid)}[starters[0]]
        self.assertEqual(p_after["exp_total"], p0["exp_total"])
        self.assertEqual(p_after["contract_term"], p0["contract_term"])
        self.assertEqual(p_after["tiredness"], p0["tiredness"])

    def test_manager_contract_auto_extension_and_expiry(self) -> None:
        squad = self.db.list_myclub_squads(self.pid)[0]
        starters = [int(x) for x in squad["member_ids"][:11]]
        coach_uid = int(squad["coach_unique_id_list"][0])
        with self.db._conn:
            self.db._conn.execute(
                "UPDATE myclub_coaches SET contract_term = 1, current_point_vscom = 12 WHERE pid = ? AND coach_unique_id = ?",
                (self.pid, coach_uid),
            )
        opp1 = self._call("CMD_GET_MYCLUB_VSCOM_OPPONENT", {"is_coach_mode": "NO", "is_team_power_lv": "NO"})
        self._call("CMD_SET_MYCLUB_VSCOM_GAMERESULT", self._build_match_req(int(opp1["base_team_id"]), starters))
        norma1 = self._call("CMD_GET_MYCLUB_COACH_CONTRACT_NORMA", {"coach_unique_id": coach_uid})
        self.assertEqual(norma1["is_contract_end"], "NO")
        self.assertEqual(norma1["current_point_vscom"], 0)
        c_row = self.db._conn.execute(
            "SELECT contract_term FROM myclub_coaches WHERE pid = ? AND coach_unique_id = ?",
            (self.pid, coach_uid),
        ).fetchone()
        self.assertEqual(int(c_row["contract_term"]), 25)

        # Contract expiry when target NOT reached
        with self.db._conn:
            self.db._conn.execute(
                "UPDATE myclub_coaches SET contract_term = 1, current_point_vscom = 0 WHERE pid = ? AND coach_unique_id = ?",
                (self.pid, coach_uid),
            )
        opp2 = self._call("CMD_GET_MYCLUB_VSCOM_OPPONENT", {"is_coach_mode": "NO", "is_team_power_lv": "NO"})
        self._call(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT",
            self._build_match_req(int(opp2["base_team_id"]), starters, winner="WINNER_AWAY", home_g=0, away_g=1),
        )
        norma2 = self._call("CMD_GET_MYCLUB_COACH_CONTRACT_NORMA", {"coach_unique_id": coach_uid})
        self.assertEqual(norma2["is_contract_end"], "YES")

    def test_max_level_30_clamped_zero_exp_and_step_table_matches_client(self) -> None:
        """Lv.30/30 players must receive exp_match=0 (never Lv.31/30) and step table matches cumulative."""
        # Verify telescoping identity: sum(step[0..L-2]) == DEFAULT_LEVEL_NEED_EXP[L-1]
        for lvl in range(1, len(DEFAULT_LEVEL_NEED_EXP) + 1):
            self.assertEqual(sum(DEFAULT_LEVEL_STEP_EXP[: lvl - 1]), DEFAULT_LEVEL_NEED_EXP[lvl - 1])
        env = self._call("CMD_GET_MYCLUB_SERVER_ENV")
        self.assertEqual(env["player_level_need_exp"][:3], [120, 360, 600])

        squad = self.db.list_myclub_squads(self.pid)[0]
        starters = [int(x) for x in squad["member_ids"][:11]]
        maxed_id = starters[10]
        with self.db._conn:
            self.db._conn.execute(
                "UPDATE myclub_players SET level = 30, level_limit = 30, exp_total = ? WHERE pid = ? AND gameplayer_id = ?",
                (DEFAULT_LEVEL_NEED_EXP[29], self.pid, maxed_id),
            )
        opp = self._call("CMD_GET_MYCLUB_VSCOM_OPPONENT", {"is_coach_mode": "NO", "is_team_power_lv": "NO"})
        self._call(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT",
            self._build_match_req(int(opp["base_team_id"]), starters, home_g=3, away_g=0, goal_ids=[maxed_id] * 3),
        )
        exp_by_id = {
            unpackb(e)["gameplayer_id"]: unpackb(e)
            for e in self._call("CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE")["exp_list"]
        }
        m_exp = exp_by_id[maxed_id]
        self.assertEqual(m_exp["exp_match"], 0)
        post = unpackb(m_exp["exp_info_postmatch"])
        self.assertEqual(post["level"], 30)
        self.assertEqual(post["level_limit"], 30)
        self.assertEqual(post["exp_total"], DEFAULT_LEVEL_NEED_EXP[29])
        self.assertEqual(post["exp_to_next_level"], 0)


if __name__ == "__main__":
    unittest.main()
