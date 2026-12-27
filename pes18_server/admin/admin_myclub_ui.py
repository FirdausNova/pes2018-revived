"""HTML panel renderer for the /admin myClub Special Agent Editor & Visual Pickers."""

from __future__ import annotations

import html
import json
from typing import Any

from .admin_myclub_js import MYCLUB_ADMIN_SCRIPT
from ..database import Database
from ..myclub_store.recruit_catalog import (
    get_catalog_status,
    get_nation_name,
    get_player_summary,
    get_team_name,
    list_catalog_nations,
)
from ..myclub_store.recruit_pool import compute_rate_info, filter_players_for_agent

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


def _parse_csv_ints(raw: str) -> list[int]:
    return [int(x.strip()) for x in str(raw or "").split(",") if x.strip().isdigit() and int(x.strip()) > 0]


def _render_agent_row(ag: dict[str, Any]) -> str:
    aid = int(ag["agent_id"])
    pool = filter_players_for_agent(ag)
    rt, cnts = compute_rate_info(pool)
    pct_blk = rt[4] / 1000.0
    pct_gld = rt[3] / 1000.0
    status = "<span class='badge green'>ON</span>" if ag.get("enabled") else "<span class='badge gray'>OFF</span>"
    pids = _parse_csv_ints(ag.get("player_ids") or "")
    tids = _parse_csv_ints(ag.get("team_ids") or "")
    filters: list[str] = []
    if pids:
        names = [html.escape(str(get_player_summary(pid)["name"])) for pid in pids[:4]]
        more = f" +{len(pids) - 4} lagi" if len(pids) > 4 else ""
        filters.append(f"<b>Custom {len(pids)} Pemain</b>: {', '.join(names)}{more}")
    else:
        if ag.get("pos_filter"):
            filters.append(f"Pos={html.escape(str(ag['pos_filter']))}")
        min_lbl = _RARITY_LABELS[int(ag["min_rarity"])][1].split()[0]
        max_lbl = _RARITY_LABELS[int(ag["max_rarity"])][1].split()[0]
        filters.append(f"Rarity={html.escape(min_lbl)}..{html.escape(max_lbl)}")
        if ag.get("league_filter_csv"):
            lgs = [html.escape(_LEAGUE_LABEL_MAP.get(x.strip(), x.strip())) for x in ag["league_filter_csv"].split(",") if x.strip()]
            filters.append(f"Liga={', '.join(lgs)}")
        if tids:
            cnames = [html.escape(str(get_team_name(t))) for t in tids[:4]]
            more = f" +{len(tids) - 4}" if len(tids) > 4 else ""
            filters.append(f"Klub={', '.join(cnames)}{more}")
        if int(ag.get("nation_id") or 0) > 0:
            filters.append(f"Negara={html.escape(str(get_nation_name(int(ag['nation_id']))))}")
    lim = f"Max {int(ag['limit_count'])}x" if int(ag.get("limit_count") or 0) > 0 else "Unlimited"
    del_confirm = html.escape(f"Hapus Special Agent #{aid} ({ag['name']})?")
    del_args = html.escape(json.dumps({"id": aid, "name": str(ag["name"])}))
    return (
        f"<tr><td><b>#{aid}</b> {status}<div class='muted mt-xs'>Lv.{int(ag['target_level'])} &middot; {lim} &middot; BGM {int(ag['bgm_id'])}</div></td>"
        f"<td><b>{html.escape(str(ag['name']))}</b><div class='muted mt-xs'>{int(ag['gp']):,} GP / {int(ag['pes_point']):,} Coins</div></td>"
        f"<td>{' &middot; '.join(filters)}<div class='muted mt-xs'>Pool: <b>{len(pool)}</b> "
        f"(Black {cnts[4]} [{pct_blk:.1f}%] &middot; Gold {cnts[3]} [{pct_gld:.1f}%] &middot; Silver {cnts[2]} &middot; Bronze {cnts[1]} &middot; White {cnts[0]})</div></td>"
        f"<td class='cell-actions'><div class='action-stack'>"
        f"<button type='button' class='sm primary' onclick='editMyClubAgent({aid})'>Edit</button>"
        f"<form method='POST' action='/admin/myclub/agent/delete' class='inline-form' "
        f"data-confirm='{del_confirm}' data-i18n-confirm='confirm.delete_agent' data-i18n-args='{del_args}'>"
        f"<input type='hidden' name='agent_id' value='{aid}'>"
        f"<button type='submit' class='sm danger'>Delete</button></form></div></td></tr>"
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
        return "<div class='subcard'><p class='muted'>Belum ada profil myClub — buka mode myClub di dalam game sekali terlebih dahulu.</p></div>"
    return (
        "<div class='subcard'>"
        "  <div class='subcard-title' data-i18n='sec.mc_topup'>Quick Top-Up GP / myClub Coins</div>"
        "  <form method='POST' action='/admin/myclub/topup' class='form-bar'>"
        f"    <select name='pid' class='grow' aria-label='Pilih profil myClub'>{opts}</select>"
        "    <label class='row muted'>GP <input type='number' name='delta_gp' value='100000' step='10000' class='w-sm' title='GP delta'></label>"
        "    <label class='row muted'>Coins <input type='number' name='delta_coins' value='1000' step='100' class='w-xs' title='Coins delta'></label>"
        "    <button type='submit' class='primary sm' data-i18n='btn.grant_topup'>+ Grant GP/Coins</button>"
        "  </form>"
        "</div>"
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
        "    <div class='mc-box'><div class='subcard-title'>1. Filter Liga <span class='muted'>(centang satu atau beberapa, kosong = semua liga)</span></div>"
        f"<div class='mc-lg-grid'>{league_cbs}</div></div>\n"
        "    <div class='mc-box'><div class='subcard-title'>2. Pilih Klub <span class='muted'>(cari nama klub &amp; klik untuk menambahkan)</span></div>"
        "<div id='mc-club-chips' class='mc-chips'></div>"
        "<input type='text' id='mc-club-q' class='w-full' placeholder='Ketik nama klub, misal: barcelona, real madrid, juventus...' oninput='mcSearchClubs()'>"
        "<div id='mc-club-results' class='mc-pick-list'></div></div>\n"
        "    <div class='mc-box'><div class='subcard-title'>3. Pilih Pemain Manual (Box Draw Custom &mdash; opsional) "
        "<button type='button' class='sm warn' onclick='mcClearPlayers()'>Clear Pemain</button></div>"
        "<div id='mc-custom-mode-note' class='note-info hidden mt-xs'>"
        "Mode Box Draw Custom aktif: Agent ini hanya akan berisi pemain-pemain pilihan di bawah.</div>"
        "<div id='mc-player-chips' class='mc-chips'></div>"
        "<div class='form-bar'>"
        "<input type='text' id='mc-player-q' class='grow' placeholder='Cari nama pemain / klub, misal: messi, ronaldo, salah...' oninput='mcSearchPlayers()'>"
        "<select id='mc-player-r' onchange='mcSearchPlayers()'><option value=''>Semua Bola</option>"
        "<option value='4'>Black (85+)</option><option value='3'>Gold (80-84)</option>"
        "<option value='2'>Silver (75-79)</option><option value='1'>Bronze (70-74)</option><option value='0'>White (&lt;70)</option></select></div>"
        "<div id='mc-player-results' class='mc-pick-list'></div></div>\n"
        "    <div id='mc-live-preview' class='mc-box mc-preview'>Memuat preview pool...</div>\n"
    )


def _render_cpk_warn(club_count: int) -> str:
    if club_count > 0:
        return ""
    return (
        '  <div class="alert warn mb-md" id="mc-cpk-warn">'
        '<div class="alert-body"><span class="alert-tag" data-i18n="tag.info">Info</span>'
        '<span data-i18n="cpk.missing_hint">Katalog CPK game lokal belum termuat, sehingga nama tampil sebagai Player #... / Club #.... '
        'Isi pes_game_dir di config.json lalu restart run_server.py atau klik Rescan Local CPK.</span></div></div>\n'
    )


def render_myclub_admin_section(db: Database) -> tuple[str, str]:
    """Return (html_block, script_block) for the /admin myClub Special Agent Editor card."""
    status = get_catalog_status()
    rc = status["rarity_counts"]
    agents = db.list_myclub_custom_agents(include_disabled=True)
    agents_map = {int(a["agent_id"]): _agent_editor_json_payload(a) for a in agents}
    rarity_opts = "".join(f"<option value='{v}'>{html.escape(lbl)}</option>" for v, lbl in _RARITY_LABELS)
    max_rarity_opts = "".join(
        f"<option value='{v}'{' selected' if v == 4 else ''}>{html.escape(lbl)}</option>" for v, lbl in _RARITY_LABELS
    )
    league_cbs = "".join(
        f"<label class='mc-lg-item'><input type='checkbox' class='mc-lg-cb' value='{code}'> {html.escape(lbl)}</label>"
        for code, lbl in _LEAGUE_CHOICES
    )
    nation_opts = "<option value='0'>Semua Negara (All Nations)</option>" + "".join(
        f"<option value='{n['id']}'>{html.escape(n['name'])} ({n['count']})</option>"
        for n in list_catalog_nations(limit=250)
    )
    rows_html = "".join(_render_agent_row(a) for a in agents) or (
        '<tr data-empty-row="1"><td colspan="4" class="muted" data-i18n="empty.agents">Belum ada Special Agent yang dikonfigurasi.</td></tr>'
    )
    cpk_warn = _render_cpk_warn(int(status.get("club_count", 0)))
    html_block = f"""<div class="card" id="mc-agent-card">
  <div class="card-head">
    <div>
      <h2 id="mc-agent-title">myClub Special Agent Editor</h2>
      <p class="card-head-sub">
        Active DB: <b>{html.escape(str(status['source']))}</b> &mdash;
        <b>{int(status.get('regular_count', status['player_count'])):,}</b> regular +
        <b>{int(status.get('legend_count', 0)):,}</b> legends
        (Black: {rc[4]}, Gold: {rc[3]}, Silver: {rc[2]}, Bronze: {rc[1]}, White: {rc[0]}) &middot;
        <b>{int(status['club_count'])}</b> clubs &middot; <b>{int(status['coach_count'])}</b> managers
      </p>
    </div>
    <form method="POST" action="/admin/myclub/rescan" class="inline-form">
      <button type="submit" class="sm" data-i18n="btn.rescan_cpk">Rescan Local CPK</button>
    </form>
  </div>
{cpk_warn}  <form id="mc-agent-form" method="POST" action="/admin/myclub/agent/create">
    <input type="hidden" name="_form_submit" value="1">
    <input type="hidden" name="agent_id" id="f_mc_aid" value="">
    <input type="hidden" name="league_filter" id="f_mc_leagues" value="">
    <input type="hidden" name="team_ids" id="f_mc_teams" value="">
    <input type="hidden" name="player_ids" id="f_mc_players" value="">
    <div class="grid">
      <div class="field"><label>Agent Name *</label><input type="text" name="name" id="f_mc_name" maxlength="60" required placeholder="e.g. El Clásico Legends"></div>
      <div class="field"><label>Price (GP)</label><input type="number" name="gp" id="f_mc_gp" value="10000" min="0"></div>
      <div class="field"><label>Price (Coins)</label><input type="number" name="pes_point" id="f_mc_coins" value="250" min="0"></div>
      <div class="field"><label>Position</label><select name="pos_filter" id="f_mc_pos"><option value="">ALL</option><option value="FW">FW</option><option value="MF">MF</option><option value="DF">DF</option><option value="GK">GK</option></select></div>
      <div class="field"><label>Min Ball Rarity</label><select name="min_rarity" id="f_mc_minr">{rarity_opts}</select></div>
      <div class="field"><label>Max Ball Rarity</label><select name="max_rarity" id="f_mc_maxr">{max_rarity_opts}</select></div>
      <div class="field"><label>Negara (Nation)</label><select name="nation_id" id="f_mc_nation">{nation_opts}</select></div>
      <div class="field"><label>Target Level</label><input type="number" name="target_level" id="f_mc_lvl" value="30" min="1" max="50"></div>
      <div class="field"><label>Spin Limit (0=Unlim)</label><input type="number" name="limit_count" id="f_mc_lim" value="0" min="0"></div>
      <div class="field"><label>BGM ID (0-10)</label><input type="number" name="bgm_id" id="f_mc_bgm" value="1" min="0" max="10"></div>
    </div>
{_render_picker_boxes(league_cbs)}
    <div class="checks"><label><input type="checkbox" name="enabled" id="f_mc_en" value="1" checked> Enabled in myClub</label></div>
    <div class="actions">
      <button type="submit" class="primary" id="btn-mc-submit" data-i18n="btn.create_agent">+ Create Special Agent</button>
      <button type="button" id="btn-mc-cancel" class="hidden" onclick="resetMyClubAgent()" data-i18n="btn.cancel_edit">Cancel Edit</button>
    </div>
  </form>
  <div class="table-toolbar mt-md">
    <div class="search-group"><input type="search" class="table-search" data-search-target="tbl-mc-agents" data-i18n-ph="ph.search_agents" placeholder="Cari nama agent, ID, liga, atau klub..."></div>
    <span class="table-count" data-search-count="tbl-mc-agents"></span>
  </div>
  <div class="table-wrap"><table id="tbl-mc-agents">
    <thead><tr><th>ID / Rules</th><th>Name &amp; Price</th><th>Filters &amp; Pool</th><th>Actions</th></tr></thead>
    <tbody>{rows_html}</tbody>
  </table></div>
  {_render_topup_bar(db)}
</div>"""
    safe_agents_json = json.dumps(agents_map).replace("</", "<\\/")
    script_block = MYCLUB_ADMIN_SCRIPT.replace("__AGENTS_JSON__", safe_agents_json)
    return html_block, script_block
