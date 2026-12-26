"""Verified PES 2018 player display name validation.

Rules verified from PES2018.exe (Patch 1.05.00, ImageBase 0x140000000):
  - Length: 1-16 Unicode codepoints (characters, not UTF-8 bytes)
    - MenuCreatingUserData TextInputConfig @ 0x142DC43F0 (init sub_1402951D0):
      max_length = 0x10 (16), flags = 1 (non-empty), input_mode = 1
    - SoftwareKeyboardImplWin UTF-8 codepoint counter sub_141263D80 and
      insertion limit check in sub_141262E80 (0x141263317..0x141263396)
  - Allowed characters: U+0020-U+007E and U+00A0-U+00FF
    (input_mode == 1 check in sub_141262BF0 at 0x141262c82..0x141262c9a,
    excluding control/DEL/C1 range U+0000-U+001F and U+007F-U+009F)
  - Leading/trailing ASCII spaces (U+0020) are trimmed; invalid values are
    rejected and never silently truncated.
"""

from __future__ import annotations

from typing import Any

PLAYER_NAME_MIN_LEN = 1
PLAYER_NAME_MAX_LEN = 16


def is_allowed_player_name_char(ch: str) -> bool:
    """Return True iff `ch` is in U+0020-U+007E or U+00A0-U+00FF."""
    cp = ord(ch)
    return (0x0020 <= cp <= 0x007E) or (0x00A0 <= cp <= 0x00FF)


def validate_player_name(raw: Any) -> tuple[bool, str]:
    """Validate and normalize a PES 2018 player display name.

    Returns `(True, cleaned_name)` if valid, or `(False, error_message)` if invalid.
    Trims leading/trailing ASCII spaces (U+0020) only so control characters such as
    '\\t', '\\n', or '\\r' at the edges are rejected rather than silently stripped.
    Never silently truncates.
    """
    if not isinstance(raw, str):
        return False, "Player name must be a string."
    cleaned = raw.strip(" ")
    if len(cleaned) < PLAYER_NAME_MIN_LEN:
        return False, f"Player name must be {PLAYER_NAME_MIN_LEN}-{PLAYER_NAME_MAX_LEN} characters."
    if len(cleaned) > PLAYER_NAME_MAX_LEN:
        return False, f"Player name must be at most {PLAYER_NAME_MAX_LEN} characters."
    for ch in cleaned:
        if not is_allowed_player_name_char(ch):
            return (
                False,
                "Player name contains unsupported characters (allowed: U+0020-U+007E, U+00A0-U+00FF).",
            )
    return True, cleaned


def is_player_name_taken(conn: Any, name: str, *, exclude_pid: int | None = None) -> bool:
    """Case-insensitive (ASCII + Latin-1) uniqueness check against `players.name`."""
    target = name.casefold()
    if exclude_pid is None:
        rows = conn.execute("SELECT name FROM players").fetchall()
    else:
        rows = conn.execute("SELECT name FROM players WHERE pid != ?", (int(exclude_pid),)).fetchall()
    return any(str(r["name"]).casefold() == target for r in rows)
