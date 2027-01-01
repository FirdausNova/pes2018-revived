"""SQLite persistence mixin for accounts, login bindings, players, avatars, and game plans."""

from __future__ import annotations

import json
import sqlite3
import time

from ..gp_achievements import diff_new_achievements, normalize_achievement_bits
from ..models import AccountRecord, PlayerRecord
from ..player_name import is_player_name_taken, validate_player_name


def _parse_achievement_bits(raw: str | None) -> list[int]:
    if not raw:
        return normalize_achievement_bits(None)
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return normalize_achievement_bits(parsed)
    except Exception:
        pass
    return normalize_achievement_bits(None)


class AccountStoreMixin:
    """Accounts, server-side account switching bindings, player profiles, avatars, and game plans.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
    """

    _conn: sqlite3.Connection

    def _row_to_account(self, r: sqlite3.Row) -> AccountRecord:
        return AccountRecord(
            id=int(r["id"]), username=str(r["username"]), steam_id=str(r["steam_id"] or ""),
            language=str(r["language"] or "en"), psid_high=int(r["psid_high"] or 0),
            psid_low=int(r["psid_low"] or 0), xb1_device_id=str(r["xb1_device_id"] or ""),
            created_at=int(r["created_at"]), last_login_at=int(r["last_login_at"] or 0),
            role=str(r["role"] or "player"), has_password=bool(r["password_hash"]),
            password_updated_at=int(r["password_updated_at"] or 0),
        )

    def _row_to_player(self, r: sqlite3.Row) -> PlayerRecord:
        return PlayerRecord(
            pid=int(r["pid"]),
            account_id=int(r["account_id"]),
            name=str(r["name"]),
            rating=int(r["rating"]),
            division=int(r["division"]),
            point=int(r["point"]),
            match_num=int(r["match_num"]),
            created_at=int(r["created_at"]),
            win_num=int(r["win_num"]),
            lose_num=int(r["lose_num"]),
            draw_num=int(r["draw_num"]),
            cont_win_num=int(r["cont_win_num"]),
            cont_win_max_num=int(r["cont_win_max_num"]),
            goal=int(r["goal"]),
            lost_goal=int(r["lost_goal"]),
            manner=str(r["manner"] or "AAA"),
            disconnect_rate=str(r["disconnect_rate"] or "0"),
            favorite_team=str(r["favorite_team"] or ""),
            favorite_player=str(r["favorite_player"] or ""),
            intro=str(r["intro"] or ""),
            is_enable_mypes=int(r["is_enable_mypes"] or 0),
            gp=int(r["gp"]),
            pes_point=int(r["pes_point"]),
            achievement_bits=_parse_achievement_bits(r["achievement_bits"]),
            avatar_data=str(r["avatar_data"] or ""),
            avatar_data_size=int(r["avatar_data_size"] or 0),
            avatar_md5=str(r["avatar_md5"] or ""),
        )

    def get_or_create_account(self, username: str, steam_id: str = "") -> int:
        cur = self._conn.cursor()
        now = int(time.time())
        row = cur.execute("SELECT id, steam_id FROM accounts WHERE username = ?", (username,)).fetchone()
        if row:
            acc_id = int(row["id"])
            if steam_id and not row["steam_id"]:
                cur.execute(
                    "UPDATE accounts SET steam_id = ?, last_login_at = ? WHERE id = ?",
                    (steam_id, now, acc_id),
                )
            else:
                cur.execute("UPDATE accounts SET last_login_at = ? WHERE id = ?", (now, acc_id))
            self._conn.commit()
            return acc_id
        cur.execute(
            "INSERT INTO accounts (username, steam_id, created_at, last_login_at) VALUES (?, ?, ?, ?)",
            (username, steam_id, now, now),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def get_account_by_id(self, account_id: int) -> AccountRecord | None:
        r = self._conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        return self._row_to_account(r) if r else None

    def set_account_language(self, account_id: int, lang: str) -> None:
        clean = (lang or "en").strip()[:16] or "en"
        self._conn.execute("UPDATE accounts SET language = ? WHERE id = ?", (clean, account_id))
        self._conn.commit()

    def set_account_psid(
        self,
        account_id: int,
        psid_high: int,
        psid_low: int,
        xb1_device_id: str = "",
    ) -> None:
        self._conn.execute(
            "UPDATE accounts SET psid_high = ?, psid_low = ?, xb1_device_id = ? WHERE id = ?",
            (int(psid_high), int(psid_low), str(xb1_device_id or "")[:64], account_id),
        )
        self._conn.commit()

    def get_players_for_account(self, account_id: int) -> list[PlayerRecord]:
        rows = self._conn.execute(
            "SELECT * FROM players WHERE account_id = ? ORDER BY pid ASC",
            (account_id,),
        ).fetchall()
        return [self._row_to_player(r) for r in rows]

    def get_player_by_pid(self, pid: int) -> PlayerRecord | None:
        r = self._conn.execute("SELECT * FROM players WHERE pid = ?", (pid,)).fetchone()
        return self._row_to_player(r) if r else None

    def create_player(self, account_id: int, name: str) -> tuple[bool, PlayerRecord | str]:
        ok_name, clean = validate_player_name(name)
        if not ok_name:
            return False, "ERR_INVALIDLETTER"
        if is_player_name_taken(self._conn, clean):
            return False, "ERR_ALREADYEXISTS"
        now = int(time.time())
        cur = self._conn.cursor()
        try:
            cur.execute("INSERT INTO players (account_id, name, created_at) VALUES (?, ?, ?)", (account_id, clean, now))
        except sqlite3.IntegrityError:
            return False, "ERR_ALREADYEXISTS"
        self._conn.commit()
        rec = self.get_player_by_pid(int(cur.lastrowid))
        assert rec is not None
        return True, rec

    def update_player_profile(
        self,
        pid: int,
        *,
        favorite_team: str | None = None,
        favorite_player: str | None = None,
        intro: str | None = None,
        is_enable_mypes: int | None = None,
    ) -> PlayerRecord | None:
        p = self.get_player_by_pid(pid)
        if not p:
            return None
        ft = p.favorite_team if favorite_team is None else str(favorite_team)[:64]
        fp = p.favorite_player if favorite_player is None else str(favorite_player)[:64]
        it = p.intro if intro is None else str(intro)[:256]
        mp = p.is_enable_mypes if is_enable_mypes is None else int(bool(is_enable_mypes))
        self._conn.execute(
            """
            UPDATE players
               SET favorite_team = ?,
                   favorite_player = ?,
                   intro = ?,
                   is_enable_mypes = ?
             WHERE pid = ?
            """,
            (ft, fp, it, mp, pid),
        )
        self._conn.commit()
        return self.get_player_by_pid(pid)

    def _sync_myclub_gp_in_tx(self, pid: int, new_gp: int, delta_gp: int, reason: str) -> None:
        now = int(time.time())
        cur = self._conn.execute(
            "UPDATE myclub_profiles SET gp = ?, updated_at = ? WHERE pid = ?",
            (new_gp, now, pid),
        )
        if cur.rowcount > 0 and delta_gp != 0:
            self._conn.execute(
                """
                INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at)
                VALUES (?, ?, 0, ?, ?)
                """,
                (pid, int(delta_gp), str(reason or "gp_achievement")[:64], now),
            )

    def update_player_gp_achievement(
        self,
        pid: int,
        *,
        gp_delta: int = 0,
        all_gp: int | None = None,
        achievement_bits: list[int] | None = None,
        reason: str = "gp_achievement",
    ) -> PlayerRecord | None:
        p = self.get_player_by_pid(pid)
        if not p:
            return None
        new_gp = max(0, int(all_gp) if all_gp is not None else p.gp + int(gp_delta))
        merged = (
            diff_new_achievements(p.achievement_bits, achievement_bits)[0]
            if achievement_bits is not None
            else normalize_achievement_bits(p.achievement_bits)
        )
        with self._conn:
            self._conn.execute(
                "UPDATE players SET gp = ?, achievement_bits = ? WHERE pid = ?",
                (new_gp, json.dumps(merged), pid),
            )
            self._sync_myclub_gp_in_tx(pid, new_gp, new_gp - p.gp, reason)
        return self.get_player_by_pid(pid)

    def apply_gp_achievement_bits(
        self,
        pid: int,
        incoming_bits: list[int],
        *,
        reason: str = "gp_achievement",
    ) -> tuple[PlayerRecord | None, list[int], int]:
        """Atomically OR incoming GP achievement bits and award Konami GP once per new bit."""
        p = self.get_player_by_pid(pid)
        if not p:
            return None, [], 0
        merged, unlocked, reward_gp = diff_new_achievements(p.achievement_bits, incoming_bits)
        new_gp = max(0, p.gp + reward_gp)
        if unlocked or merged != p.achievement_bits:
            with self._conn:
                self._conn.execute(
                    "UPDATE players SET gp = ?, achievement_bits = ? WHERE pid = ?",
                    (new_gp, json.dumps(merged), pid),
                )
                self._sync_myclub_gp_in_tx(pid, new_gp, reward_gp, reason)
        return self.get_player_by_pid(pid), unlocked, reward_gp

    def resolve_login_account(self, login_username: str) -> int:
        """Resolve login username through account_bindings (supports server-side logout/switch)."""
        cur = self._conn.cursor()
        now = int(time.time())
        binding = cur.execute(
            "SELECT active_account_id FROM account_bindings WHERE login_username = ?",
            (login_username,),
        ).fetchone()
        if binding is not None:
            bound_id = int(binding["active_account_id"])
            if bound_id > 0:
                exists = cur.execute("SELECT id FROM accounts WHERE id = ?", (bound_id,)).fetchone()
                if exists:
                    cur.execute("UPDATE accounts SET last_login_at = ? WHERE id = ?", (now, bound_id))
                    self._conn.commit()
                    return bound_id
            # bound_id == 0 means user clicked "Logout & Create New Account"
            slot = 2
            while True:
                candidate = f"{login_username}#slot{slot}"
                if not cur.execute("SELECT id FROM accounts WHERE username = ?", (candidate,)).fetchone():
                    break
                slot += 1
            cur.execute(
                "INSERT INTO accounts (username, steam_id, created_at, last_login_at) VALUES (?, '', ?, ?)",
                (candidate, now, now),
            )
            new_id = int(cur.lastrowid)
            cur.execute(
                "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, ?)",
                (login_username, new_id),
            )
            self._conn.commit()
            return new_id

        acc_id = self.get_or_create_account(login_username)
        cur.execute(
            "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, ?)",
            (login_username, acc_id),
        )
        self._conn.commit()
        return acc_id

    def prepare_new_account_on_next_login(self, login_username: str | None = None) -> int:
        """Mark login_username (or all bound logins) to create a fresh account on next login."""
        cur = self._conn.cursor()
        if login_username:
            cur.execute(
                "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, 0)",
                (login_username,),
            )
            self._conn.commit()
            return 1
        rows = cur.execute("SELECT login_username FROM account_bindings").fetchall()
        if rows:
            cur.execute("UPDATE account_bindings SET active_account_id = 0")
            self._conn.commit()
            return len(rows)
        accs = cur.execute(
            "SELECT username FROM accounts WHERE username NOT LIKE 'steam_%' AND username NOT LIKE '%#slot%'"
        ).fetchall()
        for r in accs:
            cur.execute(
                "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, 0)",
                (str(r["username"]),),
            )
        self._conn.commit()
        return len(accs)

    def switch_active_account(self, account_id: int, login_username: str | None = None) -> bool:
        cur = self._conn.cursor()
        row = cur.execute("SELECT id, username FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if not row:
            return False
        if login_username:
            cur.execute(
                "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, ?)",
                (login_username, account_id),
            )
        else:
            existing = cur.execute("SELECT login_username FROM account_bindings").fetchall()
            if existing:
                cur.execute("UPDATE account_bindings SET active_account_id = ?", (account_id,))
            else:
                base_user = str(row["username"]).split("#slot", 1)[0]
                cur.execute(
                    "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, ?)",
                    (base_user, account_id),
                )
        self._conn.commit()
        return True

    def list_accounts_summary(self) -> list[dict[str, object]]:
        rows = self._conn.execute(
            """
            SELECT a.id AS account_id, a.username, a.steam_id, a.language, a.last_login_at,
                   a.role, CASE WHEN COALESCE(a.password_hash, '') != '' THEN 1 ELSE 0 END AS has_password,
                   COALESCE(pa.filename, '') AS profile_avatar_file,
                   COALESCE(ll.launcher_id, '') AS launcher_id,
                   p.pid, p.name AS player_name, p.gp, p.rating, p.avatar_data_size,
                   CASE WHEN EXISTS (
                       SELECT 1 FROM account_bindings b WHERE b.active_account_id = a.id
                   ) THEN 1 ELSE 0 END AS is_active
              FROM accounts a
              LEFT JOIN player_profile_avatars pa ON pa.account_id = a.id
              LEFT JOIN launcher_links ll ON ll.account_id = a.id
              LEFT JOIN players p ON p.account_id = a.id
             WHERE a.username NOT LIKE 'steam_%'
             ORDER BY a.id ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]

    def update_player_avatar(
        self,
        pid: int,
        avatar_data: str,
        avatar_md5: str,
        avatar_data_size: int = 0,
    ) -> None:
        self._conn.execute(
            "UPDATE players SET avatar_data = ?, avatar_data_size = ?, avatar_md5 = ? WHERE pid = ?",
            (avatar_data, int(avatar_data_size), avatar_md5, pid),
        )
        self._conn.commit()

    def set_player_gameplan(
        self,
        pid: int,
        mode: str,
        gameplan_data_size: int,
        gameplan_data: str,
    ) -> None:
        clean_mode = (mode or "DEFAULT").strip()[:32] or "DEFAULT"
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO player_gameplans (pid, mode, gameplan_data_size, gameplan_data, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(pid, mode) DO UPDATE SET
                    gameplan_data_size = excluded.gameplan_data_size,
                    gameplan_data = excluded.gameplan_data,
                    updated_at = excluded.updated_at
                """,
                (int(pid), clean_mode, int(gameplan_data_size), str(gameplan_data), int(time.time())),
            )

    def get_player_gameplan(self, pid: int, mode: str) -> tuple[int, str]:
        clean_mode = (mode or "DEFAULT").strip()[:32] or "DEFAULT"
        row = self._conn.execute(
            "SELECT gameplan_data_size, gameplan_data FROM player_gameplans WHERE pid = ? AND mode = ?",
            (int(pid), clean_mode),
        ).fetchone()
        if row is None:
            return 0, ""
        return int(row["gameplan_data_size"] or 0), str(row["gameplan_data"] or "")
