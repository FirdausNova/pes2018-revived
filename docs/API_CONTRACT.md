# Web & Launcher API Contract (`pes2018-revived`)

> **Status:** Finalized Step 2 implementation contract on `feat/web-api`.
> **Baseline audited against:** Committed `main` (`9e521a15`).
> **Consumers:**
> - `pes2018-revived` — Python authoritative game & HTTP server (this repo)
> - `pes2018-revived-launcher` — Windows C# / WebView2 launcher
> - `pes2018-revived-web` — Static Astro frontend

This contract documents the `/api/web/v1/*` surface and `accounts.steam_id` linkage rules implemented in Step 2 on `feat/web-api`. Features intentionally deferred or not backed by `pes18_server` are explicitly marked **`[DEFERRED]`** or **`[NOT YET AVAILABLE]`**.

---

## 1. Compatibility & Route Namespace

All web and launcher endpoints live under **`/api/web/v1/*`**.

Existing routes verified on `main` (`pes18_server/httpd/http_server.py`, `http_portal.py`, `http_admin.py`, `http_admin_myclub.py`, `http_api.py`, `http_liveform.py`, `http_security.py`, `http_store.py`) MUST remain untouched and backwards-compatible:
- **Game HTTP endpoints:** `/ntl/api/GateInfo.php`, `/pes18/auth_steam`, `/pes18/avatar`, `/pes18/banner`, `/pes18/logo`, `/pes18/adfile`, `/pes18/eula`, `/pes18/flow`, `/pes18/division_rank*`, `/pes18/myclub_rank*`, `/pes18/clan_rank*`, `/pes18/rank*`, `/pes18/steam_*`, `/pes18/storelink`, `/XME998-E1/info/*`, `/pes18_trial_pc/trial/get_trial_url_list.php`
- **Public portal & downloads:** `GET /`, `GET /downloads`, `GET /health`, `GET`/`HEAD /dlc/<file>` (1 MB chunked `200 OK` streaming in `pes18_server/httpd/http_portal.py`; note: RFC 9110 `Range` `206`/`416` and `/releases/*` are not served here)
- **Admin UI & operator REST API (protected by `server.admin_token` / `server.admin_localhost_only` in `http_security.py`):** `/admin*`, `/api/accounts`, `/api/account`, `/api/account/profile`, `/api/account/steam_link`, `/api/myclub/*`, `/api/info*`, `/api/catalog/*`, `/api/liveupdate/forms*`
- **Game transport ports:** TCP Gate/Lobby (`10000`), UDP STUN (`3478`), UDP GameRelay (`15000`)

`SecurityHttpMixin._is_protected_path()` (`pes18_server/httpd/http_security.py`) exempts `/api/web/v1/*` from `admin_token` / `admin_localhost_only`, because `/api/web/v1/*` enforces its own authentication, CORS, HTTPS, and rate-limit layer defined below.

---

## 2. Common Conventions

- **Protocol:** HTTP/1.1 JSON (`Content-Type: application/json; charset=utf-8`).
- **Caching:** All `/api/web/v1/*` responses include `Cache-Control: no-store`.
- **Timestamps:** ISO-8601 UTC strings (`YYYY-MM-DDTHH:MM:SSZ`), formatted from SQLite Unix epoch integers (`created_at`, `last_login_at`, `played_at`, `published_at`, `updated_at`).
- **Request body limit:** `64 KiB` max for `/api/web/v1/*` JSON bodies (`413 Payload Too Large` if exceeded). Invalid JSON returns `400`.
- **Standard error envelope:**

```json
{
  "ok": false,
  "error": {
    "code": "INVALID_CODE",
    "message": "Login code is invalid or expired."
  }
}
```

| HTTP Status | `error.code` examples | Meaning |
|---|---|---|
| `400` | `BAD_REQUEST`, `INVALID_JSON`, `INVALID_STEAM_ID`, `INVALID_PARAM` | Malformed request or validation failure |
| `401` | `UNAUTHORIZED`, `SESSION_EXPIRED`, `INVALID_CODE` | Missing/invalid Bearer token or invalid/expired/reused login code |
| `403` | `CODE_REQUEST_DENIED`, `HTTPS_REQUIRED`, `ORIGIN_NOT_ALLOWED` | Policy, transport, proxy, or origin rejection |
| `404` | `NOT_FOUND`, `PLAYER_NOT_FOUND` | Resource or player record does not exist |
| `405` | `METHOD_NOT_ALLOWED` | HTTP method not allowed on this route (`Allow` header included) |
| `409` | `NAME_TAKEN` | Requested player name is already used by another player |
| `413` | `PAYLOAD_TOO_LARGE` | Request body exceeds `64 KiB` |
| `429` | `RATE_LIMITED` | Rate limit exceeded (`Retry-After` header in seconds) |
| `503` | `SERVICE_UNAVAILABLE`, `LAUNCHER_META_UNAVAILABLE` | Required file or feature not configured on server |

---

## 3. Transport Security, CORS, HTTPS & Rate Limiting

### 3.1 HTTPS & Proxy Trust Rules (Reverse Proxy Required for Public Hosts)

`Pes18HttpServer` (`pes18_server/httpd/http_server.py`) binds **plain HTTP** because `PES2018.exe` requires plain HTTP on game endpoints (`/ntl/`, `/pes18/`, `/XME998-E1/`, `/dlc/`).

- **Production deployment:** Terminate TLS at a reverse proxy (Caddy, Nginx, etc.) in front of `/api/web/v1/*`. Never transmit one-time login codes or Bearer session tokens over plain HTTP outside loopback.
- **`config.json` keys (`server.*`):**
  - `server.web_require_https` (`bool`, default `false` for local dev on loopback; MUST be `true` on any public/VPS host).
  - `server.trusted_proxies` (`list[str]`, default `[]` — **no proxy trusted by default**; entries may be exact IPs or CIDRs).
- **Client IP resolution rule (shared by HTTPS, `localhost_only`, `active_session_ip`, and rate limiting):**
  - Forwarding headers inspected: `X-Forwarded-For`, `Forwarded`, `X-Real-IP`, `CF-Connecting-IP`, `True-Client-IP`.
  - If **no forwarding headers** are present: `client_ip = peer_ip` (direct TCP socket address).
  - If **any forwarding header is present** and `peer_ip` is in `server.trusted_proxies`: resolve `client_ip` from the rightmost non-trusted hop in `X-Forwarded-For` (or `Forwarded` `for=`, or `X-Real-IP` / `CF-Connecting-IP` / `True-Client-IP` if single-hop). Reject with `400 BAD_REQUEST` if malformed.
  - If **any forwarding header is present** and (`server.trusted_proxies` is empty OR `peer_ip` is NOT in `server.trusted_proxies`): the request comes from an **untrusted or unconfigured proxy setup** — `client_ip` is NOT trusted as loopback/proxied, and `POST /api/web/v1/auth/code` immediately rejects it with `403 CODE_REQUEST_DENIED`.
- **HTTPS enforcement when `server.web_require_https: true`:**
  - Reject `/api/web/v1/*` requests with `403 HTTPS_REQUIRED` unless `peer_ip` is in `server.trusted_proxies` **and** `X-Forwarded-Proto` is `https`.
  - Reverse proxy should emit `Strict-Transport-Security: max-age=31536000; includeSubDomains`.

### 3.2 CORS Rules

- **`config.json` key:** `server.web_cors_origins` (`list[str]`, default `[]` — cross-origin browser access disabled until explicitly allowlisted, e.g. `["https://pes2018revived.example.com"]`).
- **Rules for `/api/web/v1/*`:**
  - Match the request `Origin` header **exactly** against `server.web_cors_origins` (case-sensitive scheme + host + port; `"*"` is never accepted).
  - Because `/api/web/v1/*` uses **Bearer tokens only and no cookies**, `Access-Control-Allow-Credentials` is **omitted** (never set to `true`).
  - When `Origin` matches:
    - `Access-Control-Allow-Origin: <matched-origin>`
    - `Vary: Origin`
  - When `Origin` is present and NOT in `server.web_cors_origins`:
    - Return `403 ORIGIN_NOT_ALLOWED` without `Access-Control-Allow-Origin`.
  - `OPTIONS` preflight on `/api/web/v1/*`:
    - Allowed origin -> `204 No Content` with `Access-Control-Allow-Origin: <matched-origin>`, `Access-Control-Allow-Methods: GET, HEAD, POST, PATCH, OPTIONS`, `Access-Control-Allow-Headers: Authorization, Content-Type`, `Access-Control-Max-Age: 600`, `Vary: Origin`, `Cache-Control: no-store`.
    - Disallowed or missing origin -> `403 ORIGIN_NOT_ALLOWED` without `Access-Control-Allow-Origin`.
  - **Admin routes (`/admin*`, `/api/accounts`, `/api/account*`, `/api/myclub/*`, `/api/info*`, `/api/catalog/*`, `/api/liveupdate/*`) MUST NEVER emit CORS headers.**

### 3.3 Rate Limit Rules

Dedicated per-endpoint sliding-window buckets on `/api/web/v1/*` return `429 RATE_LIMITED` + `Retry-After: <seconds>`:

| Route / Group | Scope Key | Default Limit | Rationale |
|---|---|---:|---|
| `GET /api/web/v1/status`, `/launcher`, `/modes`, `/changelog`, `/rankings`, `/results`, `/lobbies`, `/live`, `/competitions`, `/leaderboards`, `/myclub/pvp`, `/myclub/vscom` | Resolved `client_ip` | `60 / 60s` | Public read protection |
| `GET`/`HEAD /api/web/v1/assets/(club\|player)/<id>.png` | Resolved `client_ip` | `300 / 60s` | Burst emblem/portrait loading without exhausting JSON quota |
| `POST /api/web/v1/auth/code` | Resolved `client_ip` **and** `steam_id` | `5 / 60s` per IP, `3 / 60s` per `steam_id` | Prevent code flooding / SteamID probing |
| `POST /api/web/v1/auth/exchange` | Resolved `client_ip` | `10 / 60s` | Prevent brute-force guessing against 60s codes |
| `GET /api/web/v1/me/profile`, `/me/stats` | Session `pid` + resolved `client_ip` | `30 / 60s` | Normal dashboard polling |
| `PATCH /api/web/v1/me/name` | Session `pid` | `5 / 900s` (15 min) | Prevent rename spam |
| `POST /api/web/v1/auth/logout` | Resolved `client_ip` | `20 / 60s` | Standard session teardown |

---

## 4. `accounts.steam_id` Linkage & Web Authentication Model

### 4.1 `accounts.steam_id` Linkage Rules

1. **Direct `CMD_LOGIN.username` parsing (no IP-hint fallback):**
   - `PES2018.exe` sends the player's SteamID64 as a **15-character hexadecimal string** in `CMD_LOGIN.username` (e.g. `110000100000666` == `0x110000100000666` == `76561197960267366`).
   - The server parses `CMD_LOGIN.username` accepting either **15-char hex** (optional `0x` prefix) or **17-digit decimal** within the valid SteamID64 individual account range (`0x0110000100000000`..`0x01100001FFFFFFFF`), normalizing to canonical 17-digit decimal.
   - **No IP-hint fallback** is used to guess SteamID linkage.
   - **Security notice:** Direct `CMD_LOGIN.username` linking is **unauthenticated** (TCP `CMD_LOGIN` performs no password or Valve Steam ticket verification) and is intended for **LAN / trusted-player servers only**. Do not rely on it for open public internet VPS authentication without future cryptographic Steamworks ticket verification (`steam_ticket`).
2. **Stop creating orphan `steam_<id>` rows in `POST /pes18/auth_steam`:**
   - `POST /pes18/auth_steam` still returns `{"msgid": "CMD_AUTH_STEAM", "rqid": <rqid>, "result": "NOERR"}` for game compatibility, but no longer inserts new orphan `accounts(username='steam_<id>')` rows.
   - Existing legacy `steam_<id>` rows remain untouched in SQLite and are ignored by web account lookups.
3. **Strict non-overwrite / anti-theft invariants:**
   - Automatic `CMD_LOGIN` linkage and backfill **NEVER overwrite** an account that already has a non-empty `accounts.steam_id`.
   - Automatic `CMD_LOGIN` linkage and backfill **NEVER steal** a `steam_id` already linked to another non-`steam_%` account.
4. **Safe backfill (`tools/backfill_steam_ids.py`):**
   - Always backs up the SQLite DB before modifying anything.
   - Only backfills **unambiguous single-account SteamIDs** (exactly one non-`steam_%` account whose base username before `#slotN` / `_pN` parses to that SteamID64, and no other non-`steam_%` account already holds that `steam_id`).
   - Ambiguous SteamIDs (e.g. multiple accounts sharing the same base SteamID via `#slot2` or `_p2`) are skipped and logged for explicit admin resolution.
   - Every account changed is logged.
5. **Admin-only unlink / relink action:**
   - Protected by `server.admin_token` / `server.admin_localhost_only` (never CORS-enabled):
     - HTML form in `/admin`: `POST /admin/account/steam_link` (`account_id`, `steam_id` empty to unlink or valid 15-char hex / 17-digit decimal to link, optional `force_relink=1`).
     - Admin JSON API: `POST /api/account/steam_link` (`{"account_id": <int>, "steam_id": "<id-or-empty>", "force_relink": false}`).
   - Unlinking or relinking revokes existing `web_login_codes` and `web_sessions` for affected accounts.

### 4.2 How the Server Decides Who May Request a One-Time Code

Because `steam_id` is supplied by the client, the server MUST NOT issue a login code to an arbitrary caller passing a SteamID64. `server.web_auth_code_policy` (`config.json`) controls eligibility:

| Policy Value | How the Server Decides Eligibility | Trust Boundary / Warning | Status |
|---|---|---|---|
| `localhost_only` **(Default)** | Uses the **resolved client IP** (Section 3.1). **Immediately rejects with `403 CODE_REQUEST_DENIED` if ANY forwarding header (`X-Forwarded-For`, `Forwarded`, `X-Real-IP`, `CF-Connecting-IP`, `True-Client-IP`) is present from an untrusted or unconfigured proxy (`trusted_proxies` empty or `peer_ip` not in `trusted_proxies`).** If trusted proxy headers are present, resolves the real client IP and allows ONLY if that resolved IP is loopback (`127.0.0.1`, `::1`, `::ffff:127.0.0.1`). If no forwarding headers are present, allows ONLY if `peer_ip` is loopback. Account + player must already exist. | Single-PC / local development; safe against reverse-proxy loopback bypass. | **Implemented** |
| `active_session_ip` **(Opt-in)** | Uses the **resolved client IP** (rejecting untrusted forwarding headers as above) and verifies it matches the peer IP of an **active TCP game session** (`Pes18TcpServer.active_sessions`) logged into that `account_id` (or an in-memory TCP login IP lease within `server.web_auth_ip_lease_sec`, default `900s`). Account + player must already exist. | **LAN / private trusted-player servers ONLY.** Because TCP `CMD_LOGIN` is unauthenticated and `_ip_slots` resets on restart, any attacker who can reach TCP port `10000` can send an unauthenticated `CMD_LOGIN` claiming a victim's `username`/`steam_id` from their own IP, and shared NAT/LAN IPs overlap. **NOT safe for an open public internet VPS.** | **Implemented** |
| `disabled` | Always returns `503 SERVICE_UNAVAILABLE`. | Explicitly disables web login code minting. | **Implemented** |
| `steam_ticket` | Launcher calls Steamworks `GetAuthSessionTicket` (AppID `592580`) and submits `steam_ticket`; server verifies it server-to-server via Valve `ISteamUserAuth/AuthenticateUserTicket`. | Required for safe open public VPS hosting. | **`[NOT YET AVAILABLE]`** |

**Enumeration protection:** When `POST /api/web/v1/auth/code` fails either account/player lookup or the eligibility policy check, it returns the identical `403 CODE_REQUEST_DENIED` error so callers cannot enumerate registered Steam IDs.

### 4.3 One-Time Code, Launcher Handoff & Bearer Session Guarantees

- **One-time login code (SQLite `web_login_codes` table):**
  - Generated via `secrets.token_urlsafe(24)` (192 bits of entropy).
  - Stored **only as SHA-256 hex digest** (never stored in plaintext or written to logs).
  - **Single-use & 60-second TTL:** `expires_at = now + 60`. Atomically consumed on the first `POST /api/web/v1/auth/exchange` inside one SQLite transaction (`UPDATE ... WHERE code_hash = ? AND used = 0 AND expires_at > ?` checking `rowcount == 1`). Reusing or presenting an expired code always returns `401 INVALID_CODE`.
  - Minting a new code for an `account_id` immediately invalidates any earlier unused code for that `account_id`.
- **Launcher -> Website handoff (URL fragment ONLY):**
  - The C# launcher opens the system browser to **`<web>/account#code=<CODE>`** (or `<web>/id/account#code=<CODE>` for Indonesian) — **NEVER a query string (`?code=...`)**.
  - The static Astro `/account` page reads `code` from `window.location.hash`, immediately scrubs the fragment via `history.replaceState(null, '', window.location.pathname)`, and sends `{"code": "..."}` in the JSON body of `POST /api/web/v1/auth/exchange`.
- **Bearer-only web sessions (SQLite `web_sessions` table):**
  - **Bearer token ONLY — no cookies.** `/api/web/v1/*` never sets `Set-Cookie` and never reads `Cookie` headers.
  - Authenticated requests MUST send `Authorization: Bearer <token>`.
  - Generated via `secrets.token_urlsafe(32)` (256 bits of entropy); stored **only as SHA-256 hex digest**.
  - **Session lifetime: 1 hour (`3600` seconds)** (`expires_in: 3600`, `expires_at = now + 3600`, fixed expiry, non-sliding). Expired sessions are rejected with `401 SESSION_EXPIRED` and lazily pruned.
  - Strictly bound to `(account_id, pid)` at creation time. Every `/api/web/v1/me/*` handler derives `pid` exclusively from the validated Bearer session — **no client-supplied `pid` or `account_id` parameter is accepted**.

---

## 5. Endpoint Specifications

### 5.1 Server Status — `GET /api/web/v1/status`

Returns live server state, configured game/LiveUpdate versions, and active runtime counts.

- **Auth:** Public (none).
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "status": "online",
  "checked_at": "2026-12-25T09:30:00Z",
  "maintenance": {
    "active": false,
    "warn_level": 0,
    "time_text": ""
  },
  "versions": {
    "game": "1.05.00",
    "patch": "1.05.00",
    "dlc": "4.00",
    "livedata": "1.02"
  },
  "counts": {
    "online_players": 4,
    "active_lobbies": 1,
    "live_matches": 1
  },
  "ports": {
    "gate_tcp": 10000,
    "stun_udp": 3478,
    "gamerelay_udp": 15000
  }
}
```

- **Errors:** `403`, `405`, `429`.

### 5.2 Launcher Release Info — `GET /api/web/v1/launcher`

Returns launcher version policy and signed Windows EXE metadata from `server.launcher_version_path` (default `<dlc_dir>/launcher_version.json`), plus optional `patch_manifest.json` summary.

- **Auth:** Public (none).
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "release": {
    "minimum_version": "1.3.0",
    "latest_version": "1.3.0",
    "download_url": "https://github.com/FirdausNova/pes2018-revived-launcher/releases/download/v1.3.0/Revived.Connect.exe",
    "size": 15206400,
    "sha256": "2b952891118bcfc84ee5b64f4692450c8ebaa9df0afb7285af510dacce004c2b",
    "signature": "<base64-rsa-3072-pkcs1v15-sha256>",
    "changelog": [
      "Resumable CPK downloads with mirror fallback",
      "Verify & Repair with confirmation",
      "Signed launcher updates and 24-hour version policy cache"
    ]
  },
  "patch_catalog": {
    "available": false,
    "package_count": 0
  }
}
```

- **Errors:** `403`, `405`, `429`, `503` (`LAUNCHER_META_UNAVAILABLE`).

### 5.3 Mode List — `GET /api/web/v1/modes`

Returns the 8 online game modes implemented by `pes18_server` along with live runtime counts.

- **Auth:** Public (none).
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "modes": [
    { "id": "friendly-match-lobby", "name": "Friendly Match Lobby", "status": "live", "active_rooms": 1, "active_matches": 0 },
    { "id": "quick-match", "name": "Quick Match", "status": "live", "queued_players": 0, "active_matches": 0 },
    { "id": "online-divisions", "name": "Online Divisions", "status": "live", "queued_players": 0, "active_matches": 0 },
    { "id": "online-competition", "name": "Online Competition", "status": "live", "active_competitions": 1 },
    { "id": "pes-league", "name": "PES LEAGUE", "status": "live", "active_competitions": 2 },
    { "id": "online-co-op", "name": "Online Co-op", "status": "live", "active_rooms": 0, "active_matches": 0 },
    { "id": "myclub", "name": "myClub", "status": "live", "active_rooms": 0, "active_matches": 0 },
    { "id": "team-play-lobby", "name": "Team Play Lobby", "status": "live", "active_rooms": 0, "active_matches": 0 }
  ]
}
```

- **Errors:** `403`, `405`, `429`.

### 5.4 Changelog — `GET /api/web/v1/changelog`

Returns release entries from optional `<dlc_dir>/changelog.json` and `<dlc_dir>/launcher_version.json`, plus active `online_announcements`.

- **Auth:** Public (none).
- **Request:** Optional query `?limit=20` (`1`–`50`, default `20`).
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "items": [
    {
      "id": "launcher-1.3.0",
      "component": "launcher",
      "version": "1.3.0",
      "published_at": null,
      "entries": [
        "Resumable CPK downloads with mirror fallback",
        "Verify & Repair with confirmation"
      ]
    }
  ],
  "announcements": [
    {
      "id": "info-1",
      "title": "Welcome to PES 2018 Revived Private Server",
      "body": "Welcome to PES 2018 Revived Private Server!...",
      "published_at": "2026-12-25T03:00:00Z"
    }
  ]
}
```

- **Errors:** `400` (`INVALID_PARAM`), `403`, `405`, `429`.

### 5.5 Request One-Time Login Code (Launcher) — `POST /api/web/v1/auth/code`

Mints a single-use, 60-second login code for the C# launcher to hand off to the Astro site via `<web>/account#code=<CODE>`.

- **Auth:** Policy-enforced (`server.web_auth_code_policy`, default `localhost_only`).
- **Request:** `{"steam_id": "76561198012345678"}` (`steam_id`: required 17-digit canonical player ID; server checks `launcher_links` first and falls back to `accounts.steam_id`).
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "code": "k9F2xP_8mQ4vL7nR1tW3yZ6bC0dE5fG8",
  "expires_in": 60,
  "expires_at": "2026-12-25T09:31:00Z"
}
```

- **Errors:** `400` (`INVALID_JSON`, `INVALID_STEAM_ID`), `403` (`CODE_REQUEST_DENIED`, `HTTPS_REQUIRED`, `ORIGIN_NOT_ALLOWED`), `405`, `413`, `429`, `503` (`SERVICE_UNAVAILABLE`).

### 5.5a Link Launcher Player ID — `POST /api/web/v1/auth/link/preview` & `POST /api/web/v1/auth/link/confirm`

> **Deployment scope:** Intended **only for single-PC (`localhost_only`) or trusted LAN (`active_session_ip`) deployments**. Do **not** expose this IP-matched linking flow to untrusted public internet players (shared NAT / CGNAT / cybercafe users share a single public IP; see `docs/ISSUES.md` for the in-game 6-digit verification requirement before public hosting).

Two-step flow for linking a launcher-supplied 17-digit `player_id` to the player's currently logged-in game account without modifying `accounts.steam_id`. Links are stored separately in SQLite `launcher_links` (`launcher_id PRIMARY KEY`, `account_id UNIQUE`) and can be removed by an operator via `POST /admin/account/launcher_unlink` (which also revokes active web sessions). Player-facing messages omit the word `"Steam"`.

- **Auth & Policy:** Enforces `server.web_auth_code_policy` (`disabled` → `503`, `localhost_only` → loopback only, `active_session_ip` → resolved client IP; forwarding headers from untrusted proxies are rejected with `403`).
- **Rate Limits:** `auth_link_ip` (`10 / 60s` per resolved IP) checked first; `auth_link_id` (`5 / 60s` per `player_id`) consumed only after policy and active-session checks pass.
- **Active-Session Rules:** Inspects live TCP connections only (never historical IP leases). Rejects `0` active accounts (`409 NO_ACTIVE_GAME_SESSION`), `> 1` distinct active accounts on the same IP (`409 MULTIPLE_ACTIVE_ACCOUNTS`), or accounts without an in-game player profile (`409 PLAYER_PROFILE_MISSING`). Never steals an ID already owned by another account in `launcher_links` or `accounts.steam_id` (`409 LINK_CONFLICT`) and never overwrites an existing link on the target account (`409 ACCOUNT_ALREADY_LINKED`).

**Step 1 — `POST /api/web/v1/auth/link/preview`**
- **Request:** `{"player_id": "76561198111111111"}`
- **Response (`200 OK`, link needed):**
```json
{
  "ok": true,
  "already_linked": false,
  "confirm_token": "<192-bit-single-use-token>",
  "expires_in": 120,
  "expires_at": "2026-12-29T05:32:00Z",
  "player": { "name": "Bima" }
}
```
- **Response (`200 OK`, already linked to this active account):**
```json
{
  "ok": true,
  "already_linked": true,
  "player": { "name": "Bima" }
}
```

**Step 2 — `POST /api/web/v1/auth/link/confirm`**
- **Request:** `{"player_id": "76561198111111111", "confirm_token": "<token>"}`
- Re-verifies the single-use SHA-256 hashed token (`120s` TTL, bound to `player_id`, `account_id`, and resolved `client_ip`), re-verifies that the exact same single game account is still logged in from `client_ip`, and atomically persists `launcher_links`.
- **Response (`200 OK`):** `{"ok": true, "linked": true, "player": {"name": "Bima"}}`
- **Errors:** `400` (`INVALID_JSON`, `INVALID_PLAYER_ID`, `INVALID_CONFIRM_TOKEN`), `401` (`INVALID_CONFIRM_TOKEN`), `403` (`LINK_REQUEST_DENIED`, `HTTPS_REQUIRED`, `ORIGIN_NOT_ALLOWED`), `405`, `409` (`NO_ACTIVE_GAME_SESSION`, `MULTIPLE_ACTIVE_ACCOUNTS`, `PLAYER_PROFILE_MISSING`, `LINK_CONFLICT`, `ACCOUNT_ALREADY_LINKED`), `413`, `429`, `503` (`SERVICE_UNAVAILABLE`).

### 5.6 Exchange Login Code for Bearer Session — `POST /api/web/v1/auth/exchange`

Atomically consumes a single-use 60-second login code and issues a 1-hour Bearer session token.

- **Auth:** None (`code` is the credential).
- **Request:** `{"code": "..."}` (non-empty trimmed string, max 128 chars).
- **Response (`200 OK`):** (No `Set-Cookie` header.)

```json
{
  "ok": true,
  "session": {
    "token": "<256-bit-url-safe-bearer-token>",
    "token_type": "Bearer",
    "expires_in": 3600,
    "expires_at": "2026-12-25T10:30:15Z"
  },
  "player": {
    "pid": 2,
    "name": "Ritmada",
    "division": 12,
    "rating": 451
  }
}
```

- **Errors:** `400` (`INVALID_JSON`, `BAD_REQUEST`), `401` (`INVALID_CODE`), `403` (`HTTPS_REQUIRED`, `ORIGIN_NOT_ALLOWED`), `405`, `413`, `429`.

### 5.6a Password Login — `POST /api/web/v1/auth/login`

Authenticates an account that has configured a password using the player's **display name (`players.name`, case-insensitive)** and password (`hashlib.scrypt` + 16-byte random salt), issuing a 1-hour Bearer session (`auth_method = "password"`).

> **Plaintext HTTP warning:** `scrypt` + salt protects stored hashes at rest in SQLite only — it does **not** encrypt credentials in transit. On public internet servers, always terminate HTTPS at a trusted reverse proxy with `server.web_require_https: true` and `server.trusted_proxies` configured.

- **Auth:** Public (none).
- **Rate limits:** `auth_login_ip` (`10 / 900s` per resolved IP) and `auth_login_account` (`5 / 900s` per case-folded player name) → `429 RATE_LIMITED` + `Retry-After`.
- **Request:** `{"name": "Ritmada", "password": "..."}`
- **Response (`200 OK`):** Same Bearer `session` shape as `POST /auth/exchange`, plus `player.role` (`"player"` or `"admin"`).
- **Errors:** `400` (`INVALID_JSON`, `BAD_REQUEST`), `401` (`INVALID_CREDENTIALS` — uniform response with dummy `scrypt` work for unknown players or accounts without a password), `403` (`HTTPS_REQUIRED`, `ORIGIN_NOT_ALLOWED`), `405`, `413`, `429` (`RATE_LIMITED`).

### 5.7 Logout — `POST /api/web/v1/auth/logout`

Revokes the caller's current Bearer session token immediately without affecting active TCP game sessions.

- **Auth:** Required — `Authorization: Bearer <token>`.
- **Response (`200 OK`):** `{"ok": true}` (No `Set-Cookie` header.)
- **Errors:** `401` (`UNAUTHORIZED`, `SESSION_EXPIRED`), `403` (`HTTPS_REQUIRED`, `ORIGIN_NOT_ALLOWED`), `405`, `429`.

### 5.8 Player Profile — `GET /api/web/v1/me/profile`

Returns the authenticated player's own profile data. Strictly scoped to `session.pid` (client-supplied `pid`/`account_id` query parameters are rejected with `400 INVALID_PARAM`).

- **Auth:** Required — `Authorization: Bearer <token>`.
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "profile": {
    "pid": 2,
    "account_id": 1,
    "steam_id": "76561198012345678",
    "name": "Ritmada",
    "role": "player",
    "has_password": false,
    "avatar_url": null,
    "language": "en",
    "rating": 451,
    "division": 12,
    "point": 370,
    "manner": "AAA",
    "disconnect_rate": "0",
    "favorite_team": "109",
    "favorite_player": "",
    "intro": "",
    "gp": 28500,
    "pes_point": 6250,
    "has_avatar": true,
    "avatar_md5": "d41d8cd98f00b204e9800998ecf8427e",
    "is_online": true,
    "created_at": "2026-12-20T10:00:00Z",
    "last_login_at": "2026-12-25T09:15:00Z",
    "myclub": {
      "team_name": "REAL MADRID",
      "team_name_short": "RMA",
      "base_team_id": 109,
      "progress_status": "PROGRESS_CONTINUE_MYCLUB",
      "gp": 28500,
      "pes_point": 6250,
      "hometown_nation_id": 0,
      "hometown_label": "",
      "hometown_name": ""
    }
  }
}
```

- **Field notes:** `myclub` is `null` if the player has no `myclub_profiles` row yet. Internal/sensitive columns (`password_hash`, `psid_high`, `psid_low`, `xb1_device_id`, internal `#slot` `username`) are never exposed.
- **Errors:** `400` (`INVALID_PARAM`), `401` (`UNAUTHORIZED`, `SESSION_EXPIRED`), `403`, `404` (`PLAYER_NOT_FOUND`), `405`, `429`.

### 5.9 Match Statistics — `GET /api/web/v1/me/stats`

Returns the authenticated player's own aggregate stats, Online Divisions, myClub Divisions/VS COM, Team Play position ratings, and recent match history. Strictly scoped to `session.pid`.

- **Auth:** Required — `Authorization: Bearer <token>`.
- **Request:**
  - Optional query `limit`: integer `1`–`50` (default `20`).
  - Optional query `category`: `"ALL"` (default), `"RANK"`, `"MYCLUB"`, `"MYCLUB_COM"`, `"MYCLUB_SIM"`, `"MYCLUB_RANK"`.
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "pid": 2,
  "overall": {
    "match_num": 14,
    "win_num": 9,
    "draw_num": 2,
    "lose_num": 3,
    "cont_win_num": 2,
    "cont_win_max_num": 4,
    "goal": 27,
    "lost_goal": 12,
    "rating": 451,
    "division": 12,
    "point": 370,
    "manner": "AAA",
    "disconnect_rate": "0"
  },
  "online_divisions": null,
  "myclub_divisions": {
    "pvp": null,
    "sim": null
  },
  "myclub_vscom": null,
  "teamplay_positions": {
    "total_average_rating": 0,
    "total_games": 0,
    "positions": []
  },
  "recent_matches": []
}
```

- **Field notes:** Opponent `pid`, `account_id`, and `steam_id` are never exposed in `recent_matches`.
- **Errors:** `400` (`INVALID_PARAM`), `401` (`UNAUTHORIZED`, `SESSION_EXPIRED`), `403`, `404` (`PLAYER_NOT_FOUND`), `405`, `429`.

### 5.10 Change Player Name — `PATCH /api/web/v1/me/name`

Updates the authenticated player's in-game display name (`players.name`).

- **Auth:** Required — `Authorization: Bearer <token>`. Strictly modifies `session.pid` only (`pid` / `account_id` in query or JSON body are rejected with `400 INVALID_PARAM`).
- **Rate limit:** `5 / 900s` (15 min) per session `pid` (`429 RATE_LIMITED` + `Retry-After`).
- **Request:**

```json
{
  "name": "FirdausNova"
}
```

- **Verified validation rules (`pes18_server/player_name.py`, shared with `CMD_CREATE_PLAYER` and `POST /api/account/profile`):**
  - **Length:** **`1`–`16` characters** (counted in Unicode codepoints, **not** UTF-8 bytes — verified from `PES2018.exe` `MenuCreatingUserData` config `@ 0x142DC43F0` initialized in `sub_1402951D0` at `0x140295245`, and `SoftwareKeyboardImplWin` UTF-8 codepoint counter `sub_141263D80` / limit check in `sub_141262E80` at `0x141263317..0x141263396`).
  - **Allowed characters:** **`U+0020`–`U+007E`** and **`U+00A0`–`U+00FF`** (matches `input_mode = 1` in `sub_141262BF0` at `0x141262c82..0x141262c9a`, excluding C0 controls `U+0000`–`U+001F`, DEL `U+007F`, C1 controls `U+0080`–`U+009F`, and codepoints `> U+00FF`).
  - **Whitespace:** Leading and trailing ASCII spaces (`U+0020`) are trimmed before length/character checks; invalid names are rejected with `400 INVALID_NAME` and **never silently truncated**.
  - **Legacy data:** Pre-existing player names longer than 16 characters are **not** automatically modified; players can keep them or explicitly rename to a valid 1–16 character name. Club/team name limits (`myclub_profiles.team_name`) are separate and unchanged.
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "pid": 2,
  "previous_name": "Ritmada",
  "name": "FirdausNova",
  "changed": true
}
```

- **Server behavior & side effects:**
  - Checks uniqueness case-insensitively (`LOWER(name) = LOWER(?) AND pid != ?`), returning `409 NAME_TAKEN` on collision.
  - If the trimmed name equals the player's current `players.name`, returns `200 OK` with `"changed": false`.
  - Runs inside a single SQLite transaction (`with db._conn:`).
  - Historical `matches.home_name` / `matches.away_name` and `division_season_matches.enemy_name` retain the name at the time those matches were played and are not retroactively rewritten.
  - Active TCP game sessions reflect the new name on the next profile fetch / reconnect.
- **Errors:** `400` (`INVALID_JSON`, `INVALID_PARAM`, `INVALID_NAME`), `401` (`UNAUTHORIZED`, `SESSION_EXPIRED`), `403` (`HTTPS_REQUIRED`, `ORIGIN_NOT_ALLOWED`), `404` (`PLAYER_NOT_FOUND`), `405` (`METHOD_NOT_ALLOWED`), `409` (`NAME_TAKEN`), `413`, `429` (`RATE_LIMITED`).

### 5.10a Set or Change Account Password — `POST /api/web/v1/me/password`

Creates the account's first password or changes an existing password (`hashlib.scrypt`, `N=16384, r=8, p=1`, 16-byte random salt, 8–128 chars, no ASCII control characters).

- **Auth:** Required — `Authorization: Bearer <token>`. Client-supplied `pid`, `account_id`, or `role` fields are rejected with `400 INVALID_PARAM`.
- **Rate limit:** `me_password` (`5 / 900s` per `account_id:ip`) → `429 RATE_LIMITED` + `Retry-After`.
- **Initial password setup (when account has no password yet):**
  - Requires a session minted via the launcher (`auth_method == "launcher_code"`); non-launcher sessions receive `403 PASSWORD_SETUP_REQUIRES_LAUNCHER`.
  - **Request:** `{"new_password": "..."}`
  - **Session revocation:** Keeps the caller's current launcher Bearer session active and revokes all **other** `web_sessions`, pending `web_login_codes`, and `admin_sessions` for the account.
  - **Response (`200 OK`):** `{"ok": true, "mode": "created", "sessions_revoked": "others", "has_password": true}`
- **Changing an existing password:**
  - **Request:** `{"current_password": "...", "new_password": "..."}`
  - **Session revocation:** Atomically revokes **all** `web_sessions` (including the caller's current token), `web_login_codes`, and `admin_sessions` for the account.
  - **Response (`200 OK`):** `{"ok": true, "mode": "changed", "sessions_revoked": "all", "has_password": true}`
- **Admin roles & reset (`/admin` only — never exposed on `/api/web/v1/*`):**
  - `POST /admin/account/role` (`account_id`, `role`: `player` | `admin`) updates `accounts.role`; demoting `admin` → `player` immediately revokes all `admin_sessions` for that account.
  - `POST /admin/account/password_reset` (`account_id`) clears `password_hash` and revokes **all** `web_sessions`, `web_login_codes`, and `admin_sessions` so the player can set a new password via the launcher.
  - `/admin/login` (rate-limited `10 / 900s` per IP) accepts either an `admin`-role account (`name` + `password` → server-side `admin_sessions` cookie `pes18_admin_session`) or the legacy `server.admin_token` as a break-glass fallback (`pes18_admin` cookie, `Authorization: Bearer`, or `X-API-Key`).
- **Errors:** `400` (`INVALID_JSON`, `INVALID_PARAM`, `INVALID_PASSWORD`, `CURRENT_PASSWORD_REQUIRED`), `401` (`UNAUTHORIZED`, `SESSION_EXPIRED`, `INVALID_CREDENTIALS`), `403` (`PASSWORD_SETUP_REQUIRES_LAUNCHER`, `HTTPS_REQUIRED`, `ORIGIN_NOT_ALLOWED`), `404` (`PLAYER_NOT_FOUND`), `405`, `413`, `429` (`RATE_LIMITED`).

### 5.10b Profile Picture (PP) — `POST / DELETE /api/web/v1/me/avatar` & `GET / HEAD /api/web/v1/assets/avatar/<filename>`

Manages a player's Web/Launcher profile picture separately from PES 2018's in-game binary avatar (`players.avatar_data` is never modified).

- **Client-side resize note:** The web frontend (`Akun Saya`) resizes PNG/JPEG images to **512×512** before uploading for bandwidth and visual consistency, **but the server always re-validates file content, byte size, dimensions, frame count, and role independently** (never trusting client resizing, file extensions, or `Content-Type` headers).
- **Upload — `POST /api/web/v1/me/avatar`:**
  - **Auth:** Required — `Authorization: Bearer <token>`. Query `pid` / `account_id` rejected (`400 INVALID_PARAM`).
  - **Rate limit:** `me_avatar_upload` (`5 / 900s` per `account_id:ip`) → `429 RATE_LIMITED` + `Retry-After`.
  - **Request body:** Raw binary image bytes (`Content-Type: application/octet-stream` or `image/*`, max `2 MiB` at transport layer; all other `/api/web/v1/*` routes remain capped at `64 KiB`).
  - **Server-side content validation & metadata stripping (pure stdlib, no external image library):**
    - **PNG & JPEG** (all roles): max **1 MiB**, **16×16 to 1024×1024 px**; strips all non-visual/metadata chunks/segments (`eXIf`, `tEXt`, `zTXt`, `iTXt`, `tIME`, `pHYs`, `iCCP`, `APP1..APP15`, `COM`, JFIF thumbnails) and trailing bytes; verifies PNG chunk CRC-32 and bounded `zlib` `IDAT` decompression (`<= 16 MiB`).
    - **GIF (`GIF87a`/`GIF89a`)** (`accounts.role == "admin"` only; non-admin receives `403 GIF_REQUIRES_ADMIN`): max **2 MiB**, **16×16 to 512×512 px**, max **60 frames**; strips comments, plain-text, XMP/unknown app extensions, and trailing bytes while keeping `GCE` (`0xF9`) and `NETSCAPE2.0` / `ANIMEXTS1.0` loop control.
    - **SVG and all other formats:** rejected with `415 UNSUPPORTED_MEDIA_TYPE`.
  - **Storage:** Saved atomically outside the code directory in `server.avatars_dir` (default `data/avatars`, gitignored) using a server-generated `<32-hex>.<ext>` filename; replacing deletes the previous file.
  - **Response (`200 OK`):**
    ```json
    {
      "ok": true,
      "avatar": {
        "url": "/api/web/v1/assets/avatar/a3f98b0c1d2e3f4a5b6c7d8e9f0a1b2c.png",
        "mime_type": "image/png",
        "size_bytes": 18420,
        "width": 512,
        "height": 512,
        "frame_count": 1,
        "updated_at": "2026-12-30T01:00:00Z"
      }
    }
    ```
- **Delete own PP — `DELETE /api/web/v1/me/avatar`:**
  - **Auth:** Required (`Bearer`). Rate limit `me_avatar_delete` (`10 / 900s`).
  - **Response (`200 OK`):** `{"ok": true, "deleted": true}` (or `false` if no PP existed).
- **Serve PP — `GET` / `HEAD /api/web/v1/assets/avatar/<32-hex>.(png|jpg|gif)`:**
  - Public (shares `assets` rate limit `300 / 60s`), never leaks `pid`/`account_id`.
  - Always served with fixed `Content-Type` (`image/png`, `image/jpeg`, `image/gif`), `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'; sandbox`, `Cross-Origin-Resource-Policy: cross-origin`, and `Cache-Control: public, max-age=86400, immutable`.
- **Public feeds & Admin moderation:**
  - When a player has a PP, public feeds include optional `avatarUrl` (`/rankings`, `/leaderboards` player metrics) and `homeAvatarUrl` / `awayAvatarUrl` (`/results`, `/live` non-myClub).
  - Admins can remove any player's PP from `/admin` via `POST /admin/account/avatar_delete` (`account_id`, protected by admin auth + same-origin POST, no CORS).
- **Errors:** `400` (`INVALID_PARAM`, `INVALID_IMAGE`, `INVALID_DIMENSIONS`, `TOO_MANY_FRAMES`), `401` (`UNAUTHORIZED`, `SESSION_EXPIRED`), `403` (`GIF_REQUIRES_ADMIN`, `HTTPS_REQUIRED`, `ORIGIN_NOT_ALLOWED`), `404` (`NOT_FOUND`, `PLAYER_NOT_FOUND`), `405`, `413` (`PAYLOAD_TOO_LARGE`), `415` (`UNSUPPORTED_MEDIA_TYPE`), `429` (`RATE_LIMITED`).

### 5.11 Rankings — `GET /api/web/v1/rankings`

Returns the public Online Divisions leaderboard ordered by `division ASC, point DESC, rating DESC, pid ASC`.

- **Auth:** Public (none). Shares the `public` rate limit (`60 / 60s` per resolved `client_ip`).
- **Request:** Optional query `?limit=50` (`1`–`100`, default `50`).
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "items": [
    {
      "rank": 1,
      "player": "Ritmada",
      "division": 1,
      "points": 2400,
      "rating": 920,
      "teamId": 109,
      "clubImage": "/api/web/v1/assets/club/109.png"
    }
  ]
}
```

- **Field & privacy notes:** Real DB data only (`items: []` when no players exist). `division` is clamped to `1`–`12`. Optional `teamId` and `clubImage` are included when the player has a numeric `favorite_team > 0`. Never exposes `pid`, `account_id`, `steam_id`, or IP addresses.
- **Errors:** `400` (`INVALID_PARAM`), `403`, `405`, `429`.

### 5.12 Recent Match Results — `GET /api/web/v1/results`

Returns recent completed or interrupted matches from the `matches` table ordered newest first (`played_at DESC, id DESC`).

- **Auth:** Public (none). Shares the `public` rate limit (`60 / 60s` per resolved `client_ip`).
- **Request:** Optional query `?limit=50` (`1`–`100`, default `50`).
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "items": [
    {
      "id": "100101",
      "mode": "Competition",
      "playedAt": "2026-12-26T09:15:00Z",
      "home": "Elena",
      "away": "Farah",
      "homeTeamId": 109,
      "homeLogo": "/api/web/v1/assets/club/109.png",
      "awayTeamId": 108,
      "awayLogo": "/api/web/v1/assets/club/108.png",
      "score": [1, 0],
      "penalties": [4, 3],
      "status": "final",
      "events": [
        {
          "type": "goal",
          "side": "home",
          "minute": 34,
          "player_name": "K. BENZEMA"
        }
      ]
    }
  ]
}
```

- **Field & privacy notes:**
  - `score`: `[home_score, away_score]`.
  - `homeTeamId` / `homeLogo` and `awayTeamId` / `awayLogo`: optional, included when `home_team_id > 0` / `away_team_id > 0`.
  - `penalties`: `[home_pk, away_pk]`, included **whenever `home_pk > 0` or `away_pk > 0`** (even if the match score itself was not a draw, e.g. the second leg of a two-legged competition tie), and omitted otherwise.
  - `events`: optional list of persisted regular & extra-time goal events (omitted for legacy matches without recorded events and for matches with no non-PK goals). Penalty shootout kicks are **excluded** from `events` (they remain in `penalties` only). Each entry has:
    - `type`: always `"goal"`.
    - `side`: `"home"` or `"away"` (team awarded the goal).
    - `minute`: estimated integer match minute derived from `gtimer` + `CMD_CHANGE_GAMEPHASE` checkpoints, clamped to `45` (1st half), `90` (2nd half), `105` (ET 1st), and `120` (ET 2nd). Stoppage `added` is omitted because `PES2018.exe` does not transmit stoppage-time boundaries.
    - `player_name`: optional plain footballer name resolved from the active CPK/DP4 catalog (`"<Name> (OG)"` for own goals where `goal_side != goal_player_side`), omitted when the scorer ID cannot be verified. Assist metadata is stored in SQLite (`match_events`) but not yet exposed in the public API.
  - `status`: `"final"` when `gameend_reason == "NORMAL_END"`, otherwise `"interrupted"`.
  - `playedAt`: ISO-8601 UTC string from `played_at` (`null` if unset).
  - Real DB data only (`items: []` when no matches exist). Never exposes `pid`, `account_id`, `steam_id`, IP addresses, internal `vscom_<pid>_*` IDs, or `Player<pid>` fallbacks (blank names fall back to the player's current name, `"COM"` for CPU `pid == 0`, or `"Unknown"`).
- **Errors:** `400` (`INVALID_PARAM`), `403`, `405`, `429`.

### 5.13 Active Lobbies — `GET /api/web/v1/lobbies`

Returns currently open match rooms (Friendly, myClub, Team Play) and Co-op / myClub Co-op rooms. Internal Quick Match pairing rooms (`is_quick_match`) are excluded.

- **Auth:** Public (none). Shares the `public` rate limit (`60 / 60s` per resolved `client_ip`).
- **Request:** Optional query `?limit=50` (`1`–`100`, default `50`).
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "items": [
    {
      "id": "room-1",
      "name": "Friendly Night",
      "mode": "Friendly",
      "players": 2,
      "capacity": 2,
      "locked": true
    },
    {
      "id": "coop-1",
      "name": "Clan Alpha",
      "mode": "Co-op",
      "players": 2,
      "capacity": 3,
      "locked": false
    }
  ]
}
```

- **Field & privacy notes:** Real live server state only (`items: []` when no rooms are open). `locked` is a boolean indicating whether a password is set — room passwords, `pid`, `account_id`, `steam_id`, and IP addresses are never exposed.
- **Errors:** `400` (`INVALID_PARAM`), `403`, `405`, `429`.

### 5.14 Live Matches — `GET /api/web/v1/live`

Returns currently in-progress matches from active regular rooms (`state != "WAITING"`, `not verdict_pushed`) and Co-op rooms (`is_game == "YES"`, `not verdict_pushed`).

- **Auth:** Public (none). Shares the `public` rate limit (`60 / 60s` per resolved `client_ip`).
- **Request:** Optional query `?limit=50` (`1`–`100`, default `50`).
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "items": [
    {
      "id": "match-100101",
      "mode": "myClub",
      "home": "Garuda FC",
      "away": "Biru United",
      "homeTeamId": 109,
      "homeLogo": "/api/web/v1/assets/club/109.png",
      "awayTeamId": 108,
      "awayLogo": "/api/web/v1/assets/club/108.png",
      "score": [2, 1]
    }
  ]
}
```

- **Field notes:** `score` is omitted until at least one goal is recorded. `minute` is deferred to Stage 2 (phase tracking). Never exposes `pid`, `account_id`, `steam_id`, or IP addresses.
- **Errors:** `400` (`INVALID_PARAM`), `403`, `405`, `429`.

### 5.15 Competitions — `GET /api/web/v1/competitions`

Returns enabled online competitions, their current qualifier/playoff/finished status, playoff bracket rounds, and recent completed competition matches.

- **Auth:** Public (none). Shares the `public` rate limit (`60 / 60s` per resolved `client_ip`).
- **Request:** Optional query `?limit=50` (`1`–`100`, default `50`).
- **Response (`200 OK`):**

```json
{
  "ok": true,
  "items": [
    {
      "id": "cup-1",
      "name": "Online Competition",
      "startsAt": "2026-12-26T12:00:00Z",
      "status": "in_progress",
      "phase": { "id": "Babak Gugur", "en": "Playoffs" },
      "nextMatch": "2026-12-26T13:00:00Z",
      "playoffs": [
        {
          "round": "Final",
          "matches": [
            { "home": "Bima", "away": "Sena", "score": [2, 1] }
          ]
        }
      ],
      "results": [
        { "home": "Bima", "away": "Sena", "startsAt": "2026-12-26T12:15:00Z", "score": [1, 0], "penalties": [5, 4] }
      ]
    }
  ]
}
```

- **Field notes:** Completed qualifier matches are placed in `results` (not duplicated into `qualifiers`). `penalties` is included whenever `home_pk > 0` or `away_pk > 0`. Never exposes `pid`, `account_id`, `steam_id`, or IP addresses.
- **Errors:** `400` (`INVALID_PARAM`), `403`, `405`, `429`.

### 5.16 Leaderboards — `GET /api/web/v1/leaderboards`

Returns multi-category leaderboard entries from existing DB tables (`players`, `NORMAL_END` non-`VSCOM` `matches`, and `match_events`).

- **Auth:** Public (none). Shares the `public` rate limit (`60 / 60s` per resolved `client_ip`).
- **Request:** Optional query `?limit=10` (`1`–`50` per category, default `10`).
- **Response (`200 OK`):** `{"ok": true, "items": [{"metric", "name", "detail", "value", "teamId"?, "playerId"?, "image"?}, ...]}`
  - Categories: `active`, `goals`, `defence` (min 5 matches), `teams` (includes `teamId` + `image`), `scorers`, and `assists`.
  - `scorers` and `assists`: aggregated from `match_events` joined with `matches` using the same match filter (`gameend_reason = 'NORMAL_END'` and `UPPER(match_category) != 'VSCOM'`). Own goals (`is_own_goal = 1`) and penalty shootout kicks are excluded. Each entry includes `name`, `detail` (catalog club name if available, otherwise `""`), `value`, `playerId`, and `image` (`/api/web/v1/assets/player/<id>.png`). Footballers not present in the active catalog are skipped (never emitted as `Player #<id>`).
- **Errors:** `400` (`INVALID_PARAM`), `403`, `405`, `429`.

### 5.17 myClub PvP Rankings — `GET /api/web/v1/myclub/pvp`

Returns myClub PvP club and manager rankings aggregated strictly from `NORMAL_END` `MYCLUB*` rows in `matches`.

- **Auth:** Public (none). Shares the `public` rate limit (`60 / 60s` per resolved `client_ip`).
- **Request:** Optional query `?limit=20` (`1`–`50` per category, default `20`).
- **Response (`200 OK`):** `{"ok": true, "items": [{"metric": "teamGoals" | "wins", "name", "detail", "value", "teamId"?, "image"?, "clubImage"?}, ...]}`
  - `scorers` and `assists` will be added in Stage 2 (`match_goal_events`).
- **Errors:** `400` (`INVALID_PARAM`), `405`, `403`, `429`.

### 5.18 myClub VS COM Rankings — `GET /api/web/v1/myclub/vscom`

Returns myClub VS COM club, manager, scorer, and assist rankings from `myclub_vscom_state` and `myclub_players`, strictly separated from PvP.

- **Auth:** Public (none). Shares the `public` rate limit (`60 / 60s` per resolved `client_ip`).
- **Request:** Optional query `?limit=20` (`1`–`50` per category, default `20`).
- **Response (`200 OK`):** `{"ok": true, "items": [{"metric": "teamGoals" | "scorers" | "assists" | "wins", "name", "detail", "value", "teamId"?, "playerId"?, "image"?, "clubImage"?}, ...]}`
- **Errors:** `400` (`INVALID_PARAM`), `403`, `405`, `429`.

### 5.19 Club Emblems & Player Portraits — `GET` / `HEAD /api/web/v1/assets/(club|player)/<id>.png`

Streams club emblems and player portraits decoded on demand from the operator's local PES 2018 installation CPK files (`DpFileList.bin` overlay order -> `dt80_*` -> `Data/dt15_x64.cpk`).

- **Configuration:** Strictly reads the local game folder from `server.pes_game_dir` in `config.json` or the `PES18_GAME_DIR` environment variable (no hardcoded drive paths; no game files committed to the repo). If unconfigured or the asset does not exist, returns `404 NOT_FOUND`.
- **Auth:** Public (none). Uses the dedicated `assets` rate limit (`300 / 60s` per resolved `client_ip`).
- **Path validation:** `<id>` must be a positive integer without leading zeros (`1`–`9999999`).
- **Response (`200 OK`):** `Content-Type: image/png`, `Cache-Control: public, max-age=86400`, exact CORS allowlist headers when `Origin` matches (`HEAD` returns headers + `Content-Length` with an empty body).
- **Errors:** `403`, `404` (`NOT_FOUND`), `405` (`METHOD_NOT_ALLOWED`, `Allow: GET, HEAD, OPTIONS`), `429`.

---

## 6. Deferred / Future Items (`[NOT YET AVAILABLE]`)

| Item | Reason / Next Step |
|---|---|
| `steam_ticket` auth policy | Requires `server.steam_web_api_key`, Valve HTTP verification client, and Steamworks SDK in the C# launcher (required before open public VPS hosting) |
| Custom player avatar PNG | `players.avatar_data` is PES 2018's proprietary 12 KB binary format (only `has_avatar` + `avatar_md5` exposed) |
| Per-match box scores / goal events / cursor pagination | Not stored in `matches` table |
| SQLite `changelogs` table & `/admin` editor | Currently backed by optional `dlc/changelog.json`, `dlc/launcher_version.json`, and `online_announcements` |
