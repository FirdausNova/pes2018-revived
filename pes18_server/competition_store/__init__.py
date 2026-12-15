"""SQLite Online Competition (COMPLG) store package.

All competition enum values and field semantics were reverse-engineered directly
from PES2018.exe (sub_1402B5190..sub_1402B9ED0, CMD_GET_COMPLG_LIST @ 0x1419FB040,
CMD_GET_COMPLG_INFO @ 0x1419F6E10, CMD_GET_COMPLG_PRE_RESULTS @ 0x141A078B0).
"""

from __future__ import annotations

from .assets import CompetitionAssetsMixin
from .catalog import CompetitionCatalogMixin
from .constants import (
    COMPETITION_CYCLE_SECONDS,
    COMPETITION_MIN_REMAIN_IDLE_SECONDS,
    COMPETITION_TEMPLATES,
    MAX_COMP_ASSET_BYTES,
    MAX_DURATION_MINUTES,
    MIN_DURATION_MINUTES,
    PNG_MAGIC,
    VALID_ASSET_KINDS,
    VALID_COMPE_KINDS,
    VALID_COMPE_LICENSES,
    VALID_COMPE_MODES,
    VALID_CONDITIONS,
    VALID_GAMETIMES,
)
from .playoff import (
    CHAMPION_REWARD_GP,
    PLAYOFF_BRACKET_SEED_ORDER,
    ROUND_NAMES,
    RUNNER_UP_REWARD_GP,
    CompetitionPlayoffMixin,
)
from .schema import CompetitionSchemaMixin
from .standings import CompetitionStandingsMixin


class CompetitionStoreMixin(
    CompetitionSchemaMixin,
    CompetitionCatalogMixin,
    CompetitionAssetsMixin,
    CompetitionStandingsMixin,
    CompetitionPlayoffMixin,
):
    """Composed SQLite + in-memory store mixin for Online Competitions (COMPLG).

    Expects on `self` (provided by Database):
      - `self._conn`: sqlite3.Connection
      - `self.get_player_by_pid(pid)`
    """


__all__ = [
    "CHAMPION_REWARD_GP",
    "COMPETITION_CYCLE_SECONDS",
    "COMPETITION_MIN_REMAIN_IDLE_SECONDS",
    "COMPETITION_TEMPLATES",
    "MAX_COMP_ASSET_BYTES",
    "MAX_DURATION_MINUTES",
    "MIN_DURATION_MINUTES",
    "PLAYOFF_BRACKET_SEED_ORDER",
    "PNG_MAGIC",
    "ROUND_NAMES",
    "RUNNER_UP_REWARD_GP",
    "VALID_ASSET_KINDS",
    "VALID_COMPE_KINDS",
    "VALID_COMPE_LICENSES",
    "VALID_COMPE_MODES",
    "VALID_CONDITIONS",
    "VALID_GAMETIMES",
    "CompetitionStoreMixin",
]
