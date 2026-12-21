"""Client-side JavaScript for the /admin myClub visual Club/Player picker & Live Preview."""

from __future__ import annotations

MYCLUB_ADMIN_SCRIPT = """<script>
const MYCLUB_AGENTS = __AGENTS_JSON__;
const MC_BALL_BADGE = ['⚪W','🟤B','⚪S','🟡G','⚫BLK'];
const MC_BALL_BG = ['#eef2f6','#d4a373','#cfd8dc','#f6c343','#1f2937'];
const MC_BALL_FG = ['#222','#fff','#111','#111','#fff'];
let mcSelectedClubs = [];
let mcSelectedPlayers = [];
let mcPreviewTimer = null;

function mcEsc(s) {
  return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function mcSyncHidden() {
  document.getElementById('f_mc_teams').value = mcSelectedClubs.map(c => c.id).join(',');
  document.getElementById('f_mc_players').value = mcSelectedPlayers.map(p => p.id).join(',');
  const lgs = Array.from(document.querySelectorAll('.mc-lg-cb:checked')).map(el => el.value);
  document.getElementById('f_mc_leagues').value = lgs.join(',');
  mcRenderChips();
  mcSchedulePreview();
}

function mcRenderChips() {
  const cBox = document.getElementById('mc-club-chips');
  cBox.innerHTML = mcSelectedClubs.length ? mcSelectedClubs.map(c =>
    `<span class="mc-chip">${mcEsc(c.name)} <b onclick="mcRemoveClub(${c.id})">&times;</b></span>`
  ).join('') : '<span class="mc-muted">Semua klub (tidak difilter)</span>';
  const pBox = document.getElementById('mc-player-chips');
  pBox.innerHTML = mcSelectedPlayers.length ? mcSelectedPlayers.map(p => {
    const r = Math.max(0, Math.min(4, p.rarity || 0));
    const badge = `<span class="mc-ball" style="background:${MC_BALL_BG[r]};color:${MC_BALL_FG[r]}">${p.ovr || ''}</span>`;
    return `<span class="mc-chip">${badge} ${mcEsc(p.name)} <b onclick="mcRemovePlayer(${p.id})">&times;</b></span>`;
  }).join('') : '<span class="mc-muted">Kosong — pakai filter Liga / Klub / Negara / Rarity di atas</span>';
  const note = document.getElementById('mc-custom-mode-note');
  note.style.display = mcSelectedPlayers.length ? 'block' : 'none';
}

function mcAddClub(id, name) {
  if (!mcSelectedClubs.some(c => c.id === id)) mcSelectedClubs.push({id, name});
  mcSyncHidden();
}
function mcRemoveClub(id) {
  mcSelectedClubs = mcSelectedClubs.filter(c => c.id !== id);
  mcSyncHidden();
}
function mcAddPlayer(p) {
  if (!mcSelectedPlayers.some(x => x.id === p.id)) mcSelectedPlayers.push(p);
  mcSyncHidden();
}
function mcRemovePlayer(id) {
  mcSelectedPlayers = mcSelectedPlayers.filter(x => x.id !== id);
  mcSyncHidden();
}
function mcClearPlayers() {
  mcSelectedPlayers = [];
  mcSyncHidden();
}

async function mcSearchClubs() {
  const q = document.getElementById('mc-club-q').value.trim();
  const box = document.getElementById('mc-club-results');
  const res = await fetch('/admin/myclub/search?kind=teams&limit=25&q=' + encodeURIComponent(q));
  const data = await res.json();
  if (!data.items.length) { box.innerHTML = '<div class="mc-muted">Klub tidak ditemukan</div>'; return; }
  box.innerHTML = data.items.map(c =>
    `<button type="button" class="mc-pick-btn" onclick="mcAddClub(${c.id}, '${mcEsc(c.name).replace(/'/g, '&#39;')}')">+ ${mcEsc(c.name)} <small>(${c.count})</small></button>`
  ).join('');
}

async function mcSearchPlayers() {
  const q = document.getElementById('mc-player-q').value.trim();
  const r = document.getElementById('mc-player-r').value;
  const box = document.getElementById('mc-player-results');
  const url = '/admin/myclub/search?kind=players&limit=30&q=' + encodeURIComponent(q) + (r !== '' ? '&rarity=' + encodeURIComponent(r) : '');
  const res = await fetch(url);
  const data = await res.json();
  if (!data.items.length) { box.innerHTML = '<div class="mc-muted">Pemain tidak ditemukan</div>'; return; }
  box.innerHTML = data.items.map(p => {
    const rr = Math.max(0, Math.min(4, p.rarity || 0));
    const payload = mcEsc(JSON.stringify(p));
    return `<button type="button" class="mc-pick-btn" onclick='mcAddPlayer(${payload})'>`
      + `<span class="mc-ball" style="background:${MC_BALL_BG[rr]};color:${MC_BALL_FG[rr]}">${p.ovr}</span> `
      + `${p.is_legend ? '⭐ ' : ''}<b>${mcEsc(p.name)}</b> <small>${mcEsc(p.pos)} • ${mcEsc(p.team_name || 'Free')}</small></button>`;
  }).join('');
}

function mcSchedulePreview() {
  clearTimeout(mcPreviewTimer);
  mcPreviewTimer = setTimeout(mcRunPreview, 120);
}

async function mcRunPreview() {
  const qs = new URLSearchParams({
    pos_filter: document.getElementById('f_mc_pos').value,
    min_rarity: document.getElementById('f_mc_minr').value,
    max_rarity: document.getElementById('f_mc_maxr').value,
    league_filter: document.getElementById('f_mc_leagues').value,
    team_ids: document.getElementById('f_mc_teams').value,
    nation_id: document.getElementById('f_mc_nation').value,
    player_ids: document.getElementById('f_mc_players').value,
  });
  const box = document.getElementById('mc-live-preview');
  try {
    const res = await fetch('/admin/myclub/preview?' + qs.toString());
    const d = await res.json();
    const pills = [4,3,2,1,0].filter(i => d.counts[i] > 0).map(i =>
      `<span class="mc-ball" style="background:${MC_BALL_BG[i]};color:${MC_BALL_FG[i]};padding:2px 7px">${MC_BALL_BADGE[i]}: ${d.counts[i]} (${d.pcts[i]}%)</span>`
    ).join(' ');
    const names = (d.sample || []).map(p => `${p.is_legend ? '⭐ ' : ''}${mcEsc(p.name)} (${p.ovr})`).join(', ');
    box.innerHTML = `<b>Live Preview Pool: ${d.total} pemain</b> ${pills}`
      + (names ? `<div style="margin-top:4px;font-size:12px;color:#444">Top targets: ${names}</div>` : '');
  } catch (e) { box.textContent = 'Preview unavailable'; }
}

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
  document.getElementById('f_mc_nation').value = a.nation_id || 0;
  document.getElementById('f_mc_lvl').value = a.target_level || 30;
  document.getElementById('f_mc_lim').value = a.limit_count || 0;
  document.getElementById('f_mc_bgm').value = a.bgm_id || 1;
  document.getElementById('f_mc_en').checked = !!a.enabled;
  const activeLg = new Set((a.league_filter_csv || '').split(',').map(x => x.trim()).filter(Boolean));
  document.querySelectorAll('.mc-lg-cb').forEach(cb => { cb.checked = activeLg.has(cb.value); });
  mcSelectedClubs = (a.club_chips || []).slice();
  mcSelectedPlayers = (a.player_chips || []).slice();
  mcSyncHidden();
  document.getElementById('btn-mc-submit').textContent = 'Save Special Agent';
  document.getElementById('btn-mc-cancel').style.display = 'inline-block';
  document.getElementById('mc-agent-card').scrollIntoView({behavior:'smooth'});
}

function resetMyClubAgent() {
  document.getElementById('mc-agent-title').textContent = 'myClub Special Agent Editor';
  document.getElementById('mc-agent-form').action = '/admin/myclub/agent/create';
  document.getElementById('mc-agent-form').reset();
  document.getElementById('f_mc_aid').value = '';
  document.getElementById('f_mc_en').checked = true;
  document.querySelectorAll('.mc-lg-cb').forEach(cb => { cb.checked = false; });
  mcSelectedClubs = [];
  mcSelectedPlayers = [];
  mcSyncHidden();
  document.getElementById('btn-mc-submit').textContent = '+ Create Special Agent';
  document.getElementById('btn-mc-cancel').style.display = 'none';
}

document.addEventListener('DOMContentLoaded', () => {
  ['f_mc_pos','f_mc_minr','f_mc_maxr','f_mc_nation'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('change', mcSchedulePreview);
  });
  document.querySelectorAll('.mc-lg-cb').forEach(cb => cb.addEventListener('change', mcSyncHidden));
  mcSyncHidden();
  mcSearchClubs();
  mcSearchPlayers();
});
</script>
"""
