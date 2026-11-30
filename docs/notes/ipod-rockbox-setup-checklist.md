# iPod: Rockbox setup checklist

For after the first full sync finishes (started 6 Nov 2026, in the nano-sync days; the steps still apply to Rockbox on an iPod synced by Music Sync). Do these in Rockbox, in this order.

## Before you start
- Wait for **Finished ✓** (the finishing step can take several minutes after a big sync), then eject and unplug. The iPod restarts into Rockbox.

## One-off settings
- [ ] **Settings → General Settings → Database → Initialize Now.** Once only, now: it clears out the old entries from the earlier plain-folder layout. Wait for it to finish (a few minutes for ~11,000 tracks).
- [ ] **Settings → General Settings → Database → Auto Update → Yes.** Picks up each sync's changes when Rockbox starts. From now on use **Update Now** (or Auto Update), never Initialize Now again: Initialize wipes Rockbox's play history.
- [ ] **Settings → General Settings → System → Disk → Directory Cache → On.** Lets Auto Update notice deleted tracks too.
- [ ] **Settings → Playback Settings → Logging → On.** Records every play in `.rockbox/playback.log`. The sync counts it (at least half the track, or 4 minutes) and sends it to Apple's play counts and Jellyfin. Plays made before this is on are not recorded.
- [ ] **Settings → General Settings → Playlists → Playlist Viewer Settings → Track Display → Title & Album from ID3 tags** (or Title from ID3 tags). Playlists show real song names instead of Apple's scrambled file names.
- [ ] **Main menu: hide Files, put Database first.** Plugins → Applications → **Main Menu Config**. On an item, press Select for: Toggle Item (hide/show), Move Item Up, Move Item Down, Load Default Configuration (undo everything), Exit (saves).
  - Hide **Files** (it only shows Apple's scrambled file names).
  - Move **Database** to the top, so it's effectively the "Music" entry, then **Playlists**.
  - Settings always stays.
  - (Same thing by hand: a `root menu order:` line in `/.rockbox/config.cfg`, e.g. `root menu order:database,playlists,wps,bookmarks,shortcuts,plugins,system_menu,settings`.)
  - **Renaming Database to "Music" isn't possible cleanly:** menu names come from Rockbox's built-in language file, and shortcuts can't point into the Database. A custom-built language file would do it, but it would need rebuilding after every Rockbox update and would rename "Database" under Settings too, so it was decided against (6 Nov 2026).

## Plugging in under Rockbox (development build, 7 Nov 2026)
Switched to the Rockbox development build of 2026-11-07, which includes the fix for the USB crash (`usb_storage_init_connection(): OOM`, fixed 7 Oct 2026, commit e61aa0cd37, not reverted) plus later USB storage fixes (flush on eject, safer transfers).
- [ ] **Test:** in Rockbox, plug in. It should show the USB screen with no PANIC, and the `IPOD` drive should appear on the laptop (and auto-sync start, if it's on). If it still panics, go back to Disk Mode.
- [ ] After a sync under Rockbox: if new music doesn't show in the Database straight away, run **Database → Update Now** (Auto Update runs when Rockbox starts).

## Look: iPod Classic (7th gen) style
Apple's 5.5G firmware (last version 1.3) can't get Cover Flow or the Classic's split-screen menu: those are code in Apple's firmware, and the Classic's own firmware is for different, encrypted hardware (Samsung S5L8702) and can't run on the 5.5G. Old tools that edit the 5G firmware only swapped graphics and text, never layouts. So the Classic look is a Rockbox thing.
- [ ] **Install the Classic-style theme:** unzip it onto the root of the iPod so its files land in `/.rockbox/` (the sync never touches `.rockbox`, so themes are safe from syncs). Then in Rockbox: **Settings → Theme Settings → Browse Theme Files** and pick the theme. (Note: installing a new Rockbox build can overwrite files in `.rockbox`; reinstall the theme if it goes missing.)
- [ ] **Cover Flow:** **Plugins → Applications → PictureFlow** (Rockbox's Cover Flow). It builds its album list from the Database the first time it opens, so run it after Initialize Now. Check the covers show: the sync puts each album's cover inside its MP3s (240 px, the plain JPEG kind Rockbox can read), not as separate cover.jpg files.
- [ ] Check the theme's Now Playing screen shows album art too (same embedded covers).

## Habits
- **Browse with Database** (Artists, Albums, Songs). The Files view shows scrambled names like `F12/KCDI.mp3`.
- **Favourite a track:** while it plays, hold **Select → Playlist catalogue → Add to playlist → Favourites**. Removing it from that playlist unfavourites it. Don't use **Rating** in that menu: the sync doesn't read it (decided 6 Nov 2026 to keep the playlist method rather than read Rockbox's ratings).
- **Syncing:** plug in under Rockbox (development build, see above). **Disk Mode** is the fallback: restart with **Menu + Select**, then hold **Select + Play/Pause** at the Apple logo. Either way, let the sync reach **Finished ✓** before unplugging.
- **Boot Apple's firmware:** restart with Menu + Select, then hold **Menu** as it starts. Favourite there by rating **5 stars**.
- **The iPod sync keeps 1 GB free.** If it says the iPod is nearly full, add more to the skip list.

## Quick test (after the settings above)
- [ ] Play a track at least halfway in Rockbox, and add a different one to Favourites.
- [ ] Sync. The log should say "Since last sync: 1 play(s) in Rockbox, 1 favourite change(s) in Rockbox", and both should show in Jellyfin (and as 5 stars on Apple's firmware).

## Not needed
- **Gather Runtime Data** (only for Rockbox's own ratings and stats, which the sync doesn't use).
- **USB HID** (makes the iPod's buttons act as media keys while plugged in under Rockbox; harmless, turn it off if it gets in the way).
