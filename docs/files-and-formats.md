# Files and formats

Every file Music Sync keeps, where, and what's in it. Paths are for Linux. In the Flatpak, `~/.config/music-sync` becomes `~/.var/app/com.ballycon.MusicSync/config/music-sync`, `~/.cache/music-sync` becomes `~/.var/app/com.ballycon.MusicSync/cache/music-sync`, and `~/.local/share/music-sync` becomes `~/.var/app/com.ballycon.MusicSync/data/music-sync`.

The music library itself is only ever read.

---

## On the computer

### Settings: `~/.config/music-sync/`

| File | What | Notes |
|---|---|---|
| `music-sync.cfg` | The computer's settings: `[source]` (type, folder, NAS host/share/user/folder), `[sync]` (jobs, auto_sync, new_music_hours), `[app]` (set_up, close_to_tray, start_at_login), and one `[player <id>]` section per known player (name, uuid, label, size, ipod, last_seen) | Plain text with comments; written whole each time. A damaged one is kept as `music-sync.cfg.damaged` and the app starts fresh |
| `jellyfin.cfg` | `[jellyfin]`: local address, remote address, user, API key | **Mode 600** (only you can read it) |
| `nas.cfg` | `[nas]`: the NAS password | **Mode 600** |
| `skip-all.txt` | The all-players skip list | Also copied onto each player; the newer copy wins |
| `podcasts-played.json` | Podcast episodes played anywhere | Also copied onto each player |
| `skip-suggestions-dismissed.txt` | Suggestions marked "Not a problem" | |

### Working files and records: `~/.cache/music-sync/`

| File or folder | What |
|---|---|
| `errors.log` | Unexpected errors with their tracebacks (expected ones, like a player going away, aren't logged here) |
| `last-sync/<player id>.json` | A copy of each player's last-sync record, so its page shows while unplugged |
| `library/<player id>.json` | The library's tracks and the skip list at each player's last sync, for "new music since" |
| `new-music-told.json` | What the last new-music notification covered |
| `overview.json` | The overview's last figures |
| `no-art.json` | Library files known to have no art inside |
| `m4a-codecs.json` | Whether each `.m4a` is AAC or ALAC |
| `flac-lengths.json` | FLAC lengths read for the room check, by file time |
| `skips/<player id>.json` | An iPod's skip counts, for "Often skipped" suggestions |
| `stage/<player id>/` | Conversions in progress (emptied as albums are written) |
| `from-nas/<pid>/` | Library files fetched from the NAS for converting (deleted after) |
| `podcasts/<pid>/` | Episodes downloaded during a sync (each deleted once written) |

### Kept for good: `~/.local/share/music-sync/`

| Folder | What |
|---|---|
| `ipod-backups/<player id>/<date time>/` | iPod database back-ups: `iTunesDB.gz`, `ipod-state.json`, `podcasts.json` and `info.json` (time, tracks, episodes, size, SHA-1, version). The newest 5 different ones per iPod. Not in exported settings |
| `rockwheel/firmware/<serial>-<date time>.bin` | A copy of an iPod's whole firmware partition (Apple's firmware, and the bootloader if there was one), made before RockWheel's bootloader is written or taken off. The `.json` beside it says where it came from (offset, size, sector size), its SHA-256, Apple's firmware version and whether a bootloader was there. `<serial>` is the iPod's FireWire ID. Kept until you delete them (each is the size of the firmware partition: about 80 MB). Not in exported settings |

### Exported settings: `*.musicsync-settings`

One file (mode 600) holding:
- the cfg, `jellyfin.cfg` and `nas.cfg`;
- the all-players skip list, `podcasts-played.json` and the dismissed suggestions;
- the last-sync and library records;
- the caches `new-music-told.json`, `no-art.json`, `m4a-codecs.json` and `overview.json`.

Import only accepts Music Sync's own files from it.

### Elsewhere

- **Start at login:** `~/.config/autostart/com.ballycon.MusicSync.desktop` (outside a Flatpak), or the desktop's Background portal (in a Flatpak).
- **The running app's socket and sync locks:** `$XDG_RUNTIME_DIR` (in a Flatpak, `$XDG_RUNTIME_DIR/app/com.ballycon.MusicSync`, shared by every copy of the app and the command line).

---

### RockWheel's downloads: `~/.cache/music-sync/rockwheel/`

| File or folder | What |
|---|---|
| `latest.json` | The latest release's tag, its date and GitHub's ETag, and when it was asked (asked again after an hour) |
| `<tag>/` | A release's files: `rockbox.zip`, `bootloader-ipodvideo.ipod`, `rockbox-games.zip`, `SHA256SUMS`, `SHA256SUMS-games`, and `verified.json` (each file's checked SHA-256, so a second install, or finishing one, doesn't download them again) |

## On each player: `.musicsync/`

A hidden folder at the top of the player. It's what makes a player sync the same from any computer.

| File | What | Players |
|---|---|---|
| `profile.json` | The player's profile: every setting in the [user guide](user-guide.md#player-settings), its `id`, its podcasts and a `version` | all |
| `skip.txt` | The player's own skip list: one pattern per line (`Artist`, `Artist/Album (Year)`, `Artist/Album (Year)/NN - Title.ext`, wildcards like `*/Live at */*`); `#` comment lines are kept | all |
| `skip-all.txt` | Copy of the all-players list | all |
| `last-sync.json` | When it last synced, how it went, and the counts shown on its page (songs, artists, albums, episodes, shows, file kinds, `listens`, `listens_sent`) | all |
| `files.txt` | Every file Music Sync put on the player; only these are ever changed or removed | plain players |
| `plays.json` | Plays and favourites kept on the player (count, star, last played per track), what of Rockbox's log has been counted, and the Favourites playlist as last written | plain players with Rockbox, or without Jellyfin |
| `kept.json` | Library paths kept by "Keep tracks after they leave the playlists" | playlist-scope players with that on |
| `podcasts.json` | The player's episodes, each show's start date, episodes dropped after 30 days, and the played list | players with podcasts |
| `ipod-state.json` | Per library track: its iPod file, source and cover times, plays and favourite last agreed with Jellyfin, `gapless`, `lyrics` (the .lrc's time), `sc` (Sound Check source: tag, jf, none) and the tag's genres. Also the playlists and smart playlists Music Sync made, how much of Rockbox's log is counted, the `pending` note for a database save in progress, and `redo_art` after a restore | iPods |
| `playlist-test.txt` | The test playlists written by Playlist test, removed at the next sync | when used |

---

## On iPods: Apple's own files

Written by libgpod; Music Sync never edits them by hand.

| Path | What |
|---|---|
| `iPod_Control/Music/F00…F49/XXXX.mp3` | The music and podcasts, with Apple-style random names |
| `iPod_Control/iTunes/iTunesDB` | Apple's database: tracks, playlists, smart playlists, podcasts. On the classic and nano 3G/4G it's signed (hash58, at offset 0x58, hashing scheme 1 at 0x30) |
| `iPod_Control/iTunes/Play Counts` | Written by Apple's firmware (and RockWheel): plays, ratings, skips and bookmarks since the last sync. libgpod merges it, then deletes it when saving |
| `iPod_Control/iTunes/OTGPlaylistInfo` | On-The-Go playlists |
| `iPod_Control/Artwork/ArtworkDB`, `F1060_1.ithmb`… | Cover art for Apple's menus |
| `iPod_Control/Device/SysInfo` | `ModelNumStr: xC297` and `FirewireGuid: 0x000A27…`, written by Music Sync for libgpod when the iPod doesn't record them itself |
| `.rockbox/` | Rockbox or RockWheel. Music Sync only reads `rockbox-info.txt`, and reads then empties `playback.log` (plain Rockbox only) |
| `Playlists/*.m3u8` | Copies of the playlists for plain Rockbox |

---

## On iPods: RockWheel's files

Music Sync writes these the way RockWheel's own app does, with the same names, so either can finish what the other started:

| File or folder | What |
|---|---|
| `.rockbox/` | RockWheel itself (from `rockbox.zip`), with its settings and library files beside it (kept through updates) |
| `.rockbox/.install-incomplete` | The mark of an install that hasn't finished: `To:` (the version going on), `From:`, `Tag:`, `Started:`. Removed when the install is checked and done |
| `*.rw-new` | A file being written; renamed over the old one when it's whole. One left behind is swept at the next install |
| `.rockbox/no-extra-games` | You chose to leave the extra games off |
| `.rockbox-old-YYYYMMDD-HHMMSS/` | Another Rockbox's `.rockbox`, moved aside when RockWheel replaced it |

## Plain players

| Path | What |
|---|---|
| `<music folder>/Artist/Album/07 - Title.mp3` (or `Title.mp3`) | The music, named by the profile |
| `<music folder>/Artist/Album/cover.jpg` | The cover, when the art setting includes it |
| `<music folder>/Artist/Album/07 - Title.lrc` | Lyrics files, when that's on |
| `<playlist folder>/<name>.m3u8` (or `.m3u`) | Jellyfin's playlists and Favourites, with `#EXTINF` lines and paths from the top of the drive |
| `Podcasts/<Show>/<YYYY-MM-DD> - <Episode>.mp3` | Podcast episodes |
| `.rockbox/playback.log` | Rockbox's play log (read and then emptied, when Rockbox is there) |

---

## Conversion settings

What ffmpeg is asked for (`musicsync/media.py`):

| Output | Settings |
|---|---|
| MP3 | libmp3lame, VBR V0, V2 or V4, or CBR 320, 256 or 192 kbps; ID3v2.3; tags carried over |
| ALAC (iPods, Keep lossless on) | 16-bit, at most 48 kHz (resampled to 44.1 or 48 kHz with triangular dither when needed); `.m4a` with `+faststart` |
| FLAC (plain players, Keep lossless on) | From WAV and AIFF; FLAC copied as it is |
| Cover art | Baseline JPEG (`yuvj420p`, quality 2), the art size on the longest side, never enlarged |
| Lyrics in MP3s (iPods) | ID3 USLT frame, written by `mp3info.set_lyrics` (ffmpeg 7.1 can't write USLT) |
