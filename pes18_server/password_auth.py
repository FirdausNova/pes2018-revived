"""Stdlib-only password hashing (hashlib.scrypt + random salt) and account role constants."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from typing import Any

PASSWORD_MIN_LEN = 8
PASSWORD_MAX_LEN = 128

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SCRYPT_MAXMEM = 32 * 1024 * 1024
SALT_BYTES = 16

VALID_ACCOUNT_ROLES: frozenset[str] = frozenset({"player", "admin"})

_DUMMY_SALT = b"pes18_revived_dummy_salt_v1_0000"[:SALT_BYTES]


def validate_password_policy(raw: Any) -> tuple[bool, str]:
    """Validate plaintext password (8-128 chars, no ASCII control chars, never stripped)."""
    if not isinstance(raw, str):
        return False, "Password must be a string."
    if len(raw) < PASSWORD_MIN_LEN:
        return False, f"Password must be at least {PASSWORD_MIN_LEN} characters."
    if len(raw) > PASSWORD_MAX_LEN:
        return False, f"Password must be at most {PASSWORD_MAX_LEN} characters."
    for ch in raw:
        cp = ord(ch)
        if cp < 0x20 or cp == 0x7F:
            return False, "Password contains unsupported control characters."
    return True, raw


def hash_password(password: str) -> str:
    """Hash a password with hashlib.scrypt and a fresh 16-byte cryptographic salt."""
    salt = secrets.token_bytes(SALT_BYTES)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAXMEM,
        dklen=SCRYPT_DKLEN,
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    dk_b64 = base64.b64encode(dk).decode("ascii")
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt_b64}${dk_b64}"


def dummy_verify_password(password: str) -> None:
    """Spend equivalent scrypt work to mitigate user-enumeration timing side-channels."""
    raw = password if isinstance(password, str) else ""
    hashlib.scrypt(
        raw[:PASSWORD_MAX_LEN].encode("utf-8", errors="ignore"),
        salt=_DUMMY_SALT,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAXMEM,
        dklen=SCRYPT_DKLEN,
    )


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification of a password against a stored scrypt hash string."""
    if not isinstance(password, str) or not isinstance(stored_hash, str) or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = base64.b64decode(parts[4].encode("ascii"), validate=True)
        expected = base64.b64decode(parts[5].encode("ascii"), validate=True)
    except Exception:
        return False
    if n < 1024 or (n & (n - 1)) != 0 or r < 1 or p < 1 or not salt or not expected:
        return False
    try:
        computed = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            maxmem=max(SCRYPT_MAXMEM, 128 * n * r * 2),
            dklen=len(expected),
        )
    except ValueError:
        return False
    return hmac.compare_digest(computed, expected)
