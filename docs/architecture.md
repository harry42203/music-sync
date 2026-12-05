# Architecture

How Music Sync is put together, for working on it. The design history (why each part is the way it is) is in [music-sync-app-spec.md](music-sync-app-spec.md).

## Overview

```
 ┌──────────────── KDE app (musicsync/app) ────────────────┐
 │ QML pages (Kirigami, Kirigami Addons)  ⇄  backend.py     │
 │ tray, notifications, single instance,  (PySide6 slots,   │
 │ drive watching                          properties)       │
 └───────────────┬──────────────────────────────────────────┘
                 │ starts one process per sync / preview / check:
                 │   music-sync sync PLAYER --events
                 │ reads JSON-line events on stdout, writes control words on stdin
 ┌───────────────▼──────────────────────────────────────────┐
 │ sync engine (musicsync/*.py)                              │
 │ run.py → engine.py (plan, plain players) / ipodsync.py    │
 │ runner.py (conversions + ordered writer), room.py, …      │
 │ library.py (Folder | Share/SMB)   jellyfin.py   gpod.py   │
 │ system.py: the platform layer (UDisks, sysfs, files)      │
 └───────────────────────────────────────────────────────────┘
```

- **The engine knows nothing about the app.** The command line (`cli.py`) drives it directly; the app drives it through a subprocess. A failing sync can't take the app down, and two players can sync at once.
- **Everything OS-specific is in `system.py`** (and `paths.py` for locations): drives, mounting, ejecting, USB details, write figures, hidden files, autostart, locks. Paths inside the engine always use `/`. A Windows version would fill in that layer; the server edition ([server-brief.md](server-brief.md)) replaces it with a connector.
- **The profile is on the player.** `profile.py` reads and writes `.musicsync/profile.json`; `settings.py` holds only the computer's own settings.

## Modules

| Module | Responsibility |
|---|---|
| `cli.py` | Argument parsing and the command line's output; `--events` JSON lines |
| `run.py` | One sync from start to end: scan → plan → (room check, won't-fit question) → apply → finish; turns progress into events; `done_around`; the text output for terminals |
| `context.py` | `C`: the shared state of one sync (profile, destination, source, Jellyfin, flags, the answers queue) |
| `engine.py` | `configure`, `prepare` (the plan), `choose_action`, names, ownership (`files.txt`, `adopt_existing`, `adopt_all`), stale files, renames, playlists, playlist test, last-sync records, new music, plays for plain players, `finish` for plain players, `log_error`, `player_gone` |
| `ipodsync.py` | The iPod side: plan against Apple's database, `new_path`, `intact`, `orphans`, `apply`, `finish` (database, playlists, smart playlists, gapless, lyrics, Sound Check, genres, podcasts, plays), `settle_pending`, `merge_rockbox` |
| `gpod.py` | libgpod through ctypes: database, tracks, playlists, smart playlists, artwork, the device and SysInfo API, `identify` (model, FireWire ID, signing), `ART_BYTES` |
| `runner.py` | Parallel conversions into a working folder, one writer copying finished albums onto the player in order, covers made once per album, the per-album fit check, stop handling |
| `room.py` | The room estimate before writing; FLAC lengths from STREAMINFO; `check`, `trim` |
| `media.py` | ffprobe (tags, codecs, art) and ffmpeg argument building |
| `mp3info.py` | MP3 frame and LAME/Xing header reading for gapless; ID3 USLT lyrics writing |
| `plays.py` | Plays and favourites: Rockbox's log, the Favourites playlist, `reconcile_track`, sending to Jellyfin, the player's own store |
| `podcasts.py` | Feeds, Apple's directory search, the keep rules, downloads, writing to plain players and iPods, the shared played list |
| `skiplist.py` | Skip lists: parsing, `matcher` (one compiled pattern per list), the all-players list, pasting |
| `suggest.py` | Skip-list suggestions |
| `genres.py` | One genre per track on the iPod |
| `backups.py` | iPod database back-ups and restore |
| `ipodcheck.py` | Check iPod (read only), including the ArtworkDB and `.ithmb` parsing |
| `rockwheel/` | RockWheel on an iPod Video (0.6.0): `version` and `archive` (what may be written from a zip), `release` (GitHub: the latest release, files by exact tag, checked against SHA256SUMS) and `source` (one's own build; the known bootloaders), `install` (room, the mark, temporary names and renames, the uncached read-back check), `disk` (UDisks' OpenDevice; the helper; firmware backup, write, read-back, restore), `jobs` (status, install, uninstall) |
| `helper/` (C) | `musicsync-ipodpatcher`: ipodpatcher's code from RockWheel 2.2.1 (`helper/ipodpatcher/`, unchanged) with `ipodio-fd.c`, its disk I/O on a descriptor the app passes on (`--fd N`); `info` (JSON), `add-bootloader`, `delete-bootloader` |
| `jellyfin.py` | Jellyfin's API: connect (local, then remote), playlists, favourites, plays, NormalizationGain, `map_path` |
| `library.py` | The library: `Folder` and `Share` (SMB via smbprotocol, one request per server at a time), `walk_library`, `head` |
| `devices.py` | Finding players among the drives; `ready` (mounting a known one) |
| `profile.py` | `Profile`, presets, reading and writing profiles, `has_rockbox`, `rockwheel_version`, `ipod_model_hint` |
| `settings.py` | The computer's cfg and the private Jellyfin and NAS files |
| `transfer.py` | Export and import of settings |
| `names.py` | Names, sanitising for filesystems, natural sorting |
| `paths.py` | Where things live (config, cache, data, runtime) |
| `system.py` | The platform layer (see above): UDisks over D-Bus (jeepney), sysfs USB details, `write_atomic`, `save_error`, `Watch` (write speed, data waiting), autostart |
| `app/backend.py` | The bridge to QML: players list, sync processes and their events, notifications, settings, skip list model, suggestions, podcasts, overview, new music |
| `app/qml/*.qml` | The pages: `Main`, `PlayersPage`, `OverviewPage`, `PlayerPage`, `SyncView`, `PreviewPage`, `ProfilePage`, `AddPlayerPage`, `SkipPage`, `SuggestionsPage`, `PodcastsPage`, `ShowPage`, `SettingsPage`, `Tray`, `Notifier`, `ClosableTitle` |

## How a sync runs

1. **Start** (`run.py`): take the player's lock, load its profile, connect to the library and, if set up, Jellyfin. Emit `phase: scanning`.
2. **Plan** (`engine.prepare`):
   - iPods first: open Apple's database, settle any `pending` note from a cut-off sync, and back up the database and records to the computer (`backups.py`).
   - Walk the library. For each track, apply the skip lists, the scope (playlists, whole albums, kept tracks), and `choose_action`.
   - Compare with what's on the player: `files.txt` and the folder on plain players; Apple's database plus `ipod-state.json` on iPods.
   - The result is the plan: jobs to write, renames, removals, playlists, podcasts, notes and warnings. Emit `plan`.
3. **Room check** (`room.check`):
   - Estimate the size, and compare it with the room on the player.
   - If it won't fit, follow `when_full`: ask (emit `wontfit` and wait for `fit` or `nofit` on stdin), trim the plan to what fits (`room.trim`), or stop.
4. **Apply:**
   - Renames and removals first.
   - Then `runner.py`: conversions in parallel, and one writer copying each finished album in order, checking each album fits first.
   - Then podcasts.
   - Progress events throughout.
5. **Finish:**
   - Plain players: playlists, plays, the `files.txt` manifest and the last-sync record.
   - iPods (`ipodsync.finish`): add the written tracks, take off removed ones, playlists, smart playlists, gapless, lyrics, Sound Check, genres, plays, then save the database (libgpod writes the iTunesDB, artwork and SysInfo), then the records, then send plays to Jellyfin.
   - Emit `summary`.
6. **Eject**, if asked.

## Safety design

- **Never double-count a play:**
  1. A `pending` note is saved in `ipod-state.json` before Apple's database is saved.
  2. Plays are sent to Jellyfin only after the database and the player's record are saved.
  3. `settle_pending` finishes the job at the next sync, if a sync stopped between the two.
- **The order of writes:** the music first, Apple's database after it, then Music Sync's records. A cut-off sync leaves stray files (removed next time) or missing ones (written next time), never a database pointing at nothing it can repair.
- **SysInfo:** the model is written before the database is read. The FireWire ID is saved by libgpod straight after the database it signed.
- **Room for the pictures:** libgpod writes cover art when the database is saved, after all the music. The writer keeps room for it, so the drive can't fill up just then.
- **Records are written atomically** (`system.write_atomic`).
- **A save that fails** on a read-only, full or vanished drive gives `system.save_error`'s plain-words message.
- **A drive that drops out** (0.5.9): written tracks whose file has gone are left out of the database. A vanished drive (`engine.player_gone`, comparing the folder's filesystem with `C.dest_dev` from the start) gives a plain note, not an error report.
- **Only Music Sync's own files** on plain players (`files.txt`) and its own tracks and playlists on iPods are ever changed.
- **RockWheel** (0.6.0), as RockWheel's own app does it:
  - everything that can refuse (the model, the zip, the room, the bootloader file) refuses before the password or any write;
  - files go under a temporary name and are renamed, `rockbox.ipod` last, with the mark `.rockbox/.install-incomplete` until the copy is read back past the cache and checked;
  - the disk is only ever opened through UDisks after the system's password dialog, and only while the volume is unmounted (O_EXCL);
  - the firmware partition is copied to the computer and checked before the bootloader is written or removed, the disk is read again just before writing, and the bootloader is read back afterwards, with the copy written back if it doesn't match;
  - the helper does the disk work with ipodpatcher's own code, tested byte for byte against ipodpatcher's own tool.

## The app

- `app/main.py` creates the QApplication (needed for Breeze and the tray), keeps a single instance (`paths.instance_socket`), loads `Main.qml` and exposes `backend`.
- `backend.py` owns the players list (rebuilt from UDisks signals and the cfg), runs syncs as `QProcess`es (one per player), parses their events into properties the pages bind to, answers the won't-fit question, and sends notifications through KNotifications (in a Flatpak, through the notification portal, which carries plain text only).
- **Pages** are opened with `applicationWindow().openFrom(page, "Name", props)`. The QML can't be run where the code is usually written, so QML changes are tested on the laptop.

## The Flatpak

- KDE runtime 6.11 with the PySide6 base app.
- Bundled and built from source: ffmpeg 7.1 with LAME (a private static copy), libgpod 0.8.3 with libplist 2.6, jeepney and smbprotocol from pip, and the RockWheel helper (`helper/`, built with make in the music-sync module).
- **Permissions:**
  - network, for the NAS and Jellyfin;
  - `/run/media` and `/media`, for players;
  - `xdg-music` and `/mnt` read-only, for the library;
  - UDisks on the system bus (which also lets the system open an iPod's disk for RockWheel's bootloader, after its password dialog);
  - the tray.
- Other music folders come in through the file-chooser portal. Start at login goes through the Background portal.

See [building.md](building.md).
