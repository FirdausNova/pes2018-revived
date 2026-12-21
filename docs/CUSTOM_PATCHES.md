# Custom Patch & Database Rules — PES 2018 Revived

`pes18_revived` is **100% patch-agnostic**: it does not bundle any copyrighted game files and does **not** hardcode any specific third-party patch (works identically with vanilla Data Pack 4.00 or any custom CPK patch such as SmokePatch, PTE Patch, VirtuaRED, EvoWeb, or self-authored CPK packs).

This document explains the **native `PES2018.exe` (PC x64 Patch 1.05.00 / Data Pack 4.00) engine rules** that govern custom patches, how the server automatically adapts to whatever CPK database you install, and what rules you must follow so online P2P matches and myClub stay in sync.

---

## 1. How `PES2018.exe` Loads CPK Patches (`download/DpFileList.bin`)

`PES2018.exe` mounts game data in a strict overlay stack:

1. **Base game CPKs** (`Data/dt10_x64.cpk` .. `dt44_all.cpk`) — lowest priority.
2. **Official Data Packs** (`download/dt80_100E_x64.cpk` .. `dt80_400E_x64.cpk`) — registered at the top of `download/DpFileList.bin` (`dp_ver = 100..400`, `exe_ver = 10200..10500`).
3. **Custom Patch CPKs** — appended after the official Data Packs in `download/DpFileList.bin`.
4. **LiveUpdate (`LIVE00000000`)** — downloaded from the server's HTTP `/dlc/` endpoint and overlaid on top of `common/etc/pesdb/` when active.

### Binary `DpFileList.bin` Rules
- Fixed size: **`3,080` bytes** (`8`-byte header `<II` = `(version, count)` + up to `64` × `48`-byte slots: `<II` `(dp_ver, exe_ver)`, `36`-byte ASCII filename, `<I` `enabled`).
- **Last enabled entry wins**: if two CPKs both contain `common/etc/pesdb/Player.bin`, `PES2018.exe` uses the one appearing **later** in `DpFileList.bin`.
- **Never remove official `dt80_*` slots** above your custom CPKs unless your patch explicitly replaces all DP4 assets; keep `PES2018.exe` at Patch **1.05.00** (Data Pack **4.00**).

### How `pes18_server` Auto-Discovers Your Patch
- On startup (and whenever you click **Rescan Local CPK** in `/admin`), [cpk_scanner.py](../pes18_server/myclub_store/cpk_scanner.py) reads `download/DpFileList.bin` from `PES18_GAME_DIR` (or `pes_game_dir` in `config.json`) in **reverse order** (highest priority first) and selects the first enabled CPK containing `common/etc/pesdb/player.bin`.
- If `DpFileList.bin` is absent, it falls back cleanly to `download/dt80_400E_x64.cpk` → `Data/dt10_x64.cpk` → built-in 87-player numeric DP4 fallback (for headless/CI servers without a local PES install).

---

## 2. Binary `common/etc/pesdb/*.bin` Engine Rules (`PES2018.exe` Verified)

All database `.bin` files inside PES 2018 CPKs are either raw binary tables or zlib-compressed with a 16-byte `...WESYS` header. Any custom patch you use must preserve these native PES 2018 structures:

| File | Record Size | `PES2018.exe` Rule & Server Behavior |
|---|---:|---|
| `Player.bin` | `192` bytes | Bitfield-packed abilities (`sub_141273490`) & OVR formula (`sub_141B1AC30`). Server computes exact Lv. 30 OVR from your active CPK so roulette ball tiers (`White <70`, `Bronze 70–74`, `Silver 75–79`, `Gold 80–84`, `Black 85+`) match `PES2018.exe` to the exact integer. |
| `Team.bin` | `1,400` bytes | Club ID at offset `8` (`<I`), English name at `24..94`, and **team classification nibble** `(uint32_at_20 >> 8) & 0xF`: **`2` = Classic / Legend teams**, **`10` = Master League Default teams**. |
| `PlayerAssignment.bin` | `16` bytes | `<4I` `(_, player_id, team_id, _)`. Links each player to their club (`team_id >= 100`) and national team (`1..99`). |
| `CompetitionEntry.bin` | `12` bytes | `<I4H` `(team_id, ..., competition_id)`. Maps clubs into domestic leagues (`15=ENG`, `16=ITA`, `17=SPA`, `18=FRA`, `19=NET`, `20=POR`, `21=BRA`, `22=ARG`, `23=CHL`, `11/12=Other Europe`) used by myClub Scouts. |
| `SpecialPlayerAssignment.bin` | `8` bytes | `<IHH` `(player_id, slot, kind)`. **`kind == 5` (`EXTRA`)** marks official myClub Legends; **`kind 1..4`** are Master League Youth (`ML_NEWFACE_*`); **`kind == 6`** are `MONTAGE_PRESET` (`FACE EDIT 01..18`). |
| `PlayerDeleteList.bin` | `4` bytes | `<I` `player_id`. Retired/deleted player IDs excluded from recruitment pools. |
| `Coach.bin` | `108` bytes | `<I` `coach_id` at offset `0`, English name at `62..108`. **Rule**: any `coach_id` not present in the active CPK's `Coach.bin` renders as an **invisible silhouette with blank name** in `Hire New Managers`. The server automatically filters market coaches against the active CPK's `Coach.bin` IDs. |
| `TacticsFormation.bin` | variable | `Coach.bin` managers use `formation_data=""` so `PES2018.exe` loads their real tactics locally; custom/starter managers (`CMD_GET_MYCLUB_SPECIAL_COACH_DATA_LIST`) require exact 1056-byte Base64 `formation_data` (two 396-byte Offensive/Defensive halves). |

### Automatic Legend & Dummy Filtering (Any Patch)
When scanning your active CPK, the server separates players using PES 2018's own binary metadata — no patch-specific lists needed:
- **Legends (`is_legend = True`)**: any player assigned to a `Team.bin` Classic team (`ttype == 2`), listed in `SpecialPlayerAssignment.bin` (`kind == 5`), in the 42 numeric DP4 Legend IDs, or carrying a `★` name prefix.
  - **Excluded** from all Scouts, Top Agents, Welcome Special Agent, and regular Special Agents (matching Konami PES 2018 rules).
  - **Available** in `/admin` Special Agent Editor via the **`Legends / Classics`** (`LEAGUE_LEGENDS`) filter or manual Box Draw selection.
- **Non-Recruitable Dummies (excluded completely)**: `ML_NEWFACE_*` (`kind 1..4`), `MONTAGE_PRESET` (`FACE EDIT 01..18`, `kind == 6`), Master League Default squads (`ttype == 10`), `PES UNITED` / `WE UNITED` (`team_id 199, 200`), starter clone range (`55249..55271`), and `PlayerDeleteList.bin`.

---

## 3. Multiplayer & P2P Sync Rules (Critical)

### Rule 1 — Identical Database CPKs Required for Online Matches
PES 2018 uses deterministic lockstep P2P simulation for 1v1 matches (`Quick Match`, `Friendly Match Lobby`, `Online Divisions`, `Online Competition`, `PES League`, `myClub Divisions`).
- **Every client in a match MUST have the exact same database CPKs** (`Player.bin`, `Team.bin`, `PlayerAssignment.bin`, `Coach.bin`, `Tactics*.bin`, `Competition*.bin`).
- If Player 1 has a custom database patch and Player 2 runs vanilla DP4 (or a different patch version), stats/rosters diverge and the match will **desync or disconnect immediately**.

### Rule 2 — Cosmetic CPKs Are Client-Local & Safe to Customize
Purely visual/audio CPKs **do not affect P2P determinism** and can be kept, swapped, or stripped independently:
- Safe to remove or customize per PC: **scoreboards**, **menu/World Cup themes**, **adboards**, **stadiums/turfs**, **commentary/chants**, **boots/gloves/balls** (unless referenced by modified `Boots.bin`/`Ball.bin` IDs).
- Keeping kits, emblems, and minifaces aligned across both PCs is recommended so team badges and uniforms look right for both players, though minor texture differences do not cause gameplay desync.

### Rule 3 — LiveUpdate (`LIVE00000000`) Must Match Your Active Patch
- When a client clicks **Apply Live Update** (or during login LiveUpdate check), `PES2018.exe` loads `LIVE00000000` on top of your CPK database.
- If you host a custom patch, generate `dlc/LIVE00000000` from your active CPK database using [tools/build_liveupdate_cpk.py](../tools/build_liveupdate_cpk.py) so LiveUpdate never reverts your custom patch back to vanilla DP4 rosters or generic team names.

### Rule 4 — Never Redistribute Copyrighted Patch/Game Files in Git
- Never commit `.cpk`, `.bin` game databases, `LIVE00000000`, or extracted textures/faces into this repository. Distribute custom patches externally or over LAN/HTTP using `tools/install_patch.py`.

---

## 4. Installing, Syncing & Verifying Any Custom Patch

### A. Point the Server to Your Local PES 2018 Install
Set the environment variable (or `pes_game_dir` in `config.json`) before starting `run_server.py`:
```powershell
$env:PES18_GAME_DIR = "D:\Games\Pro Evolution Soccer 2018"
python run_server.py
```
On startup, check the log line:
```text
Loaded <N> players (<R> regular, <L> legends), <C> clubs, <K> nations, <M> coaches from <your_db.cpk>
```
If you swap CPKs while the server is running, click **Rescan Local CPK** in `/admin` (no restart needed).

### B. Sync the Same Patch Cleanly Across Player PCs (`tools/install_patch.py`)
```powershell
# Local folder sync (backs up original DpFileList.bin automatically)
python tools/install_patch.py install --target "D:\PES2018-Player2" --from-dir "E:\Pro Evolution Soccer 2018\download"

# Or build a manifest & sync over LAN/HTTP
python tools/install_patch.py make-manifest --download-dir "E:\Pro Evolution Soccer 2018\download" --out dlc/patch_manifest.json
python tools/install_patch.py install --target "D:\PES2018-Player2" --from-server "http://<server-ip>/dlc"

# Roll back cleanly to vanilla DP4
python tools/install_patch.py uninstall --target "D:\PES2018-Player2"
```

### C. Quick Verification Checklist for Any New Custom Patch
1. **Server Startup Log**: Confirm `<your_db.cpk>` was auto-detected via `DpFileList.bin` with reasonable `regular` and `legends` counts.
2. **myClub Scouts**: Open **Contract → Scouts → Available Players** and confirm **no Legends** and **no `FACE EDIT`** dummy rows appear, and ball colors match player OVRs.
3. **myClub Managers**: Open **Contract → Hire New Managers** and confirm **every manager row has a valid name & portrait** (no blank silhouettes).
4. **LiveUpdate**: Confirm login does not loop on *"Live Update Downloading"* and team names/rosters stay intact after *Apply Live Update*.
5. **2-Client P2P Test**: Play one match between two PCs on the same patch to confirm kickoff + goal + full-time complete with zero desync.
