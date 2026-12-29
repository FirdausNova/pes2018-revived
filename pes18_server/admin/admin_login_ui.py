"""HTML renderer for /admin/login supporting Admin Account (name+password) and admin_token fallback."""

from __future__ import annotations

import html


def render_admin_login_page(error: str = "") -> bytes:
    err_html = (
        f'<div class="alert err mt-sm" role="alert"><div class="alert-body">'
        f'<span class="alert-tag" data-i18n="tag.err">Gagal</span><span>{html.escape(error)}</span></div></div>'
        if error
        else ""
    )
    body = f"""<!doctype html>
<html lang="id"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PES 2018 Revived — Admin Login</title>
<link rel="stylesheet" href="/admin/assets/admin.css">
</head><body class="login-body">
<div class="login-card">
  <div class="login-head">
    <div>
      <div class="brand-kicker">PES 2018 REVIVED</div>
      <h1 class="brand-title" data-i18n="login.title">Admin Panel Login</h1>
    </div>
    <div class="lang-switch" role="group" aria-label="Language">
      <button type="button" class="lang-btn active" data-lang-btn="id" aria-pressed="true">ID</button>
      <button type="button" class="lang-btn" data-lang-btn="en" aria-pressed="false">EN</button>
    </div>
  </div>
  <p class="brand-sub" data-i18n="login.sub">Masuk dengan akun admin (nama pemain &amp; kata sandi) atau admin_token cadangan.</p>
  {err_html}
  <form method="POST" action="/admin/login" class="mt-md">
    <div class="field">
      <label for="admin-name-input" data-i18n="login.name_label">Nama Pemain (Admin)</label>
      <input id="admin-name-input" type="text" name="name" maxlength="64" autocomplete="username" autofocus required data-i18n-ph="ph.login_name" placeholder="Nama pemain ber-role admin">
    </div>
    <div class="field mt-sm">
      <label for="admin-pass-input" data-i18n="login.pass_label">Kata Sandi</label>
      <input id="admin-pass-input" type="password" name="password" maxlength="128" autocomplete="current-password" required data-i18n-ph="ph.login_pass" placeholder="Masukkan kata sandi">
    </div>
    <button type="submit" class="primary login-submit" data-i18n="login.submit_account">Masuk dengan Akun Admin</button>
  </form>
  <details class="guide-details mt-md">
    <summary data-i18n="login.token_summary">Cadangan: Masuk dengan admin_token</summary>
    <form method="POST" action="/admin/login" class="mt-sm">
      <div class="field">
        <label for="admin-token-input" data-i18n="login.label">Admin Token</label>
        <input id="admin-token-input" type="password" name="token" required data-i18n-ph="ph.login_token" placeholder="Masukkan admin_token">
      </div>
      <button type="submit" class="login-submit" data-i18n="login.submit">Sign In</button>
    </form>
  </details>
</div>
<script src="/admin/assets/admin_i18n.js" defer></script>
</body></html>"""
    return body.encode("utf-8")
