"""SteamID64 parsing, safe account linkage, admin relink/unlink, and backfill mixin.

Security note:
  Direct `CMD_LOGIN.username` SteamID64 linkage is UNAUTHENTICATED because PES 2018 TCP
  `CMD_LOGIN` performs no Valve Steamworks ticket verification. It is intended for
  LAN / trusted-player servers only.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
from typing import Any

from .models import AccountRecord

log = logging.getLogger("pes18.steam_link")

# Standard Steam individual account SteamID64 range:
#   0x0110000100000000 (76561197960265728) .. 0x01100001FFFFFFFF (76561202255233023)
STEAMID64_MIN = 0x0110000100000000
STEAMID64_MAX = 0x01100001FFFFFFFF

_DEC_STEAM_RE = re.compile(r"^\d{17}$")
_HEX_STEAM_RE = re.compile(r"^(?:0[xX])?([0-9a-fA-F]{15})$")
_SUFFIX_RE = re.compile(r"(?:#slot\d+|_p\d+)$", re.IGNORECASE)


def parse_decimal_steam_id64(raw: str | None) -> str:
    """Parse a strict 17-digit decimal SteamID64, returning canonical string or ''."""
    s = str(raw or "").strip()
    if not _DEC_STEAM_RE.match(s):
        return ""
    val = int(s)
    if STEAMID64_MIN <= val <= STEAMID64_MAX:
        return s
    return ""


def parse_steam_id64(raw: str | None) -> str:
    """Parse SteamID64 from 15-char hex (PES2018.exe CMD_LOGIN) or 17-digit decimal.

    Example: '110000100000666' (0x110000100000666) -> '76561197960267366'.
    Returns canonical 17-digit decimal string, or '' if invalid.
    """
    s = str(raw or "").strip()
    if not s:
        return ""
    dec = parse_decimal_steam_id64(s)
    if dec:
        return dec
    m = _HEX_STEAM_RE.match(s)
    if not m:
        return ""
    val = int(m.group(1), 16)
    if STEAMID64_MIN <= val <= STEAMID64_MAX:
        return str(val)
    return ""


def extract_base_login_username(username: str | None) -> str:
    """Strip server-side '#slotN' and '_pN' suffixes to recover the base login username."""
    base = str(username or "").strip()
    while True:
        trimmed = _SUFFIX_RE.sub("", base)
        if trimmed == base:
            return base
        base = trimmed


class LoginIpLeaseTracker:
    """Bounded in-memory (account_id, peer_ip) -> monotonic_ts lease tracker for LAN auth policy."""

    def __init__(self, max_entries: int = 512) -> None:
        self._max_entries = max(16, int(max_entries))
        self._leases: dict[tuple[int, str], float] = {}

    def record(self, account_id: int, client_ip: str, now: float | None = None) -> None:
        if not client_ip or int(account_id) <= 0:
            return
        ts = time.monotonic() if now is None else now
        self._leases[(int(account_id), client_ip)] = ts
        if len(self._leases) > self._max_entries:
            drop = len(self._leases) - self._max_entries
            for key, _ in sorted(self._leases.items(), key=lambda kv: kv[1])[:drop]:
                self._leases.pop(key, None)

    def has_recent(self, account_id: int, client_ip: str, lease_sec: int, now: float | None = None) -> bool:
        if not self._leases or not client_ip or int(account_id) <= 0:
            return False
        ts_now = time.monotonic() if now is None else now
        ttl = max(0, int(lease_sec))
        prune_ttl = max(ttl, 900)
        for key in [k for k, v in self._leases.items() if ts_now - v > prune_ttl]:
            self._leases.pop(key, None)
        recorded = self._leases.get((int(account_id), client_ip))
        return recorded is not None and (ts_now - recorded) <= ttl

    def clear(self) -> None:
        self._leases.clear()


class SteamLinkStoreMixin:
    """SQLite helpers for safe `accounts.steam_id` linkage, admin relink, and backfill.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
      - `self._row_to_account(row)`
    """

    _conn: sqlite3.Connection

    def _revoke_web_auth_for_account_in_tx(self, account_id: int) -> None:
        tables = {
            str(r["name"])
            for r in self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ('web_login_codes', 'web_sessions')"
            ).fetchall()
        }
        if "web_login_codes" in tables:
            self._conn.execute("DELETE FROM web_login_codes WHERE account_id = ?", (int(account_id),))
        if "web_sessions" in tables:
            self._conn.execute("DELETE FROM web_sessions WHERE account_id = ?", (int(account_id),))

    def get_account_by_steam_id(self, steam_id: str) -> AccountRecord | None:
        """Resolve a single unambiguous non-orphan account by canonical SteamID64."""
        sid = parse_steam_id64(steam_id)
        if not sid:
            return None
        rows = self._conn.execute(
            """
            SELECT * FROM accounts
             WHERE steam_id = ? AND username NOT LIKE 'steam_%'
             ORDER BY id ASC
             LIMIT 2
            """,
            (sid,),
        ).fetchall()
        if len(rows) != 1:
            return None
        return self._row_to_account(rows[0])  # type: ignore[attr-defined]

    def link_account_steam_id_if_unclaimed(self, account_id: int, raw_steam_id: str) -> bool:
        """Link `accounts.steam_id` from direct CMD_LOGIN username if unclaimed and empty.

        Invariants:
          - Never overwrites an existing non-empty `accounts.steam_id`.
          - Never steals a `steam_id` already linked to another non-`steam_%` account.
          - Never touches orphan `steam_%` rows.
        Note: Unauthenticated (LAN / trusted-player servers only).
        """
        sid = parse_steam_id64(raw_steam_id)
        if not sid or int(account_id) <= 0:
            return False
        aid = int(account_id)
        with self._conn:
            row = self._conn.execute(
                "SELECT id, username, steam_id FROM accounts WHERE id = ?",
                (aid,),
            ).fetchone()
            if row is None:
                return False
            uname = str(row["username"] or "")
            if uname.startswith("steam_") or str(row["steam_id"] or "").strip():
                return False
            holder = self._conn.execute(
                """
                SELECT id FROM accounts
                 WHERE steam_id = ? AND username NOT LIKE 'steam_%' AND id != ?
                 LIMIT 1
                """,
                (sid, aid),
            ).fetchone()
            if holder is not None:
                return False
            cur = self._conn.execute(
                "UPDATE accounts SET steam_id = ? WHERE id = ? AND (steam_id IS NULL OR steam_id = '')",
                (sid, aid),
            )
        if cur.rowcount == 1:
            log.info("Linked account_id=%d username=%s -> steam_id=%s", aid, uname, sid)
            return True
        return False

    def admin_set_account_steam_id(
        self,
        account_id: int,
        raw_steam_id: str,
        *,
        force_relink: bool = False,
    ) -> tuple[bool, str, int]:
        """Admin-only action to unlink (`raw_steam_id == ''`) or relink `accounts.steam_id`."""
        aid = int(account_id)
        if aid <= 0:
            return False, "Invalid account_id", 400
        cleaned = str(raw_steam_id or "").strip()
        target_sid = ""
        if cleaned:
            target_sid = parse_steam_id64(cleaned)
            if not target_sid:
                return False, "Invalid SteamID64 (expected 17-digit decimal or 15-char hex)", 400

        with self._conn:
            row = self._conn.execute(
                "SELECT id, username, steam_id FROM accounts WHERE id = ?",
                (aid,),
            ).fetchone()
            if row is None:
                return False, f"Account #{aid} not found", 404
            uname = str(row["username"] or "")
            old_sid = str(row["steam_id"] or "").strip()
            if uname.startswith("steam_"):
                return False, "Cannot modify legacy orphan steam_* row", 400

            if not target_sid:
                self._conn.execute("UPDATE accounts SET steam_id = '' WHERE id = ?", (aid,))
                self._revoke_web_auth_for_account_in_tx(aid)
                log.info("Admin unlinked steam_id=%r from account_id=%d (%s)", old_sid, aid, uname)
                return True, f"Unlinked SteamID from account #{aid} ({uname})", 200

            holder = self._conn.execute(
                """
                SELECT id, username FROM accounts
                 WHERE steam_id = ? AND username NOT LIKE 'steam_%' AND id != ?
                 LIMIT 1
                """,
                (target_sid, aid),
            ).fetchone()
            unlinked_msg = ""
            if holder is not None:
                hid = int(holder["id"])
                if not force_relink:
                    return (
                        False,
                        f"SteamID {target_sid} is already linked to account #{hid} ({holder['username']}); unlink first or enable force relink",
                        409,
                    )
                self._conn.execute("UPDATE accounts SET steam_id = '' WHERE id = ?", (hid,))
                self._revoke_web_auth_for_account_in_tx(hid)
                log.info("Admin force-unlinked steam_id=%s from account_id=%d (%s)", target_sid, hid, holder["username"])
                unlinked_msg = f" (unlinked from account #{hid})"

            self._conn.execute("UPDATE accounts SET steam_id = ? WHERE id = ?", (target_sid, aid))
            if old_sid != target_sid:
                self._revoke_web_auth_for_account_in_tx(aid)
            log.info("Admin linked account_id=%d (%s) -> steam_id=%s%s", aid, uname, target_sid, unlinked_msg)
            return True, f"Linked SteamID {target_sid} to account #{aid} ({uname}){unlinked_msg}", 200

    def backfill_unambiguous_steam_ids(self, *, dry_run: bool = False) -> dict[str, Any]:
        """Backfill `accounts.steam_id` ONLY for unambiguous single-account SteamIDs.

        Skips:
          - Any account that already has a non-empty `steam_id`.
          - Any SteamID already claimed by a non-`steam_%` account.
          - Any SteamID matched by >1 non-`steam_%` accounts (e.g. `#slot2`, `_p2` siblings).
        """
        rows = self._conn.execute(
            "SELECT id, username, steam_id FROM accounts WHERE username NOT LIKE 'steam_%' ORDER BY id ASC"
        ).fetchall()
        already_claimed: dict[str, list[int]] = {}
        candidates: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            aid = int(r["id"])
            uname = str(r["username"] or "")
            existing_sid = str(r["steam_id"] or "").strip()
            if existing_sid:
                norm_existing = parse_steam_id64(existing_sid) or existing_sid
                already_claimed.setdefault(norm_existing, []).append(aid)
            derived = parse_steam_id64(extract_base_login_username(uname))
            if derived:
                candidates.setdefault(derived, []).append(
                    {"account_id": aid, "username": uname, "steam_id": existing_sid}
                )

        updated: list[dict[str, Any]] = []
        skipped_ambiguous: list[dict[str, Any]] = []
        skipped_claimed: list[dict[str, Any]] = []

        with self._conn:
            for sid, group in sorted(candidates.items()):
                if sid in already_claimed:
                    skipped_claimed.append({"steam_id": sid, "claimed_by": already_claimed[sid]})
                    log.info("Backfill skipped steam_id=%s (already claimed by %s)", sid, already_claimed[sid])
                    continue
                if len(group) != 1:
                    ids = [g["account_id"] for g in group]
                    skipped_ambiguous.append({"steam_id": sid, "account_ids": ids})
                    log.warning("Backfill skipped ambiguous steam_id=%s (accounts=%s)", sid, ids)
                    continue
                target = group[0]
                if target["steam_id"]:
                    continue
                if not dry_run:
                    cur = self._conn.execute(
                        "UPDATE accounts SET steam_id = ? WHERE id = ? AND (steam_id IS NULL OR steam_id = '')",
                        (sid, target["account_id"]),
                    )
                    if cur.rowcount != 1:
                        continue
                entry = {"account_id": target["account_id"], "username": target["username"], "steam_id": sid}
                updated.append(entry)
                log.info(
                    "Backfill %s account_id=%d username=%s -> steam_id=%s",
                    "would update" if dry_run else "updated",
                    entry["account_id"],
                    entry["username"],
                    sid,
                )

        return {
            "dry_run": dry_run,
            "updated": updated,
            "skipped_ambiguous": skipped_ambiguous,
            "skipped_claimed": skipped_claimed,
        }
