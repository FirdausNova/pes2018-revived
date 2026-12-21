"""SQLite DDL statements for PES 2018 myClub tables."""

from __future__ import annotations

MYCLUB_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS myclub_schema_version (
    version INTEGER PRIMARY KEY,
    applied_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_profiles (
    pid INTEGER PRIMARY KEY,
    gp INTEGER NOT NULL DEFAULT 10000,
    pes_point INTEGER NOT NULL DEFAULT 250,
    progress_status TEXT NOT NULL DEFAULT 'PROGRESS_CONTINUE_MYCLUB',
    team_name TEXT NOT NULL DEFAULT 'PES 18 Revived FC',
    team_name_short TEXT NOT NULL DEFAULT 'REV',
    base_team_id INTEGER NOT NULL DEFAULT 108,
    main_squad_id INTEGER NOT NULL DEFAULT 0,
    cloud_squad_id INTEGER NOT NULL DEFAULT 0,
    player_slot_max INTEGER NOT NULL DEFAULT 50,
    scout_slot_max INTEGER NOT NULL DEFAULT 50,
    total_get_player_num INTEGER NOT NULL DEFAULT 18,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_economy_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    delta_gp INTEGER NOT NULL DEFAULT 0,
    delta_coins INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_players (
    pid INTEGER NOT NULL,
    gameplayer_id INTEGER NOT NULL,
    level INTEGER NOT NULL DEFAULT 1,
    level_limit INTEGER NOT NULL DEFAULT 30,
    exp_total INTEGER NOT NULL DEFAULT 0,
    contract_term INTEGER NOT NULL DEFAULT 900,
    tiredness INTEGER NOT NULL DEFAULT 0,
    uniform_number INTEGER NOT NULL DEFAULT 1,
    games INTEGER NOT NULL DEFAULT 0,
    goals INTEGER NOT NULL DEFAULT 0,
    assists INTEGER NOT NULL DEFAULT 0,
    is_protected INTEGER NOT NULL DEFAULT 0,
    affinity INTEGER NOT NULL DEFAULT 80,
    PRIMARY KEY (pid, gameplayer_id)
);

CREATE TABLE IF NOT EXISTS myclub_coaches (
    coach_unique_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    coach_id INTEGER NOT NULL,
    contract_term INTEGER NOT NULL DEFAULT 25,
    management INTEGER NOT NULL DEFAULT 420,
    adaptability INTEGER NOT NULL DEFAULT 75,
    adaptability_rate INTEGER NOT NULL DEFAULT 100000,
    current_point_division INTEGER NOT NULL DEFAULT 0,
    current_point_sim INTEGER NOT NULL DEFAULT 0,
    current_point_vscom INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS myclub_squads (
    squad_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    name TEXT NOT NULL DEFAULT 'Squad 1',
    coach_unique_id INTEGER NOT NULL DEFAULT 0,
    coach_unique_ids_json TEXT NOT NULL DEFAULT '',
    member_ids_json TEXT NOT NULL DEFAULT '[]',
    gameplan_data TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS myclub_inbox (
    present_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    title TEXT NOT NULL,
    item_type TEXT NOT NULL DEFAULT 'GP',
    amount INTEGER NOT NULL DEFAULT 0,
    claimed INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS myclub_items (
    pid INTEGER NOT NULL,
    item_type TEXT NOT NULL,
    item_variation TEXT NOT NULL DEFAULT 'NONE',
    item_effect_arg INTEGER NOT NULL DEFAULT 0,
    count INTEGER NOT NULL DEFAULT 0,
    pes_point_price INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, item_type, item_variation)
);

CREATE TABLE IF NOT EXISTS myclub_staff (
    staff_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    gameplayer_id INTEGER NOT NULL,
    gameplayer_level INTEGER NOT NULL DEFAULT 1,
    registered_position TEXT NOT NULL DEFAULT 'CMF',
    position_json TEXT NOT NULL DEFAULT '[]',
    stronger_foot TEXT NOT NULL DEFAULT 'STRONGER_FOOT_RIGHT',
    overall INTEGER NOT NULL DEFAULT 65,
    ability_json TEXT NOT NULL DEFAULT '[]',
    play_style TEXT NOT NULL DEFAULT 'PLAY_STYLE_NONE',
    nation_id INTEGER NOT NULL DEFAULT 0,
    club_team_id INTEGER NOT NULL DEFAULT 0,
    base_exp INTEGER NOT NULL DEFAULT 1200
);

CREATE TABLE IF NOT EXISTS myclub_player_numbers (
    pid INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    number INTEGER NOT NULL,
    PRIMARY KEY (pid, player_id)
);

CREATE TABLE IF NOT EXISTS myclub_profile_extras (
    pid INTEGER PRIMARY KEY,
    commentary_id INTEGER NOT NULL DEFAULT 0,
    hometown_nation_id INTEGER NOT NULL DEFAULT 0,
    hometown_label TEXT NOT NULL DEFAULT '',
    hometown_name TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS myclub_owned_agents (
    pid INTEGER NOT NULL,
    agent_id INTEGER NOT NULL,
    agent_type TEXT NOT NULL DEFAULT 'SCOUT',
    skill TEXT NOT NULL DEFAULT 'SPECIAL',
    grade INTEGER NOT NULL DEFAULT 3,
    team_id INTEGER NOT NULL DEFAULT 0,
    nation_id INTEGER NOT NULL DEFAULT 0,
    count INTEGER NOT NULL DEFAULT 1,
    target_level INTEGER NOT NULL DEFAULT 1,
    name TEXT NOT NULL DEFAULT '',
    sell_gp INTEGER NOT NULL DEFAULT 0,
    bgm_id INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, agent_id, agent_type, skill, grade, team_id, nation_id)
);

CREATE TABLE IF NOT EXISTS myclub_agent_usage (
    pid INTEGER NOT NULL,
    agent_id INTEGER NOT NULL,
    use_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, agent_id)
);

CREATE TABLE IF NOT EXISTS myclub_rental_players (
    pid INTEGER NOT NULL,
    gameplayer_id INTEGER NOT NULL,
    contract_term INTEGER NOT NULL DEFAULT 900,
    rented_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, gameplayer_id)
);

CREATE TABLE IF NOT EXISTS myclub_auctions (
    product_id INTEGER PRIMARY KEY AUTOINCREMENT,
    scout_id INTEGER NOT NULL,
    skill TEXT NOT NULL,
    grade INTEGER NOT NULL,
    team_id INTEGER NOT NULL DEFAULT 0,
    nation_id INTEGER NOT NULL DEFAULT 0,
    price_start INTEGER NOT NULL DEFAULT 1000,
    price_now INTEGER NOT NULL DEFAULT 1000,
    second_price INTEGER NOT NULL DEFAULT 0,
    third_price INTEGER NOT NULL DEFAULT 0,
    bid_num INTEGER NOT NULL DEFAULT 0,
    highest_bidder_pid INTEGER NOT NULL DEFAULT 0,
    start_time INTEGER NOT NULL,
    end_time INTEGER NOT NULL,
    finalround_end_time INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_auction_bids (
    product_id INTEGER NOT NULL,
    pid INTEGER NOT NULL,
    bid_gp INTEGER NOT NULL DEFAULT 0,
    reservation_gp INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (product_id, pid)
);

CREATE TABLE IF NOT EXISTS myclub_auction_watch (
    pid INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (pid, product_id)
);

CREATE TABLE IF NOT EXISTS myclub_auction_wish (
    wishlist_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    skill TEXT NOT NULL,
    grade INTEGER NOT NULL,
    team_id INTEGER NOT NULL DEFAULT 0,
    nation_id INTEGER NOT NULL DEFAULT 0,
    priority INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_auction_refunds (
    refund_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    amount_gp INTEGER NOT NULL,
    claimed INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_custom_agents (
    agent_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    gp INTEGER NOT NULL DEFAULT 10000,
    pes_point INTEGER NOT NULL DEFAULT 250,
    target_level INTEGER NOT NULL DEFAULT 30,
    limit_count INTEGER NOT NULL DEFAULT 0,
    bgm_id INTEGER NOT NULL DEFAULT 1,
    pos_filter TEXT NOT NULL DEFAULT '',
    min_rarity INTEGER NOT NULL DEFAULT 0,
    max_rarity INTEGER NOT NULL DEFAULT 4,
    league_filter TEXT NOT NULL DEFAULT '',
    team_id INTEGER NOT NULL DEFAULT 0,
    team_ids TEXT NOT NULL DEFAULT '',
    nation_id INTEGER NOT NULL DEFAULT 0,
    player_ids TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_vscom_state (
    pid INTEGER PRIMARY KEY,
    cpu_level TEXT NOT NULL DEFAULT 'NORMAL',
    match_num INTEGER NOT NULL DEFAULT 0,
    win_num INTEGER NOT NULL DEFAULT 0,
    draw_num INTEGER NOT NULL DEFAULT 0,
    lose_num INTEGER NOT NULL DEFAULT 0,
    cont_win_num INTEGER NOT NULL DEFAULT 0,
    cont_win_max INTEGER NOT NULL DEFAULT 0,
    goal INTEGER NOT NULL DEFAULT 0,
    lost_goal INTEGER NOT NULL DEFAULT 0,
    level_streak INTEGER NOT NULL DEFAULT 0,
    first_win_day TEXT NOT NULL DEFAULT '',
    last_bonus_json TEXT NOT NULL DEFAULT '',
    last_exp_json TEXT NOT NULL DEFAULT '',
    bonus_claimed INTEGER NOT NULL DEFAULT 1,
    updated_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS myclub_match_dedup (
    match_key TEXT PRIMARY KEY,
    pid INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_compev_catalog (
    compe_id INTEGER PRIMARY KEY,
    compe_mode TEXT NOT NULL DEFAULT 'EVENT_COM_COMPE',
    compe_kind TEXT NOT NULL DEFAULT 'KO',
    compe_license TEXT NOT NULL DEFAULT 'NO_LICENSE',
    compe_name TEXT NOT NULL,
    cpu_level TEXT NOT NULL DEFAULT 'NORMAL',
    clear_match_num INTEGER NOT NULL DEFAULT 3,
    clear_win_point INTEGER NOT NULL DEFAULT 9,
    first_reward_gp INTEGER NOT NULL DEFAULT 10000,
    repeat_reward_gp INTEGER NOT NULL DEFAULT 2000,
    opponents_json TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS myclub_compev_entries (
    pid INTEGER NOT NULL,
    compe_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'PROGRESS',
    result TEXT NOT NULL DEFAULT 'NORESULT',
    is_active INTEGER NOT NULL DEFAULT 0,
    cpu_level TEXT NOT NULL DEFAULT 'NORMAL',
    cleared_count INTEGER NOT NULL DEFAULT 0,
    match_history_json TEXT NOT NULL DEFAULT '[]',
    updated_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, compe_id)
);

CREATE TABLE IF NOT EXISTS myclub_division_seasons (
    pid INTEGER NOT NULL,
    is_coach INTEGER NOT NULL DEFAULT 0,
    season_no INTEGER NOT NULL DEFAULT 1,
    division INTEGER NOT NULL DEFAULT 12,
    season_points INTEGER NOT NULL DEFAULT 0,
    matches_played INTEGER NOT NULL DEFAULT 0,
    win_num INTEGER NOT NULL DEFAULT 0,
    draw_num INTEGER NOT NULL DEFAULT 0,
    lose_num INTEGER NOT NULL DEFAULT 0,
    cont_win INTEGER NOT NULL DEFAULT 0,
    cont_win_max INTEGER NOT NULL DEFAULT 0,
    rating INTEGER NOT NULL DEFAULT 400,
    updated_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, is_coach)
);

CREATE TABLE IF NOT EXISTS myclub_division_matches (
    match_row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    is_coach INTEGER NOT NULL DEFAULT 0,
    season_no INTEGER NOT NULL,
    enemy_name TEXT NOT NULL DEFAULT '',
    enemy_team_id INTEGER NOT NULL DEFAULT 0,
    enemy_side TEXT NOT NULL DEFAULT 'AWAY',
    home_score INTEGER NOT NULL DEFAULT 0,
    away_score INTEGER NOT NULL DEFAULT 0,
    win_lose TEXT NOT NULL DEFAULT 'DRAW',
    division_point INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS myclub_match_ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    gameplayer_id INTEGER NOT NULL,
    rating INTEGER NOT NULL DEFAULT 60,
    created_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS myclub_achievements (
    pid INTEGER NOT NULL,
    category TEXT NOT NULL,
    value INTEGER NOT NULL DEFAULT 0,
    received_level INTEGER NOT NULL DEFAULT 0,
    is_new INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, category)
);

CREATE TABLE IF NOT EXISTS myclub_login_bonus (
    pid INTEGER PRIMARY KEY,
    last_claim_day TEXT NOT NULL DEFAULT '',
    day_index INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS myclub_custom_news (
    announce_id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'EVENT',
    category TEXT NOT NULL DEFAULT 'CAMPAIGN',
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    begin_date INTEGER NOT NULL DEFAULT 0,
    end_date INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS myclub_news_reads (
    pid INTEGER NOT NULL,
    announce_id INTEGER NOT NULL,
    read_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, announce_id)
);

CREATE TABLE IF NOT EXISTS myclub_cloud_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    opponent_name TEXT NOT NULL DEFAULT 'COM',
    opponent_team_id INTEGER NOT NULL DEFAULT 101,
    home_score INTEGER NOT NULL DEFAULT 0,
    away_score INTEGER NOT NULL DEFAULT 0,
    outcome TEXT NOT NULL DEFAULT 'DRAW',
    claimed INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL DEFAULT 0
);
"""
