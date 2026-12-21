# HTTP JSON REST API — PES 2018 Revived

`pes18_server` exposes a clean JSON REST API (`/api/*`) on the built-in HTTP server (`http://<host>:<http_port>`, default port `80`) so an external Web User Portal or Admin Dashboard can manage **Accounts**, **myClub Clubs (change club logo/kits/name)**, **Custom myClub Inbox Gifts**, **Custom myClub News & Popups**, **Online Information**, and **Special Agents / CPK Catalog**.

- **Input formats**: All `POST` endpoints accept **either** `application/json` bodies **or** `application/x-www-form-urlencoded` / query parameters.
- **Response format**: Always `application/json; charset=utf-8` with `{"ok": true, ...}` on success and `{"ok": false, "error": "..."}` (`400` / `404`) on error.
- **Atomicity**: Every economy, inbox, club-profile, and reset mutation executes inside a single SQLite transaction (`with self._conn:`).
- **Security & Auth (Opt-In for Public / VPS)**: On LAN/localhost with `admin_token` empty, `/api/*` and `/admin` stay open for convenience. When `server.admin_token` is set in `config.json` (or `PES18_ADMIN_TOKEN` env var), **all `/api/*` and `/admin*` routes require authentication**:
  - **REST API**: send `Authorization: Bearer <token>` or `X-API-Key: <token>` (`401 Unauthorized` JSON when missing/invalid).
  - **Browser `/admin`**: redirects to `/admin/login` and sets an `HttpOnly; SameSite=Lax` HMAC-signed session cookie (`POST /admin/logout_admin` signs out).
  - Optional hardening in `config.json`: `server.admin_localhost_only` (`bool`), `server.http_rate_limit_rpm` (`int`, `429 Too Many Requests`), and `server.max_tcp_connections_per_ip` (`int`). Game & public endpoints (`/`, `/health`, `/ntl/api/GateInfo.php`, `/pes18/*`, `/dlc/*`) always stay accessible.

---

## 1. Accounts & myClub Club Management (Web User Portal)

### `GET /api/accounts`
List all registered PES accounts, base player profiles, and myClub club summaries.

```json
{
  "ok": true,
  "count": 1,
  "accounts": [
    {
      "pid": 2,
      "account_id": 1,
      "username": "steam_7656119...",
      "steam_id": "7656119...",
      "player_name": "Ritmada",
      "favorite_team": 109,
      "intro": "",
      "gp": 28500,
      "pes_point": 6250,
      "rating": 451,
      "team_name": "REAL MADRID",
      "team_name_short": "RMA",
      "base_team_id": 109,
      "base_team_name": "REAL MADRID",
      "progress_status": "PROGRESS_CONTINUE_MYCLUB",
      "myclub_player_count": 25,
      "unclaimed_inbox_count": 1
    }
  ]
}
```

### `GET /api/account?pid=<pid>`
Fetch full overview for a single player (`pid`).

### `POST /api/myclub/club` — Change myClub Club (Logo, Kits, Team Name, Short Tag, Hometown)
Allows a web user portal to **switch a player's myClub Base Club** (`base_team_id` — which immediately changes their emblem & kits in-game), club name (`team_name`), 3-letter scoreboard tag (`team_name_short`), or hometown (`hometown_*`). Only fields provided in the request are modified.

| Field | Type | Required | Description |
|---|---|:-:|---|
| `pid` | `int` | Yes | Player ID |
| `base_team_id` | `int` | No | Official/patch `Team.bin` club ID (lookup via `GET /api/catalog/teams`) |
| `team_name` | `string` | No | myClub display name (max 24 chars) |
| `team_name_short` | `string` | No | 3-char scoreboard abbreviation (e.g. `BAR`, `RMA`, `LIV`) |
| `hometown_nation_id` | `int` | No | Country ID (lookup via `GET /api/catalog/nations`) |
| `hometown_label` | `string` | No | Short region code (max 8 chars, e.g. `ID`) |
| `hometown_name` | `string` | No | City/region label (max 32 chars, e.g. `Jakarta`) |

```bash
curl -X POST http://127.0.0.1/api/myclub/club \
  -H "Content-Type: application/json" \
  -d '{"pid": 2, "base_team_id": 108, "team_name": "FC BARCELONA", "team_name_short": "FCB"}'
```
Response:
```json
{
  "ok": true,
  "club": {
    "pid": 2,
    "team_name": "FC BARCELONA",
    "team_name_short": "FCB",
    "base_team_id": 108,
    "base_team_name": "FC BARCELONA",
    "hometown_nation_id": 0,
    "hometown_label": "",
    "hometown_name": ""
  }
}
```

### `POST /api/account/profile`
Update base PES player profile (`name`, `favorite_team`, `intro`).

| Field | Type | Required | Description |
|---|---|:-:|---|
| `pid` | `int` | Yes | Player ID |
| `name` | `string` | No | Online display name (max 24 chars) |
| `favorite_team` | `int` | No | Favorite `Team.bin` club ID |
| `intro` | `string` | No | Profile greeting/bio (max 120 chars) |

### `POST /api/myclub/currency`
Atomically adjust a player's GP and/or myClub Coins (syncs `myclub_profiles`, `players`, and `myclub_economy_ledger`; rejects negative resulting balances).

| Field | Type | Required | Description |
|---|---|:-:|---|
| `pid` | `int` | Yes | Player ID |
| `delta_gp` | `int` | No | GP change (positive or negative) |
| `delta_coins` | `int` | No | myClub Coins change (positive or negative) |
| `reason` | `string` | No | Audit tag written to `myclub_economy_ledger` |

### `POST /api/myclub/reset`
Reset a player's myClub team back to onboarding (`PROGRESS_CREATE_TEAM`, `0 GP`, preserves myClub Coins). Body: `{"pid": 2}`.

---

## 2. Custom myClub Inbox (`myclub_inbox` → `CMD_GET_MYCLUB_PRESENTLIST`)

### `GET /api/myclub/inbox?pid=<pid>&all=0`
List unclaimed inbox gifts (`all=1` includes already-claimed gifts).

### `POST /api/myclub/inbox/send`
Deliver a custom gift directly to one player's myClub Inbox **or broadcast to all myClub clubs** (`pid: "all"`). Supports **GP**, **myClub Coins**, **Special Agents**, **Top Agents**, **Scouts**, and **Consumable Items**. Appears immediately in-game under **myClub → Inbox** (`present_num` badge updates on next menu refresh); claiming a Special Agent, Top Agent, or Scout atomically adds it to the player's Contract list ready to spin.

| Field | Type | Required | Description |
|---|---|:-:|---|
| `pid` | `int \| "all"` | Yes | Specific `pid`, or `"all"` to broadcast to every myClub club |
| `title` | `string` | Yes | Title column text shown in Inbox (e.g. `Veterans Bonus`, `myClub Starter Kit`) |
| `item_type` | `string` | No | `"GP"`, `"PES_POINT"` (`"COINS"`), `"SPECIAL_AGENT"`, `"TOP_AGENT"`, `"SCOUT"`, or `"ITEM"` |
| `amount` | `int` | Yes | Quantity (GP/Coins amount, or `1+` for Agents/Scouts/Items) |
| `agent_id` | `int` | Opt | For `SPECIAL_AGENT`/`TOP_AGENT`: market agent ID (e.g. `2001`, `2003`, `9001`, `1001..1004`; auto-resolves name, skill & pool) |
| `name` | `string` | Opt | Custom Content column label (e.g. `PES2017-18 Special Agent`) |
| `grade` / `skill` | `int` / `string` | Opt | For `SCOUT`: star grade (`1`–`5`) and skill (`LEAGUE_ENG`, `POSITION_CF`, `NATION_EURO`, etc.) |
| `item_sub_type` | `string` | Opt | For `ITEM`: `EXTEND_PLAYER`, `RECOVERY_ALL`, `TACTICS_TRAINING`, `IMPROVE_MANAGEMENT` |

```bash
# 1. Broadcast 10,000 GP Jump Start Campaign gift to all myClub players
curl -X POST http://127.0.0.1/api/myclub/inbox/send \
  -H "Content-Type: application/json" \
  -d '{"pid": "all", "title": "Jump Start Campaign Bonus", "item_type": "GP", "amount": 10000}'

# 2. Send a Special Agent (e.g. #2001 PES 18 Revived Stars) to player #2's Inbox
curl -X POST http://127.0.0.1/api/myclub/inbox/send \
  -H "Content-Type: application/json" \
  -d '{"pid": 2, "title": "Veterans Bonus", "item_type": "SPECIAL_AGENT", "agent_id": 2001, "name": "PES 18 Special Agent", "amount": 1}'
```

### `POST /api/myclub/inbox/delete`
Remove an inbox entry by `present_id`. Body: `{"present_id": 12}`.

---

## 3. Custom Berita — myClub Ticker, myClub Urgent Popup & Online Information

### A. myClub Event Feed Ticker & Urgent Popup (`myclub_custom_news`)
Controls two live in-game myClub news channels:
- **`kind: "EVENT"`** → scrolling news ticker at the bottom of the myClub main menu (`CMD_GET_MYCLUB_EVENT_FEED`).
- **`kind: "URGENT"`** → full-screen campaign popup modal upon entering myClub (`CMD_GET_URGENT_ANNOUNCEMENT`, e.g. *Jump Start Campaign* modal).

| Endpoint | Method | Body / Params | Description |
|---|---|---|---|
| `/api/myclub/news` | `GET` | `kind=EVENT\|URGENT` (opt), `all=1` (opt) | List custom myClub news/popups |
| `/api/myclub/news/create` | `POST` | `kind`, `title`, `body`, `category` (opt), `begin_date` (opt), `end_date` (opt), `enabled` (opt) | Create ticker item or urgent popup |
| `/api/myclub/news/update` | `POST` | `announce_id` + any fields to update | Edit text, dates, or toggle `enabled: 0\|1` |
| `/api/myclub/news/delete` | `POST` | `announce_id` | Delete item |

```bash
# Create a full-screen myClub campaign popup modal
curl -X POST http://127.0.0.1/api/myclub/news/create \
  -H "Content-Type: application/json" \
  -d '{
    "kind": "URGENT",
    "category": "CAMPAIGN",
    "title": "Jump Start Campaign for myClub!",
    "body": "Log in every day this week to receive daily GP & myClub Coins in your Inbox!",
    "enabled": 1
  }'
```

### B. Online Information (Main Menu News & Privacy Policy / EULA)
Controls the **Online Information** feed (`CMD_GET_INFO` / `/XME998-E1/info/`) shown on PES 2018's main online menu:

| Endpoint | Method | Body / Params | Description |
|---|---|---|---|
| `/api/info` | `GET` | — | List all Online Information articles + current EULA/Privacy Policy text |
| `/api/info/create` | `POST` | `title`, `body_text`, `footer_text` (opt), `announce_type` (opt), `link_url` (opt), `enabled` (opt) | Create custom Online Information article |
| `/api/info/delete` | `POST` | `announce_id` | Delete article |

---

## 4. CPK Catalog & myClub Special Agents

| Endpoint | Method | Query Params | Description |
|---|---|---|---|
| `/api/catalog/status` | `GET` | — | Active CPK source (`Custom Patch CPK` / `Official PES 2018 CPK`), `regular_count`, `legend_count`, `club_count`, `coach_count`, `rarity_counts` |
| `/api/catalog/teams` | `GET` | `q`, `limit` (1–200) | Search all clubs from active CPK (use to populate the **Change Club** picker on web) |
| `/api/catalog/nations` | `GET` | `q`, `limit` (1–300) | Search all nations from active CPK |
| `/api/catalog/players` | `GET` | `q`, `rarity` (0–4), `team_id`, `pos`, `limit` (1–100) | Search players (returns `id`, `name`, `ovr`, `rarity`, `pos`, `team_id`, `team_name`, `is_legend`) |
| `/api/myclub/agents` | `GET` | — | List all configured Special Agents with live `pool_total`, `rarity_counts`, and `rarity_pcts` |
| `/admin/myclub/preview` | `GET` | `pos_filter`, `min_rarity`, `max_rarity`, `league_filter`, `team_ids`, `nation_id`, `player_ids` | Live pool preview & ball odds for building Special Agents |

---

## 5. Browser / Frontend `fetch()` Example (Change myClub Club)

```javascript
// 1. Search clubs from active CPK
const clubs = await fetch('/api/catalog/teams?q=madrid').then(r => r.json());

// 2. Switch user #2's myClub club to Real Madrid (base_team_id = 109)
const res = await fetch('/api/myclub/club', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    pid: 2,
    base_team_id: clubs.items[0].id,
    team_name: 'REAL MADRID',
    team_name_short: 'RMA',
  }),
}).then(r => r.json());
```

---

## 6. LiveUpdate Weekly Condition Ratings (`PlayerWeekly.bin` & `TeamWeekly.bin` A–E Form)

Binary-verified (`PES2018.exe` `sub_1412984F0` / `sub_1412AFBB0`): condition ratings `A=4`, `B=3`, `C=2`, `D=1`, `E=0` are packed into WESYS-compressed `PlayerWeekly.bin` (12 B/record, max `19,200`) and `TeamWeekly.bin` (8 B/record, max `600`) inside a `Sorted=1` `LIVE00000000.cpk`.

- `GET /api/liveupdate/forms` — Return counts (`A`–`E`), configured players, and clubs.
- `POST /api/liveupdate/forms/set` — Set a single player (`{"player_id": 7511, "condition": "A"}`) or whole club (`{"team_id": 109, "condition": "B", "include_players": true}`).
- `POST /api/liveupdate/forms/simulate` — Auto-generate a realistic Konami-style weekly A–E distribution across top OVR catalog players (`{"limit": 200, "seed": 42}`).
- `POST /api/liveupdate/forms/clear` — Clear all configured weekly condition ratings.
- `POST /api/liveupdate/forms/publish` — Build & register a new `LIVE00000000.cpk` (optional `{"version": 105}`, otherwise auto-increments `dlc_version + 1`). PES 2018 automatically downloads it on next login / Apply Live Update.
