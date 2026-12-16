"""HTML & JS panel renderer for the /admin myClub Special Agent Editor & CPK Status."""

from __future__ import annotations

import html
import json
from typing import Any

from .database import Database
from .myclub_store.recruit_catalog import get_catalog_status
from .myclub_store.recruit_pool import compute_rate_info, filter_players_for_agent

_RARITY_LABELS = (
    (0, "White (<70)"),
    (1, "Bronze (70-74)"),
    (2, "Silver (75-79)"),
    (3, "Gold (80-84)"),
    (4, "Black (85+)"),
)

_AGENT_SCRIPT = """<script>
const MYCLUB_AGENTS = __AGENTS_JSON__;
function editMyClubAgent(id) {
  const a = MYCLUB_AGENTS[id];
  if (!a) return;
  document.getElementById('mc-agent-title').textContent = 'Edit Special Agent #' + id;
  document.getElementById('mc-agent-form').action = '/admin/myclub/agent/update';
  document.getElementById('f_mc_aid').value = id;
  document.getElementById('f_mc_name').value = a.name || '';
  document.getElementById('f_mc_gp').value = a.gp;
  document.getElementById('f_mc_coins').value = a.pes_point;
  document.getElementById('f_mc_pos').value = a.pos_filter || '';
  document.getElementById('f_mc_minr').value = a.min_rarity;
  document.getElementById('f_mc_maxr').value = a.max_rarity;
  document.getElementById('f_mc_leagues').value = a.league_filter_csv || '';
  document.getElementById('f_mc_team').value = a.team_id || 0;
  document.getElementById('f_mc_nation').value = a.nation_id || 0;
  document.getElementById('f_mc_lvl').value = a.target_level || 30;
  document.getElementById('f_mc_lim').value = a.limit_count || 0;
  document.getElementById('f_mc_bgm').value = a.bgm_id || 1;
  document.getElementById('f_mc_en').checked = !!a.enabled;
  document.getElementById('btn-mc-submit').textContent = 'Save Special Agent #' + id;
  document.getElementById('btn-mc-cancel').style.display = 'inline-block';
  document.getElementById('mc-agent-card').scrollIntoView({ behavior: 'smooth' });
}
function resetMyClubAgent() {
  document.getElementById('mc-agent-title').textContent = 'myClub Special Agent Editor';
  document.getElementById('mc-agent-form').action = '/admin/myclub/agent/create';
  document.getElementById('mc-agent-form').reset();
  document.getElementById('f_mc_aid').value = '';
  document.getElementById('f_mc_en').checked = true;
  document.getElementById('btn-mc-submit').textContent = '+ Create Special Agent';
  document.getElementById('btn-mc-cancel').style.display = 'none';
}
</script>"""


def _render_agent_row(ag: dict[str, Any]) -> str:
    aid = int(ag["agent_id"])
    badge = "<span class='badge green'>LIVE</span>" if ag.get("enabled") else "<span class='badge gray'>HIDDEN</span>"
    pool = filter_players_for_agent(ag)
    _rt, cnts = compute_rate_info(pool)
    flt_parts = [f"Pos: {ag['pos_filter'] or 'ALL'}", f"Rarity: {ag['min_rarity']}..{ag['max_rarity']}"]
    if ag.get("league_filter_csv"):
        flt_parts.append(f"League: {ag['league_filter_csv']}")
    if int(ag.get("team_id") or 0) > 0:
        flt_parts.append(f"Club #{ag['team_id']}")
    if int(ag.get("nation_id") or 0) > 0:
        flt_parts.append(f"Nation #{ag['nation_id']}")
    lim_txt = f"Limit: {ag['limit_count']}" if int(ag.get("limit_count") or 0) > 0 else "Unlimited"
    return (
        f"<tr>"
        f"<td><b>#{aid}</b> {badge}<br><small style='color:#555'>{lim_txt} | Lv.{ag['target_level']}</small></td>"
        f"<td><b>{html.escape(str(ag['name']))}</b><br>"
        f"<small style='color:#555'>{int(ag['gp']):,} GP / {int(ag['pes_point']):,} Coins</small></td>"
        f"<td><small>{html.escape(' | '.join(flt_parts))}</small><br>"
        f"<small style='color:#0b5'>Pool: <b>{len(pool)}</b> (Blk {cnts[4]} / Gld {cnts[3]} / Slv {cnts[2]} / Brz {cnts[1]} / Wht {cnts[0]})</small></td>"
        f"<td style='white-space:nowrap'>"
        f"<button type='button' class='sm primary' onclick='editMyClubAgent({aid})'>Edit</button> "
        f"<form method='POST' action='/admin/myclub/agent/delete' style='display:inline' "
        f"onsubmit=\"return confirm('Delete Special Agent #{aid}?')\">"
        f"<input type='hidden' name='agent_id' value='{aid}'>"
        f"<button type='submit' class='sm danger'>Delete</button></form>"
        f"</td></tr>"
    )


def _render_topup_bar(db: Database) -> str:
    rows = db._conn.execute(
        "SELECT pid, team_name, gp, pes_point FROM myclub_profiles ORDER BY pid ASC"
    ).fetchall()
    if not rows:
        return ""
    opts = "".join(
        f"<option value='{int(r['pid'])}'>#{int(r['pid'])} {html.escape(str(r['team_name']))} "
        f"({int(r['gp']):,} GP / {int(r['pes_point']):,} Coins)</option>"
        for r in rows
    )
    return (
        "<form method='POST' action='/admin/myclub/topup' "
        "style='display:flex;gap:8px;flex-wrap:wrap;align-items:flex-end;margin-top:12px;"
        "padding-top:10px;border-top:1px solid #e5e7eb'>"
        f"<div class='field'><label>myClub Club (Top-Up)</label><select name='pid'>{opts}</select></div>"
        "<div class='field'><label>+ GP</label><input type='number' name='delta_gp' value='100000' style='width:120px'></div>"
        "<div class='field'><label>+ Coins</label><input type='number' name='delta_coins' value='1000' style='width:100px'></div>"
        "<button type='submit' class='primary'>+ Grant GP/Coins</button>"
        "</form>"
    )


def render_myclub_admin_section(db: Database) -> tuple[str, str]:
    """Return (html_block, script_block) for the /admin myClub Special Agent Editor & CPK Status."""
    status = get_catalog_status()
    rc = status["rarity_counts"]
    agents = db.list_myclub_custom_agents(include_disabled=True)
    agents_map = {int(a["agent_id"]): a for a in agents}
    rarity_opts = "".join(f"<option value='{v}'>{html.escape(lbl)}</option>" for v, lbl in _RARITY_LABELS)
    max_rarity_opts = "".join(
        f"<option value='{v}'{' selected' if v == 4 else ''}>{html.escape(lbl)}</option>"
        for v, lbl in _RARITY_LABELS
    )
    rows_html = "".join(_render_agent_row(a) for a in agents) or (
        "<tr><td colspan='4'>No Special Agents configured.</td></tr>"
    )
    html_block = (
        "<div class='card' id='mc-agent-card'>\n"
        "  <div style='display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px'>\n"
        "    <h2 id='mc-agent-title' style='margin:0'>myClub Special Agent Editor</h2>\n"
        "    <form method='POST' action='/admin/myclub/rescan' style='margin:0'>\n"
        "      <button type='submit' class='sm'>Rescan Local CPK</button>\n"
        "    </form>\n"
        "  </div>\n"
        f"  <p style='margin:6px 0 12px;font-size:13px;color:#444'>Active Player DB: <b>{html.escape(str(status['source']))}</b> — "
        f"<b>{int(status['player_count']):,}</b> players "
        f"(Black: {rc[4]}, Gold: {rc[3]}, Silver: {rc[2]}, Bronze: {rc[1]}, White: {rc[0]}) | "
        f"<b>{int(status['coach_count'])}</b> managers</p>\n"
        "  <form id='mc-agent-form' method='POST' action='/admin/myclub/agent/create'>\n"
        "    <input type='hidden' name='_form_submit' value='1'>\n"
        "    <input type='hidden' name='agent_id' id='f_mc_aid' value=''>\n"
        "    <div class='grid'>\n"
        "      <div class='field'><label>Agent Name *</label>"
        "<input type='text' name='name' id='f_mc_name' maxlength='60' required placeholder='e.g. Serie A Legends'></div>\n"
        "      <div class='field'><label>Price (GP)</label><input type='number' name='gp' id='f_mc_gp' value='10000' min='0'></div>\n"
        "      <div class='field'><label>Price (Coins)</label><input type='number' name='pes_point' id='f_mc_coins' value='250' min='0'></div>\n"
        "      <div class='field'><label>Position</label><select name='pos_filter' id='f_mc_pos'>"
        "<option value=''>ALL</option><option value='FW'>FW</option><option value='MF'>MF</option>"
        "<option value='DF'>DF</option><option value='GK'>GK</option></select></div>\n"
        f"      <div class='field'><label>Min Ball Rarity</label><select name='min_rarity' id='f_mc_minr'>{rarity_opts}</select></div>\n"
        f"      <div class='field'><label>Max Ball Rarity</label><select name='max_rarity' id='f_mc_maxr'>{max_rarity_opts}</select></div>\n"
        "      <div class='field'><label>Leagues (CSV, optional)</label>"
        "<input type='text' name='league_filter' id='f_mc_leagues' placeholder='LEAGUE_SPA,LEAGUE_ENG'></div>\n"
        "      <div class='field'><label>Club ID (0=All)</label><input type='number' name='team_id' id='f_mc_team' value='0' min='0'></div>\n"
        "      <div class='field'><label>Nation ID (0=All)</label><input type='number' name='nation_id' id='f_mc_nation' value='0' min='0'></div>\n"
        "      <div class='field'><label>Target Level</label><input type='number' name='target_level' id='f_mc_lvl' value='30' min='1' max='50'></div>\n"
        "      <div class='field'><label>Spin Limit (0=Unlim)</label><input type='number' name='limit_count' id='f_mc_lim' value='0' min='0'></div>\n"
        "      <div class='field'><label>BGM ID (0-3)</label><input type='number' name='bgm_id' id='f_mc_bgm' value='1' min='0' max='10'></div>\n"
        "    </div>\n"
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
    script_block = _AGENT_SCRIPT.replace("__AGENTS_JSON__", safe_agents_json)
    return html_block, script_block
