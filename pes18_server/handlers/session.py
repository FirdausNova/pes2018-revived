"""Per-connection session state for PES 2018 TCP clients."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ClientSession:
    peer: str
    challenge_code: str = ""
    account_id: int | None = None
    username: str = ""
    current_pid: int | None = None
    current_lobby_id: int | None = None
    seq_out: int = 1
    enhanced_mode: bool = False
    in_coop_mode: bool = False
    extra: dict[str, Any] = field(default_factory=dict)
    pending_pushes: list[dict[str, Any]] = field(default_factory=list)
