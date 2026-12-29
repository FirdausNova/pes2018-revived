"""Data models for accounts, players, and active match rooms."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class GoalTelemetry:
    """Deduplicated in-match goal event captured from CMD_ADD_SCORE."""

    gtimer: int
    side: str
    goal_gameplayer_id: int = 0
    goal_player_side: str = ""
    assist_gameplayer_id: int = 0
    assist_player_side: str = ""
    phase: str = ""


@dataclass
class AccountRecord:
    id: int
    username: str
    steam_id: str
    language: str
    psid_high: int
    psid_low: int
    xb1_device_id: str
    created_at: int
    last_login_at: int
    role: str = "player"
    has_password: bool = False
    password_updated_at: int = 0


@dataclass
class PlayerRecord:
    pid: int
    account_id: int
    name: str
    rating: int
    division: int
    point: int
    match_num: int
    created_at: int
    win_num: int = 0
    lose_num: int = 0
    draw_num: int = 0
    cont_win_num: int = 0
    cont_win_max_num: int = 0
    goal: int = 0
    lost_goal: int = 0
    manner: str = "AAA"
    disconnect_rate: str = "0"
    favorite_team: str = ""
    favorite_player: str = ""
    intro: str = ""
    is_enable_mypes: int = 0
    gp: int = 10000
    pes_point: int = 0
    achievement_bits: list[int] = field(default_factory=lambda: [0] * 16)
    avatar_data: str = ""
    avatar_data_size: int = 0
    avatar_md5: str = ""


@dataclass
class MatchRecord:
    id: int
    match_id: str
    room_id: int
    played_at: int
    home_pid: int
    away_pid: int
    home_name: str
    away_name: str
    home_team_id: int
    away_team_id: int
    home_score: int
    away_score: int
    home_pk: int
    away_pk: int
    winner_side: str
    gameend_reason: str
    match_category: str
    home_old_rating: int
    home_new_rating: int
    away_old_rating: int
    away_new_rating: int


@dataclass
class RoomRecord:
    room_id: int
    lobby_id: int
    owner_pid: int
    name: str
    match_type: str
    max_players: int
    password: str
    members: list[int]
    gameenv_bytes: bytes = b""
    state: str = "WAITING"
    game_no: int = 0
    is_anyplayers: str = "NO"
    is_select_gk: str = "NO"
    vs_com: str = "PL_VS_PL"
    is_original_player: str = "NO"
    is_invite_limit: str = "NO"
    auto_start_num: int = 0
    game_rating_limit: str = "NONE"
    is_multi_lobby: bool = False
    entries: dict[int, int] = field(default_factory=dict)
    member_sides: dict[int, str] = field(default_factory=dict)
    side_leaders: dict[str, int] = field(default_factory=dict)
    kicked_pids: set[int] = field(default_factory=set)
    listening: set[int] = field(default_factory=set)
    left_game: set[int] = field(default_factory=set)
    phases: dict[int, str] = field(default_factory=dict)
    teams: dict[int, int] = field(default_factory=dict)
    goals: set[tuple[int, str]] = field(default_factory=set)
    pk_goals: set[tuple[int, str]] = field(default_factory=set)
    goal_events: list[GoalTelemetry] = field(default_factory=list)
    phase_timers: dict[str, int] = field(default_factory=dict)
    shootout_gtimer: int | None = None
    verdict_pushed: bool = False
    verdict_body: dict[str, Any] | None = None
    abnormal_verdicts: dict[int, dict[str, Any]] = field(default_factory=dict)
    is_quick_match: bool = False
    matching_type: str = ""

    def side_for_player(self, pid: int) -> str:
        side = self.member_sides.get(pid)
        if side in ("HOME", "AWAY"):
            return side
        return "HOME" if pid == self.owner_pid else "AWAY"

    def active_participants(self) -> list[int]:
        if self.is_multi_lobby and self.entries:
            active = [m for m in self.members if m in self.entries]
            if active:
                return active
        return list(self.members)

    def reset_match_state(self) -> None:
        self.left_game.clear()
        self.phases.clear()
        self.teams.clear()
        self.goals.clear()
        self.pk_goals.clear()
        self.goal_events.clear()
        self.phase_timers.clear()
        self.shootout_gtimer = None
        self.verdict_pushed = False
        self.verdict_body = None
        self.abnormal_verdicts.clear()


@dataclass
class QuickMatchOption:
    """Per-player Quick Match filter settings (PES2018.exe sub_141A24520)."""

    is_pass_level: str = "NO"
    rating_level: str = "RATING_LEVEL_NONE"
    ping_level: str = "PING_LEVEL_NONE"
    team_class: str = "TEAM_NONE"
    is_league: str = "NO"
    is_team_power_lv: str = "NO"


@dataclass
class QuickMatchEntry:
    """Player queued for Quick Match / automatic matchmaking."""

    pid: int
    matching_type: str = "OC_QUICK"
    has_guestplayer: str = "NO"
    pass_level: int = 0
    is_pass_level: str = "NO"
    is_coach_mode: str = "NO"
    rating_level: str = "RATING_LEVEL_NONE"
    ping_level: str = "PING_LEVEL_NONE"
    class_type: str = "TEAM_NONE"
    use_team_class_type: str = "TEAM_NONE"
    is_team_power_lv: str = "NO"
    enqueued_at: float = 0.0
