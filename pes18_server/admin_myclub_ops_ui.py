"""HTML panel renderer for /admin myClub Custom Inbox, News/Popups & Club Switcher."""

from __future__ import annotations

import html
from typing import Any

from .database import Database
from .myclub_store.recruit_catalog import get_team_name


def _render_news_rows(items: list[dict[str, Any]]) -> str:
    if not items:
        return "<tr><td colspan='4' style='color:#666'>No custom myClub news yet (using built-in default ticker).</td></tr>"
    out: list[str] = []
    for it in items:
        aid = int(it["announce_id"])
        kind = html.escape(str(it.get("kind") or "EVENT"))
        badge = "<span class='badge live'>ON</span>" if int(it.get("enabled") or 0) else "<span class='badge'>OFF</span>"
        kind_lbl = "Popup Modal (URGENT)" if kind == "URGENT" else "Bottom Ticker (EVENT)"
        title = html.escape(str(it.get("title") or ""))
        body = html.escape(str(it.get("body") or "")[:140])
        nxt = "0" if int(it.get("enabled") or 0) else "1"
        tog_lbl = "Disable" if nxt == "0" else "Enable"
        out.append(
            f"<tr><td><b>#{aid}</b> {badge}<br><small>{kind_lbl}</small></td>"
            f"<td><b>{title}</b><br><small>{body}</small></td>"
            f"<td><small>{html.escape(str(it.get('category') or 'CAMPAIGN'))}</small></td>"
            f"<td><form method='POST' action='/admin/myclub/news/toggle' style='display:inline'>"
            f"<input type='hidden' name='announce_id' value='{aid}'><input type='hidden' name='enabled' value='{nxt}'>"
            f"<button type='submit' class='sm'>{tog_lbl}</button></form> "
            f"<form method='POST' action='/admin/myclub/news/delete' style='display:inline' "
            f"onsubmit=\"return confirm('Delete myClub news #{aid}?')\">"
            f"<input type='hidden' name='announce_id' value='{aid}'>"
            f"<button type='submit' class='sm danger'>Delete</button></form></td></tr>"
        )
    return "".join(out)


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
    news_items = db.list_myclub_custom_news(include_disabled=True)
    club_form = (
        "<form method='POST' action='/admin/myclub/club/update' class='inline-form' style='gap:8px;flex-wrap:wrap'>"
        f"<select name='pid'>{pid_opts_single}</select>"
        "<input type='text' name='team_name' placeholder='New Club Name (opt)' maxlength='24' style='width:165px'>"
        "<input type='text' name='team_name_short' placeholder='3-char (opt)' maxlength='3' style='width:90px'>"
        "<input type='number' name='base_team_id' placeholder='Base Club ID (e.g. 108)' min='1' style='width:155px'>"
        "<button type='submit' class='primary sm'>Save Club</button></form>"
        if pid_opts_single
        else "<p style='color:#666;font-size:13px'>No myClub profiles yet.</p>"
    )
    return (
        "<div class='card' id='mc-ops-card'>\n"
        "  <h2 style='margin-top:0'>myClub Inbox Gifts, News/Popups &amp; Club Editor</h2>\n"
        "  <div class='mc-box'>\n"
        "    <label><b>1. Send Custom myClub Inbox Gift</b> <span class='mc-muted'>(API: <code>POST /api/myclub/inbox/send</code>)</span></label>\n"
        "    <form method='POST' action='/admin/myclub/inbox/send' class='inline-form' style='margin-top:6px;gap:8px;flex-wrap:wrap'>\n"
        f"      <select name='pid'>{pid_opts_inbox}</select>\n"
        "      <input type='text' name='title' required maxlength='120' placeholder='e.g. Jump Start Campaign Bonus' style='width:220px'>\n"
        "      <select name='item_type'><option value='GP'>GP</option><option value='PES_POINT'>myClub Coins</option></select>\n"
        "      <input type='number' name='amount' value='10000' min='1' step='50' style='width:105px'>\n"
        "      <button type='submit' class='primary sm'>+ Send to Inbox</button>\n"
        "    </form>\n"
        "  </div>\n"
        "  <div class='mc-box'>\n"
        "    <label><b>2. Custom myClub News (Bottom Ticker &amp; Full-Screen Campaign Popup)</b> <span class='mc-muted'>(API: <code>/api/myclub/news/*</code>)</span></label>\n"
        "    <form method='POST' action='/admin/myclub/news/create' style='margin-top:6px'>\n"
        "      <div style='display:flex;gap:8px;flex-wrap:wrap;margin-bottom:6px'>\n"
        "        <select name='kind'><option value='EVENT'>Bottom Event Ticker (EVENT)</option><option value='URGENT'>Campaign Popup Modal (URGENT)</option></select>\n"
        "        <input type='text' name='category' value='CAMPAIGN' maxlength='32' style='width:120px' placeholder='Category'>\n"
        "        <input type='text' name='title' required maxlength='120' placeholder='Headline / Campaign Title' style='flex:1;min-width:200px'>\n"
        "      </div>\n"
        "      <textarea name='body' rows='2' required maxlength='2000' placeholder='Announcement body text (shown in ticker or popup modal)' style='width:100%'></textarea>\n"
        "      <button type='submit' class='primary sm' style='margin-top:6px'>+ Publish myClub News</button>\n"
        "    </form>\n"
        "    <table style='margin-top:10px'><thead><tr><th>ID / Channel</th><th>Title &amp; Body</th><th>Category</th><th>Actions</th></tr></thead>"
        f"<tbody>{_render_news_rows(news_items)}</tbody></table>\n"
        "  </div>\n"
        "  <div class='mc-box'>\n"
        "    <label><b>3. Change myClub Club (Name / Short Tag / Base Logo &amp; Kits)</b> <span class='mc-muted'>(API: <code>POST /api/myclub/club</code>)</span></label>\n"
        f"    <div style='margin-top:6px'>{club_form}</div>\n"
        "  </div>\n"
        "</div>"
    )
