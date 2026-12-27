"""HTML panel renderer for /admin myClub Custom Inbox, News/Popups & Club Switcher."""

from __future__ import annotations

import html
import json
from typing import Any

from ..database import Database
from ..myclub_store.recruit_catalog import get_team_name


def _render_news_rows(items: list[dict[str, Any]]) -> str:
    if not items:
        return '<tr data-empty-row="1"><td colspan="4" class="muted" data-i18n="empty.mc_news">Belum ada berita myClub kustom (memakai ticker bawaan).</td></tr>'
    out: list[str] = []
    for it in items:
        aid = int(it["announce_id"])
        kind = html.escape(str(it.get("kind") or "EVENT"))
        is_on = bool(int(it.get("enabled") or 0))
        badge = "<span class='badge green'>ON</span>" if is_on else "<span class='badge gray'>OFF</span>"
        kind_lbl = "Popup Modal (URGENT)" if kind == "URGENT" else "Bottom Ticker (EVENT)"
        title = html.escape(str(it.get("title") or ""))
        body = html.escape(str(it.get("body") or "")[:140])
        nxt = "0" if is_on else "1"
        tog_lbl = "Disable" if nxt == "0" else "Enable"
        tog_cls = "sm warn" if nxt == "0" else "sm primary"
        del_confirm = html.escape(f"Hapus berita myClub #{aid}?")
        del_args = html.escape(json.dumps({"id": aid}))
        out.append(
            f"<tr><td><b>#{aid}</b> {badge}<div class='muted mt-xs'>{kind_lbl}</div></td>"
            f"<td><b>{title}</b><div class='muted mt-xs'>{body}</div></td>"
            f"<td class='muted'>{html.escape(str(it.get('category') or 'CAMPAIGN'))}</td>"
            f"<td class='cell-actions'><div class='action-stack'>"
            f"<form method='POST' action='/admin/myclub/news/toggle' class='inline-form'>"
            f"<input type='hidden' name='announce_id' value='{aid}'><input type='hidden' name='enabled' value='{nxt}'>"
            f"<button type='submit' class='{tog_cls}'>{tog_lbl}</button></form>"
            f"<form method='POST' action='/admin/myclub/news/delete' class='inline-form' "
            f"data-confirm='{del_confirm}' data-i18n-confirm='confirm.delete_mc_news' data-i18n-args='{del_args}'>"
            f"<input type='hidden' name='announce_id' value='{aid}'>"
            f"<button type='submit' class='sm danger'>Delete</button></form></div></td></tr>"
        )
    return "".join(out)


def _render_inbox_sender_box(pid_opts_inbox: str, agent_opts: str) -> str:
    return f"""  <div class="mc-box">
    <div class="subcard-title">1. Send Custom myClub Inbox Gift <span class="muted">(GP / Coins / Agent / Scout / Item &mdash; API: <code>POST /api/myclub/inbox/send</code>)</span></div>
    <form method="POST" action="/admin/myclub/inbox/send">
      <div class="grid">
        <div class="field"><label>Target Club / Broadcast</label><select name="pid">{pid_opts_inbox}</select></div>
        <div class="field"><label>Reward Type</label>
          <select name="item_type" id="mc-in-type" onchange="mcToggleInboxFields()">
            <option value="GP">GP</option><option value="PES_POINT">myClub Coins</option>
            <option value="SPECIAL_AGENT">Special Agent</option><option value="TOP_AGENT">Top Agent</option>
            <option value="SCOUT">Scout (1★-5★)</option><option value="ITEM">Consumable Item</option>
          </select>
        </div>
        <div class="field"><label>Title *</label><input type="text" name="title" required maxlength="120" placeholder="e.g. Veterans Bonus"></div>
        <div class="field"><label>Quantity</label><input type="number" name="amount" id="mc-in-amt" value="10000" min="1"></div>
      </div>
      <div id="mc-in-agent-row" class="form-bar mt-sm hidden">
        <label class="muted">Agent:</label><select name="agent_id">{agent_opts}</select>
        <input type="text" name="name" placeholder="Custom Agent Label (opt)" maxlength="80" class="w-lg">
      </div>
      <div id="mc-in-scout-row" class="form-bar mt-sm hidden">
        <label class="muted">Scout:</label>
        <select name="grade"><option value="5">5★ (Black)</option><option value="4">4★ (Gold)</option><option value="3" selected>3★ (Silver)</option><option value="2">2★ (Bronze)</option><option value="1">1★ (White)</option></select>
        <select name="skill"><option value="LEAGUE_ENG">English League</option><option value="LEAGUE_SPA">Spanish League</option><option value="LEAGUE_ITA">Italian League</option><option value="LEAGUE_FRA">French League</option><option value="NATION_EURO">Europe</option><option value="NATION_AME">America</option><option value="POSITION_CF">Position: CF</option><option value="POSITION_LWG">Position: LWF</option><option value="POSITION_CMF">Position: CMF</option><option value="POSITION_CB">Position: CB</option></select>
      </div>
      <div id="mc-in-item-row" class="form-bar mt-sm hidden">
        <label class="muted">Item:</label>
        <select name="item_sub_type"><option value="EXTEND_PLAYER">Contract Renewal Ticket</option><option value="RECOVERY_ALL">Stamina Recovery</option><option value="TACTICS_TRAINING">Tactical Training</option><option value="IMPROVE_MANAGEMENT">Management Skills Boost</option></select>
      </div>
      <div class="actions mt-sm"><button type="submit" class="primary sm" data-i18n="btn.send_inbox">+ Send to Inbox</button></div>
    </form>
  </div>"""


def render_myclub_ops_section(db: Database) -> str:
    """Render /admin card for Custom myClub Inbox, myClub Ticker/Popup News & Club Switcher."""
    profiles = db._conn.execute(
        """
        SELECT m.pid, p.name AS player_name, a.username, m.team_name, m.team_name_short,
               m.base_team_id, m.gp, m.pes_point
        FROM myclub_profiles m
        LEFT JOIN players p ON p.pid = m.pid
        LEFT JOIN accounts a ON a.id = p.account_id
        ORDER BY m.pid ASC
        """
    ).fetchall()
    pid_opts_single = "".join(
        f"<option value='{int(r['pid'])}'>{html.escape(str(r['player_name'] or 'Player'))} "
        f"(@{html.escape(str(r['username'] or '?'))} · PID #{int(r['pid'])}) — "
        f"Club: {html.escape(str(r['team_name']))} [{html.escape(get_team_name(int(r['base_team_id'])))}] "
        f"({int(r['gp']):,} GP / {int(r['pes_point']):,}c)</option>"
        for r in profiles
    )
    pid_opts_inbox = "<option value='all'>ALL myClub Clubs (Broadcast)</option>" + pid_opts_single
    agents = db.get_effective_market_agents()
    agent_opts = "<option value='9001'>#9001 Welcome Special Agent (Silver+)</option>" + "".join(
        f"<option value='{int(a['agent_id'])}'>#{int(a['agent_id'])} [{html.escape(str(a['type']))}] {html.escape(str(a['name']))}</option>"
        for a in agents
    )
    news_items = db.list_myclub_custom_news(include_disabled=True)
    club_form = (
        f"<form method='POST' action='/admin/myclub/club/update'>"
        f"<div class='grid'>"
        f"<div class='field'><label>Target Profile</label><select name='pid'>{pid_opts_single}</select></div>"
        f"<div class='field'><label>New Club Name (opt)</label><input type='text' name='team_name' placeholder='New Club Name' maxlength='24'></div>"
        f"<div class='field'><label>Short Tag (3-char, opt)</label><input type='text' name='team_name_short' placeholder='ABC' maxlength='3'></div>"
        f"<div class='field'><label>Base Club ID (opt)</label><input type='number' name='base_team_id' placeholder='e.g. 108' min='1'></div>"
        f"</div><div class='actions mt-sm'><button type='submit' class='primary sm' data-i18n='btn.save_club'>Save Club</button></div></form>"
        if pid_opts_single
        else "<p class='muted'>Belum ada profil myClub.</p>"
    )
    return f"""<div class="card" id="mc-ops-card">
  <div class="card-head"><h2>myClub Inbox Gifts, News/Popups &amp; Club Editor</h2></div>
{_render_inbox_sender_box(pid_opts_inbox, agent_opts)}
  <div class="mc-box">
    <div class="subcard-title">2. Custom myClub News (Bottom Ticker &amp; Campaign Popup) <span class="muted">(API: <code>/api/myclub/news/*</code>)</span></div>
    <form method="POST" action="/admin/myclub/news/create">
      <div class="grid">
        <div class="field"><label>Channel</label><select name="kind"><option value="EVENT">Bottom Event Ticker (EVENT)</option><option value="URGENT">Campaign Popup Modal (URGENT)</option></select></div>
        <div class="field"><label>Category</label><input type="text" name="category" value="CAMPAIGN" maxlength="32" placeholder="Category"></div>
        <div class="field"><label>Headline *</label><input type="text" name="title" required maxlength="120" placeholder="Headline / Campaign Title"></div>
      </div>
      <div class="field mt-sm"><label>Body *</label><textarea name="body" rows="2" required maxlength="2000" placeholder="Isi pengumuman untuk ticker bawah atau popup modal..."></textarea></div>
      <div class="actions mt-sm"><button type="submit" class="primary sm" data-i18n="btn.publish_mc_news">+ Publish myClub News</button></div>
    </form>
    <div class="table-toolbar mt-md">
      <div class="search-group"><input type="search" class="table-search" data-search-target="tbl-mc-news" data-i18n-ph="ph.search_mc_news" placeholder="Cari judul, kategori, atau isi berita myClub..."></div>
      <span class="table-count" data-search-count="tbl-mc-news"></span>
    </div>
    <div class="table-wrap"><table id="tbl-mc-news">
      <thead><tr><th>ID / Channel</th><th>Title &amp; Body</th><th>Category</th><th>Actions</th></tr></thead>
      <tbody>{_render_news_rows(news_items)}</tbody>
    </table></div>
  </div>
  <div class="mc-box">
    <div class="subcard-title">3. Change myClub Club (Name / Short Tag / Base Logo &amp; Kits) <span class="muted">(API: <code>POST /api/myclub/club</code>)</span></div>
    {club_form}
  </div>
</div>"""
