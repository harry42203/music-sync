# Changelog

What changed in each version of Music Sync, newest first. The same notes are in the Flatpak's metainfo (`packaging/flatpak/com.ballycon.MusicSync.metainfo.xml`); the full story of each change (what was asked, why, how it was tested) is in [docs/music-sync-app-spec.md](docs/music-sync-app-spec.md).

## Not built yet

Changes designed after 0.5.9 and listed in [docs/server-brief.md §11.22](docs/server-brief.md); not in this code (0.6.0 added RockWheel only):

- The time left and "done around" only show while a sync is writing (the Stopped card kept showing them).
- The Room note says when its size is only a rough guess (an estimate that clearly fits isn't checked against the FLAC files' real lengths).
- "This is an iPod" instead of "This is an iPod (Apple's firmware)", Player settings showing "Rockbox/RockWheel is on it", and presets renamed "iPod classic", "iPod Video, MP3 only" and "iPod (other models)" (Rockbox and RockWheel were always found at each sync; the wording suggested otherwise).
- Keeping the computer awake during a sync.

## 0.6.0 (2026-12-05)

RockWheel can be installed, updated and taken off from an iPod Video's page (or with `music-sync rockwheel`). It installs the latest release from GitHub, checked against its checksums, or your own build from its `rockbox.zip`.
- **Updates** copy RockWheel's files the careful way RockWheel's own app does: each under a temporary name, `rockbox.ipod` last, a mark until it's done, and every file read back and checked. An update that's cut off is finished next time.
- **A first install** also writes the bootloader, with ipodpatcher's own code, after your system asks for your password. A copy of the iPod's firmware area is kept on the computer first, and put back if the bootloader doesn't read back right.
- **The page says when a newer RockWheel is out.**
- **The extra games** can be kept, put on or taken off.

A sync no longer starts while Check iPod, a restore or a RockWheel job has the iPod. The project now has a `tests/` folder (pytest).

## 0.5.9 (2026-11-19)

An iPod sync whose drive drops out near the end is handled: tracks written but gone from the iPod by the end are left out of Apple's database (and written again next time) instead of the database not being saved at all, and when the iPod's drive has gone altogether the log says so in plain words rather than with an error report.

## 0.5.8 (2026-11-18)

RockWheel on an iPod video is recognised. It plays from Apple's database, so Music Sync no longer writes Rockbox copies of the playlists to it or reads Rockbox's play log (its plays and ratings come back through Apple's Play Counts, and reading both would count them twice), and doesn't remind you to update Rockbox's database. The sync's log, the player's page and Check iPod say it's there.

## 0.5.7 (2026-11-18)

The time a sync should be done says the day when it isn't today ("tomorrow 09:12", "Sat 16:14"), and the time left only shows once there's enough to go on (5 files and a minute in), instead of a wild guess from the first track or two.

## 0.5.6 (2026-11-18)

An iPod sync writes again any track whose file on the iPod is shorter than its database says (cut off when the iPod lost power or was unplugged mid-write, or emptied by a filesystem check), and Check iPod lists them as "Cut-short files".

## 0.5.5 (2026-11-18)

When a change to a skip list can't be saved on the player (its drive gone read-only, full or unplugged), the app says why in plain words and shows the list as it's saved, instead of failing.

## 0.5.4 (2026-11-18)

Room on the player, checked before a sync writes anything:

- Each sync estimates what the music will take after converting (FLAC lengths are read from the files' headers, once), plus room for an iPod's database and cover art, and compares it with the space left.
- If it won't all fit, the app asks: Sync What Fits (whole albums, in order, the rest waiting for room) or Don't Sync. Tick Remember this choice and later syncs, plug-in ones too, do the same without asking. The player's settings have it too ("If it won't all fit").
- While writing, an iPod sync now keeps room for the cover art libgpod makes at the end (about 270 KB a track on an iPod classic), so the drive can't fill up just as the pictures are written.
- The sync screen and the players list show the time a sync should be done.

## 0.5.3 (2026-11-18)

Two new settings for players that only get your Jellyfin playlists and favourites:

- Whole albums: every album with a track in a playlist or favourites goes on whole, so favouriting one song of a new album brings all of it.
- Keep tracks after they leave the playlists: tracks stay on the player when they're taken out of a playlist or unfavourited, until you put them on the skip list.

## 0.5.2 (2026-11-18)

The iPod classic (Apple's firmware):

- Its database is signed with the iPod's FireWire ID, which Apple's firmware on the iPod classic needs before it shows any music. Music Sync reads the ID from the iPod's USB connection and records it on the iPod.
- The iPod classic doesn't record its own model, so enter its model number in its player settings (Settings → About on the iPod shows it, e.g. MC297). A sync that needs it says so, and changes nothing until it's there.
- When an iPod's storage is moved to another iPod, the FireWire ID left from the old one is put right at the next sync, and a model of the wrong kind is reported.
- An "iPod classic" preset, with album art made at 320 pixels for its Now Playing screen. A sync warns when the art is made smaller than the iPod shows it.
- Check iPod shows the kind of iPod, its FireWire ID and model, and whether its database is signed.

Rockbox playlists and .lrc lyrics files are only written to an iPod that has Rockbox on it.

## 0.5.1 (2026-11-13)

More for the iPod (Apple's firmware):

- Its database is backed up on this computer at the start of every sync (the last five different copies), and "Restore a Back-up" on its page puts one back.
- "Check iPod" looks for problems with its database, music files and cover art, and says what fixes them. It changes nothing.
- The skip list's suggestions include tracks you often skip on the iPod.

## 0.5.0 (2026-11-13)

New for the iPod (Apple's firmware):

- Gapless playback: albums play without a gap between tracks. Tracks already on the iPod are set up at the first sync.
- Lyrics on the Now Playing screen, from the .lrc files next to the tracks in your library. Tracks already on the iPod get them a couple of hundred per sync, favourites and the most played first. A New Lyrics playlist holds the latest ones, so you can check them.
- Sound Check for tracks without ReplayGain tags, from Jellyfin's loudness scan (its Audio Normalization task).
- Smart playlists that the iPod keeps up to date itself as you listen: Recently Added, Most Played, Recently Played, Never Played and Not Heard in a While.

## 0.4.10 (2026-11-13)

A finished sync's log now also shows what happened while it was finishing, such as cover art made again, listens sent to Jellyfin, and any warnings.

## 0.4.9 (2026-11-13)

A player's page shows its music's total listens, and how many listens went to Jellyfin at the last sync, on players that count plays.

## 0.4.8 (2026-11-13)

iPod: "Redo Cover Art" makes every track's picture in Apple's menus again from your library, without rewriting the music. Use it when tracks show the wrong album's picture.

## 0.4.7 (2026-11-13)

Podcasts: every new episode goes on the player and leaves once it has been played, or after 30 days on the player if it was never started. Episodes you've started stay until you finish them. Each show can be set to only keep its latest episodes instead.

## 0.4.6 (2026-11-13)

On the iPod, each track gets one genre instead of every combination of genres becoming a genre of its own. Each track gets the genre from its list that most music on the iPod shares.

## 0.4.5 (2026-11-13)

A tidy-up of the code for stability and speed. Nothing looks or works differently, but several rare failures are fixed: the first sync of an iPod with no music database, the NAS connection being closed under another part of the app, a mistyped podcast address leaving the page waiting, and the overview getting stuck after an unexpected error.

## 0.4.4 (2026-11-09)

"On the player" is laid out like the iPod's Music menu: Tracks, Artists, Albums, Podcasts.

## 0.4.3 (2026-11-09)

Each player's page shows what's on it as of its last sync: songs, artists, albums, podcast episodes, and MP3 versus lossless files.

## 0.4.2 (2026-11-09)

Suggestions: a single's copy of a song is never the one kept when an album has it.

## 0.4.1 (2026-11-09)

Suggestions: a re-release or best-of that's mostly songs from other albums is one row; a full album is kept over a single of the same year.

## 0.4.0 (2026-11-09)

Skip list suggestions: duplicates, live versions, demos, remixes, instrumentals and interviews, ready to skip in a few clicks.

## 0.3.3 (2026-11-09)

Syncing from a NAS share no longer fails tracks with "Request requires 1 credits but only 0 credits are available".

## 0.3.2 (2026-11-09)

The new-music notification is plain text in the Flatpak (no tags showing). The version number is shown at the bottom of Settings.

## 0.3.1 (2026-11-09)

iPods: podcast episodes appear only under Podcasts, not in Songs, Artists and Albums.

## 0.3.0 (2026-11-08)

Podcasts: search or paste a feed, choose how many new episodes each player keeps; played episodes are removed at the next sync. Now free software (GPL-3.0-or-later).

## 0.2.2 (2026-11-08)

Reading a NAS share is many times faster. Clearer messages when the NAS password isn't saved.

## 0.2.1 (2026-11-08)

Export and import settings, to move them to another computer or from the Arch package to the Flatpak.

## 0.2.0 (2026-11-08)

First Flatpak release: built-in NAS connection, works on the Steam Deck and other distros.
