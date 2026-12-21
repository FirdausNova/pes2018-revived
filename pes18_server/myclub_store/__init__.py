"""Modular SQLite persistence package for PES 2018 myClub."""

from __future__ import annotations

from .achievements import MYCLUB_ACHIEVEMENT_DEFS, MyClubAchievementsMixin
from .actions import MyClubActionsMixin
from .agents import MyClubAgentsMixin
from .auction_lists import MyClubAuctionListsMixin
from .auctions import MyClubAuctionsMixin
from .compev import MyClubCompevMixin
from .custom_agents import MyClubCustomAgentsMixin
from .divisions import MYCLUB_DIVISION_RULES, MYCLUB_SEASON_MATCH_LIMIT, MyClubDivisionsMixin
from .constants import (
    CONTRACT_MINUTES_PER_MATCH,
    DEFAULT_COACH_ADAPTABILITY_RATE,
    DEFAULT_COACH_CONTRACT_COINS,
    DEFAULT_COACH_CONTRACT_GP,
    DEFAULT_COACH_CONTRACT_TERM,
    DEFAULT_COACH_SELL_GP,
    DEFAULT_LEVEL_NEED_EXP,
    DEFAULT_LEVEL_STEP_EXP,
    DEFAULT_MYCLUB_COINS,
    DEFAULT_MYCLUB_GP,
    DEFAULT_PLAYER_CONTRACT_COINS,
    DEFAULT_PLAYER_CONTRACT_GP,
    DEFAULT_PLAYER_CONTRACT_TERM,
    DEFAULT_PLAYER_SELL_GP,
    EXTEND_SLOT_COINS,
    EXTEND_SLOT_GP,
    MYCLUB_SCHEMA_VERSION,
    PLAYER_LEVEL_MAX,
    PRESENT_RESULT_FAIL_DUPLICATE,
    PRESENT_RESULT_SUCCESS_ADDED,
    STARTER_COACH_IDS,
    STARTER_GK_IDS,
    STARTER_ITEMS,
    STARTER_OUTFIELD_IDS,
    VALID_PROGRESS_STATUSES,
)
from .economy import MyClubEconomyMixin, deterministic_starter_selection
from .onboarding import DAILY_LOGIN_BONUS_SCHEDULE, MyClubOnboardingMixin
from .progression import MyClubProgressionMixin
from .schema import MyClubSchemaMixin
from .squad import MyClubSquadMixin
from .training import MyClubTrainingMixin
from .vscom import MyClubVscomMixin
from .web_ops import MyClubWebOpsMixin

__all__ = [
    "CONTRACT_MINUTES_PER_MATCH",
    "DEFAULT_COACH_ADAPTABILITY_RATE",
    "DEFAULT_COACH_CONTRACT_COINS",
    "DEFAULT_COACH_CONTRACT_GP",
    "DEFAULT_COACH_CONTRACT_TERM",
    "DEFAULT_COACH_SELL_GP",
    "DEFAULT_LEVEL_NEED_EXP",
    "DEFAULT_LEVEL_STEP_EXP",
    "DEFAULT_MYCLUB_COINS",
    "DEFAULT_MYCLUB_GP",
    "DEFAULT_PLAYER_CONTRACT_COINS",
    "DEFAULT_PLAYER_CONTRACT_GP",
    "DEFAULT_PLAYER_CONTRACT_TERM",
    "DEFAULT_PLAYER_SELL_GP",
    "EXTEND_SLOT_COINS",
    "EXTEND_SLOT_GP",
    "MYCLUB_ACHIEVEMENT_DEFS",
    "MYCLUB_DIVISION_RULES",
    "MYCLUB_SCHEMA_VERSION",
    "MYCLUB_SEASON_MATCH_LIMIT",
    "MyClubStoreMixin",
    "PLAYER_LEVEL_MAX",
    "PRESENT_RESULT_FAIL_DUPLICATE",
    "PRESENT_RESULT_SUCCESS_ADDED",
    "STARTER_COACH_IDS",
    "STARTER_GK_IDS",
    "STARTER_ITEMS",
    "STARTER_OUTFIELD_IDS",
    "VALID_PROGRESS_STATUSES",
    "deterministic_starter_selection",
]


class MyClubStoreMixin(
    MyClubSchemaMixin,
    MyClubEconomyMixin,
    MyClubSquadMixin,
    MyClubActionsMixin,
    MyClubTrainingMixin,
    MyClubAgentsMixin,
    MyClubCustomAgentsMixin,
    MyClubAuctionsMixin,
    MyClubAuctionListsMixin,
    MyClubVscomMixin,
    MyClubProgressionMixin,
    MyClubCompevMixin,
    MyClubDivisionsMixin,
    MyClubAchievementsMixin,
    MyClubOnboardingMixin,
    MyClubWebOpsMixin,
):
    """Combined myClub persistence mixin composed into Database."""
