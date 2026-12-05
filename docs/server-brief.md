# Music Sync, server edition: build brief for Claude Code

Written 23 Nov 2026 from the Music Sync 0.5.9 code and its spec, and from the user's requests in the chat that planned this. Give this whole file to Claude Code. It describes what exists, what to build, every feature the new version must keep, and how to work with the user.

---

## 0. How to use this brief (for Claude Code)

- **Read all of it before writing code.** Then read the existing app's code in `~/src/music-sync` (Music Sync 0.5.9) and its spec `~/src/music-sync/docs/music-sync-app-spec.md`. They hold the full history of every decision.
- **The existing code is the reference for behaviour.** Section 11 lists every feature, but when a detail here is thin or seems to disagree with the code, do what the 0.5.9 code does, unless this brief says that behaviour changes. If you're still unsure, ask the user.
- **Reuse the engine; don't rewrite it.** The sync engine (`musicsync/*.py`, about 11,000 lines of Python) is tested against real iPods and players. Move it to the server and change how it reaches the player's files (section 6.3). Don't reimplement it in another language.
- **Work in the phases in section 15.** Each phase ends with something the user can test on real hardware. Stop at the end of each phase, tell the user what to test, and wait.
- **Ask before decisions that are the user's:** names, URLs, dataset paths, anything that changes what they'll see or how they'll work. Section 15 lists the ones known now. Don't ask about things you can decide from this brief, the code or sensible defaults.
- **Keep the docs current.** Add a section to `docs/music-sync-app-spec.md` for each change, as has been done since 0.1.0 (what the user asked, in their words; what was built; how it was tested). Keep a release-notes list (today it's the `<releases>` in the Flatpak metainfo).

---

## 1. The user and how to work with them

- **Harry, in Ireland.** Uses Irish/British spelling (favourites, colour), and the app's text does too.
- **Computers:**
  - A laptop dual-booting **CachyOS** (Arch-based, KDE Plasma, **fish** shell) and **Windows 11**.
  - A **TrueNAS SCALE** server.
  - Possibly a Steam Deck later.
- **Clean, supported solutions only.** No janky or hacky workarounds. The user would rather skip a feature than bodge it. If the only way to do something is a hack, say so and leave it out.
- **Music in the library is only ever read.** Nothing Music Sync does may write to the music library or the NAS share.
- **Secrets are never in code or in the repo.** The Jellyfin API key, NAS password, tokens and Cloudflare service-token secrets live in private files (mode 600) or the OS's secret store, and are entered by the user in the app.
- **The user runs anything that needs sudo or admin rights themselves.** Never handle their passwords. Give commands for them to run.
- **Commands for the user must work in fish:** no heredocs, no `$(...)` (fish uses `(...)`), no `export VAR=` (use `set -x VAR`). Put them in the final message of a turn, in a code block.
- **Don't work around blocks.** If a site, download or action is refused (proxy, permissions, classifier), don't retry it another way. Tell the user.
- **The app isn't shared publicly yet.** Don't publish anything: no public repos, packages or pushes, unless the user asks. Don't put the user's email anywhere.
- **The app's text is plain words.** Short and specific, saying what happened and what to do: "The iPod went away before the sync could finish (its drive stopped responding, or it was unplugged), so Apple's database wasn't saved: the tracks written this time are added at the next sync." Match the tone of the existing app's messages; reuse its wording where the meaning is the same.
- **When reporting back:** say what changed, what was tested and how, and what the user needs to do. Be honest about what hasn't been tested on real hardware.

---

## 2. What exists today

**Music Sync 0.5.9:** a KDE desktop app (Kirigami/QML front end, PySide6) with a Python sync engine and a command line. It's installed as a Flatpak (`com.ballycon.MusicSync`) built from `~/src/music-sync` with `packaging/flatpak/build.sh`. GPL-3.0-or-later, copyright "2026 Ballycon".

**What it does:** it syncs a music library (a local folder, or a NAS share it reads itself over SMB) to any number of portable players:
- plain USB/SD players,
- Rockbox players,
- iPods with Apple's firmware (through libgpod), including the iPod classic, whose database must be signed,
- iPods running RockWheel.

On top of the music it handles conversions, cover art, playlists from Jellyfin, plays and favourites both ways with Jellyfin, podcasts, skip lists with suggestions, a room check, iPod database back-ups, iPod checks, and plug-in auto-sync from a tray icon.

**Code layout (`musicsync/`):**

| Module | What it does |
|---|---|
| `engine.py` | the plan for plain players, finishing, playlists, plays, last-sync records, new music |
| `ipodsync.py` | Apple's layout, through `gpod.py` (libgpod via ctypes) |
| `runner.py` | parallel conversions and a single ordered writer |
| `run.py` | a sync from start to end, emitting events |
| `room.py` | the room check |
| `media.py` | ffprobe and ffmpeg command lines |
| `mp3info.py` | gapless details and lyrics frames |
| `plays.py` | plays and favourites |
| `podcasts.py` | podcasts |
| `skiplist.py` | skip lists |
| `suggest.py` | skip-list suggestions |
| `genres.py` | one genre per track on the iPod |
| `backups.py` | iPod database back-ups and restore |
| `ipodcheck.py` | Check iPod |
| `jellyfin.py` | talking to Jellyfin |
| `library.py` | the library: `Folder` or `Share` (SMB via smbprotocol) |
| `devices.py` | finding players |
| `system.py` | the platform layer: drives, UDisks over D-Bus, mounting, ejecting, sysfs, write figures, autostart |
| `settings.py` | the computer's settings |
| `profile.py` | player profiles and presets |
| `transfer.py` | settings export and import |
| `names.py` | names and sorting |
| `paths.py` | where files live |
| `context.py` | the shared state of a sync |
| `cli.py` | the command line |
| `app/` | the KDE front end: `backend.py` plus `qml/*.qml` pages |

**How a sync runs today:** each sync is its own process (`music-sync sync PLAYER --events`), which streams JSON-line events to the app and reads control words on stdin: `stop`, `hangup`, `fit`, `nofit`.

**The user's players:**
- **iPod classic 7th gen** (model MC297, black, 160 GB model; FireWire ID `000A270021155177`; USB `05ac:1261`). Now has an iFlash with a 512 GB card, restored by iTunes on Windows (FAT32). Runs Apple's firmware 2.0.4, with Rockbox 4.0 (the "iPod Classic (6th gen)" build) also installed. Holds the whole library: about 15,600 tracks, about 130 GB as MP3 V0 with 320 px art. Daily player.
- **iPod video 5.5G** (USB `05ac:1209`, model xA448). Has a dying 80 GB Toshiba hard drive that drops out at the end of syncs. Runs **RockWheel** (a Rockbox build that plays from Apple's iTunesDB; see 11.10). A generic SD flash board with a 128 or 256 GB card is due to go in.
- **Snowsky Echo Nano:** a plain-folder player and the user's sleep player. Title-only file names, albums written whole in track order, no art, MP3 V0, playlists `.m3u` in `!Playlists`, a limit of 8,192 tracks.

**Unreleased changes made after 0.5.9 and lost before they were built:** these are now requirements, listed in 11.22.

---

## 3. What to build

**One app, on the server.** Everything that processes music runs in one container on the TrueNAS SCALE server:
- reading the library, conversions, Apple's database and cover art, signing,
- plans, skip lists, suggestions, podcasts, plays and Jellyfin,
- records, back-ups and checks.

Its interface is a **web app** served by that container, used from any browser (laptop on Linux or Windows, phone).

**A tiny connector on each PC.** The only per-OS part is a small program on each computer the players get plugged into: **Windows 11** and **Arch Linux / CachyOS**. It:
- notices players being plugged in,
- reads their identity (including USB details),
- does the file operations the server asks for on that player's drive, and nothing else,
- ejects the player,
- shows a tray icon and desktop notifications,
- keeps the PC awake during a sync.

It holds no sync logic.

**Why:** the user wants it to work on Windows without keeping two versions of the app. libgpod, ffmpeg and the engine are Linux-friendly and stay on the server, so the Windows part is only the connector. Other benefits:
- Conversions run on the server's CPU.
- No SMB share is needed: the library is mounted read-only into the container.
- Syncs can start from the phone.

**One version, not two:**
- The KDE app (0.5.x) gets fixes only from now on, and is retired once the server version does everything it does.
- During the change-over, the server keeps writing the on-player records in the same formats (section 12), so a player can still be synced by the KDE app if something goes wrong.

```
 Browser (any PC / phone) ──HTTPS + WebSocket──┐
                                               ▼
                         Nginx Proxy Manager (TLS) ◄── Cloudflare Tunnel + Access (from outside)
                                               ▼
                   ┌────────── TrueNAS SCALE: music-sync container ──────────┐
                   │ web app + API + WebSocket hub                             │
                   │ sync engine (Python, from 0.5.9) + libgpod + ffmpeg/LAME │
                   │ per-player workers (one process per sync)                │
                   │ shadow copies of iPod databases, conversion cache        │
                   │ /music (library, read-only)   /data   /cache             │
                   └───────────────▲───────────────────────────────────────────┘
                                   │ outbound WSS (control) + HTTPS (data), from the PC
                 Connector (Windows 11 / CachyOS) ── USB ── iPod / Echo Nano / SD card
```

---

## 4. The environment

- **Server: TrueNAS SCALE** at `10.0.0.3`. A Ryzen 5 5600X (12 threads), 64 GB RAM, in a Fractal Define R6. Apps run as Docker containers through TrueNAS's Apps system: use a **Custom App** defined in YAML (docker compose), not anything installed on the host. TrueNAS discourages changes to the host OS, so don't plan any.
  - **Pools:** "Main" is 6× 3 TB SAS HDDs in RAIDZ1 (with SSD metadata, dedup and L2ARC vdevs). "SSD" is 4× 1 TB SATA SSDs in RAIDZ1.
  - **The music library** is the `userShares/Music` dataset on the SSD pool, probably mounted at `/mnt/SSD/userShares/Music`. Confirm the exact host path with the user. Mount it **read-only** into the container. Library layout: `Artist/Album (Year)/NN - Title.ext`, with `.lrc` lyrics files next to tracks (made by a scheduled task every 24 h).
  - **Jellyfin** runs on the same box as a TrueNAS app at `http://10.0.0.3:30013`, with user `harry42203`. Its Audio Normalization task is on. Jellyfin sees the same library at its own path inside its container, and the existing `jellyfin.map_path` matches those paths by folder pairs.
  - TrueNAS apps commonly run as the `apps` user (UID/GID 568). The container must be able to read the library, so check the dataset's ACL with the user rather than running as root.
  - Other apps already on the box include Tdarr (node "Ares"), Dispatcharr, Immich's machine-learning container, the NEXUS web console and a Home Assistant VM. Music Sync must coexist politely with them (section 6.6).
- **Network:**
  - Home LAN `10.0.0.0/24`.
  - **Pi-hole** at `10.0.0.2` is the local DNS.
  - **Nginx Proxy Manager (NPM)** runs on a Raspberry Pi ("muininn") at `10.0.0.21`. It terminates TLS for internal services, and public ones come through a **Cloudflare Tunnel** (cloudflared) in front of NPM.
  - The router is an ASUS RT-BE92U (Asuswrt-Merlin) and is also the **WireGuard** server. The phone is always on WireGuard when away from home.
  - The user's domains include `ballycon.com`. `musicsync.ballycon.com` was earlier planned for downloads; ask which hostname to use for the web app.
- **Access plan (user):**
  - Local DNS, NPM, and possibly **Cloudflare Zero Trust** (Access) for the server and web UI.
  - **Split-horizon DNS:** on the home network, Pi-hole resolves the hostname straight to NPM, bypassing Cloudflare. From outside it goes through the Cloudflare Tunnel. Section 10 covers what this means for the design.
- **PCs:**
  - The laptop: CachyOS (KDE Plasma 6, fish) and Windows 11 on the same machine.
  - iPods connect over USB as mass storage, both under Apple's firmware disk mode and under Rockbox's USB mode, with the same USB IDs either way.
  - The Echo Nano and SD cards are plain USB storage.

---

## 5. Requirements that apply to everything

1. **Feature parity:** every feature in section 11 works in the new version before the KDE app is retired.
2. **Fast and lightweight** (user):
   - Fast to set up: one Custom App YAML on TrueNAS, one small installer or package per PC, a guided first-run in the web app.
   - Fast in use, and light on the server and the PCs (budgets in 14.4).
   - No polling where events exist.
3. **The web UI is modern, clean, intuitive and accessible** (user). Section 9 has the details: WCAG 2.2 AA, full keyboard use, screen readers, light/dark, phone-friendly.
4. **The library is read-only, always.** It's mounted `:ro`, and the code never opens library files for writing.
5. **Player safety:**
   - Nothing on a player is changed by a preview or a check.
   - Writes are ordered so a sync cut off at any point leaves the player usable and the next sync puts it right. Apple's database is saved after the music, and Music Sync's record of the database is saved with it.
   - The player's existing on-device records are respected and kept in the same formats (section 12).
6. **Security:**
   - The web app requires sign-in (passkeys; see 10.3).
   - Connectors use revocable tokens.
   - The connector only touches drives it has recognised as players or offered for setup, and only inside them.
   - Secrets are kept in mode-600 files in `/data` or the OS's secret store.
   - No secret is ever logged or sent to the browser.
7. **Clean and supported only.** No privileged container, no host changes on TrueNAS, no raw-device hacks on PCs, no reliance on undocumented behaviour where a documented one exists.
8. **Resilient:**
   - Network drops, drives dropping out (as the 80 GB does), PCs sleeping and browser tabs closing must never corrupt a player.
   - A sync carries on server-side if the browser closes. If the connector or the drive goes away, the sync stops cleanly as in 0.5.9: what was written and is still there is kept, and the rest comes at the next sync.

---

## 6. Server design

### 6.1 Technology

- **Python 3.13.** Keep the engine's modules and style (ruff config in `pyproject.toml`). Use a small async web framework (Starlette or FastAPI on uvicorn) for the API, the WebSocket hub and static files.
- **Base image:** Debian slim (e.g. `python:3.13-slim` on trixie) with Debian's `ffmpeg`, which includes libmp3lame, and Debian's **libgpod** (0.8.3, built with gdk-pixbuf so artwork works), plus libplist. Using distro packages keeps the image simple. Pin the versions, and check at start-up that ffmpeg has libmp3lame and that libgpod loads, naming anything missing.
- **No SMB client is needed for the user's setup:** the library is a mounted folder. Keep `library.Share` (SMB) working anyway, since the app is meant to stay universal for other people's setups. It's already written and tested.
- **Server-only state** (connectors, sessions, passkeys, job history): use SQLite in `/data`, in WAL mode. Keep the engine's existing JSON and cfg records as they are, now living in `/data` instead of `~/.config`, `~/.local/share` and `~/.cache`. Don't redesign formats that work.

### 6.2 Processes and jobs

- **Each sync, preview, check, restore and Redo Cover Art runs in its own worker process,** as today, so a failure can't take the server down.
  - The worker emits the same events as today's `--events` JSON lines: `plan`, `progress`, `wontfit`, `summary` and the rest. It accepts `stop`, `hangup`, `fit` and `nofit`.
  - The server relays events to subscribed browsers and to the connector of that player.
- **One sync per player at a time** (the per-player lock, as today). Several players can sync at once, on the same PC or on different PCs.
- **Conversions share one pool across all running syncs:** the "Conversions at once" setting. On the server, default to about half the threads (6 on the 5600X) instead of one per thread.
  - Run conversions at low CPU and IO priority (`nice` 10, `ionice` idle or best-effort 7) so Jellyfin streaming and other apps aren't disturbed.
- **Jobs survive the browser closing.** They don't survive the container restarting: a restart mid-sync is treated like a cut-off sync, and the next sync puts it right.

### 6.3 Reaching the player through the connector (the main refactor)

Today the engine writes straight to a mounted path (`C.dest`, `engine.full()`, `os.*` calls, libgpod on the mountpoint). On the server, the player is on another computer.

**1. A `PlayerFS` interface.** Introduce one interface with the operations the engine needs on a player:
- `list` (a recursive listing with sizes and times; or one folder),
- `stat`, `read` (whole file or a range), `write` (whole file, or ranges at offsets),
- `rename`, `delete`, `mkdir`, `rmdir_if_empty`,
- `free_space`, `flush`, `set_hidden`,
- `eject`, `usb_identity`, `volume_identity`.

Every place the engine or `ipodsync` touches the player goes through it. Two implementations:
- `LocalFS`: a mounted path, for tests and a server-attached drive.
- `ConnectorFS`: remote operations sent over the connector's control channel, with bulk data over HTTPS (section 8).

**2. Shadow copies for libgpod.** libgpod needs a real directory. For each iPod the server keeps a shadow directory in `/data/shadows/<player id>/` holding exact copies of:
- `iPod_Control/iTunes/*` (iTunesDB, iTunesCDB if any, Play Counts, OTGPlaylistInfo, iTunesPrefs and the rest),
- `iPod_Control/Artwork/*` (ArtworkDB and the `.ithmb` files),
- `iPod_Control/Device/SysInfo` and `SysInfoExtended`,
- what's needed from `.rockbox/` (the play log, `rockbox-info.txt`, and RockWheel's marker files).

How a sync uses it:
- **At the start:** the connector reports sizes, times and a quick hash of those files. Only changed files are uploaded into the shadow.
- **During the sync:** libgpod opens the shadow as its mountpoint. The engine's checks on music files (`intact`, `orphans`, missing files, cut-short files) use the connector's listing of `iPod_Control/Music`, not the shadow.
- **When libgpod saves:** the server works out what changed in the shadow (created, modified and deleted files) and applies it to the iPod in a safe order:
  1. new and changed `.ithmb` files and ArtworkDB;
  2. the iTunesDB (and iTunesCDB), each written to a temporary name and then renamed over the old one;
  3. SysInfo, keeping today's rule that the FireWire ID is written right after the database it signed;
  4. deletions such as Play Counts and OTGPlaylistInfo, which libgpod removes once it has merged them;
  5. Music Sync's own records (`ipod-state.json` and the others), in the same order today's `finish` uses.
  - Keep the "pending" note mechanism (`settle_pending`) working across this.
- **Large files go as deltas.** `.ithmb` files can be gigabytes (4.3 GB on the classic). The server keeps the version it last wrote, compares chunk hashes (e.g. 1 MiB chunks), and sends only changed ranges, which the connector writes at their offsets. Measure what libgpod rewrites in practice; Phase 0 proves this.
- **If the shadow is lost or out of date** (another computer synced the iPod with the KDE app, or the server was rebuilt), it's rebuilt from the iPod. The hashes tell.

**3. Prove it first (Phase 0, section 15).** Run libgpod against a shadow and apply the result to a separate "device" folder, and confirm that:
- the iPod database is byte-identical to what libgpod writes on a mounted iPod;
- signing (hash58) works;
- artwork deltas are small for a small sync;
- a cut-off at each step leaves a player the next sync puts right.

Use a real libgpod build and a fake iPod folder, as the 0.5.x tests did: SysInfo with `ModelNumStr: xC297` and `FirewireGuid`.

**4. Plain players** need no shadow. The engine's plan works from the connector's listing and Music Sync's `files.txt` manifest. Writes, renames and removals are remote operations.

**5. Per-album fit check and write figures.**
- The connector reports free space after each album, and the server keeps the space-kept-free and room-for-pictures rules (`runner._album_fits`).
- The "System" figures on the sync screen come from both sides: the server reports CPU use and conversions running; the connector reports its write speed and data still waiting in memory, where the OS allows. On Linux, use `/sys/block/*/stat` and Dirty plus Writeback, as `system.Watch` does today. On Windows, report write speed only.

### 6.4 Conversions and the conversion cache

**Conversions run on the server,** with the same ffmpeg arguments as `media.audio_args` and `media.cover_args`:
- LAME V0, V2 or V4, or CBR 320, 256 or 192; ID3v2.3; baseline JPEG art (`yuvj420p`, `-q:v 2`, never enlarged);
- ALAC at 16-bit, ≤48 kHz with triangular dither, `-f ipod`, `+faststart`;
- FLAC.

They also keep:
- **gapless details**, read from the LAME header with `mp3info.gapless`;
- **lyrics inside MP3s** (ID3 USLT, via `mp3info.set_lyrics`);
- **covers** made once per album, as `runner.make_cover` does.

**The conversion cache** (new; user: "server side mp3 conversion"):
- Keep converted audio in `/cache/conversions` so a sync becomes mostly a download. Key each file by (library path, size, mtime, action, quality, the LAME and ffmpeg versions).
- Keep the cover and the lyrics out of the cached audio, and add them per player when sending: it's a cheap remux and an ID3 frame. That way players with different art sizes share one cache.
- **Proof needed:** the remux must keep the gapless details correct. Verify that `mp3info.gapless` on the final file equals what the current one-step conversion gives. If it doesn't, cache the final per-profile file instead.
- **Converting ahead of syncs** (low priority): when the library changes, convert in the background what each known player would get at its next sync.
  - Notice changes through a periodic cheap scan, using the folder listing's sizes and times as `library.py` does.
  - inotify on a ZFS dataset bind-mounted into a container is unreliable, so don't depend on it.
  - The user should be able to turn this off.
- **Cache size:** a configurable cap (setting), with least-recently-used files evicted first. Ask the user which pool or dataset holds `/cache`, and the cap. The whole library at V0 is about 130 GB.
- **Keep today's caches:**
  - `m4a-codecs.json` (whether an .m4a is AAC or ALAC),
  - `no-art.json` (files with no art inside),
  - `flac-lengths.json` (FLAC lengths read from STREAMINFO for the room check),
  - the per-iPod skip counts in `skips/`.

### 6.5 Settings and data on the server

| Today (KDE app) | Server |
|---|---|
| `~/.config/music-sync/music-sync.cfg` (source, jobs, auto-sync, new-music interval, close to tray, start at login, known players) | `/data/config/music-sync.cfg` (same format; drop the desktop-only keys or move them to the connector) |
| `jellyfin.cfg` (mode 600) | `/data/config/jellyfin.cfg` (mode 600) |
| `nas.cfg` (mode 600) | `/data/config/nas.cfg` (mode 600), only if an SMB source is used |
| all-players skip list, `podcasts-played.json`, `skip-suggestions-dismissed.txt`, `overview.json`, `new-music-told.json`, last-sync copies, library records for new music | `/data/...`, same files |
| `~/.local/share/music-sync/ipod-backups/<player id>/<time>/` | `/data/ipod-backups/...` (same layout) |
| `errors.log` | `/data/errors.log`, viewable and downloadable from the web app (new) |
| — | `/data/server.db` (SQLite: connectors, sessions, passkeys, job history), `/data/shadows/...`, `/cache/...` |

### 6.6 Being a good neighbour on the TrueNAS box

- Idle: no CPU use, and memory under about 150 MB, not counting the worker processes.
- Workers start per job and exit when it ends.
- Conversions at low priority (6.2), and a sensible default for conversions at once.
- No scanning of the whole library on a timer more often than the user's "Check for new music" setting (default once a day), apart from the cheap change check for converting ahead.

### 6.7 The command line

Keep `music-sync` working inside the container (`docker exec … music-sync …`), with the same commands, now acting through connectors:
- `players`, `devices` (drives offered by connected connectors), `add`, `show`, `set`,
- `sync [--rebuild|--redo-art] [--eject] [--events]`,
- `preview [--details] [--drive …] [--preset …] [--skip-list FILE]`,
- `playlist-test`, `eject`, `ipod-check [--no-pictures]`, `ipod-restore [NAME] [--yes]`,
- `source --nas|--local`, `jellyfin --local/--remote/--user/--test/--forget`,
- `skip --paste FILE [--all-players] [--replace]`,
- `podcasts list|add|remove|search|episodes|played|unplayed` with `--player`, `--keep`, `--latest-only`/`--all-new`,
- `export-settings FILE`, `import-settings FILE [--yes]`.

---

## 7. The connector

### 7.1 What it does, and nothing more

1. **Starts at login** (a setting, on by default), shows a tray icon, and connects **out** to the server. Nothing on the PC listens for incoming connections.
2. **Watches for drives** being added, removed, mounted and unmounted, and tells the server about each removable volume:
   - filesystem UUID or FAT volume serial, label, size, free space, filesystem type, mount point or drive letter;
   - USB vendor, product and serial (the serial is the iPod's FireWire ID);
   - whether `.musicsync/profile.json` exists, and its contents if so.
   - It does this for players and for unconfigured drives (for "Add a Player"), but never for internal disks.
3. **Mounts** a known player's volume if the OS hasn't (Linux: UDisks, no password, as today).
4. **Does the file operations the server asks for** (6.3's PlayerFS list), only inside volumes it has reported, with every path checked to stay inside the volume root: no `..`, no absolute paths, no symlinks out. It writes whole files atomically (a temporary name, flush, then rename) where the server asks, and flushes to disk when asked.
5. **Ejects:** unmounts and powers off, the same as the desktop's own eject.
6. **Keeps the PC awake while a sync it's part of is running.** This was asked for after 0.5.9: a laptop going to sleep cut syncs off. Release it the moment the sync ends.
7. **Shows desktop notifications** for its players: plugged in, syncing (with "done around"), won't fit (with Sync What Fits / Don't Sync actions where the OS supports them), in sync, stopped, failed, new music. Clicking one opens the web app at that player's page.
8. **Tray menu:** Open Music Sync, Sync when plugged in (on/off), each plugged-in player with Sync and Eject, Pause syncing, and Quit. Quitting while a sync runs asks first, and stops the sync safely: "The syncs running now are stopped safely first: what's written is kept…".
9. **Pairing and settings:**
   - The first run asks for the server URL and a one-time pairing code shown in the web app (Settings → Computers → Add a computer). It then gets its own long-lived token.
   - Optionally, a Cloudflare Access service token (client ID and secret) for when the server is reached through Cloudflare.
   - Tokens are kept in the OS's secret store.
10. **Reports its version.** The server can say when a connector is out of date. Updating stays the user's action (no self-updating binaries).

### 7.2 Language and size

**Write it once, in Go** (recommended), sharing all logic and keeping the per-OS parts in a few files behind build tags. Go builds one static binary per OS, cross-compiles to Windows from Linux, and has mature libraries for D-Bus, systray and the Win32 APIs. Rust is acceptable if you prefer, with the same constraints. Not Python with PyInstaller: too large and slow to start for something running all day.

Targets: binary under about 15 MB, idle memory under about 30 MB, no CPU use while idle (event-driven, not polling).

### 7.3 Windows 11

- **Drives:** watch `WM_DEVICECHANGE`, with device-interface notifications for volumes, on a hidden message-only window.
  - Volume identity: `GetVolumeInformationW` gives the label and the volume serial. The FAT serial matches the UUID Linux shows (e.g. `ABCD-1234`), which is how a player is recognised on both OSes today.
  - USB details: from the volume, find its disk and the parent USB device with SetupAPI / CfgMgr32 (`CM_Get_Parent`). Read the VID, PID and serial from the device instance ID (`USB\VID_05AC&PID_1261\000A270021155177`).
  - Free space: `GetDiskFreeSpaceExW`.
- **Files:** use long-path-safe APIs (`\\?\` paths). Flush with `FlushFileBuffers`, on files and on the volume when asked. Make `.musicsync` hidden (`FILE_ATTRIBUTE_HIDDEN`, as `system.hide` does). FAT32 is case-insensitive, and its file size limit is 4 GB.
- **Eject:** `CM_Request_Device_EjectW` on the USB device (after closing all handles), the same as the system's "Safely remove". On failure, report the process holding the drive when Windows says.
- **Keep awake:** `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` for the sync's duration.
- **Tray and notifications:** a notification-area icon, and Windows toast notifications with action buttons.
- **Secrets:** Windows Credential Manager, or DPAPI-protected files under `%LOCALAPPDATA%`.
- **Install:** per user, with no admin rights, into `%LOCALAPPDATA%\Programs\Music Sync Connector`. Start at login through the user's `Run` registry key. Include an uninstaller.
  - It will be unsigned, so SmartScreen will warn the first time. Tell the user that, and don't try to get around it.
- **Test on the user's Windows 11.** The user boots into it and runs the tests: you can't run Windows yourself. Cross-compile from Linux and give clear steps.

### 7.4 Arch Linux / CachyOS

- **Drives:** UDisks2 over D-Bus (system bus): list, watch (`InterfacesAdded` / `InterfacesRemoved`, property changes), `Filesystem.Mount` / `Unmount`, `Drive.PowerOff`. This is what `system.py` does today with jeepney; port the logic.
  - USB details: from sysfs, walking up from the block device to `idVendor`, `idProduct` and `serial`, as `system.usb_device` does.
- **Files:** POSIX, with `fsync` and `syncfs` for flushing. Write speed from `/sys/block/<dev>/stat`; data waiting from `/proc/meminfo` (Dirty and Writeback).
- **Keep awake:** `org.freedesktop.login1.Manager.Inhibit("sleep:idle", "Music Sync", "Syncing <player>", "block")`, holding the returned file descriptor for the sync.
- **Tray and notifications:** a StatusNotifierItem (KDE Plasma's tray) and `org.freedesktop.Notifications` with actions.
- **Secrets:** the Secret Service (KWallet answers it on Plasma), falling back to a mode-600 file in `~/.config/music-sync-connector/`.
- **Start at login:** an XDG autostart entry in `~/.config/autostart`, toggled from the tray menu, as the KDE app does today.
- **Package:** a PKGBUILD (`makepkg -si`) with the binary, a `.desktop` file, the icon and a dependency on `udisks2`. Nothing from pip or curl-pipe-sh.
- No Flatpak is needed for the connector. Keep a Flatpak possible later (the Steam Deck).

---

## 8. Connector ⇄ server protocol

- **Control:** one WebSocket per connector (`wss://<host>/api/connector`), carrying JSON messages, authenticated by the connector's token. If the server is reached through Cloudflare Access, the connector also sends the `CF-Access-Client-Id` and `CF-Access-Client-Secret` headers.
  - Heartbeat every 20 s: NPM and Cloudflare drop idle WebSockets (Cloudflare after about 100 s).
  - Automatic reconnection with backoff.
  - On reconnecting, the connector re-reports its volumes, and the server resumes or stops any sync that was waiting on it.
- **Message shapes:**
  - Requests carry an `id`, an `op`, a `volume` (the volume's id) and arguments. Replies carry `id` plus `ok`/`result` or `error` (`code`, plain-words `message`).
  - Events from the connector: `volume-added`, `volume-removed`, `volume-changed`, `drive-gone` (mid-operation).
  - Events from the server: `notify`, `keep-awake on|off`, `sync-state`.
- **Bulk data over HTTPS, outside the WebSocket:**
  - Downloads (server → player): `GET /api/blobs/<id>` with `Range` support. The connector downloads and writes straight to the player, resuming on failure.
  - Uploads (player → server: database files, Play Counts, Rockbox logs, shadow rebuilds): `PUT /api/uploads/<id>/<chunk>` in chunks of at most 50 MB. Cloudflare's free plan rejects request bodies over 100 MB, so a chunked, resumable protocol is needed for the shadow's first fill (gigabytes of `.ithmb`).
  - Integrity: every transfer carries a SHA-256. The connector checks downloads before renaming them into place. Uploads are checked by the server.
- **Through Cloudflare or not:**
  - On the home network and on WireGuard, the hostname resolves to NPM directly (split-horizon), which is fast with no Cloudflare limits.
  - From outside without WireGuard, traffic goes through Cloudflare. Cloudflare's terms restrict using its proxy for large volumes of non-web media, and it's slower. So the connector notices when it's going through Cloudflare (a `cf-ray` response header) and, for a sync with more than a small amount to write, asks first ("You're connected through Cloudflare: syncing 12 GB this way will be slow. Sync anyway / Wait until I'm home or on WireGuard"). Mention Cloudflare's terms to the user when setting this up; don't decide for them.
- **Versioning:** the protocol has a version number. The server supports the current connector version and the one before it, and says so when a connector is too old.

---

## 9. The web app

### 9.1 Principles (user: "modern, clean, intuitive and accessible", "fast and lightweight")

- **Modern and clean.** Calm, roomy layout. System font stack, follows the OS's light or dark setting (with a manual override), one accent colour, real icons (an open icon set). The user liked the KDE app's Kirigami look, especially the "On the player" rows laid out like the iPod's Music menu; keep that feel.
- **Intuitive.** The most common jobs take one click from a player's page: sync, preview, skip list, eject. Destructive actions are confirmed, saying what happens: Rebuild, Restore a Back-up, Forget this player, "Keep on every player", Import Settings. Errors say what happened and what to do, in plain words.
- **Accessible: WCAG 2.2 AA throughout.**
  - Semantic HTML and landmarks; every control labelled.
  - Full keyboard use with visible focus. The skip-list tree follows the ARIA tree pattern: arrow keys, expand and collapse, type-ahead, Shift and Ctrl selection, the shortcuts.
  - Screen-reader support. Sync progress is announced through a polite live region, throttled to milestones, not every tick.
  - Contrast ≥ 4.5:1; colour is never the only signal (failed rows have an icon and text).
  - `prefers-reduced-motion` respected; reflows at 320 px and at 200 % zoom; touch targets ≥ 24 px, 44 px on touch layouts.
  - Test with axe-core in CI, keyboard-only passes, and a screen reader (Orca on CachyOS, NVDA on Windows).
- **Fast and light.**
  - A single-page app built to static files served by the server.
  - Initial JavaScript under about 150 KB gzipped; first useful paint under 1 s on the LAN.
  - Live updates over one WebSocket, with no polling. Progress is pushed at most about 4 times a second and drawn without layout thrash.
  - Long lists are virtualised: the skip list holds about 20,000 rows smoothly, and so do suggestions and previews.
  - Recommended: Svelte 5 with Vite and TypeScript, or Preact. Use headless accessible primitives rather than a heavy component kit. Explain your choice to the user before starting.
- **Phone-friendly.** The same app works on a phone: the navigation collapses, cards stack and touch targets grow. Make it installable as a PWA (manifest plus a service worker caching only the app shell, never data).
- **Same words.** Labels, descriptions and messages come from the KDE app's QML and engine text wherever the meaning is unchanged. Section 11 quotes many of them.

### 9.2 Pages (everything the KDE app has)

**Navigation:**
- Players (list), Overview, Podcasts (reached per player, as today), Settings.
- New: Computers (paired connectors), and Diagnostics (errors.log and server status).

1. **Players list.** One row per known player:
   - its icon, name and a status line: "Syncing · 13,128 of 13,773 · done around 19:47" with a thin progress bar; "887 new track(s) · Not plugged in · last sync 14 Nov 20:5…"; "482.1 GB free · last sync today 16:41 · stopped early · …"; "asking";
   - which computer it's plugged into, when it is.
   - Buttons: **Add Player**, Settings.
   - Empty state: "No players yet" and "Choose Music Source" when the source isn't set.
2. **Overview** (shown when no player is open on wide screens):
   - Players: synced from here, plugged in now, syncing, each with its last sync.
   - Music library: tracks, artists, albums, size, how many are lossless.
   - Jellyfin: favourites, playlists, tracks, which address answered, or "Couldn't reach Jellyfin" or "Not set up" ("Set it up to copy playlists and favourites, and sync plays").
   - New music per player. **Refresh.** Counted in the background; the last figures show meanwhile.
3. **Player page:**
   - **On the player** (as of its last sync, shown even when unplugged): Tracks, Artists, Albums, Podcasts (episodes and shows), file kinds ("All files MP3", or "6,000 MP3 · 1,800 lossless"), Listens, "Imported to Jellyfin at the last sync" (the last two only on players that count plays; the second only with Jellyfin), and "As of its last sync <time>".
   - Its free space, which computer it's plugged into, New music, Last sync, Music from (the source).
   - What's on the player, when there is something: "Rockbox is on this player" / "RockWheel 2.0.1 is on this player".
   - **Actions:**
     - Sync, Preview, Eject.
     - Skip list ("Choose what's left off this player (or every player)").
     - Podcasts.
     - Player settings ("File names, format, art, playlists, limits…").
     - Rebuild ("Write everything on the player again", with confirmation: "Every track is converted and written again. This takes a long time, and is only needed if something on the player looks wrong.").
     - On iPods: **Check iPod**, **Redo Cover Art** ("Make every track's picture in the iPod's menus again, for pictures showing the wrong album", confirmed with "This syncs the iPod and makes every track's picture again from your library. The music stays as it is. It takes a few minutes."), **Restore a Back-up** (a list of back-ups with time, tracks, episodes and size; a confirmation saying plays since the last sync are lost).
     - Forget this player ("Removes it from this computer's list (nothing on the player changes)"; now "from Music Sync's list").
   - The live **sync view** when a sync is running (9.2.4).
4. **Sync view** (everything the dashboard shows today; see 11.16):
   - Header: player, source → player, phase (Syncing / Stopping / Finishing / Finished / Stopped), percentage and bar.
   - "2h 36m elapsed · about 7m 41s left · done around 19:47". The time left shows **only while writing** (11.22).
   - Counters: Tracks done of total, Artists done of total, Failed, Written, Already up to date, Left off (skip list), Removed.
   - Now writing: track, artist · album (year) · n of m.
   - "Converting · 17 of 24 at once · 44 ready to write", with the list of tracks converting and their action (→ MP3, → ALAC, copy, cover) and "+N more".
   - System: server CPU, conversions running, the player's write speed, data waiting, free space on the player.
   - Log: notes, warnings and failures, in colour plus icons.
   - **Stop Safely**, two-step: "Stop now? What's written is kept." with Keep Going.
   - The **won't-fit card**: the text, **Sync What Fits** / **Don't Sync**, and "Remember this choice (later syncs, plug-in ones too, do the same without asking)".
   - **Finishing:** data still to reach the player, the current step with a spinner (adding to the iPod database, making cover art, playlists, sending to Jellyfin, flushing), and "Don't unplug it yet."
   - **Summary:** "Synced X of Y tracks", size and time, removed, playlists, failures listed, why it stopped, the after-sync hint, "Safe to unplug." Buttons: **Eject** and **Done**. "Couldn't sync" with the reason.
5. **Preview:** what would be written (tracks and albums, covers), renames, removals, kept, skipped, Jellyfin playlists (count and tracks), podcasts to add and remove (today: "After the music; each is deleted from this computer once it's on the player"; reword for the server), the room estimate, notes and warnings. Full lists of each. **Sync Now**. A loading state until ready. Also the preview of a drive that isn't set up yet, from "Add a Player".
6. **Skip list:** see 11.13.
   - Toolbar: **Skip**, **Skip on All Players**, **Keep**, **Keep on Every Player**, Select All, Clear Selection, Find an artist…, Suggestions, Edit as Text…, Edit All-Players List as Text…, Paste a Skip List….
   - The live count "on the player: N (of limit) · skipping K". "Reading the library…" while it loads.
7. **Suggestions:** groups (Duplicates, Live, Demos and alternate takes, Remixes and edits, Instrumentals and karaoke, Interviews and commentary, Acoustic and unplugged (not ticked), Often skipped (iPods; not ticked)).
   - Each group has Tick All / Untick All; rows are tickable, with a reason line.
   - **Skip** ("Leave the ticked tracks off this player"), **Skip on All Players**, **Not a problem** ("don't suggest this again").
   - "Looking through the library…" while it loads; "Nothing to suggest".
8. **Podcasts (per player):** the shows on this player, "Add a show": Search (Apple's directory, "Show name or topic") or "Or a feed address" (`https://…/feed.xml`) with **Add This Feed**. Empty state: "No podcasts yet…".
9. **Show page:**
   - Episodes, with a Played tick ("Ticked episodes count as played").
   - "On this player": **Only keep the latest episodes** (a switch) and "How many to keep" (1–50).
   - **Remove From This Player** ("Its episodes are taken off at the next sync").
   - "Checking the feed…" while it loads, and the explanatory text about played episodes.
10. **Add a Player:**
    1. Choose the drive: unconfigured drives on any connected computer, with name, label, size, model and computer. "No new drives plugged in. Plug in the player (or its SD card) and it appears here."
    2. Start from: a preset.
    3. Name it.
    - Then "Next: check its settings", which opens Player settings. A preview of the drive is available before saving.
11. **Player settings:** every field in 11.3, with the same groups and show/hide rules as `ProfilePage.qml`: Player; Music / What goes on it; Format; Album art and lyrics; Playlists, plays and favourites; iPod extras; Limits; When it's plugged in; Advanced.
12. **Settings:**
    - **Music source:** A folder (the mounted library; a server path) or A NAS share (address, share, folder in the share, user, password; Test; "Read directly over the network (read only)"). **Save Music Source.**
    - **Jellyfin (optional):** Local address, Remote address ("Either one is enough. With both, each sync uses whichever answers, local first."), User, API key, Test (says which address answered), **Save Jellyfin**, **Forget Jellyfin**.
    - **Syncing:** Sync players when they're plugged in (the global auto-sync), Check for new music (Every hour / Every day / Every week / Never), Conversions at once (0 = automatic), Convert ahead of syncs (new), Conversion cache size (new).
    - **Computers** (new): paired connectors with name, OS, version, last seen and whether online; Add a computer (shows a pairing code); Remove.
    - **Sign-in** (new): passkeys (add, rename, remove), signed-in sessions (sign out others).
    - **Move settings:** Export Settings… and Import Settings… (11.17).
    - **Diagnostics** (new): view and download errors.log; server, ffmpeg and libgpod versions.
    - The version number at the bottom.
13. **Check iPod:** a dialog or page with a row per finding (label, what was found, problems marked), what fixes them, and progress while it reads every picture (11.9).

---

## 10. Access, proxies and sign-in

### 10.1 Behind Nginx Proxy Manager

- **Run behind a reverse proxy:** honour `X-Forwarded-Proto` and `X-Forwarded-For` from NPM only (a configured trusted-proxy address). Generate correct absolute URLs, and allow a base path option even though the plan is a whole hostname.
- **What the NPM proxy host needs** (give the user these as steps):
  - "Websockets Support" on;
  - an SSL certificate for the hostname (Let's Encrypt with a DNS challenge works for a LAN-only host too);
  - a custom Nginx snippet raising `client_max_body_size` above the upload chunk size, with `proxy_request_buffering off` and `proxy_buffering off` for the blob and upload paths, and `proxy_read_timeout` above the heartbeat.
- **The app's own cookies:** `Secure`, `HttpOnly`, `SameSite=Strict`. Strict CSP. No third-party requests from the web app.

### 10.2 Split-horizon DNS and Cloudflare

- **One hostname everywhere** (e.g. `musicsync.ballycon.com`, to confirm with the user). Pi-hole resolves it to NPM (`10.0.0.21`) on the LAN and over WireGuard. Public DNS points it at the Cloudflare Tunnel. This matters because passkeys are tied to the hostname (10.3), and the connector stores one URL.
- **Cloudflare Zero Trust (optional; the user may add it):**
  - an Access application in front of the hostname for browsers;
  - a **Service Token** for connectors (7.1, 8);
  - a bypass for nothing else.
- **Optionally trust Access's JWT:** when a request comes through Cloudflare with a valid `Cf-Access-Jwt-Assertion` (checked against the team's certs and the application's AUD), the app may treat that as signed in, so the user isn't asked twice. Off by default, and configured in Settings → Sign-in.
- **Bulk syncs through Cloudflare:** see 8. The web app itself is fine through Cloudflare.

### 10.3 Sign-in

- **Passkeys (WebAuthn) as the sign-in.** The user's own NEXUS console is passkey-only, and they like it.
  - First run: the container log prints a one-time setup code. Opening the web app asks for it, then registers the first passkey.
  - Sessions are long-lived, with "sign out other sessions" available.
  - The relying-party ID is the hostname, which is why one hostname everywhere matters.
- **Ask the user** whether sign-in may be skipped on the home network. The default is no: sign-in is always required.
- **Connectors:** per-computer tokens from pairing codes (single use, valid for 10 minutes), revocable in Settings → Computers.

---

## 11. Feature parity: everything 0.5.9 does (plus the unreleased changes)

Every item here must work in the new version. "Player" means any of the user's players. Paths "on the player" are relative to its root.

### 11.1 Music source and library

- **Source:** a folder (the mounted library) or an SMB share (SMB2/3, read-only, with no system mount; one request per server at a time because of the credits limit fixed in 0.3.3; the folder listing's times are compared to the microsecond, as in 0.2.2). A folder in the share is optional.
- **The walk:** `walk_library` gives each folder with its files in track order (`names.natural_key`). Album = the library's `Artist/Album` folder; disc subfolders belong to their album.
- **Plain messages:** a library that can't be read (not there, wrong password, network down) says why. For a share: Test uses what's typed, a sync uses what's saved, and "enter and save the password" when none is saved.
- **Overview counts:** tracks, artists, albums, size, lossless count, worked out in the background.

### 11.2 Jellyfin

- **The connection:** a local address and/or a remote address, user and API key, kept together privately. Each sync uses whichever answers, local first (`jellyfin.connect`). Test says which answered.
- **Playlists:** Jellyfin's playlists and Favourites (favourited tracks in album order, first). "<user>'s Mix · " is dropped from mix playlist names. Server paths are matched to library paths whatever Jellyfin's mount point (`map_path`).
- **Per-track data:** id, plays, favourite, last played, and the loudness correction (`NormalizationGain`, to a −18 LUFS reference).
- **Plays sent back:** `add_play`, `set_favourite`, with legacy endpoints for older servers.
- A Jellyfin failure only warns; the sync goes ahead without it.

### 11.3 Players, profiles and presets

- **Recognition:** by the profile on the player (`.musicsync/profile.json`, with its `id`), and by filesystem UUID / FAT volume serial (the same on Linux and Windows), with the label as a fallback. Known players are listed while unplugged.
- **Add a Player:** pick an unconfigured drive; choose a preset; name it. The iPod switch is suggested when the drive has `iPod_Control`. You can preview a drive with a preset and a skip-list file before saving (`preview --drive`).
- **Presets** (starting points only), with the names as renamed after 0.5.9 (11.22):

  | Preset | Name | Settings |
  |---|---|---|
  | custom | "Custom (start blank and set everything yourself)" | nothing chosen; all settings shown |
  | plain | "Music player (plain folders)" | numbered names, art inside each file, `Playlists`, `.m3u8` |
  | copy-order | "Player that lists files in copy order" | title names, albums in order, no art, `!Playlists`, `.m3u` |
  | rockbox | "Rockbox player (plain folders)" | numbered names, cover.jpg, `Playlists`, `.m3u8` |
  | ipod | "iPod (other models)" | iPod, art inside, 1 GB kept free |
  | echo-nano | "Snowsky Echo Nano" | title names, in order, no art, `!Playlists`, `.m3u`, MP3 V0, lossy kept, 8,192 tracks |
  | ipod-video | "iPod Video, MP3 only" | iPod, art inside at 240 px, MP3 V0, lossy converted, 1 GB kept free |
  | ipod-classic | "iPod classic" | iPod, art inside at 320 px, 1 GB kept free |

- **Profile fields** (all editable; the same names and defaults as `profile.Profile`):
  - `name`;
  - `ipod`: the switch, now labelled **"This is an iPod"** (11.22);
  - **plain players:** `names` (numbered "07 - Song.mp3" / title "Song.mp3"), `in_order` ("Write albums whole, in track order"), `music_dir` ("Music folder on the player", "" = the top);
  - **format:** `allow_lossless` (off: lossless → MP3; on: FLAC copied on plain players (WAV and AIFF → FLAC), ALAC on iPods), `quality` (V0, V2, V4, 320, 256, 192), `keep_lossy` (AAC, Ogg and Opus as they are, or → MP3; on an iPod Ogg and Opus are always converted);
  - **art:** `art` (none / inside each file / cover.jpg / both; on iPods "Inside each file (for Rockbox) and in Apple's artwork database"), `art_size` (pixels, never enlarged);
  - `lyrics`: now "Lyrics files for Rockbox (.lrc)";
  - **playlists:** `playlists` ("Copy Jellyfin's playlists"), `favourites` ("Favourites playlist"), `playlist_dir`, `playlist_ext` (.m3u8 UTF-8 / .m3u);
  - `plays` ("Plays and favourites");
  - **iPod:** `ipod_model` ("iPod model number", e.g. MC297, with the hint underneath), `sound_check`, `ipod_lyrics`, `smart_playlists`;
  - **what goes on it:** `scope` ("Everything (minus the skip list)" / "Only Jellyfin playlists and favourites"), `whole_albums`, `keep_listed`, `when_full` (Ask me / Sync what fits / Don't sync (I'll use the skip list));
  - **limits:** `track_limit` (0 = none), `reserve_mb` ("Space kept free (MB)");
  - **when it's plugged in:** `on_plug` (Sync it / Ask first / Nothing), `eject_after` ("Eject it when the sync finishes");
  - `podcasts` (subscriptions), `version`.
- **The iPod model number field:** typed as on the iPod; MC297, MC297B/A, C297 and xC297 all read as xC297. A note under it says "Read as model C297", "That isn't a model number", or how to find it ("On the iPod, Settings → About shows it (e.g. MC297)").
- **Show/hide rules:** iPod players hide file names, write order, playlist folder and format. The "playlists" scope shows Whole albums and Keep tracks. Only Player settings for a new player shows everything.
- **Forget a player:** removed from the known list; nothing on the player changes.
- **Profile saving:** an unreadable or damaged profile is reported, not crashed on. A save that fails on a read-only, full or gone drive gives `system.save_error`'s plain message.

### 11.4 The plan and sync for plain players (`engine.py`, `runner.py`)

- **What it should hold:** every library track not skipped, by `choose_action` (copy, MP3 encode, FLAC encode, or none for non-music), with names by profile (`numbered_name`, `title_name`, `sanitize` for the filesystem) under `music_dir`.
- **Ownership:** a manifest of what Music Sync put there (`.musicsync/files.txt`).
  - First sync of an unrecorded player: `adopt_existing` owns files already there under the names it would give them, and leaves everything else alone.
  - A player synced by nano-sync: `adopt_all`.
- **Name-style changes rename files rather than rewriting them.** Renames happen before writes.
- **Stale files** (owned, no longer wanted) are removed; FAT is case-insensitive, so names are compared without case. Half-written files from a cut-off sync are removed. Folders emptied by removals are removed, only ones Music Sync's files were in.
- **Modes:** sync, preview (changes nothing), rebuild (write everything again).
- **Writing:**
  - Conversions run in parallel into a working folder; **one writer** copies each finished album onto the player in track order.
  - Albums are written whole and in order when `in_order` is set (players that list files by copy time).
  - Covers (cover.jpg) and `.lrc` files are written with their albums.
- **The per-album fit check:** keeps the space kept free, plus (iPods) room for Apple's database and the pictures of the tracks written so far plus this album's. The message says what it keeps ("it keeps 1.0 GB free and 7.9 MB for Apple's database and cover art").
- **The track limit:** a warning when over; the skip list shows "N of limit".
- **Write atomically** where records are concerned (`system.write_atomic`: a whole file or nothing).
- **Stop safely:** the current file finishes or is cleaned up; databases and playlists are still saved; "What was written is kept".
- **Stopped reasons** in the summary: player full, space kept free reached, read-only, disconnected.
- **Failures** are listed per track; they're written again at the next sync.

### 11.5 Conversions, art, lyrics, tags

- **ffmpeg arguments** exactly as `media.audio_args` and `cover_args` (6.4). Tags carried with `-map_metadata` (stream tags for formats in `STREAM_TAGS`).
- **ALAC:** only from 16-bit at ≤48 kHz sources, or resampled to 44.1 or 48 kHz with triangular dither.
- **Covers:** from an image in the album folder (cover.jpg, folder.jpg and the other names in `art_source`), else the art inside the first track (the front cover stream). Remember files with no art (`no-art.json`). One small baseline JPEG per album per sync (`make_cover`).
- **ReplayGain:** read the track gain from the tags (`track_gain`, `replay_gain`).
- **`.m4a`:** whether it's AAC or ALAC is remembered (`m4a-codecs.json`).
- **ID3v2.3 for MP3s.** Lyrics in MP3s as USLT (iPods; 11.9).
- **Raw AAC podcast episodes** go into an M4A container for iPods; others that aren't MP3 or AAC become MP3.

### 11.6 Playlists

- **From Jellyfin** (its playlists, and Favourites first when on), on plain players as `.m3u8` (UTF-8) or `.m3u`, in `playlist_dir`, with `#EXTINF` (seconds, artist, title). Paths from the top of the drive by default.
- **Only tracks actually on the player are listed;** the count of missing entries is reported. Playlists Music Sync wrote and no longer wants are removed.
- **Playlist test** (Advanced): writes one test playlist per path style pointing at the same tracks, so you can see on the player which it understands. The next sync removes them.
- **Favourites playlist without Jellyfin:** made from the favourites stored on the player (11.11).
- **On iPods:** playlists and Favourites go in Apple's database. `.m3u8` copies go in `/Playlists` only when plain Rockbox is on the iPod (not with RockWheel).

### 11.7 What goes on it: scope

- **"Everything (minus the skip list)"**, or **"Only Jellyfin playlists and favourites"** for small players.
- **Whole albums (`whole_albums`):** every album with a track in a playlist or favourites goes on whole. An album is the library's `Artist/Album` folder, disc subfolders included; loose tracks aren't expanded. Matched by folder pairs from Jellyfin's paths.
- **Keep tracks after they leave the playlists (`keep_listed`):**
  - Recorded in `.musicsync/kept.json` (library paths), rewritten at each sync's plan (not previews) as exactly what passes this time.
  - A kept track goes when it's put on the skip list (and is never kept again) or is gone from the library.
  - Turning the switch off, or the scope to everything, deletes the file.
- **Notes:** "Whole albums: N more track(s) from M album(s)…", "Kept: N track(s) no longer in a playlist or favourites (the skip list takes them off)". The removal note on these players: "no longer wanted (gone from the library or from the playlists and favourites, or on the skip list)".

### 11.8 Room, limits and timing

- **The room check** (`room.py`), before anything is written, on every sync and preview with something to write. The "Room:" note says what was found.
  - **The estimate:**
    - copies at their size;
    - MP3 = length × the bit rate (V0 260, V2 205, V4 175 kbps; 320, 256 and 192 a little over);
    - ALAC from 16-bit at ≤48 kHz = FLAC × 1.06, from high resolution at most 1,150 kbps × length;
    - WAV/AIFF → FLAC × 0.75;
    - 64 KB for the cover inside each file; cover.jpg 256 KB at most;
    - less any copy a job replaces.
  - **Lengths:** first from size at a typical bit rate (lossless 900, PCM 1,411, lossy 256 kbps). Unless that comes to under ¾ of the room, read the FLAC files' real lengths from STREAMINFO (the first 8 KB, past an ID3 tag) and cache them by file time.
  - **Room:** free space, plus files removed before writing, minus the space kept free, minus (iPods) 4 MB + 4 KB per track for Apple's database, or (plain players) 8 MB for playlists and records. Plus, per track written with a cover on an iPod, libgpod's pictures: `gpod.ART_BYTES` (video 100,000; classic and nano 3G 276,608; nano 4G 313,736 bytes).
  - **The rough-estimate note** (11.22): when a first estimate clearly fits and so wasn't checked against the real FLAC lengths, the note says so.
- **When it won't fit** (`when_full`):
  - The note gives the estimate, how much is over, and how many tracks and albums fit, up to the first that doesn't ("from <Artist – Album> on").
  - **Ask:** the sync waits before changing anything; the won't-fit question appears in the web app and as a notification on the PC; Remember saves `fit` or `stop` in the profile. Stop while asking ends it with nothing written. From the CLI, it asks in a terminal or refuses with how to set `when_full=fit`.
  - **Sync what fits:** the albums that fit, in plan order; a warning says how many wait for room; the "in sync" notification says "N left for lack of room".
  - **Don't sync:** an error with the details; nothing changed.
- **Space kept free:** the sync stops before an album would cut into it, still saves databases and playlists, and says to use the skip list.
- **Done around:**
  - From the time left: "17:05", "tomorrow 09:12", "Sat 16:14" within a week, else "24 Nov 16:14".
  - The time left (`eta`) is only sent after 5 files and 60 seconds.
  - It's counted by tracks done. It was within about 20 % on the user's 15,600-track sync; track sizes stayed even, and writing slowed from about 20 to 8 MB/s later on. Keep it by tracks unless you can do measurably better.
  - Shown on the sync view, the players list and in the connector's notifications, in the PC's local time. The server gives the time left; the browser formats "done around" in its own time zone.

### 11.9 iPods with Apple's firmware (`ipodsync.py`, `gpod.py`)

- **Layout and naming:**
  - Files in `iPod_Control/Music/F00…F49` with iTunes-style random names (`new_path`), listed in the iTunesDB via libgpod.
  - Tracks are added to the master playlist; podcasts go only in the Podcasts playlist, never in the library playlist (fixed in 0.3.1).
  - `choose_action` for iPods: MP3 / AAC copied, ALAC when allowed, others → MP3.
- **Identity and signing** (`gpod.identify`):
  - **USB product IDs:** 1209 video, 1261 classic (6th, 6.5th, 7th gen), 1262/1263 nano 3G/4G, 1265/1266 nano 5G/6G. The USB serial (16 hex digits) is the FireWire ID.
  - **The model** libgpod uses: what the iPod recorded, if it fits the kind of iPod; else the profile's model number, if it fits; normalised to libgpod's "x" + code form (xC297).
  - **Signing:** classic and nano 3G/4G databases are signed (hash58) by libgpod with the FireWire ID.
  - **When SysInfo is written:** the model before the database is read; the FireWire ID given to libgpod in memory and saved straight after the database it signs. For a new database (`itdb_init_ipod` saves at once), both are recorded first, and the known model is passed to `itdb_init_ipod` (passing NULL wrote an iTunesSD). Previews and checks never write. The log says what was recorded: "Recording the iPod's model (C297) and its FireWire ID (000A270021155177) in its SysInfo, for libgpod to sign its database with".
  - **Refused, with nothing changed:**
    - a signed model whose model isn't known (asks for the model number);
    - a model of the wrong kind for the USB connection;
    - a signed model with no FireWire ID (first sync through a card reader: "sync it in the iPod once");
    - a SysInfoExtended from another iPod.
  - An iPod video with no known model still syncs, with a warning that there'll be no cover art in Apple's menus. Moving storage between two classics just re-signs for the new one.
  - **In the new design,** the connector reads the USB serial (7.3, 7.4), and the server applies all of this to the shadow.
- **Cover art in Apple's database:** made by libgpod from each track's cover, at the generation's formats (classic Now Playing 320×320, format 1060; video 200×200; nano 4G 240). A sync warns when the profile's art size is smaller than the iPod's biggest picture. Art inside files too ("for Rockbox").
- **ALAC switch:** turning lossless on or off converts tracks to the other format, carrying their plays over (the plan's "old path" mapping).
- **Gapless** (0.5.0):
  - For every MP3 written, read the LAME/Xing header and the last eight frames (`mp3info.gapless`): pregap = delay; postgap = padding; samplecount = frames × samples per frame − delay − padding (one more frame for a CBR "Info" header); gapless_data = the bytes from the first frame to the start of the eighth from last; set gapless_track_flag.
  - MP3s already on the iPod get it once, reading only their start and end (`fill_gapless`; recorded as `gapless` in ipod-state.json). AAC and ALAC are left without.
  - **New design:** reading the start and end of files already on the iPod goes through the connector (range reads).
- **Lyrics** (0.5.0, setting `ipod_lyrics`, on by default):
  - The `.lrc` words, with timings and `[ar:]` lines removed, go inside each MP3 as ID3 USLT, with the database's lyrics flag set. MP3s only.
  - Tracks already on the iPod catch up 200 per sync: favourites first, then by play count. Each is rewritten from the library with its lyrics, in its place in its album.
  - A changed `.lrc` (newer time) is put in again. Recorded per track as `lyrics` (the .lrc's time).
  - An empty `.lrc` counts as done; an unreadable one is tried again next sync.
  - The **New Lyrics** playlist holds the tracks that got lyrics at the last sync that gave any. The log says how many and names the first five.
- **Sound Check** (setting `sound_check`): from ReplayGain tags (1000 × 10^(−gain/10)), else from Jellyfin's `NormalizationGain`, following it if it changes. Recorded per track as `sc` ("tag", "jf", "none").
- **Smart playlists** (setting `smart_playlists`), live-updating, made with libgpod's smart-playlist API, all music only:
  - Recently Added: last 30 days, newest 100.
  - Most Played: played at least once, top 25.
  - Recently Played: last 2 weeks, latest 50.
  - Never Played: 100 at random.
  - Not Heard in a While: played before but not in 6 months, 100 at random.
  - Made again every sync. The names Music Sync made are recorded in `smart`; the user's own smart playlists are left alone.
- **One genre per track** (`genres.py`, 0.4.6):
  - Each track gets the one of its tag's genres that the most tracks on the iPod have. Ties go to the one listed first. Case-insensitive, with the capitalised spelling preferred; ID3v1 "AlternRock" = "Alternative Rock".
  - The full tag lists are kept in ipod-state.json, and the choice is remade every sync.
  - Only Apple's database changes; files keep their tags.
- **Plays, ratings, skips:**
  - Apple's play counts and star ratings (five stars = favourite), via libgpod's reading of Play Counts. Synced with Jellyfin (11.11).
  - Skip counts are recorded per sync for suggestions (`record_skips` → `skips/<player id>.json`).
  - With plain Rockbox: its play log and Favourites playlist are merged into Apple's database first (`merge_rockbox`).
- **Records:** `.musicsync/ipod-state.json` (per-track records: gapless, lyrics, sc, genres, smart names, the pending note) and `podcasts.json`. `settle_pending`: if the last sync stopped between saving the database and recording that it had, finish recording it now, so nothing is counted twice.
- **Robustness:**
  - **Cut-short files** (0.5.6): a track whose file is shorter than the database's size is written again (`intact`).
  - **Stray files** in `iPod_Control/Music` that nothing refers to are removed (`orphans`).
  - **Missing files:** tracks in the database whose file is gone are rewritten.
  - **Record tracks missing from the database** are put back.
  - **Vanished files** (0.5.9): written tracks whose file is gone by the end are left out of the database, with a warning, and written again next sync; the rest is saved.
  - **The drive gone** (0.5.9: the player's folder is missing, or on another filesystem than at the start): "The <player> went away before the sync could finish (its drive stopped responding, or it was unplugged), so Apple's database wasn't saved: the tracks written this time are added at the next sync". Nothing goes to errors.log.
  - **In the new design,** "drive gone" comes from the connector (`volume-removed` or I/O errors with the volume gone).
- **Database back-ups** (`backups.py`, 0.5.1):
  - At the start of every sync (not previews; not when the sync creates the database), the iTunesDB (gzipped) plus ipod-state.json and podcasts.json as loaded are saved with info.json (time, tracks, episodes, size, SHA-1, version) in `/data/ipod-backups/<player id>/<time>/`.
  - A copy identical to the newest isn't kept again; the newest 5 are kept.
  - **Restore a Back-up:**
    1. Check the copy (header, SHA-1).
    2. Delete the iPod's Play Counts and OTGPlaylistInfo; the dialog says plays since the last sync are lost.
    3. Write the database and the records.
    4. Mark `redo_art`.
  - The next sync then puts back music added since (strays removed and rewritten), takes off what's gone, rewrites missing files, and makes every picture again. Music files aren't touched. It runs under the player's lock.
- **Check iPod** (`ipodcheck.py`, read only), rows:
  - Connected as (kind, USB ids, FireWire ID; "not an iPod's own connection (a card reader?)"), Model (or the problem), what the next sync will record in SysInfo, Signature (hashing scheme 1 with a non-zero hash58 at 0x58; "signed for another iPod").
  - libgpod; cover-art support; tracks (music, episodes, in Music Sync's record, in the main list); when saved.
  - Plays (total, new since the last sync), favourites, skips, lyrics, gapless (of the MP3s), smart playlists.
  - File types to repair, missing files, cut-short files, stray files, record tracks missing from the database.
  - Rockbox's log, RockWheel.
  - Cover art: ArtworkDB readable, picture files present, pictures past the end of their file or sharing a place, tracks linked to a missing picture or to another album's. Then, reading every picture (about a minute, with progress), tracks whose picture differs from the rest of their album.
  - The back-ups held.
  - The summary counts problem rows ("N problem(s) found"), and says what fixes each.
  - **In the new design,** the check reads the shadow plus the connector's listing; reading every picture reads the shadow's `.ithmb` files after refreshing them.
- **Redo Cover Art** (0.4.8, mode "art"): a normal sync that also makes every track's picture again from the library covers, about one per album and in parallel, so libgpod starts its picture files afresh. The music isn't rewritten. Stopped partway, the pictures are left as they were. Log: "Made the cover art again".

### 11.10 Rockbox and RockWheel

- **Rockbox on a player** is found by its `.rockbox` folder (`has_rockbox`), at every sync. Nothing is set in the profile (11.22's wording change makes that clear). It brings:
  - Rockbox's play log (`.rockbox/playback.log`): plays counted, then the log is emptied unless more was added.
  - Its Favourites playlist (adding and removing tracks).
  - `.m3u8` copies of the playlists in `/Playlists` on iPods.
  - `.lrc` files when "Lyrics files for Rockbox" is on.
  - The after-sync hint to update Rockbox's database.
- **RockWheel** (0.5.8): found when `rockbox-info.txt`'s Features list `covers_inbox`, or `.rockbox/itunesdb.dat` exists; its version comes from `rockbox-info.txt`. With RockWheel:
  - no Rockbox `.m3u8` copies (it shows Apple's playlists);
  - its play log and Favourites aren't merged (it records plays and ratings in Apple's Play Counts, so merging would double-count);
  - no "update Rockbox's database" hint (it updates its library itself);
  - `.lrc` files still written when on;
  - notes say "RockWheel 2.0.0 is on this iPod: …", and plays "on the iPod".
  - The player page shows "RockWheel x is on this player"; Check iPod has a RockWheel row.
- **Installing, updating and removing RockWheel** (0.6.0): see 11.23.
- **Keeping up with RockWheel** (the user: "keep on top of the releases and keep maximum support"):
  - Project: `github.com/ssarkisy/RockWheel`. Last checked: **v2.0.1** (power-off changes only; detection unchanged). Test builds `v2.0.2-test1…3` were for libraries over 32,000 songs, which the user doesn't need.
  - GitHub's releases page can be stale, so read the tags and commits from a shallow clone: `git ls-remote --tags`.
  - **No iPod classic support yet.** The user will move the 7th gen to RockWheel when it comes. When it does, check that detection works on a classic (`Target: ipod6g`), that the database is still signed for Apple's firmware, and how RockWheel makes the classic's covers.
  - The project doc `claude/rockwheel-tracking.md` holds the checklist still to confirm on the device: plays come back once, ratings, smart playlists, podcasts, covers, Sound Check.

### 11.11 Plays and favourites (all players that record them)

- **Sources:** Apple's play counts and ratings (iPods), Rockbox's play log and Favourites playlist (any player with Rockbox), or none (the Echo Nano's stock firmware). The per-player "Plays and favourites" switch is on by default where possible.
- **With Jellyfin** (`plays.reconcile_track`): the player ends up with Jellyfin's count plus its own new plays, and those new plays are sent to Jellyfin after the player's record is saved, so a play is only ever sent once. For favourites, a change on either side since last time wins. "Imported to Jellyfin" counts are recorded (`listens_sent`).
- **Without Jellyfin:** stored on the player in `.musicsync/plays.json` (count, star, last; Rockbox's log as counted; the Favourites playlist as last written). The Favourites playlist is made from those. When Jellyfin is set up later, the stored plays go to it at the next sync.
- **Listens:** the total play count of the music on the player, recorded at each sync.

### 11.12 Podcasts (`podcasts.py`)

- **Subscribing:** per player, part of the profile (on the player). Search Apple's podcast directory (no account) or paste a feed (http/https only; read first, so a wrong address says so). Audio episodes only; video episodes are left out.
- **Keeping** (0.4.7):
  - A show gets its newest N (default 3, 1–50) when added, then every new one (dated on or after the oldest of those first N; the date is kept per player per show).
  - An episode leaves when fully played (any player, or ticked played in the app), or after 30 days on the player without being started. A started one stays until finished.
  - Episodes that left after 30 days are recorded ("dropped") and not put back.
  - "Started" = Apple's bookmark > 0, or a Rockbox log entry short of the played mark.
  - **Per-show "Only keep the latest":** its newest N unplayed; older ones leave as new ones come; played ones leave; no 30-day rule.
- **Played:**
  - Apple's play count or unplayed dot; Rockbox's log (played at 90 % or within its last minute; Rockbox's plays of episodes aren't counted as music plays); or ticked in the app.
  - Shared through `podcasts-played.json` (now on the server) and a copy on each player. Played on one player means played everywhere, so it leaves the others at their next sync and is never downloaded again.
- **At each sync:**
  - Feeds are checked while scanning, four at a time; a feed that can't be read leaves that show's episodes as they are, with a warning.
  - Played and unwanted episodes are removed with the other removals.
  - New ones are downloaded **after the music**, converted only if needed, written, and their download deleted at once. Anything not written is deleted at the end and downloaded again next time.
  - The space kept free is respected, and music goes first.
- **Plain players:** `Podcasts/<show>/<YYYY-MM-DD> - <episode>.<ext>`. MP3 as is; AAC, M4A, Ogg and Opus as they are if lossy files are kept, else MP3; anything else MP3.
- **iPods:** in the Podcasts menu (podcast media type, grouped by show, unplayed dot, resume position, skipped when shuffling, release date, show notes).
  - The record of episodes is saved just before Apple's database. A sync cut off between the two is put right next time: episodes the database lacks are fetched again, ones the record lacks are taken off, and leftover files are removed.
- **Records on the player:** `.musicsync/podcasts.json` (its episodes, the shows' dates, dropped, the played list).
- **The preview** lists episodes to add and remove. The sync view has a **Podcasts stage** after the music (downloading, written, removed as played).
- Episodes aren't sent to Jellyfin.

### 11.13 Skip list (`skiplist.py`)

- **The tree:**
  - Artists → albums (in release order when the folder has a year) → tracks, expandable.
  - A tick box per row shows what's skipped. An artist or album is partly ticked when only some of its tracks are skipped; ticking it skips all of them.
  - Tracks skipped by the all-players list show a distinct "all players" icon in every player's list.
- **Selecting like Dolphin:** click; Shift+click for a range; Ctrl+click to add or remove; Ctrl+A for all. Act on the selection from buttons, the right-click menu or shortcuts:
  - **Skip on this player**, **Skip on all players**, **Keep**.
  - **Keep** on something skipped on all players asks first, since it brings the track back on every player ("Some of this is skipped on all players. Keeping it takes it off the all-players list, so it comes back on every player at their next sync.").
- **The all-players list:** kept centrally (now on the server) and copied onto each player at sync (`.musicsync/skip-all.txt`), the newer copy winning, so the KDE app and another machine stay compatible during the change-over.
- **Paste a Skip List:** paste text or open a file (nano-sync's `nano-skip-list.txt` and `ipod-skip-list.txt` work as they are), into this player's list or the all-players list, added to it or replacing it ("Replace the list instead of adding to it"). Comment lines are kept.
- **Also:**
  - Find an artist.
  - Edit as Text (this list and the all-players list), keeping hand-written wildcard patterns (`Artist/Album (2020)/*`) and saying which one blocks a change.
  - The live count "on the player: N (of limit) · skipping K".
- **Performance:** each list is compiled into one pattern (`matcher`), about 30× faster than pattern by pattern.
- **Saving:** a save that fails (read-only, full or gone drive) shows `save_error`'s plain message, and the list is re-read as saved (0.5.5). In the new design, the player's own list is saved on the player through the connector. If the player isn't plugged in, save it on the server and write it at the next connection, saying so in the UI. Ask the user if that isn't wanted.
- **Files:** `.musicsync/skip.txt` (the player's own list, with its comment header) and `skip-all.txt` (the copy of the all-players list).

### 11.14 Skip-list suggestions (`suggest.py`, 0.4.0–0.4.2, 0.5.1)

- **Kinds:**
  - **Duplicates:** same artist and song on more than one album. The copy on the original album is kept: the earliest; a studio album over a compilation, best-of, various-artists or deluxe/anniversary/remastered edition; when years tie, the album with more tracks; a single's copy is never kept when an album has the song.
  - Live versions; demos and alternate takes; remixes and edits; instrumentals and karaoke; interviews and commentary.
  - Acoustic and unplugged (shown, not ticked).
  - Often skipped (iPods: at least 3 skips and more skips than plays, most skipped first, not ticked).
- **Matching:**
  - From folder and file names, and with Jellyfin its titles, years and lengths (copies whose lengths differ by over 10 s aren't duplicates).
  - Remaster/mono/stereo/bonus tags are ignored when comparing titles; generic titles (Intro, Interlude…) aren't duplicates; "Live and Let Die"-style titles aren't live.
  - A whole album of one kind ("Live at …", "Demos") is suggested as the album.
  - An album where at least 3 songs and at least half of it are on the artist's other albums is one row ("5 of 6 songs are on other albums (the rest stay)"); ticking it skips only the repeated songs.
  - Singles and EPs (named so; one or two tracks; or up to five tracks with the release named after one of its songs) whose songs are all on albums are one row. A B-side only on the single stays.
- **Using them:** Tick All / Untick All per group; Skip, or Skip on All Players, through the skip list; **Not a problem** stops one being suggested again (`skip-suggestions-dismissed.txt`, included in exported settings). Already-skipped tracks aren't suggested.

### 11.15 Overview, new music and notifications

- **New music since each player's last sync:**
  - After every finished sync, record the library's tracks and the skip list used (`save_library`).
  - At the "Check for new music" interval (hourly, daily, weekly or never; default daily), work out per player what's new since its own last sync and not skipped (`new_since_sync`, `new_albums`, `describe_new`: "1 Sabrina Carpenter album, 12 tracks and 1 John Mayer album, 13 tracks").
  - **One notification for all players**, only when something new has arrived since the last one (`new-music-told.json`): plain lines, the player name and then "• album" lines.
  - Counts on the players list, the player page and the overview.
- **Notifications** (now from the connector on each PC, and in the web app):
  - "Syncing <player>" ("Click to see how it's going.");
  - "<player> plugged in" ("Open Music Sync to sync it.") when set to ask;
  - "<player> won't all fit";
  - "<player> is in sync" (with "N left for lack of room" when some waited);
  - "<player>: sync stopped" (why, or "What was written is kept.");
  - "<player>: sync failed" (the error, or "See Music Sync for details.");
  - "New music since your last sync".
  - Optional and later: Web Push to the phone. Ask the user first.

### 11.16 Sync view, preview, finishing, summary

- Everything listed in 9.2 items 4 and 5, from today's `SyncView.qml`, `PreviewPage.qml` and `run.py` events (`plan_event`, `preview_event`, `progress_event`, `summary_event`, `finish_with_progress`).
- "Nothing new" results still show removals, playlists and notes.
- **The finishing notes** (cover art made again, plays sent, one genre each, warnings while saving) are added to the log after the plan's notes (0.4.10).
- **The after-sync hint:** what to do on the player afterwards, e.g. update Rockbox's database; not for RockWheel.
- **"Couldn't sync":** a `SyncError`'s plain explanation (source missing, wrong password, iPod model unknown, and so on).
- **The last-sync record** (`.musicsync/last-sync.json`, plus a copy on the server): when, what happened, the counts (songs, artists, albums, episodes and shows, file kinds, `listens`, `listens_sent`). Shown as "last sync today 16:41 · stopped early".

### 11.17 Settings: export and import

- **Export Settings…** writes one `.musicsync-settings` file, readable only by the user: the cfg (source, known players, app settings), `jellyfin.cfg`, `nas.cfg`, the all-players skip list, `podcasts-played.json`, `skip-suggestions-dismissed.txt`, the records behind last sync and new music, and the codec and no-art caches.
- **Import Settings…** shows what's in a file (summary: "music from smb://…, Jellyfin, 2 players"), asks before replacing, and only accepts Music Sync's own files.
- **In the new design:**
  - **Import accepts files exported from the KDE app.** That's the migration path (section 12).
  - Start-at-login now belongs to the connector.
  - Export also covers server-only settings, but never passkeys or connector tokens: those are re-made on a new server.

### 11.18 Plug-in behaviour and locks

- **The global auto-sync** ("Sync players when they're plugged in") and the per-player `on_plug` (Sync it / Ask first / Nothing), with `eject_after` ejecting after a clean plug-in sync.
- Pausing syncing from the connector's tray.
- One sync per player (a lock on the server); a second request says it's already syncing.
- **Mounting:** a known player that isn't mounted is mounted by the connector (`devices.ready`).
- Single instance per computer, now per connector.

### 11.19 Command line

As in 6.7. `music-sync --help` documents every command. Each long job takes `--events` for JSON lines.

### 11.20 Robustness kept from 0.4.5 onwards (see `docs/changes-0.4.5.md`)

- A first sync of an iPod with no database works (no crash).
- A damaged cfg is kept as `music-sync.cfg.damaged` and doesn't stop the app; damaged record files don't stop it either.
- The overview can't stick on "checking"; a stray line from a sync can't break the sync view; a sync that couldn't start doesn't show "starting" for ever; ffmpeg for podcasts doesn't read the sync's control input.
- Podcast feeds can only be http or https.
- **The read-only drive** (0.5.5): a plain message ("eject, check it for errors, plug it in again"), and lists re-read as saved.
- **errors.log** records unexpected errors with tracebacks, but not expected ones like the drive going away.

### 11.21 What the KDE app does that becomes the connector's, or is dropped

| Today | New version |
|---|---|
| Tray icon, start at login, close to tray, Quit while syncing | the connector |
| Notifications | the connector (and the web app) |
| Drive watching, mounting, ejecting (UDisks) | the connector |
| Music folder picker (desktop portal) | a server path chooser in the web app, limited to the mounted library root |
| Flatpak packaging, PKGBUILD for the app | the container image, plus the connector's packages |
| `import-nano-sync`, adopting nano-sync players | keep `adopt_all` in the engine; the one-off import command isn't needed again |

### 11.22 Changes made after 0.5.9 (lost before they were built): include them

1. **The time left after a sync stops.** The sync card showed "about 2h 16m left · done around 18:58" after a sync had stopped. The time left and "done around" now show **only while writing**: not while stopping, finishing or over. "elapsed" is always shown with the elapsed time.
2. **A rough room estimate says so.** The Room note said "about 197.5 GB to write" when the library came to about 130 GB on the iPod. A first estimate that clearly fits isn't checked against the FLAC files' real lengths, by design to save reading them, and it can be well out (high-resolution FLAC makes it high). The note now ends "…: it fits (easily, so the size to write is a rough guess from the files' sizes)".
3. **There's no "firmware" choice to change, so stop implying one.** The user said: "music sync currently has no way to change a player i set up the classic as apple firmware but i added rockbox later i cant change it". In fact Rockbox and RockWheel are found at every sync. So:
   - the switch is **"This is an iPod"**, described as "Music goes in Apple's layout and database, with its artwork, playlists and play counts. Rockbox or RockWheel on the same iPod is found at each sync, with nothing to set here: it plays the same music.";
   - Player settings shows **"Rockbox is on it"** or **"RockWheel x is on it"** when found, with a line on what that means;
   - the presets are renamed **"iPod classic"**, **"iPod Video, MP3 only"** and **"iPod (other models)"** (keys unchanged);
   - the CLI says "isn't set up as an iPod".
4. **Keep the PC awake during a sync** (offered after 0.5.9; now the connector's job, 7.1 item 6).

### 11.23 RockWheel: install, update, finish, uninstall (0.6.0)

Built in the KDE app in 0.6.0 (`musicsync/rockwheel/`, `helper/`, the design in `docs/superpowers/specs/2026-12-05-rockwheel-design.md`). The user: "i dont want 2 ipod management apps", so Music Sync does what RockWheel's own app does for his iPods. Keep every part of it:

- **What's on an iPod Video:** RockWheel and its version (or "your own build"), Rockbox, or Apple's firmware; whether an install didn't finish; the latest release (GitHub API `releases/latest`, kept an hour) and whether it's newer. iPod Video only (`Target: ipodvideo`, or USB `05ac:1209` with Apple's firmware). The photo and the classic are refused with a line saying why.
- **Install from:**
  - a release, by its exact tag, checked against `SHA256SUMS`/`SHA256SUMS-games`, cached by tag;
  - the user's own build (`rockbox.zip`, or a folder with one: he builds RockWheel from his own fork, including a feature that won't go upstream and will later need controls in this app).
- **The copy, exactly as RockWheel's app** (`core/src/install.rs`), with its names so either can finish the other's:
  - the zip checked first;
  - the room checked (bytes − replaced bytes + the largest replaced file + 40 MB);
  - another Rockbox moved aside to `.rockbox-old-<date>`;
  - the mark `.rockbox/.install-incomplete`;
  - each file as `.rw-new`, then renamed, in this order: the rest, `rockbox-info.txt`, `rockbox.ipod`, the games;
  - every file read back past the cache (O_DIRECT) and compared by CRC32 and size: rewritten once, then an error;
  - finally the mark removed, `.rw-new`/`._*` swept, the disk synced.
- **The disk** (first install and uninstall only; an update is files only, no password): the volume unmounted, then the whole disk opened read-write and exclusive, after the OS's own password dialog. On Linux that's UDisks `Block.OpenDevice`. On Windows the connector needs an elevated helper (UAC) for `\\.\PhysicalDriveN`, the way RockWheel's own Windows app does it.
  - **Checks:** a Windows-formatted iPod Video, Apple's firmware 1.3+ (osos version low byte ≥ 0x12), osos the first image, and a bootloader in the known table (Rockbox's v4.0 for the Video, by SHA-256).
  - **Order:** the firmware partition backed up to the computer and checked; the disk read again just before writing; ipodpatcher's own `add_bootloader`/`delete_bootloader` (vendored unchanged); the bootloader read back; the backup written back if it doesn't match.
- **In the server edition** the connector does all of the iPod-side work above, because it has the iPod. The server holds the release cache and the user's uploaded builds, and the web app shows the card and the dialog. Keep the same events: `phase`, `password`, `progress`, `result`, `error`.

---

## 12. Compatibility, migration and the change-over

- **On-player files keep their formats and names exactly**, and the server keeps writing them, so a player can still be synced by the KDE app during the change-over:
  - `.musicsync/`: `profile.json`, `skip.txt`, `skip-all.txt`, `last-sync.json`, `files.txt`, `kept.json`, `plays.json`, `podcasts.json`, `ipod-state.json` (with its pending note), `playlist-test.txt`;
  - Apple's `iPod_Control/...`;
  - Rockbox's `.rockbox/playback.log` (read, then cleared as today);
  - playlists.
  - Add fields only in backward-compatible ways: older readers ignore unknown keys, and `profile.from_dict` already drops unknown fields.
- **One writer at a time:**
  - If the KDE app has synced a player since the server last did (the iTunesDB hash or last-sync time differs from the shadow's), the server rebuilds its shadow before planning and says so in the log.
  - Never let both sync the same player at once: the KDE app's lock is local to its PC, so tell the user to quit the KDE app before using the connector on that PC. The connector warns if it sees the KDE app running.
- **Migrating:**
  - Settings: in the KDE app, Settings → Export Settings; in the web app, Import Settings.
  - iPod back-ups: optionally upload the KDE app's `ipod-backups` folder. On the Flatpak it's `~/.var/app/com.ballycon.MusicSync/data/music-sync/ipod-backups/`. Give the user a command or a page to do it.
  - The caches (`flac-lengths.json`, `skips/`) can be uploaded too; nothing breaks if they aren't.
  - Players bring their own profiles, lists and records with them.
- **Retiring the KDE app:** only when every item in section 11 is checked off and the user agrees. Then remove the Flatpak and its autostart entry (give the user the commands).

---

## 13. Deployment on TrueNAS SCALE

- **The image:** a multi-stage Dockerfile: build the web app, then a Debian slim runtime with Python, ffmpeg (libmp3lame), libgpod and libplist. Run as a non-root user (default UID/GID 568, configurable). Add a healthcheck (`/api/health`). Target size: as small as practical (aim under about 400 MB).
- **Where the image comes from:** the user can't push to a public registry (nothing published). Options:
  - build on the laptop and load it on TrueNAS;
  - a private registry the user already runs;
  - building on TrueNAS from a Dockerfile, if the Custom App flow supports it.
  - Ask the user which, and give exact steps for it.
- **Custom App YAML** (docker compose), with:
  - **Volumes:**
    - the music dataset → `/music:ro`;
    - an app dataset for `/data` (on the SSD pool, since it's small and busy);
    - a dataset for `/cache` (the conversion cache: ask which pool; Main is fine);
    - optionally a tmpfs or dataset for the working folder `/work`.
  - **Environment:** the timezone (`Europe/Dublin`), the trusted proxy address (NPM's), the public URL, and the log level. **No secrets in the YAML:** they're entered in the web app and stored in `/data` with mode 600.
  - **Ports:** one HTTP port for NPM to reach, e.g. 30080. Ask the user, avoiding clashes with their other apps. Nothing else is exposed.
  - **Resources:** CPU and memory limits sized for conversions (e.g. 8 CPUs, 4 GB) so it can't starve Jellyfin. Ask.
  - Restart unless stopped.
- **NPM:** a proxy host for the chosen hostname → `10.0.0.3:<port>`, with WebSockets on, SSL, and the advanced snippet in 10.1.
- **Pi-hole:** a local DNS record for the hostname → NPM (`10.0.0.21`). Their other local names use CNAMEs to `npm.local`; follow their pattern.
- **Cloudflare (optional):** a public hostname on the existing tunnel → NPM; an Access application; a service token for connectors. Write the steps; the user does them.
- **Updates:** a new image tag, and the user updates the Custom App. Database and config migrations run automatically at start-up and are logged.
- **Give the user a short `docs/deploy-truenas.md`** with every step.

---

## 14. Testing and verification

### 14.1 Test harnesses (rebuild them; the 0.5.x ones lived outside the repo)

- **A fake iPod:** a folder with `iPod_Control/Device/SysInfo` (`ModelNumStr: xC297`, `FirewireGuid: 0x000A270021155177`), tested with real libgpod in a container. Variants: iPod video (xA448), no SysInfo, wrong-kind model, a card-reader connection, RockWheel files (`rockbox-info.txt` with `covers_inbox`, `.rockbox/itunesdb.dat`), plain Rockbox.
- **A fake plain player:** an Echo Nano-like profile, and a custom one (FLAC, lyrics, art inside and cover.jpg, a Music folder, Rockbox plays).
- **A Jellyfin stand-in:** playlists, favourites, plays, NormalizationGain, both addresses; failures.
- **An SMB stand-in** that enforces the credits limit (for `library.Share`).
- **A connector simulator:** a test connector that serves a local folder as a player over the real protocol. It can inject drive removal mid-file, mid-database, and between the database and the records; slow writes; network drops; reconnection; and a full drive.
- **A test library:** small real audio files (FLAC 16/44.1, 24/96, MP3 VBR/CBR, AAC, ALAC, Ogg, Opus, WAV), covers in folders and embedded, `.lrc` files, multi-genre tags, singles, live albums and duplicates for suggestions.

### 14.2 Parity tests against 0.5.9 (the key check)

For each harness scenario, run the **0.5.9 engine** (from the user's existing repo, against a mounted test folder) and the **new server** (through the connector simulator) on identical inputs, and compare:
- **Plain players:** the same files with the same bytes, the same playlists, the same `.musicsync` records apart from timestamps.
- **iPods:** the same iTunesDB contents (compare libgpod's parsed view: tracks, fields, playlists, smart rules, podcasts, signatures), the same ArtworkDB pictures, and the same records.
- **Events:** the same notes, warnings and counts, apart from the wording changes in 11.22.
- **Scenarios** (from the 0.5.x suites):
  - first sync; second sync (nothing to do); name-style changes (renames);
  - scope playlists, with whole albums and keep tracks;
  - the ALAC switch; Sound Check from tags and from Jellyfin; lyrics catch-up; gapless fill; smart playlists; one genre each;
  - podcasts (add, played, 30-day drop, latest-only);
  - won't fit (ask, fit, stop, remembered); space kept free reached;
  - Redo Cover Art; restore a back-up; cut-short files; stray files; vanished files; drive gone;
  - Rockbox plays; RockWheel; a stop at each phase.

### 14.3 Real-hardware tests (the user does these; give exact steps each phase)

- **The Echo Nano on CachyOS, then on Windows:** a sync and nothing-new; the skip list; playlists.
- **The iPod classic 7th gen:**
  - a sync of a few albums, then a large one; the database signed and accepted by the iPod (music shows), covers right;
  - lyrics; gapless; Sound Check; smart playlists;
  - plays both ways with Jellyfin;
  - Check iPod; Redo Cover Art; restore a back-up;
  - Rockbox's play log merged.
- **The iPod video with RockWheel:** plays come back once, ratings, smart playlists, podcasts, covers, Sound Check (the open checklist).
- Plug-in auto-sync, eject after, won't fit with the question answered from the phone, a stop, a drive pulled mid-sync, the laptop staying awake, and a sync over WireGuard.

### 14.4 Performance and accessibility budgets (checked in CI where possible)

- **Server:** idle memory under about 150 MB; idle CPU about 0; a "nothing new" sync of the classic (15,600 tracks) planned in under about 10 s with warm caches; no change in parity outputs.
- **Connector:** under about 15 MB binary, under about 30 MB idle memory, no idle CPU. Writes at the drive's speed: the iFlash classic took 15–20 MB/s with the KDE app, and the connector shouldn't be slower.
- **Web app:** initial JavaScript under about 150 KB gzipped; skip-list scrolling smooth at 20,000 rows; axe-core clean; keyboard-only and screen-reader passes on the main flows (sync, skip list, settings).

---

## 15. Phases

Stop after each phase for the user to test and agree.

0. **Prove the hard part.** Shadow iPod plus libgpod plus applying the changes through a simulated connector. Signing, artwork deltas measured, every cut-off point checked. Report the findings, including how much `.ithmb` data a typical sync rewrites. **Decision for the user:** go ahead with the design, or adjust.
1. **Server core.**
   - The `PlayerFS` refactor, the server process, workers, events over WebSocket, the CLI.
   - The connector simulator, and the parity suite passing.
   - The container image runs locally.
   - Nothing for real players yet.
2. **CachyOS connector.** Pairing, drive watching, file operations, transfers, keep-awake, tray, notifications, eject, the PKGBUILD. A minimal web page to start a sync and watch it. Real tests with the Echo Nano and the classic.
3. **The full web app.** Every page in 9.2 and every feature in section 11 reachable. Sign-in with passkeys. Accessibility and performance budgets met.
4. **Windows 11 connector.** Real tests on the user's Windows 11 with the same players.
5. **Deployment and migration.** TrueNAS Custom App, NPM, Pi-hole, optionally Cloudflare; import of the KDE app's settings and back-ups; docs.
6. **Conversion cache and converting ahead.** Measured, with gapless parity proven. Then **retire the KDE app** when the user agrees.

**Questions for the user, to ask at the phase where each matters:**
- the hostname;
- the dataset paths for `/music`, `/data` and `/cache`, and the cache size cap;
- the container port and resource limits;
- how the image gets to TrueNAS;
- whether sign-in may be skipped on the LAN;
- whether to set up Cloudflare Access now;
- Web Push or not;
- the web app's framework (after you propose one);
- the version number for the first server release (suggest 0.6.0).

---

## 16. Not in scope now (don't build; don't design them out)

These are agreed designs, kept in the spec:
- **A music player inside the app**, laid out like Finamp's: mini player, big player, queue, played straight from the library.
- **Rockbox themes and Rockbox updates,** shelved until there's a stable platform to test on.
- **Video podcasts** on the iPod video.
- **An Android app.**
- **The Steam Deck connector,** later.

Also separate projects, not part of this build:
- a Linux installer for RockWheel (designed, paused);
- a RockWheel port to the iPod classic (only if its developer doesn't add it).

---

## 17. Quick facts

| Item | Value |
|---|---|
| App ID | `com.ballycon.MusicSync` |
| Licence | GPL-3.0-or-later ("2026 Ballycon") |
| Current version | 0.5.9 (19 Nov 2026) |
| Existing code | `~/src/music-sync` on the laptop |
| Server | TrueNAS SCALE, `10.0.0.3`, Ryzen 5 5600X, 64 GB |
| Library | dataset `userShares/Music` on pool `SSD` (confirm the path), mounted read-only |
| Jellyfin | `http://10.0.0.3:30013`, user `harry42203` (API key entered in the app) |
| DNS / proxy | Pi-hole `10.0.0.2`; NPM `10.0.0.21`; Cloudflare Tunnel in front of NPM; WireGuard on the router |
| PCs | CachyOS (KDE Plasma, fish) and Windows 11 |
| iPod classic 7G | MC297, USB `05ac:1261`, FireWire ID `000A270021155177`, 512 GB iFlash, Apple firmware 2.0.4 + Rockbox 4.0 |
| iPod video 5.5G | USB `05ac:1209`, model xA448, RockWheel 2.0.1, dying 80 GB drive (flash card coming) |
| Echo Nano | plain folders, 8,192-track limit |
| libgpod picture bytes per track | video 100,000; classic / nano 3G 276,608; nano 4G 313,736 |
| Biggest pictures | classic 320×320 (format 1060); video 200×200 |
| Room numbers | DB 4 MB + 4 KB/track; plain players 8 MB; cover inside 64 KB; cover.jpg ≤256 KB; MP3 V0/V2/V4 = 260/205/175 kbps; ALAC ×1.06; typical lossless 900 kbps |
| ETA | shown after 5 files and 60 s |
| Back-ups kept | 5 |
| Lyrics catch-up | 200 per sync |
| Podcasts | keep 3 by default (1–50); 30 days unstarted; played at 90 % or the last minute |
