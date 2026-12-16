"""Server-authoritative Phase 2 squad, contract, release, and team settings actions."""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from .constants import (
    DEFAULT_COACH_CONTRACT_COINS,
    DEFAULT_COACH_CONTRACT_GP,
    DEFAULT_COACH_CONTRACT_TERM,
    DEFAULT_COACH_SELL_GP,
    DEFAULT_PLAYER_CONTRACT_COINS,
    DEFAULT_PLAYER_CONTRACT_GP,
    DEFAULT_PLAYER_CONTRACT_TERM,
    DEFAULT_PLAYER_SELL_GP,
    EXTEND_SLOT_COINS,
    EXTEND_SLOT_GP,
    PLAYER_SLOT_STEP,
    SCOUT_SLOT_STEP,
)


class MyClubActionsMixin:
    """Transactional contract renewals, releases, squad CRUD, and profile settings.

    Expects on `self`: `_conn`, `ensure_myclub_profile`.
    """

    _conn: sqlite3.Connection

    def _sync_balances_in_tx(
        self, pid: int, new_gp: int, new_coins: int, d_gp: int, d_coins: int, reason: str, now: int
    ) -> None:
        self._conn.execute(
            "UPDATE myclub_profiles SET gp = ?, pes_point = ?, updated_at = ? WHERE pid = ?",
            (new_gp, new_coins, now, pid),
        )
        self._conn.execute(
            "UPDATE players SET gp = ?, pes_point = ? WHERE pid = ?",
            (new_gp, new_coins, pid),
        )
        self._conn.execute(
            """
            INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (pid, d_gp, d_coins, reason[:64], now),
        )

    def _remove_players_from_squads_in_tx(self, pid: int, removed: set[int]) -> None:
        rows = self._conn.execute(
            "SELECT squad_id, member_ids_json FROM myclub_squads WHERE pid = ?",
            (pid,),
        ).fetchall()
        for r in rows:
            try:
                mids = [int(x) for x in json.loads(r["member_ids_json"] or "[]")]
            except Exception:
                mids = []
            filtered = [x for x in mids if x not in removed]
            if len(filtered) != len(mids):
                self._conn.execute(
                    "UPDATE myclub_squads SET member_ids_json = ? WHERE pid = ? AND squad_id = ?",
                    (json.dumps(filtered), pid, int(r["squad_id"])),
                )

    def renew_myclub_players(
        self, pid: int, player_ids: list[int], use_coins: bool = False
    ) -> tuple[bool, dict[str, Any]]:
        """Atomically renew contracts (+900 min = 10 matches) for selected owned players."""
        pid = int(pid)
        prof = self.ensure_myclub_profile(pid)
        ids = [int(x) for x in player_ids if int(x) > 0]
        if not ids:
            return False, {"gp": int(prof["gp"]), "pes_point": int(prof["pes_point"]), "updated": []}
        now = int(time.time())
        with self._conn:
            owned = [
                dict(r)
                for r in self._conn.execute(
                    f"SELECT gameplayer_id, contract_term FROM myclub_players WHERE pid = ? AND gameplayer_id IN ({','.join('?' for _ in ids)})",
                    [pid, *ids],
                ).fetchall()
            ]
            if not owned:
                return False, {"gp": int(prof["gp"]), "pes_point": int(prof["pes_point"]), "updated": []}
            cost_gp = 0 if use_coins else DEFAULT_PLAYER_CONTRACT_GP * len(owned)
            cost_coins = DEFAULT_PLAYER_CONTRACT_COINS * len(owned) if use_coins else 0
            cur_gp, cur_coins = int(prof["gp"]), int(prof["pes_point"])
            if cur_gp < cost_gp or cur_coins < cost_coins:
                return False, {"gp": cur_gp, "pes_point": cur_coins, "updated": []}
            updated: list[dict[str, int]] = []
            for row in owned:
                new_term = min(99 * 90, int(row["contract_term"]) + DEFAULT_PLAYER_CONTRACT_TERM)
                self._conn.execute(
                    "UPDATE myclub_players SET contract_term = ? WHERE pid = ? AND gameplayer_id = ?",
                    (new_term, pid, int(row["gameplayer_id"])),
                )
                updated.append({"gameplayer_id": int(row["gameplayer_id"]), "contract_term": new_term})
            new_gp, new_coins = cur_gp - cost_gp, cur_coins - cost_coins
            self._sync_balances_in_tx(pid, new_gp, new_coins, -cost_gp, -cost_coins, "extend_player", now)
        return True, {"gp": new_gp, "pes_point": new_coins, "updated": updated}

    def renew_myclub_player_with_ticket(self, pid: int, gameplayer_id: int) -> tuple[bool, dict[str, int]]:
        """Atomically consume 1 EXTEND_PLAYER ticket and add +900 min (10 matches)."""
        pid, gp_id = int(pid), int(gameplayer_id)
        self.ensure_myclub_profile(pid)
        with self._conn:
            p_row = self._conn.execute(
                "SELECT contract_term FROM myclub_players WHERE pid = ? AND gameplayer_id = ?",
                (pid, gp_id),
            ).fetchone()
            t_row = self._conn.execute(
                "SELECT count FROM myclub_items WHERE pid = ? AND item_type = 'EXTEND_PLAYER' AND item_variation = 'NONE'",
                (pid,),
            ).fetchone()
            tickets = int(t_row["count"]) if t_row else 0
            if p_row is None or tickets <= 0:
                return False, {"gameplayer_id": gp_id, "contract_term": int(p_row["contract_term"]) if p_row else 0, "extend_ticket": tickets}
            new_term = min(99 * 90, int(p_row["contract_term"]) + DEFAULT_PLAYER_CONTRACT_TERM)
            new_tickets = tickets - 1
            self._conn.execute(
                "UPDATE myclub_players SET contract_term = ? WHERE pid = ? AND gameplayer_id = ?",
                (new_term, pid, gp_id),
            )
            self._conn.execute(
                "UPDATE myclub_items SET count = ? WHERE pid = ? AND item_type = 'EXTEND_PLAYER' AND item_variation = 'NONE'",
                (new_tickets, pid),
            )
        return True, {"gameplayer_id": gp_id, "contract_term": new_term, "extend_ticket": new_tickets}

    def renew_myclub_coach(
        self, pid: int, coach_unique_id: int, use_coins: bool = False
    ) -> tuple[bool, dict[str, int]]:
        """Atomically renew a coach contract (+25 matches) for GP or myClub Coins."""
        pid, cuid = int(pid), int(coach_unique_id)
        prof = self.ensure_myclub_profile(pid)
        now = int(time.time())
        with self._conn:
            c_row = self._conn.execute(
                "SELECT contract_term FROM myclub_coaches WHERE pid = ? AND coach_unique_id = ?",
                (pid, cuid),
            ).fetchone()
            cur_gp, cur_coins = int(prof["gp"]), int(prof["pes_point"])
            if c_row is None:
                return False, {"contract_term": 0, "gp": cur_gp, "pes_point": cur_coins}
            cost_gp = 0 if use_coins else DEFAULT_COACH_CONTRACT_GP
            cost_coins = DEFAULT_COACH_CONTRACT_COINS if use_coins else 0
            if cur_gp < cost_gp or cur_coins < cost_coins:
                return False, {"contract_term": int(c_row["contract_term"]), "gp": cur_gp, "pes_point": cur_coins}
            new_term = min(99, int(c_row["contract_term"]) + DEFAULT_COACH_CONTRACT_TERM)
            self._conn.execute(
                "UPDATE myclub_coaches SET contract_term = ? WHERE pid = ? AND coach_unique_id = ?",
                (new_term, pid, cuid),
            )
            new_gp, new_coins = cur_gp - cost_gp, cur_coins - cost_coins
            self._sync_balances_in_tx(pid, new_gp, new_coins, -cost_gp, -cost_coins, f"extend_coach:{cuid}", now)
        return True, {"contract_term": new_term, "gp": new_gp, "pes_point": new_coins}

    def sell_myclub_players(self, pid: int, player_ids: list[int]) -> tuple[int, int]:
        """Atomically release unprotected owned players and credit GP."""
        pid = int(pid)
        prof = self.ensure_myclub_profile(pid)
        ids = [int(x) for x in player_ids if int(x) > 0]
        cur_gp, cur_coins = int(prof["gp"]), int(prof["pes_point"])
        if not ids:
            return 0, cur_gp
        now = int(time.time())
        with self._conn:
            rows = self._conn.execute(
                f"SELECT gameplayer_id FROM myclub_players WHERE pid = ? AND is_protected = 0 AND gameplayer_id IN ({','.join('?' for _ in ids)})",
                [pid, *ids],
            ).fetchall()
            sell_ids = [int(r["gameplayer_id"]) for r in rows]
            if not sell_ids:
                return 0, cur_gp
            gain = DEFAULT_PLAYER_SELL_GP * len(sell_ids)
            self._conn.execute(
                f"DELETE FROM myclub_players WHERE pid = ? AND gameplayer_id IN ({','.join('?' for _ in sell_ids)})",
                [pid, *sell_ids],
            )
            self._remove_players_from_squads_in_tx(pid, set(sell_ids))
            new_gp = cur_gp + gain
            self._sync_balances_in_tx(pid, new_gp, cur_coins, gain, 0, "sell_player", now)
        return gain, new_gp

    def sell_myclub_coach(self, pid: int, coach_unique_id: int) -> tuple[int, int]:
        """Atomically release a coach (keeping at least 1 coach owned) and credit GP."""
        pid, cuid = int(pid), int(coach_unique_id)
        prof = self.ensure_myclub_profile(pid)
        cur_gp, cur_coins = int(prof["gp"]), int(prof["pes_point"])
        now = int(time.time())
        with self._conn:
            total = int(self._conn.execute("SELECT COUNT(*) FROM myclub_coaches WHERE pid = ?", (pid,)).fetchone()[0])
            exists = self._conn.execute(
                "SELECT 1 FROM myclub_coaches WHERE pid = ? AND coach_unique_id = ?",
                (pid, cuid),
            ).fetchone()
            if total <= 1 or exists is None:
                return 0, cur_gp
            self._conn.execute("DELETE FROM myclub_coaches WHERE pid = ? AND coach_unique_id = ?", (pid, cuid))
            new_gp = cur_gp + DEFAULT_COACH_SELL_GP
            self._sync_balances_in_tx(pid, new_gp, cur_coins, DEFAULT_COACH_SELL_GP, 0, f"sell_coach:{cuid}", now)
        return DEFAULT_COACH_SELL_GP, new_gp

    def set_myclub_players_protected(self, pid: int, player_ids: list[int], protected: bool) -> int:
        pid = int(pid)
        ids = [int(x) for x in player_ids if int(x) > 0]
        if not ids:
            return 0
        flag = 1 if protected else 0
        with self._conn:
            cur = self._conn.execute(
                f"UPDATE myclub_players SET is_protected = ? WHERE pid = ? AND gameplayer_id IN ({','.join('?' for _ in ids)})",
                [flag, pid, *ids],
            )
            return int(cur.rowcount or 0)

    def list_myclub_player_numbers(self, pid: int) -> list[dict[str, int]]:
        rows = self._conn.execute(
            "SELECT player_id, number FROM myclub_player_numbers WHERE pid = ? ORDER BY player_id ASC",
            (int(pid),),
        ).fetchall()
        return [{"player_id": int(r["player_id"]), "number": int(r["number"])} for r in rows]

    def set_myclub_player_numbers(self, pid: int, entries: list[tuple[int, int]]) -> None:
        pid = int(pid)
        with self._conn:
            self._conn.execute("DELETE FROM myclub_player_numbers WHERE pid = ?", (pid,))
            for player_id, num in entries:
                if player_id > 0 and 1 <= num <= 99:
                    self._conn.execute(
                        "INSERT OR REPLACE INTO myclub_player_numbers (pid, player_id, number) VALUES (?, ?, ?)",
                        (pid, int(player_id), int(num)),
                    )
                    self._conn.execute(
                        "UPDATE myclub_players SET uniform_number = ? WHERE pid = ? AND gameplayer_id = ?",
                        (int(num), pid, int(player_id)),
                    )

    def extend_myclub_slots(self, pid: int, kind: str, use_coins: bool = False) -> tuple[bool, dict[str, int]]:
        """Atomically expand player_slot_max or scout_slot_max by +5 slots."""
        pid = int(pid)
        prof = self.ensure_myclub_profile(pid)
        col = "player_slot_max" if kind == "player" else "scout_slot_max"
        step = PLAYER_SLOT_STEP if kind == "player" else SCOUT_SLOT_STEP
        cur_gp, cur_coins, cur_max = int(prof["gp"]), int(prof["pes_point"]), int(prof[col])
        cost_gp = 0 if use_coins else EXTEND_SLOT_GP
        cost_coins = EXTEND_SLOT_COINS if use_coins else 0
        if cur_gp < cost_gp or cur_coins < cost_coins:
            return False, {"gp": cur_gp, "pes_point": cur_coins, "slot_max": cur_max}
        now = int(time.time())
        new_gp, new_coins, new_max = cur_gp - cost_gp, cur_coins - cost_coins, cur_max + step
        with self._conn:
            self._conn.execute(f"UPDATE myclub_profiles SET {col} = ? WHERE pid = ?", (new_max, pid))
            self._sync_balances_in_tx(pid, new_gp, new_coins, -cost_gp, -cost_coins, f"extend_{kind}_slots", now)
        return True, {"gp": new_gp, "pes_point": new_coins, "slot_max": new_max}
