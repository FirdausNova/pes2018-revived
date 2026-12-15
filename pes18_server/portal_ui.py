"""Public player-facing Web User Portal & Optional License Patch Download UI."""

from __future__ import annotations

import html
from typing import Any

from .config import ServerConfig

_PORTAL_STYLES = """<style>
:root { color-scheme: dark; }
body { font-family: system-ui, -apple-system, sans-serif; max-width: 980px; margin: 28px auto; padding: 0 18px; background: #0f172a; color: #e2e8f0; line-height: 1.5; }
h1 { margin: 0 0 6px; font-size: 26px; color: #f8fafc; }
h2 { margin: 0 0 12px; font-size: 18px; color: #93c5fd; }
.sub { color: #94a3b8; margin: 0 0 22px; font-size: 14px; }
.card { background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 18px; margin-bottom: 18px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; }
.stat { background: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 12px; }
.stat .k { font-size: 12px; color: #94a3b8; text-transform: uppercase; letter-spacing: .04em; }
.stat .v { font-size: 20px; font-weight: 700; color: #f8fafc; margin-top: 2px; }
pre { background: #0b1120; border: 1px solid #334155; border-radius: 6px; padding: 12px; overflow-x: auto; font-size: 13px; color: #cbd5e1; margin: 10px 0; }
code { font-family: ui-monospace, Consolas, monospace; font-size: 13px; color: #7dd3fc; }
table { width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 14px; }
th, td { border-bottom: 1px solid #334155; padding: 9px 10px; text-align: left; }
th { color: #94a3b8; font-size: 12px; text-transform: uppercase; }
a.btn, button.btn { display: inline-block; padding: 6px 12px; border-radius: 6px; background: #2563eb; color: #fff; text-decoration: none; border: none; font-size: 13px; font-weight: 600; cursor: pointer; }
a.btn:hover, button.btn:hover { background: #1d4ed8; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; }
.badge.ok { background: #064e3b; color: #6ee7b7; }
.badge.muted { background: #334155; color: #cbd5e1; }
.footer { color: #64748b; font-size: 12px; margin-top: 24px; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 10px; }
.footer a { color: #93c5fd; }
</style>"""


def _fmt_size(num_bytes: int) -> str:
    val = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0 or unit == "GB":
            return f"{val:.2f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{num_bytes} B"


def _base_http_url(cfg: ServerConfig) -> str:
    if cfg.http_port == 80:
        return f"http://{cfg.public_host}"
    return f"http://{cfg.public_host}:{cfg.http_port}"


def _render_hosts_card(cfg: ServerConfig) -> str:
    ip = html.escape(cfg.public_host)
    hosts_text = "\n".join(
        [
            f"{ip} pes18-pc-gate.cs.konami.net",
            f"{ip} pes18-pc-stun.cs.konami.net",
            f"{ip} ntl.service.konami.net",
            f"{ip} ntljp.service.konami.net",
            f"{ip} ntleu.service.konami.net",
            f"{ip} ntlus.service.konami.net",
            f"{ip} info.service.konami.net",
            f"{ip} pes18-trial.cs.konami.net",
        ]
    )
    return (
        "<div class='card'>\n"
        "  <h2>1. Connect to Server (<code>hosts</code>)</h2>\n"
        "  <p style='margin:0 0 8px;font-size:14px'>Add these lines to <code>C:\\Windows\\System32\\drivers\\etc\\hosts</code> (Run as Administrator):</p>\n"
        f"  <pre id='hosts-box'>{hosts_text}</pre>\n"
        "  <button class='btn' type='button' onclick=\"copyText('hosts-box')\">Copy hosts entries</button>\n"
        "</div>"
    )


def _render_liveupdate_card(dlc_meta: dict[str, Any] | None) -> str:
    if dlc_meta and dlc_meta.get("enabled"):
        body = (
            f"<p style='margin:0'><span class='badge ok'>ACTIVE</span> "
            f"<code>{html.escape(str(dlc_meta['filename']))}</code> &middot; "
            f"Version <b>v{int(dlc_meta['dlc_version'])}</b> &middot; "
            f"{_fmt_size(int(dlc_meta['size']))} &middot; "
            f"MD5 <code>{html.escape(str(dlc_meta['md5']))}</code></p>"
            "<p style='margin:8px 0 0;font-size:13px;color:#94a3b8'>"
            "Automatically downloaded and verified in-game on login / <b>Extras &rarr; Apply Live Update</b>."
            "</p>"
        )
    else:
        body = (
            "<p style='margin:0'><span class='badge muted'>OFF</span> "
            "No in-game LiveUpdate CPK is currently active.</p>"
        )
    return (
        "<div class='card'>\n"
        "  <h2>2. In-Game LiveUpdate (<code>LIVE00000000</code>)</h2>\n"
        f"  {body}\n"
        "</div>"
    )


def _render_license_patch_card(cfg: ServerConfig, manifest: dict[str, Any] | None) -> str:
    base = _base_http_url(cfg)
    files = list(manifest.get("files") or []) if manifest else []
    if not files:
        return (
            "<div class='card' id='downloads'>\n"
            "  <h2>3. Optional Full-License Patch Downloads</h2>\n"
            "  <p style='margin:0;font-size:14px;color:#94a3b8'>"
            "No optional license CPK pack is currently published on this server. "
            "Server hosts can publish a pack into <code>dlc/</code> with "
            "<code>python tools/install_patch.py make-manifest --download-dir &lt;dir&gt; --out dlc/patch_manifest.json</code>."
            "</p>\n"
            "</div>"
        )

    total_size = sum(int(item.get("size", 0)) for item in files)
    rows: list[str] = []
    for item in files:
        name = str(item.get("name", ""))
        safe = html.escape(name)
        sz = _fmt_size(int(item.get("size", 0)))
        md5 = html.escape(str(item.get("md5", ""))[:12])
        rows.append(
            f"<tr><td><code>{safe}</code></td><td>{sz}</td>"
            f"<td><code>{md5}...</code></td>"
            f"<td><a class='btn' href='/dlc/{safe}' download>Download</a></td></tr>"
        )
    sync_cmd = (
        f'python tools/install_patch.py install --target "E:\\Pro Evolution Soccer 2018" '
        f'--from-server "{base}/dlc"'
    )
    return (
        "<div class='card' id='downloads'>\n"
        "  <h2>3. Optional Full-License Patch Downloads</h2>\n"
        f"  <p style='margin:0 0 8px;font-size:14px'><b>{len(files)} CPK file(s)</b> &middot; Total size: <b>{_fmt_size(total_size)}</b> "
        "(club/league names, emblems, kits, database &mdash; keeps original <code>PES2018.exe</code> &amp; backs up <code>DpFileList.bin</code>).</p>\n"
        "  <p style='margin:0 0 4px;font-size:13px;color:#94a3b8'>One-command automatic sync &amp; <code>DpFileList.bin</code> setup:</p>\n"
        f"  <pre id='sync-cmd'>{html.escape(sync_cmd)}</pre>\n"
        "  <button class='btn' type='button' onclick=\"copyText('sync-cmd')\">Copy sync command</button>\n"
        "  <table><tr><th>CPK File</th><th>Size</th><th>MD5</th><th>Download</th></tr>"
        f"{''.join(rows)}</table>\n"
        "</div>"
    )


def render_portal_page(
    cfg: ServerConfig,
    online_count: int,
    dlc_meta: dict[str, Any] | None,
    patch_manifest: dict[str, Any] | None,
) -> str:
    ver_label = f"{cfg.version} / DP {cfg.dlc_version}"
    return (
        "<!doctype html>\n"
        "<html><head><meta charset='utf-8'><title>PES 2018 Revived — Player Portal &amp; Downloads</title>\n"
        f"{_PORTAL_STYLES}</head><body>\n"
        "<h1>PES 2018 Revived</h1>\n"
        "<p class='sub'>Private Online Server &mdash; Player Connection Guide, LiveUpdate Status &amp; Optional License Patch Downloads</p>\n"
        "<div class='card'><div class='grid'>\n"
        "  <div class='stat'><div class='k'>Server Status</div><div class='v' style='color:#34d399'>ONLINE</div></div>\n"
        f"  <div class='stat'><div class='k'>Players Online</div><div class='v'>{int(online_count)}</div></div>\n"
        f"  <div class='stat'><div class='k'>Game Target</div><div class='v' style='font-size:16px'>{html.escape(ver_label)}</div></div>\n"
        f"  <div class='stat'><div class='k'>Gate / HTTP</div><div class='v' style='font-size:16px'>{cfg.gate_tcp_port} / {cfg.http_port}</div></div>\n"
        "</div></div>\n"
        f"{_render_hosts_card(cfg)}\n"
        f"{_render_liveupdate_card(dlc_meta)}\n"
        f"{_render_license_patch_card(cfg, patch_manifest)}\n"
        "<div class='footer'>"
        "<span>PES 2018 Revived Private Server</span>"
        "<span><a href='/downloads'>Downloads</a> &middot; <a href='/health'>Health JSON</a> &middot; <a href='/admin'>Host Admin Panel</a></span>"
        "</div>\n"
        "<script>function copyText(id){const el=document.getElementById(id);if(el&&navigator.clipboard){navigator.clipboard.writeText(el.textContent);}}</script>\n"
        "</body></html>"
    )
