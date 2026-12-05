# RockWheel tracking (for Music Sync)

Started 18 Nov 2026. The user runs **RockWheel** on the iPod video 5.5G (80 GB Toshiba MK8010GAH hard drive, which is dying) "for the foreseeable", and wants Music Sync to keep up with its releases and support it as fully as possible.

- Project: https://github.com/ssarkisy/RockWheel (releases: https://github.com/ssarkisy/RockWheel/releases)
- **Last release checked: v2.2.1 (5 Dec 2026).** Update this line after each check. (GitHub's releases page as fetched can be stale and the tags/issues pages are closed to the fetch tool: read the tags and commits from a clone instead — `git ls-remote --tags https://github.com/ssarkisy/rockwheel`, then a shallow clone/fetch of the tags.)
- **Watch for iPod classic support (user, 20 Nov 2026):** the 7th gen (MC297, iFlash with a 512 GB card) runs Apple's firmware with Rockbox (the "iPod Classic (6th gen)" build) for now; the user will switch it to RockWheel "as soon as its dev makes it available". At each release check, look for classic (ipod6g) support. When it comes, check in Music Sync: detection on a classic (`rockbox-info.txt` would say `Target: ipod6g`; detection looks at Features `covers_inbox` and `.rockbox/itunesdb.dat`, not the target); keep signing the database (hash58) for Apple's firmware; whether RockWheel makes the classic's covers itself from the embedded art (the ipod-classic preset embeds 320 px); and the RockWheel behaviour (no Rockbox playlists, no playback.log merge) replacing the plain-Rockbox one.

## What RockWheel is
A Rockbox build (from Rockbox commit f3ffe789ef) for the iPod video 5G/5.5G and iPod photo/color that plays from **Apple's iTunesDB** instead of Rockbox's own database. No iPod classic support. Installed from a Mac/Windows app or scripts (bootloader + a `.rockbox` folder); a first install needs Apple's firmware 1.3 restored by iTunes. v2.0.0: Play Next/Last queue, Compilations, Dieter theme, Last.fm log (`/.scrobbler.log`, on by default), sleep, second-core decoding, playlist folders, covers made on the iPod during "Updating Library" from the art in the files, damaged iTunesDB/ArtworkDB rejected, play counts and ratings kept through syncs, updates and power cuts. Changes from tools that only edit the iPod's database (like Music Sync/libgpod) are picked up.

## Moving the Video to flash (planned)
The user plans a generic SD flash board for the 5.5G with a 128 GB or 256 GB card once the board arrives (20 Nov 2026: not here yet). From RockWheel's README (checked 20 Nov 2026):
- RockWheel's author tested one 5.5G (30 GB model, 32 MB RAM) converted to an iFlash card of about 256 GB, with about 13,000 tracks. The 60/80 GB models (64 MB RAM) and original hard drives are listed as untested.
- The iPod must be FAT32 (Windows-formatted); a Mac-formatted iPod is converted, which erases it. The manual `ipodpatcher --convert` route handles 2048-byte sectors.
- "Don't choose Restore": restoring erases the iPod and removes RockWheel.
- For Music Sync: the 7G's profile (whole library) came to about 130 GB on the 7th gen once written (20 Nov 2026; the 197.5 GB the room note showed was a rough first estimate), so a 128 GB card would hold nearly all of it: the room check would read the real lengths and "sync what fits" would leave the last albums off, or use playlists mode or the skip list. 256 GB holds it all with room to grow.

## What's on the iPod (v2.0.0, read from the user's 5.5G)
- `.rockbox/rockbox-info.txt`: `Version: 2.0.0`, `Target: ipodvideo`, `Host system: Darwin`, Features include `covers_inbox` (not in Rockbox itself).
- RockWheel's own files in `.rockbox`: `itunesdb.dat`, `itunesdb_flags.dat`, `itunesdb_gains.dat`, `itunesdb_imported.dat`, `itunesdb_notes.dat`, `itunesdb_playlists.txt` ("version 2"), `itunesdb_smart.dat`, `itunesdb_sort.dat`, `itunesdb_tags.dat`, `drive.txt` (drive identify data), `health.log` (start-up drive and FAT checks), `playername.txt` ("Apple iPod Video"), `list_covers.todo`, Rockbox's `database_*.tcd`, `tagnavi.config`.

## Installing and updating it from Music Sync (0.6.0)
Music Sync installs, updates, finishes and removes RockWheel on an iPod Video, from a release or the user's own build, the way RockWheel's own app does (its Linux version, an AppImage, came out on 30 Nov 2026; the user doesn't want two iPod management apps). See the user guide's *Installing and updating RockWheel*.

**At each release check, also check:**
- the release's file names, `rockbox.zip`, `rockbox-games.zip`, `bootloader-ipodvideo.ipod`, `SHA256SUMS` and `SHA256SUMS-games` (`musicsync/rockwheel/source.py`);
- the Video's bootloader in RockWheel's app's table, `core/src/bootloaders.rs` in ssarkisy/RockWheel-Installer (`source.KNOWN_VIDEO`; a new bootloader needs adding there before Music Sync writes it);
- the names on the iPod, in the app's `core/src/install.rs` and `state.rs`: `.install-incomplete` and its fields, `.rw-new`, `no-extra-games`, `.rockbox-old-`, the marker file `wps/iClassic-Square/About Backdrop.bmp`;
- `utils/ipodpatcher/` changes (vendored in `helper/ipodpatcher/` at v2.2.1: update `VENDORED` and run the tests).

## What Music Sync does with it (0.5.8)
- Detects it: `profile.rockwheel_version(mount)` — "covers_inbox" in rockbox-info.txt's Features, or `.rockbox/itunesdb.dat` present; the version from rockbox-info.txt. **If a release renames these, detection breaks: check every release.**
- With RockWheel: no Rockbox `.m3u8` playlist copies (it shows the iTunesDB's playlists); Rockbox's `playback.log` and Favourites playlist aren't merged (it records plays and ratings in Apple's Play Counts, read by libgpod with the database; merging the log too would double-count); no "update Rockbox's database" hint; `.lrc` files still written when "Lyrics files" is on. Shown in the sync log, the player page and Check iPod.
- Everything else as for Apple's firmware: libgpod writes the iTunesDB, ArtworkDB (for Apple's firmware), smart playlists, podcasts, Sound Check, gapless details; art embedded in files (ipod-video preset: 240 px baseline JPEG).

## To confirm on the device
- [ ] Plays on RockWheel come back once (not twice) at the next sync ("Since last sync: N play(s) on the iPod") and reach Jellyfin.
- [ ] Ratings/favourites (five stars) come back and sync with Jellyfin.
- [ ] Music Sync's smart playlists (Recently Added, Most Played, Recently Played, Never Played, Not Heard in a While) show and fill correctly (RockWheel 1.4.1's live smart playlists only took play count, rating and kind rules).
- [ ] Podcasts appear (Podcasts menu), with played state and resume points coming back.
- [ ] Covers look right (made by RockWheel from the embedded art).
- [ ] Sound Check / gains (RockWheel keeps `itunesdb_gains.dat`).

## Release log
- **v2.0.0 (18 Nov 2026):** first version supported (Music Sync 0.5.8).
- **v2.0.1 (tagged 18 Nov 2026, checked 20 Nov):** power only: Play held about 3 s sleeps (as before), about 3 s more turns the iPod off the orderly way (place, play log, Last.fm and settings saved); Settings › Turn Off does it at once; neither works on a charger or USB, and a charger plugged in during the power-off now cancels it instead of cutting the power 20 s later. Plus README changes (installing by script). Nothing touches the iTunesDB handling, `.rockbox` file names or rockbox-info.txt Features (`covers_inbox` still in `apps/features.txt`; `.rockbox/itunesdb.dat` still the state file), so Music Sync's detection and behaviour are unchanged: no Music Sync change needed. Still iPod video (5G/5.5G) and iPod photo/color (beta) only: no classic.
- **v2.0.2-test1/2/3 (19 Nov 2026, test builds, "not a release"):** for a user with 33,174 songs on a 64 MB iPod: the playlist and lists sized at boot from the library (up to 65,000, max_files_in_playlist's limit raised from 32,000 on the Video/photo), a double close of a tag file during the database load fixed (could take a font's or another reader's file), more in health.log. In 2.0.1 the Video's playlist default is already 32,000, so the user's 15,639 tracks play whole; nothing for Music Sync. Watch for 2.0.2 proper.
- **v2.2.1 (2 Dec 2026, checked 5 Dec):** detection unchanged (`covers_inbox` still in `apps/features.txt`, `.rockbox/itunesdb.dat` still the state file). Release files as Music Sync 0.6.0 expects (`rockbox.zip` 542 entries, 117 MB; `bootloader-ipodvideo.ipod` is Rockbox's v4.0, SHA-256 `19dfa0e9…`). RockWheel's own app (RockWheel-Installer) now runs on Linux (v1.1, an AppImage, 30 Nov). Music Sync 0.6.0 vendors ipodpatcher from this tag.
