<div align="center">
  <img src="docs/assets/a-sprint.svg" width="88" alt="">
  <h1>PES 2018 Revived</h1>
  <p>Host your own <strong>Pro Evolution Soccer 2018</strong> server for PC.<br>
  Play a quick 1v1, run a cup, or bring 22 players together for Team Play.</p>
  <p>
    <a href="#quick-start"><strong>Quick start</strong></a> &nbsp; · &nbsp;
    <a href="#online-modes">Online modes</a> &nbsp; · &nbsp;
    <a href="GUIDE.md">LAN &amp; VPS setup</a> &nbsp; · &nbsp;
    <a href="docs/API.md">API reference</a>
  </p>
  <img src="docs/assets/live_gameplay.jpg" width="100%" alt="Two players in a live PES 2018 online match hosted on Revived">
</div>

## Quick start

For a first match on one PC, use your own copy of **PES 2018 PC x64** with **Patch 1.05.00** and **Data Pack 4.00**. The server runs on Windows, Linux, or macOS with **Python 3.10+** and its standard library.

### 1. Start the server

```sh
git clone https://github.com/FirdausNova/pes2018-revived.git
cd pes2018-revived
cp config.example.json config.json
python -u run_server.py --http-port 80
```

If you downloaded the ZIP, open a terminal in the extracted folder, copy `config.example.json` to `config.json` (optional — the server uses built-in defaults if `config.json` is absent), and run the last command. Use `python3` if that's how your system runs Python.

> [!IMPORTANT]
> The game connects on HTTP port **80**. The sample `config.example.json` uses **8080**, so the command above overrides it for this run. If port 80 is busy or requires elevated privileges, see the [setup guide](GUIDE.md).

Keep the terminal open and visit the [Player Portal](http://127.0.0.1/) on the server PC. If it loads, the HTTP service is running.

### 2. Connect the game

Open the system `hosts` file with administrator privileges. On Windows, use `C:\Windows\System32\drivers\etc\hosts`. On Linux with Wine, use `/etc/hosts`.

Append the following lines, replacing each `<SERVER_IP>` with `127.0.0.1` for a **single-PC setup** or the server’s LAN address for **LAN play**. Save the file, then launch PES 2018.

```text
<SERVER_IP> pes18-pc-gate.cs.konami.net
<SERVER_IP> pes18-pc-stun.cs.konami.net
<SERVER_IP> ntl.service.konami.net
<SERVER_IP> ntljp.service.konami.net
<SERVER_IP> ntleu.service.konami.net
<SERVER_IP> ntlus.service.konami.net
<SERVER_IP> info.service.konami.net
<SERVER_IP> pes18-trial.cs.konami.net
```

To undo the redirect, remove the eight lines you added.

### 3. Invite players over LAN

Copy `config.example.json` to `config.json` (ignored by git so your local settings stay private), set `server.public_host` in `config.json` to the server's LAN address (for example, `192.168.1.20`), and restart the server. On **each player's PC**, replace `<SERVER_IP>` in the eight entries above with that same address. The server uses it to tell players where to fetch banners and connect to GameRelay.

PES 2018 automatically skips **Select server** when only one lobby matches the requested mode. Keep at least two `FREE` lobbies with distinct `lobby_id` values in `config.json` so Friendly Match players can compare player counts and capacity before joining. Set each lobby’s limit with `player_num_max`. The separate **Select lobby** screen is also skipped when the server offers only one block.

Allow **TCP 80** (HTTP), **TCP 10000** (game gateway), **UDP 3478** (STUN), and **UDP 15000** (GameRelay) through the server firewall for your LAN. See the [full guide](GUIDE.md) for firewall rules, public hosting, and troubleshooting.

## Online modes

All eight modes are live. See the [milestone log](docs/MILESTONES.md) for implementation details and the [issue tracker](docs/ISSUES.md) for known problems and fixes.

| Mode | What you can do |
| --- | --- |
| **Friendly Match Lobby** | Create a room, chat, save game plans, and play 1v1 with Elo ratings and match history. |
| **Quick Match** | Find a 1v1 opponent automatically and carry your Elo rating into the next match. |
| **Online Divisions** | Climb from D12 to D1 in 10-match seasons with 478 teams and live leaderboards. |
| **Online Competition** | Run custom cups with qualifiers, a top-16 knockout bracket, and your own banners and logos. |
| **PES LEAGUE** | Compete in 1v1 events with balanced player stats and persistent standings. |
| **Online Co-op** | Play Casual, Clan, or myClub Co-op and track clan rankings. |
| **myClub** | Recruit through agents and auctions, build squads, and enter cups and divisions online or solo. |
| **Team Play Lobby** | Fill up to 22 slots for 11v11, choose captains, coordinate in team chat, and earn position ratings. |

<details>
<summary>How multiplayer connections and accounts work</summary>

Friendly and Quick Match use peer-to-peer connections. Co-op and Team Play use the server's UDP GameRelay.

When two game windows start on the same PC, the server uses a five-second queue window for the account-to-menu handoff. Remote LAN clients sharing a SteamID get separate account slots and player IDs.

</details>

## Server tools

These links use the single-PC setup on port 80.

| Tool | Use it to |
| --- | --- |
| [Player Portal](http://127.0.0.1/) · [Downloads](http://127.0.0.1/downloads) | Browse published patches and follow the installation instructions. |
| [Admin panel](http://127.0.0.1/admin) | Manage sessions, edit myClub agents and clubs, publish news, configure cups, and upload LiveUpdates. |
| [JSON API](docs/API.md) | Connect a web portal to accounts, inboxes, news, and the myClub catalog. |

<details>
<summary>Custom patches and LiveUpdate</summary>

- **Local game database** — Add `--pes-dir "C:\Games\PES 2018"` to the launch command or set `PES18_GAME_DIR`. The server reads `DpFileList.bin` to discover the active CPKs.
- **In-game updates** — Build a delta package (`LIVE00000000.cpk`) with [build_liveupdate_cpk.py](tools/build_liveupdate_cpk.py) and upload it through the admin panel.
- **Optional patch packs** — Put packs in the server's Git-ignored `dlc/` directory and publish a manifest with `python tools/install_patch.py make-manifest`. Players can follow the portal instructions to sync files with [install_patch.py](tools/install_patch.py). The installer backs up `DpFileList.bin` automatically.

See [Custom patches](docs/CUSTOM_PATCHES.md) for load order and multiplayer compatibility.

</details>

## Companion apps

- [PES 2018 Revived Launcher](https://github.com/FirdausNova/pes2018-revived-launcher) — Windows launcher for connecting to the server, syncing patch packs, and browsing live community feeds.
- [PES 2018 Revived Web](https://github.com/FirdausNova/pes2018-revived-web) — Web portal for player accounts, stats, rankings, and match history.

## Development

Start with the [contributing guide](docs/CONTRIBUTING.md). Run the same checks as CI from the repository root.

```sh
python -m compileall -q pes18_server run_server.py tests tools
python -m unittest discover -s tests -v
python tools\check_sizes.py --strict
```

- [Architecture](docs/ARCHITECTURE.md) covers the modules, request flow, and test strategy.
- [Protocol](docs/PROTOCOL.md) documents the game client's network messages and reverse-engineering notes.
- [myClub rules](docs/MYCLUB_RULES.md) cover the economy, rewards, and post-match progression.
- [Maintainability](docs/MAINTAINABILITY.md) covers size limits and refactoring guidelines.

## License

The server code is available under the [MIT License](LICENSE). PES 2018 Revived is an unofficial fan project for preservation and education. It has no affiliation with or endorsement from Konami Digital Entertainment. The repository includes no game binaries or CPK packs.
