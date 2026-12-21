"""HTML renderer for the LiveUpdate Weekly Condition (A-E Form) Editor inside /admin."""

from __future__ import annotations

import html
from typing import Any

from .myclub_store.recruit_catalog import list_catalog_teams

_COND_STYLE = {
    "A": "background:#16a34a;color:#fff",
    "B": "background:#65a30d;color:#fff",
    "C": "background:#eab308;color:#111",
    "D": "background:#f97316;color:#fff",
    "E": "background:#dc2626;color:#fff",
}


def _cond_badge(letter: str) -> str:
    st = _COND_STYLE.get(letter, "background:#94a3b8;color:#fff")
    return f"<span class='badge' style='{st};min-width:18px;text-align:center'>{html.escape(letter)}</span>"


def _cond_select(name: str = "condition", default: str = "A") -> str:
    opts = []
    labels = {
        "A": "A — Best (Green)",
        "B": "B — Good (Light Green)",
        "C": "C — Normal (Yellow)",
        "D": "D — Poor (Orange)",
        "E": "E — Worst (Red)",
    }
    for k, lbl in labels.items():
        sel = " selected" if k == default else ""
        opts.append(f"<option value='{k}'{sel}>{html.escape(lbl)}</option>")
    return f"<select name='{name}'>{''.join(opts)}</select>"


def _render_liveform_table(summary: dict[str, Any]) -> str:
    rows_html = []
    for r in (summary.get("players") or [])[:25]:
        pid = int(r["player_id"])
        rows_html.append(
            f"<tr><td>{_cond_badge(str(r['condition']))}</td>"
            f"<td><b>{html.escape(str(r['name']))}</b> <small style='color:#666'>#{pid}</small></td>"
            f"<td>{int(r['ovr'])}</td><td>{html.escape(str(r['team_name']))}</td>"
            f"<td><form method='POST' action='/admin/liveform/remove' style='margin:0'>"
            f"<input type='hidden' name='player_id' value='{pid}'>"
            f"<button class='sm danger' type='submit'>Remove</button></form></td></tr>"
        )
    extra = int(summary.get("player_count", 0)) - len(rows_html)
    if extra > 0:
        rows_html.append(f"<tr><td colspan='5' style='color:#555;font-size:12px'>... and {extra} more players configured (see <code>GET /api/liveupdate/forms</code>).</td></tr>")
    body = "".join(rows_html) or "<tr><td colspan='5' style='color:#666'>No weekly condition ratings configured yet.</td></tr>"
    return f"<table style='margin-bottom:4px'><tr><th>Form</th><th>Player</th><th>OVR</th><th>Club</th><th>Action</th></tr>{body}</table>"


def render_liveform_section(summary: dict[str, Any], next_version: int = 100) -> str:
    counts = summary.get("counts") or {}
    pills = " ".join(f"{_cond_badge(k)} <b>{int(counts.get(k, 0))}</b>" for k in ("A", "B", "C", "D", "E"))
    club_opts = ["<option value=''>-- Choose Club --</option>"] + [
        f"<option value='{int(t['id'])}'>{html.escape(str(t['name']))} (#{int(t['id'])})</option>"
        for t in list_catalog_teams(limit=200)
    ]
    return f"""<div class='card'>
  <h2 style='margin-top:0'>LiveUpdate Weekly Condition Ratings (<code>PlayerWeekly.bin</code> A&ndash;E Form)</h2>
  <p style='margin:0 0 10px;font-size:13px'>
    Configured: <b>{int(summary.get('player_count', 0))}</b> players &middot; <b>{int(summary.get('team_count', 0))}</b> clubs
    &nbsp;|&nbsp; {pills}
  </p>
  <div class='actions' style='margin-bottom:12px'>
    <form method='POST' action='/admin/liveform/simulate' style='display:flex;gap:6px;align-items:center'>
      <input type='number' name='limit' value='200' min='10' max='2000' style='width:74px;padding:4px 6px'>
      <button class='sm' type='submit'>Auto-Simulate Top Players (A&ndash;E)</button>
    </form>
    <form method='POST' action='/admin/liveform/publish' style='display:flex;gap:6px;align-items:center'>
      <label style='font-size:12px'>v<input type='number' name='version' value='{int(next_version)}' min='1' max='999999' style='width:72px;padding:4px 6px'></label>
      <button class='sm primary' type='submit'>Build &amp; Publish LIVE00000000.cpk</button>
    </form>
    <form method='POST' action='/admin/liveform/clear' onsubmit="return confirm('Clear all weekly form ratings?')">
      <button class='sm danger' type='submit'>Clear All</button>
    </form>
  </div>
  <div style='display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px;margin-bottom:12px'>
    <form method='POST' action='/admin/liveform/set_player' style='padding:10px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px'>
      <div style='font-weight:600;font-size:13px;margin-bottom:6px'>Set Single Player Condition</div>
      <div style='display:flex;gap:6px;flex-wrap:wrap;align-items:center'>
        <input type='text' id='lf_search' placeholder='Search player name...' style='width:150px;padding:5px' oninput='lfSearchPlayers(this.value)'>
        <select id='lf_pid_pick' style='max-width:170px;padding:5px' onchange="if(this.value) document.getElementById('lf_pid').value=this.value"><option value=''>-- Matches --</option></select>
        <input type='number' name='player_id' id='lf_pid' placeholder='Player ID' required style='width:92px;padding:5px'>
        {_cond_select('condition', 'A')}
        <button class='sm primary' type='submit'>Set Player</button>
      </div>
    </form>
    <form method='POST' action='/admin/liveform/set_club' style='padding:10px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px'>
      <div style='font-weight:600;font-size:13px;margin-bottom:6px'>Set Whole Club Condition</div>
      <div style='display:flex;gap:6px;flex-wrap:wrap;align-items:center'>
        <select name='team_id' required style='max-width:210px;padding:5px'>{''.join(club_opts)}</select>
        {_cond_select('condition', 'A')}
        <button class='sm primary' type='submit'>Set Club</button>
      </div>
    </form>
  </div>
  {_render_liveform_table(summary)}
  <p style='margin:6px 0 0;font-size:12px;color:#555'>After publishing, PES 2018 automatically downloads the new <code>LIVE00000000.cpk</code> version on next login / Apply Live Update and displays the A&ndash;E icons in-game.</p>
  <script>
  let _lfTimer = null;
  function lfSearchPlayers(q) {{
    clearTimeout(_lfTimer);
    if (!q || q.trim().length < 2) return;
    _lfTimer = setTimeout(async () => {{
      const r = await fetch('/api/catalog/players?q=' + encodeURIComponent(q.trim()) + '&limit=25');
      const d = await r.json();
      const sel = document.getElementById('lf_pid_pick');
      sel.innerHTML = '<option value="">-- Select (' + (d.count || 0) + ') --</option>';
      (d.players || []).forEach(p => {{
        const opt = document.createElement('option');
        opt.value = p.id;
        opt.textContent = p.name + ' (' + p.ovr + ' · #' + p.id + ')';
        sel.appendChild(opt);
      }});
    }}, 180);
  }}
  </script>
</div>"""
