"""Modular SQLite persistence package for PES LEAGUE mode."""

from __future__ import annotations

from .catalog import PesLeagueCatalogMixin
from .schema import DEFAULT_PESLEAGUE_COMPETITIONS, PesLeagueSchemaMixin
from .standings import PesLeagueStandingsMixin

__all__ = [
    "DEFAULT_PESLEAGUE_COMPETITIONS",
    "PesLeagueCatalogMixin",
    "PesLeagueSchemaMixin",
    "PesLeagueStandingsMixin",
    "PesLeagueStoreMixin",
]


class PesLeagueStoreMixin(
    PesLeagueSchemaMixin,
    PesLeagueCatalogMixin,
    PesLeagueStandingsMixin,
):
    """Combined SQLite store mixin for PES LEAGUE catalog, entries, and standings."""
