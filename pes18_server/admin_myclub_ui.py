"""HTML panel renderer for the /admin myClub Special Agent Editor & Visual Pickers."""

from __future__ import annotations

import html
import json
from typing import Any

from .admin_myclub_js import MYCLUB_ADMIN_SCRIPT
from .database import Database
from .myclub_store.recruit_catalog import (
    get_catalog_status,
    get_nation_name,
    get_player_summary,
    get_team_name,
    list_catalog_nations,
)
from .myclub_store.recruit_pool import compute_rate_info, filter_players_for_agent

_RARITY_LABELS = (
    (0, "White (<70)"),
    (1, "Bronze (70-74)"),
    (2, "Silver (75-79)"),
    (3, "Gold (80-84)"),
    (4, "Black (85+)"),
)

_LEAGUE_CHOICES = (
    ("LEAGUE_ENG", "Premier League"),
    ("LEAGUE_SPA", "La Liga"),
    ("LEAGUE_ITA", "Serie A"),
    ("LEAGUE_FRA", "Ligue 1"),
    ("LEAGUE_NET", "Eredivisie"),
    ("LEAGUE_POR", "Liga NOS"),
    ("LEAGUE_BRA", "Brasileirão"),
    ("LEAGUE_ARG", "Argentina"),
    ("LEAGUE_CHL", "Chile"),
    ("LEAGUE_OTHER_EURO", "UCL / Other Europe"),
    ("LEAGUE_LEGENDS", "⭐ Legends / Classics"),
)

_LEAGUE_LABEL_MAP = dict(_LEAGUE_CHOICES)

_MC_STYLES = """<style>
.mc-box{background:#f8fafc;border:1px solid #d0d7de;border-radius:6px;padding:10px;margin-top:10px}
.mc-chips{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.mc-chip{display:inline-flex;align-items:center;gap:5px;background:#e0f2fe;color:#0c4a6e;padding:3px 8px;border-radius:14px;font-size:12px;font-weight:600}
.mc-chip b{cursor:pointer;color:#b91c1c;font-size:14px;line-height:1}
.mc-pick-list{display:flex;flex-wrap:wrap;gap:5px;max-height:125px;overflow-y:auto;margin-top:6px;padding:4px;background:#fff;border:1px solid #e2e8f0;border-radius:4px}
.mc-pick-btn{font-size:12px;padding:3px 7px;background:#fff;border:1px solid #cbd5e1;border-radius:4px;cursor:pointer;text-align:left}
.mc-pick-btn:hover{background:#eff6ff;border-color:#2563eb}
.mc-ball{display:inline-block;padding:1px 5px;border-radius:10px;font-size:11px;font-weight:700}
.mc-muted{color:#64748b;font-size:12px}
.mc-lg-grid{display:flex;flex-wrap:wrap;gap:8px;margin-top:4px}
.mc-lg-item{font-size:12px;background:#fff;border:1px solid #d0d7de;padding:3px 8px;border-radius:4px;cursor:pointer}
</style>"""


def _parse_csv_ints(raw: str) -> list[int]:
    return [int(x.strip()) for x in str(raw or "").split(",") if x.strip().isdigit() and int(x.strip()) > 0]


def _render_agent_row(ag: dict[str, Any]) -> str:
    aid = int(ag["agent_id"])
    pool = filter_players_for_agent(ag)
    rt, cnts = compute_rate_info(pool)
    pct_blk = rt[4] / 1000.0
    pct_gld = rt[3] / 1000.0
    status = "<span class='badge live'>ON</span>" if ag.get("enabled") else "<span class='badge'>OFF</span>"
    pids = _parse_csv_ints(ag.get("player_ids") or "")
    tids = _parse_csv_ints(ag.get("team_ids") or "")
    filters: list[str] = []
    if pids:
        names = [get_player_summary(pid)["name"] for pid in pids[:4]]
        more = f" +{len(pids) - 4} lagi" if len(pids) > 4 else ""
        filters.append(f"<b>Custom {len(pids)} Pemain</b>: {', '.join(names)}{more}")
    else:
        if ag.get("pos_filter"):
            filters.append(f"Pos={ag['pos_filter']}")
        filters.append(f"Rarity={_RARITY_LABELS[int(ag['min_rarity'])][1].split()[0]}..{_RARITY_LABELS[int(ag['max_rarity'])][1].split()[0]}")
        if ag.get("league_filter_csv"):
            lgs = [_LEAGUE_LABEL_MAP.get(x.strip(), x.strip()) for x in ag["league_filter_csv"].split(",") if x.strip()]
            filters.append(f"Liga={', '.join(lgs)}")
        if tids:
            cnames = [get_team_name(t) for t in tids[:4]]
            more = f" +{len(tids) - 4}" if len(tids) > 4 else ""
            filters.append(f"Klub={', '.join(cnames)}{more}")
        if int(ag.get("nation_id") or 0) > 0:
            filters.append(f"Negara={get_nation_name(int(ag['nation_id']))}")
    lim = f"Max {ag['limit_count']}x" if int(ag.get("limit_count") or 0) > 0 else "Unlimited"
    return (
        f"<tr><td><b>#{aid}</b> {status}<br><small>Lv.{ag['target_level']} | {lim} | BGM {ag['bgm_id']}</small></td>"
        f"<td><b>{html.escape(str(ag['name']))}</b><br><small>{int(ag['gp']):,} GP / {int(ag['pes_point']):,} Coins</small></td>"
        f"<td>{' • '.join(filters)}<br><small>Pool: <b>{len(pool)}</b> "
        f"(⚫ {cnts[4]} [{pct_blk:.1f}%] | 🟡 {cnts[3]} [{pct_gld:.1f}%] | ⚪ {cnts[2]} | 🟤 {cnts[1]} | W {cnts[0]})</small></td>"
        f"<td><button type='button' class='sm' onclick='editMyClubAgent({aid})'>Edit</button> "
        f"<form method='POST' action='/admin/myclub/agent/delete' style='display:inline' "
        f"onsubmit=\"return confirm('Delete Special Agent #{aid}?')\">"
        f"<input type='hidden' name='agent_id' value='{aid}'>"
        f"<button type='submit' class='sm danger'>Delete</button></form></td></tr>"
    )


def _render_topup_bar(db: Database) -> str:
    rows = db._conn.execute(
        """
        SELECT m.pid, p.name AS player_name, a.username, m.team_name, m.gp, m.pes_point
        FROM myclub_profiles m
        LEFT JOIN players p ON p.pid = m.pid
        LEFT JOIN accounts a ON a.id = p.account_id
        ORDER BY m.pid ASC
        """
    ).fetchall()
    opts = "".join(
        f"<option value='{int(r['pid'])}'>{html.escape(str(r['player_name'] or 'Player'))} "
        f"(@{html.escape(str(r['username'] or '?'))} · PID #{int(r['pid'])}) — "
        f"{html.escape(str(r['team_name']))} ({int(r['gp']):,} GP / {int(r['pes_point']):,}c)</option>"
        for r in rows
    )
    if not opts:
        return "<p style='color:#666;font-size:13px'>No myClub profiles yet — open myClub in-game once first.</p>"
    return (
        "<form method='POST' action='/admin/myclub/topup' class='inline-form' style='margin-top:12px;gap:8px;flex-wrap:wrap'>"
        f"<label><b>Quick Top-Up:</b></label><select name='pid'>{opts}</select>"
        "<input type='number' name='delta_gp' value='100000' step='10000' style='width:120px' title='GP delta'> GP "
        "<input type='number' name='delta_coins' value='1000' step='100' style='width:95px' title='Coins delta'> Coins "
        "<button type='submit' class='primary sm'>+ Grant GP/Coins</button></form>"
    )


def _agent_editor_json_payload(ag: dict[str, Any]) -> dict[str, Any]:
    tids = _parse_csv_ints(ag.get("team_ids") or "")
    pids = _parse_csv_ints(ag.get("player_ids") or "")
    out = dict(ag)
    out["league_filter"] = list(ag.get("league_filter") or ())
    out["club_chips"] = [{"id": t, "name": get_team_name(t)} for t in tids]
    out["player_chips"] = [get_player_summary(pid) for pid in pids]
    return out


def _render_picker_boxes(league_cbs: str) -> str:
    return (
        "    <div class='mc-box'><label><b>1. Filter Liga</b> <span class='mc-muted'>(centang satu atau beberapa, kosong = semua liga)</span></label>"
        f"<div class='mc-lg-grid'>{league_cbs}</div></div>\n"
        "    <div class='mc-box'><label><b>2. Pilih Klub</b> <span class='mc-muted'>(cari nama klub &amp; klik untuk menambahkan)</span></label>"
        "<div id='mc-club-chips' class='mc-chips'></div>"
        "<input type='text' id='mc-club-q' placeholder='Ketik nama klub, misal: barcelona, real madrid, juventus...' oninput='mcSearchClubs()' style='width:100%;max-width:420px'>"
        "<div id='mc-club-results' class='mc-pick-list'></div></div>\n"
        "    <div class='mc-box'><label><b>3. Pilih Pemain Manual (Box Draw Custom — opsional)</b> "
        "<button type='button' class='sm' onclick='mcClearPlayers()' style='margin-left:8px'>Clear Pemain</button></label>"
        "<div id='mc-custom-mode-note' style='display:none;font-size:12px;color:#0369a1;margin-top:3px'>"
        "Mode Box Draw Custom aktif: Agent ini hanya akan berisi pemain-pemain pilihan di bawah.</div>"
        "<div id='mc-player-chips' class='mc-chips'></div>"
        "<div style='display:flex;gap:8px;flex-wrap:wrap'>"
        "<input type='text' id='mc-player-q' placeholder='Cari nama pemain / klub, misal: messi, ronaldo, salah...' oninput='mcSearchPlayers()' style='flex:1;min-width:240px'>"
        "<select id='mc-player-r' onchange='mcSearchPlayers()'><option value=''>Semua Bola</option>"
        "<option value='4'>⚫ Black (85+)</option><option value='3'>🟡 Gold (80-84)</option>"
        "<option value='2'>⚪ Silver (75-79)</option><option value='1'>🟤 Bronze (70-74)</option><option value='0'>White (&lt;70)</option></select></div>"
        "<div id='mc-player-results' class='mc-pick-list'></div></div>\n"
        "    <div id='mc-live-preview' class='mc-box' style='background:#eef6ff;border-color:#93c5fd'>Loading preview...</div>\n"
    )


def render_myclub_admin_section(db: Database) -> tuple[str, str]:
    """Return (html_block, script_block) for the /admin myClub Special Agent Editor card."""
    status = get_catalog_status()
    rc = status["rarity_counts"]
    agents = db.list_myclub_custom_agents(include_disabled=True)
    agents_map = {int(a["agent_id"]): _agent_editor_json_payload(a) for a in agents}
    rarity_opts = "".join(f"<option value='{v}'>{lbl}</option>" for v, lbl in _RARITY_LABELS)
    max_rarity_opts = "".join(
        f"<option value='{v}'{' selected' if v == 4 else ''}>{lbl}</option>" for v, lbl in _RARITY_LABELS
    )
    league_cbs = "".join(
        f"<label class='mc-lg-item'><input type='checkbox' class='mc-lg-cb' value='{code}'> {lbl}</label>"
        for code, lbl in _LEAGUE_CHOICES
    )
    nation_opts = "<option value='0'>Semua Negara (All Nations)</option>" + "".join(
        f"<option value='{n['id']}'>{html.escape(n['name'])} ({n['count']})</option>"
        for n in list_catalog_nations(limit=250)
    )
    rows_html = "".join(_render_agent_row(a) for a in agents) or (
        "<tr><td colspan='4'>No Special Agents configured.</td></tr>"
    )
    html_block = (
        f"{_MC_STYLES}\n<div class='card' id='mc-agent-card'>\n"
        "  <div style='display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px'>\n"
        "    <h2 id='mc-agent-title' style='margin:0'>myClub Special Agent Editor</h2>\n"
        "    <form method='POST' action='/admin/myclub/rescan' style='margin:0'>"
        "<button type='submit' class='sm'>Rescan Local CPK</button></form>\n"
        "  </div>\n"
        f"  <p style='margin:6px 0 12px;font-size:13px;color:#444'>Active DB: <b>{html.escape(str(status['source']))}</b> — "
        f"<b>{int(status.get('regular_count', status['player_count'])):,}</b> regular + "
        f"<b>{int(status.get('legend_count', 0)):,}</b> ⭐ legends "
        f"(⚫ Black: {rc[4]}, 🟡 Gold: {rc[3]}, ⚪ Silver: {rc[2]}, 🟤 Bronze: {rc[1]}, White: {rc[0]}) | "
        f"<b>{int(status['club_count'])}</b> clubs | <b>{int(status['coach_count'])}</b> managers</p>\n"
        "  <form id='mc-agent-form' method='POST' action='/admin/myclub/agent/create'>\n"
        "    <input type='hidden' name='_form_submit' value='1'>\n"
        "    <input type='hidden' name='agent_id' id='f_mc_aid' value=''>\n"
        "    <input type='hidden' name='league_filter' id='f_mc_leagues' value=''>\n"
        "    <input type='hidden' name='team_ids' id='f_mc_teams' value=''>\n"
        "    <input type='hidden' name='player_ids' id='f_mc_players' value=''>\n"
        "    <div class='grid'>\n"
        "      <div class='field'><label>Agent Name *</label><input type='text' name='name' id='f_mc_name' maxlength='60' required placeholder='e.g. El Clásico Legends'></div>\n"
        "      <div class='field'><label>Price (GP)</label><input type='number' name='gp' id='f_mc_gp' value='10000' min='0'></div>\n"
        "      <div class='field'><label>Price (Coins)</label><input type='number' name='pes_point' id='f_mc_coins' value='250' min='0'></div>\n"
        "      <div class='field'><label>Position</label><select name='pos_filter' id='f_mc_pos'>"
        "<option value=''>ALL</option><option value='FW'>FW</option><option value='MF'>MF</option>"
        "<option value='DF'>DF</option><option value='GK'>GK</option></select></div>\n"
        f"      <div class='field'><label>Min Ball Rarity</label><select name='min_rarity' id='f_mc_minr'>{rarity_opts}</select></div>\n"
        f"      <div class='field'><label>Max Ball Rarity</label><select name='max_rarity' id='f_mc_maxr'>{max_rarity_opts}</select></div>\n"
        f"      <div class='field'><label>Negara (Nation)</label><select name='nation_id' id='f_mc_nation'>{nation_opts}</select></div>\n"
        "      <div class='field'><label>Target Level</label><input type='number' name='target_level' id='f_mc_lvl' value='30' min='1' max='50'></div>\n"
        "      <div class='field'><label>Spin Limit (0=Unlim)</label><input type='number' name='limit_count' id='f_mc_lim' value='0' min='0'></div>\n"
        "      <div class='field'><label>BGM ID (0-3)</label><input type='number' name='bgm_id' id='f_mc_bgm' value='1' min='0' max='10'></div>\n"
        "    </div>\n"
        f"{_render_picker_boxes(league_cbs)}"
        "    <div style='margin-top:10px;display:flex;gap:12px;align-items:center'>\n"
        "      <label style='font-size:13px'><input type='checkbox' name='enabled' id='f_mc_en' value='1' checked> Enabled in myClub</label>\n"
        "      <button type='submit' class='primary' id='btn-mc-submit'>+ Create Special Agent</button>\n"
        "      <button type='button' id='btn-mc-cancel' style='display:none' onclick='resetMyClubAgent()'>Cancel Edit</button>\n"
        "    </div>\n"
        "  </form>\n"
        "  <table style='margin-top:14px'><thead><tr><th>ID / Rules</th><th>Name &amp; Price</th><th>Filters &amp; Pool</th><th>Actions</th></tr></thead>"
        f"<tbody>{rows_html}</tbody></table>\n"
        f"  {_render_topup_bar(db)}\n"
        "</div>"
    )
    safe_agents_json = json.dumps(agents_map).replace("</", "<\\/")
    script_block = MYCLUB_ADMIN_SCRIPT.replace("__AGENTS_JSON__", safe_agents_json)
    return html_block, script_block
