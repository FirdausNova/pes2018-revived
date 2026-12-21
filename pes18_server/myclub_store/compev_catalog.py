"""Seeded catalog definitions for myClub VS COM & Online Challenge Cups (COMPEV)."""

from __future__ import annotations

from typing import Any

# Seeded VS COM (EVENT_COM_COMPE: 5001..5003) and Online (EVENT_COMPE: 5101..5102) Challenge Cups
# Balanced to authentic Konami PES 2018 myClub reward scale (5k/10k/15k GP first clear, 500..1,500 repeat)
DEFAULT_COMPEV_CUPS: tuple[dict[str, Any], ...] = (
    {
        "compe_id": 5001, "compe_mode": "EVENT_COM_COMPE", "compe_kind": "ONEMATCH",
        "compe_license": "NO_LICENSE", "compe_name": "Step-Up Trial (VS COM)",
        "cpu_level": "NORMAL", "clear_match_num": 1, "clear_win_point": 3,
        "first_reward_gp": 5000, "repeat_reward_gp": 500,
        "opponents": [{"team_id": 101, "name": "ARSENAL FC", "short": "ARS", "cpu_level": "NORMAL"}],
    },
    {
        "compe_id": 5002, "compe_mode": "EVENT_COM_COMPE", "compe_kind": "KO",
        "compe_license": "NO_LICENSE", "compe_name": "European Champions Challenge",
        "cpu_level": "HARD", "clear_match_num": 3, "clear_win_point": 9,
        "first_reward_gp": 10000, "repeat_reward_gp": 1000,
        "opponents": [
            {"team_id": 101, "name": "ARSENAL FC", "short": "ARS", "cpu_level": "NORMAL"},
            {"team_id": 120, "name": "JUVENTUS FC", "short": "JUV", "cpu_level": "HARD"},
            {"team_id": 109, "name": "REAL MADRID", "short": "RMA", "cpu_level": "VERYHARD"},
        ],
    },
    {
        "compe_id": 5003, "compe_mode": "EVENT_COM_COMPE", "compe_kind": "LEAGUE",
        "compe_license": "NO_LICENSE", "compe_name": "Superstar Legends Cup",
        "cpu_level": "VERYHARD", "clear_match_num": 3, "clear_win_point": 6,
        "first_reward_gp": 15000, "repeat_reward_gp": 1500,
        "opponents": [
            {"team_id": 172, "name": "ATLETICO MADRID", "short": "ATM", "cpu_level": "HARD"},
            {"team_id": 114, "name": "PARIS SG", "short": "PSG", "cpu_level": "VERYHARD"},
            {"team_id": 108, "name": "FC BARCELONA", "short": "FCB", "cpu_level": "HARDEST"},
        ],
    },
    {
        "compe_id": 5101, "compe_mode": "EVENT_COMPE", "compe_kind": "ONEMATCH",
        "compe_license": "NO_LICENSE", "compe_name": "Online Step-Up Challenge",
        "cpu_level": "NORMAL", "clear_match_num": 1, "clear_win_point": 3,
        "first_reward_gp": 5000, "repeat_reward_gp": 500,
        "opponents": [],
    },
    {
        "compe_id": 5102, "compe_mode": "EVENT_COMPE", "compe_kind": "LEAGUE",
        "compe_license": "NO_LICENSE", "compe_name": "Online Champions Challenge",
        "cpu_level": "NORMAL", "clear_match_num": 3, "clear_win_point": 4,
        "first_reward_gp": 10000, "repeat_reward_gp": 1000,
        "opponents": [],
    },
)
