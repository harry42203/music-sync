# Music Sync

**Music Sync keeps portable music players in sync with your music library.** Plug a player in and it syncs: new music goes on, converted to what the player can play; music you've removed comes off; whatever you've chosen to skip stays off. It's a KDE app (Kirigami) with a tray icon, and also a command line.

It works with:
- **iPods with Apple's firmware:** video, classic (6th–7th gen, with the signed database they need), nano 3G–6G. It writes Apple's own database through libgpod, with cover art, playlists, smart playlists, podcasts, gapless playback, lyrics and Sound Check.
- **iPods running Rockbox or RockWheel,** alongside Apple's firmware.
- **Plain USB and SD-card players,** such as the Snowsky Echo Nano, with numbered or title-only file names, albums written in order, and playlists.
- **Rockbox players** with plain folders.

The music comes from **a folder or a NAS share** (read only, over SMB, by the app itself). **Jellyfin** is optional: it supplies playlists, favourites, play counts and loudness, and gets the players' plays and favourites back.

> **Version 0.5.9** (19 Nov 2026). Private repository. Licence: GPL-3.0-or-later.
> A server edition (one server, a web app and small connectors for Windows and Linux) is planned: see [`docs/server-brief.md`](docs/server-brief.md).

---

## What it does

**Syncing**
- Converts what a player can't play: lossless to MP3 (V0, V2, V4 or CBR), or keeps lossless as FLAC (plain players) or ALAC (iPods). Covers go inside each file and/or as `cover.jpg`, at the size you choose.
- Writes only what's new or changed, renames files instead of rewriting them when you change the naming style, and removes what's gone.
- Writes albums whole and in track order for players that list files in copy order.
- Conversions run in parallel, with one writer keeping the player's writes in order.
- **Checks there's room first.** It estimates the converted size and asks "Sync what fits / Don't sync" when it won't all fit, with "Remember this choice". It always keeps the space you set free, plus room for the iPod's database and cover art.
- **A live sync screen:** progress, what's converting, write speed, the time left and "done around 19:47", stop safely, then a summary.

**Choosing what goes on**
- **Skip lists:** per player and for all players, in a Dolphin-style tree (Shift/Ctrl selection, find, edit as text, paste an old list).
- **Suggestions:** duplicates (keeping the original album's copy), live versions, demos, remixes, instrumentals, interviews, acoustic versions, and tracks you often skip on an iPod.
- **"Only Jellyfin playlists and favourites"** for small players, optionally with whole albums, and optionally keeping tracks after they leave a playlist.
- A track limit per player.

**Jellyfin, plays and favourites**
- Copies Jellyfin's playlists and a Favourites playlist.
- Plays and favourites go both ways (Apple's play counts and ratings, Rockbox's play log and Favourites playlist), without ever counting a play twice.
- Works without Jellyfin too: plays are kept on the player and sent when Jellyfin is set up.

**harmonie: Instant Mix and Personal Mixes** (optional)
- At each sync, asks [harmonie](https://github.com/mxschll/harmonie) to scan for new music and keeps a copy of its analysis on the computer, so syncs never wait for it.
- Writes RockWheel's **Instant Mix** file to iPods running a [RockWheel](https://github.com/ssarkisy/RockWheel) build with Instant Mix, with each song's styles, for mixes that keep to a genre and **Daily Mixes** made on the iPod.
- Makes weekly **Personal Mixes** in Jellyfin, one per style you play most.

**iPods**
- Apple's layout and database through libgpod, signed with the iPod's FireWire ID where Apple's firmware needs it (iPod classic, nano 3G/4G).
- Cover art in Apple's menus; **gapless playback**; **lyrics** on Now Playing (from `.lrc` files, with a New Lyrics playlist); **Sound Check** from ReplayGain tags or Jellyfin's loudness scan.
- **Live smart playlists:** Recently Added, Most Played, Recently Played, Never Played, Not Heard in a While.
- **One genre per track** on Apple's menus, without touching your files' tags.
- **Database back-ups** at every sync, with Restore a Back-up.
- **Check iPod:** database, files, signature and cover art, with what fixes each problem.
- **Redo Cover Art,** and recovery from drives that drop out or files left cut short.

**Podcasts**
- Search Apple's directory or paste a feed. New episodes are downloaded at each sync, played ones are removed, and unstarted ones leave after 30 days. Or keep only a show's latest episodes.
- On iPods they appear in the Podcasts menu, with resume positions.

**Everything else**
- An overview of your players, library and Jellyfin, and a notification when there's new music since a player's last sync.
- Plug-in auto-sync per player (sync, ask or nothing), ejecting when finished.
- Every player's settings live on the player, so any computer syncs it the same way. Export and import moves the computer's own settings.

The full list, with how each part behaves, is in the [user guide](docs/user-guide.md).

---

## Install

### Flatpak (the main way; works on Arch, Fedora, Ubuntu, the Steam Deck…)

```fish
cd ~/src/music-sync
packaging/flatpak/build.sh --install
flatpak run com.ballycon.MusicSync
```

`build.sh` needs `flatpak`, `flatpak-builder`, `git` and `python3` (on Arch: `sudo pacman -S --needed flatpak flatpak-builder git python`). The first build takes a while: ffmpeg (with LAME) and libgpod are compiled from source. It writes `dist/music-sync.flatpak`, which installs anywhere with `flatpak install music-sync.flatpak` or by opening it in Discover.

The command line inside the Flatpak:

```fish
flatpak run --command=music-sync com.ballycon.MusicSync --help
```

### Arch / CachyOS package (alternative)

```fish
cd ~/src/music-sync/packaging/arch
makepkg -si
```

The details, including updating, development set-up and making a release, are in [docs/building.md](docs/building.md).

---

## First run

1. **Settings → Music source:** a folder, or a NAS share (server, share, user and password; **Test**, then **Save**). The music is only ever read.
2. **Settings → Jellyfin (optional):** a local and/or a remote address, user and API key, then **Test**.
   **Settings → harmonie (optional):** its address and API key, then **Test**, for Instant Mix and the mixes.
3. **Add Player:** plug the player in, choose its drive, pick a preset (e.g. *iPod classic*, *Snowsky Echo Nano*), and name it. Then check its settings. For an iPod classic, enter its model number (Settings → About on the iPod, e.g. MC297).
4. **Preview,** then **Sync.** From then on it syncs whenever it's plugged in, unless you change that.

---

## Documentation

| Document | What's in it |
|---|---|
| [docs/user-guide.md](docs/user-guide.md) | Every screen and setting, and how each feature behaves |
| [docs/cli.md](docs/cli.md) | The `music-sync` command line, command by command |
| [docs/files-and-formats.md](docs/files-and-formats.md) | Every file Music Sync keeps, on the computer and on players |
| [docs/architecture.md](docs/architecture.md) | How the code is organised and how a sync works, for working on it |
| [docs/building.md](docs/building.md) | Building, installing, developing, testing and releasing |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Problems seen so far and what fixes them |
| [CHANGELOG.md](CHANGELOG.md) | What changed in each version |
| [docs/music-sync-app-spec.md](docs/music-sync-app-spec.md) | The full design history: every request and decision since 0.1.0 |
| [docs/server-brief.md](docs/server-brief.md) | The plan for the server edition (TrueNAS, web app, Windows/Linux connectors) |
| [docs/rockwheel-tracking.md](docs/rockwheel-tracking.md) | Keeping up with RockWheel releases |
| [docs/README.md](docs/README.md) | Index of all the docs, including notes and history |

---

## Licence

Music Sync is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version. See [`LICENSE`](LICENSE). Copyright 2026 Ballycon.
