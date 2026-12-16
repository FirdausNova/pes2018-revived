"""Modular SQLite persistence package for PES 2018 myClub."""

from __future__ import annotations

from .constants import (
    DEFAULT_LEVEL_NEED_EXP,
    DEFAULT_MYCLUB_COINS,
    DEFAULT_MYCLUB_GP,
    MYCLUB_SCHEMA_VERSION,
    PLAYER_LEVEL_MAX,
    STARTER_COACH_IDS,
    STARTER_GK_IDS,
    STARTER_OUTFIELD_IDS,
    VALID_PROGRESS_STATUSES,
)
from .economy import MyClubEconomyMixin, deterministic_starter_selection
from .schema import MyClubSchemaMixin
from .squad import MyClubSquadMixin

__all__ = [
    "DEFAULT_LEVEL_NEED_EXP",
    "DEFAULT_MYCLUB_COINS",
    "DEFAULT_MYCLUB_GP",
    "MYCLUB_SCHEMA_VERSION",
    "MyClubStoreMixin",
    "PLAYER_LEVEL_MAX",
    "STARTER_COACH_IDS",
    "STARTER_GK_IDS",
    "STARTER_OUTFIELD_IDS",
    "VALID_PROGRESS_STATUSES",
    "deterministic_starter_selection",
]


class MyClubStoreMixin(MyClubSchemaMixin, MyClubEconomyMixin, MyClubSquadMixin):
    """Combined myClub persistence mixin composed into Database."""
