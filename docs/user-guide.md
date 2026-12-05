# Music Sync user guide

For Music Sync 0.5.9. This covers every screen and setting, and how each feature behaves. For the command line, see [cli.md](cli.md); for where files are kept, [files-and-formats.md](files-and-formats.md).

- [The idea](#the-idea)
- [Setting up](#setting-up)
- [Players and presets](#players-and-presets)
- [Player settings](#player-settings)
- [Syncing](#syncing)
- [Room on the player](#room-on-the-player)
- [Skip lists](#skip-lists)
- [Skip-list suggestions](#skip-list-suggestions)
- [Playlists](#playlists)
- [Plays and favourites](#plays-and-favourites)
- [iPods with Apple's firmware](#ipods-with-apples-firmware)
- [Rockbox and RockWheel](#rockbox-and-rockwheel)
- [Podcasts](#podcasts)
- [The overview and new music](#the-overview-and-new-music)
- [Plugging in, the tray and notifications](#plugging-in-the-tray-and-notifications)
- [Settings](#settings)
- [Moving to another computer](#moving-to-another-computer)

---

## The idea

- **The library is the master.** Music Sync makes each player match it, minus whatever that player skips, converted to what that player plays. The library is only ever read: nothing Music Sync does writes to your music folder or NAS share.
- **Every player carries its own settings.** A player's profile, skip list and records live on the player, in a hidden `.musicsync` folder. Plug it into another computer with Music Sync and it syncs the same way.
- **The computer keeps only computer things:** where the music is, Jellyfin, the all-players skip list, and a list of players it has seen.
- **A sync can be stopped, unplugged or interrupted at any point** and the next sync puts things right. It never counts a play twice, and never leaves Apple's database pointing at music that isn't there.

---

## Setting up

### Music source

**Settings → Music source.** One of:
- **A folder** on this computer (picked with the desktop's own file picker).
- **A NAS share:** server, share, an optional folder inside the share, user and password. Music Sync reads the share itself over SMB (SMB2/3), with nothing mounted on the system. **Test** tries what you've typed; a sync uses what's saved, so remember **Save**. The password is kept in a private file only you can read.

The library is expected as `Artist/Album/NN - Title.ext` (a year in the album folder, `Album (2016)`, is used for ordering). Disc subfolders belong to their album. `.lrc` lyrics files next to the tracks are used if present.

### Jellyfin (optional)

**Settings → Jellyfin:** a **local address** (on the home network) and/or a **remote address** (from anywhere), your **user** and an **API key** (Jellyfin Dashboard → API Keys). Either address on its own is enough. With both, each sync uses whichever answers, local first. **Test** says which one answered. **Forget Jellyfin** removes it all.

With Jellyfin set up you get its playlists and favourites on your players, plays and favourites both ways, Sound Check from its loudness scan (turn on its *Audio Normalization* scheduled task), and better suggestions (its titles, years and lengths). Without it, everything else still works.

---

## Players and presets

### Adding a player

**Add Player** (top of the players list):
1. **Choose the drive.** The list shows drives that aren't set up yet, with name, label, size and model. Plug the player (or its SD card) in and it appears.
2. **Start from a preset** (below). Presets only fill in the form; you can change everything afterwards.
3. **Name it.**

Then **Next: check its settings** opens its Player settings. The **This is an iPod** switch is suggested when the drive has an `iPod_Control` folder.

A player is recognised by the profile on it, and by its filesystem's UUID (a FAT volume serial, which reads the same on Linux and Windows), with the label as a fallback.

### Presets

| Preset | What it sets |
|---|---|
| **Custom** | Nothing chosen: every setting shown, to build the profile by hand |
| **Music player (plain folders)** | Numbered file names (`07 - Song.mp3`), art inside each file, playlists `.m3u8` in `Playlists` |
| **Player that lists files in copy order** | Title-only names, albums written whole in order, no art, `.m3u` in `!Playlists` |
| **Rockbox player (plain folders)** | Numbered names, `cover.jpg` per album, `.m3u8` in `Playlists` |
| **iPod with Apple's firmware** | iPod layout, art inside, 1 GB kept free |
| **Snowsky Echo Nano** | Title-only names, albums in order, no art, MP3 V0, lossy kept, `.m3u` in `!Playlists`, 8,192-track limit |
| **iPod Video (Apple's firmware + Rockbox), MP3 only** | iPod, everything to MP3 V0, 240 px art inside, 1 GB kept free |
| **iPod classic (Apple's firmware)** | iPod, 320 px art inside (the classic's Now Playing size), 1 GB kept free |

(Rockbox or RockWheel on an iPod is found by itself at each sync, whichever preset you started from: nothing needs changing when you install either.)

### The player's page

- **On the player** (as of its last sync, shown even when it's unplugged): Tracks, Artists, Albums, Podcasts (episodes and shows), file kinds ("All files MP3", or "6,000 MP3 · 1,800 lossless"), Listens (total plays of the music on it), and Imported to Jellyfin at the last sync. The last two only show on players that count plays; the second only with Jellyfin.
- Its free space, new music since its last sync, the last sync, and the music source.
- "Rockbox is on this player" or "RockWheel 2.0.1 is on this player" when found.
- **Actions:**
  - **Sync, Preview, Eject.**
  - **Skip list** and **Podcasts.**
  - **Player settings.**
  - **Rebuild:** convert and write everything again; only needed if something on the player looks wrong.
  - On iPods: **Check iPod**, **Redo Cover Art** and **Restore a Back-up**.
  - **Forget this player:** removes it from this computer's list; nothing on the player changes.

---

## Player settings

Every setting, grouped as on the page. iPods hide the settings that don't apply to them (file names, write order, playlist folder and format). The command line sets the same options with `music-sync set PLAYER option=value`.

### Player
| Setting | Option | Values |
|---|---|---|
| Name | `name` | |
| This is an iPod (Apple's firmware) | `ipod` | yes/no. Apple's layout and database, with its artwork, playlists and play counts; Rockbox on the same iPod plays it too |
| iPod model number | `ipod_model` | e.g. `MC297`. Only needed when the iPod doesn't record its own model (the iPod classic). Typed as on the iPod (Settings → About): MC297, MC297B/A, C297 and xC297 all work. The note under it says how it was read |

### Music: what goes on it
| Setting | Option | Values |
|---|---|---|
| Music | `scope` | `all`: everything (minus the skip list), or `playlists`: only Jellyfin's playlists and favourites (for small players) |
| Whole albums | `whole_albums` | With `playlists`: every album with a track in a playlist or favourites goes on whole, so favouriting one song brings its album |
| Keep tracks after they leave the playlists | `keep_listed` | With `playlists`: tracks stay when they're taken out of a playlist or unfavourited, until you put them on the skip list |
| If it won't all fit | `when_full` | `ask` (default), `fit` (sync what fits) or `stop` (don't sync; use the skip list). See [Room on the player](#room-on-the-player) |

### Plain folders (not iPods)
| Setting | Option | Values |
|---|---|---|
| File names | `names` | `numbered` (`07 - Song.mp3`) or `title` (`Song.mp3`) |
| Write albums whole, in track order | `in_order` | For players that list files in the order they were copied |
| Music folder on the player | `music_dir` | Empty = the top of the drive |

### Format
| Setting | Option | Values |
|---|---|---|
| Keep lossless | `allow_lossless` | Off: lossless becomes MP3. On: FLAC copied as is on plain players (WAV and AIFF become FLAC); ALAC (16-bit, at most 48 kHz) on iPods |
| MP3 quality | `quality` | `V0` (default), `V2`, `V4`, `320`, `256`, `192` |
| Keep AAC, Ogg and Opus | `keep_lossy` | On: copied as they are. Off: converted to MP3. Ogg and Opus are always converted on an iPod; AAC can stay |

### Album art and lyrics
| Setting | Option | Values |
|---|---|---|
| Album art | `art` | `none`, `embedded` (inside each file), `cover` (`cover.jpg` per album), `both`. On iPods: inside each file (for Rockbox) and in Apple's artwork database |
| Art size | `art_size` | Pixels on the longest side, never enlarged. A plain baseline JPEG, which old players and Rockbox can read. A sync warns if it's smaller than the iPod's biggest picture |
| Lyrics files for Rockbox (.lrc) | `lyrics` | Copies `.lrc` files next to the tracks |

### Playlists, plays and favourites
| Setting | Option | Values |
|---|---|---|
| Copy Jellyfin's playlists | `playlists` | |
| Favourites playlist | `favourites` | From Jellyfin's favourites, or the player's own when there's no Jellyfin |
| Playlist folder / type | `playlist_dir`, `playlist_ext` | Plain players: e.g. `Playlists` and `.m3u8` (UTF-8), or `!Playlists` and `.m3u` |
| Plays and favourites | `plays` | Collect plays and favourites from the player and sync them (see [Plays and favourites](#plays-and-favourites)) |

### iPod extras
| Setting | Option | What it does |
|---|---|---|
| Sound Check | `sound_check` | Evens out loudness, from ReplayGain tags or Jellyfin's loudness scan |
| Lyrics (iPod) | `ipod_lyrics` | Lyrics inside the MP3s for the Now Playing screen, from the `.lrc` files |
| Smart playlists | `smart_playlists` | The five live smart playlists |

### Limits
| Setting | Option | Values |
|---|---|---|
| Track limit | `track_limit` | 0 = none. The skip list shows "N of limit"; the sync warns when over |
| Space kept free (MB) | `reserve_mb` | Never written into. The sync stops before an album would cut into it |

### When it's plugged in
| Setting | Option | Values |
|---|---|---|
| When it's plugged in | `on_plug` | `sync` (default), `ask` (a notification with a Sync button) or `nothing` |
| Eject it when the sync finishes | `eject_after` | After a clean plug-in sync |

### Advanced
- **Playlist test:** writes one test playlist per path style, all pointing at the same tracks, so you can see on the player which style it understands. The next sync removes them.

---

## Syncing

### Preview

**Preview** shows what a sync would do, changing nothing:
- what would be written (tracks and albums, covers), renamed, removed, kept and skipped;
- Jellyfin's playlists, and podcast episodes to add and remove;
- the room estimate, notes and warnings.

Each list can be opened in full. **Sync Now** starts the sync from there. You can also preview a drive that isn't set up yet, with a preset and a skip-list file (from Add Player, or `music-sync preview --drive`).

### The sync screen

- **Header:** the player, source → player, and the phase (Syncing, Stopping, Finishing, Finished, Stopped).
- **Progress:** percentage and bar; "2h 36m elapsed · about 7m 41s left · done around 19:47". The time left appears after 5 files and a minute, and "done around" gives the day when it isn't today ("tomorrow 09:12", "Sat 16:14").
- **Counts:** Tracks done of total, Artists done of total, Failed, Written, Already up to date, Left off (skip list), Removed.
- **Now writing:** the track, and its artist, album, year and position in the album.
- **Converting:** "17 of 24 at once · 44 ready to write", the tracks being converted with what's happening to each (→ MP3, → ALAC, copy, cover) and "+N more".
- **System:** CPU use, write speed to the player, data still waiting in memory, and free space on the player.
- **Log:** notes, warnings and failures.
- **Stop Safely:** two steps ("Stop now? What's written is kept." / Keep Going). The file being written finishes or is cleaned up, and Apple's database and playlists are still saved.
- **Finishing:** after the music, it adds to the iPod's database, makes cover art, writes playlists, sends plays to Jellyfin and flushes, with "Don't unplug it yet".
- **Summary:** synced X of Y tracks, size and time, removed, playlists, failures (each listed; they're written again next sync), why it stopped if it did, what to do on the player afterwards, and **Safe to unplug.** Then **Eject** or **Done**.

### How a sync decides

- Each library track not skipped gets an action: copy, convert to MP3, convert to FLAC or ALAC, or leave it off (not music).
- **On plain players,** Music Sync owns only the files it put there, listed in `.musicsync/files.txt`. Your own files are never touched. On a player's first sync, files already there under the names it would use are adopted rather than written again.
- **Changing the file-name style renames files** rather than rewriting them.
- **Music that's gone from the library, or newly skipped, is removed,** along with folders it leaves empty.
- **Conversions run side by side** (Settings → Conversions at once). One writer copies each finished album to the player in track order.
- **Rebuild** writes everything again.

---

## Room on the player

**Before anything is written,** every sync and preview estimates how much the music will take after conversion, and compares it with the room on the player. The "Room:" line in the log says what it found.

- **The estimate:** copies at their size; MP3 by length × bit rate (V0 about 260 kbps); ALAC about 1.06 × the FLAC; a cover inside each file 64 KB; on iPods, Apple's database and the cover-art pictures libgpod makes (about 270 KB per track on a classic, 100 KB on a video).
  - At first, lengths are guessed from file sizes. When that's close to the room available, the FLAC files' real lengths are read from their headers (once; remembered afterwards).
  - When it fits easily, the figure is only a rough guess. High-resolution FLAC makes it come out high: a whole library estimated at 197.5 GB took about 130 GB.
- **The room:** free space, plus what's being removed, minus the space kept free, minus room for Apple's database (or 8 MB for playlists and records on plain players).
- **When it won't all fit** (setting "If it won't all fit"):
  - **Ask me:** the sync waits, changing nothing, and shows how much is over and how many albums would fit ("up to <Artist – Album>"), with **Sync What Fits** / **Don't Sync** and **Remember this choice**. A notification says so too.
  - **Sync what fits:** the albums that fit, in order; the rest wait for room ("N left for lack of room").
  - **Don't sync:** nothing is changed; use the skip list.
- **While writing,** each album is checked before it's written. It must leave the space kept free, plus room for the database and the pictures still to be written. If it wouldn't, the sync stops cleanly, still saving the database and playlists.

---

## Skip lists

**Player → Skip list.** What's ticked stays off.

- **The tree:** Artists → Albums (in release order) → Tracks. An artist or album is partly ticked when only some of its tracks are skipped; ticking it skips all of them.
- **Selecting like Dolphin:** click; **Shift+click** for a range; **Ctrl+click** to add or remove; **Ctrl+A** for all.
- **Acting on the selection** (buttons, right-click menu or shortcuts):
  - **Skip:** on this player.
  - **Skip on All Players:** the shared all-players list. It shows with a distinct icon in every player's list.
  - **Keep.** Keeping something that's skipped on all players asks first, since it comes back on every player at their next sync.
- **Also:**
  - **Find an artist.**
  - **Edit as Text** (this player's list) and **Edit All-Players List as Text.** Hand-written patterns like `Artist/Album (2020)/*` are kept, and you're told which pattern blocks a change.
  - **Paste a Skip List:** paste text or open a file (old `nano-skip-list.txt` / `ipod-skip-list.txt` files work as they are), into this player's list or the all-players list, adding to it or replacing it.
- **The count** at the top: "on the player: N (of limit) · skipping K".
- **The all-players list** is kept on this computer and copied onto each player at sync. The newer copy wins, so another computer picks it up from any player it syncs.
- If the player's drive has gone read-only, full or away, saving says so in plain words, and the list shows what's actually saved.

---

## Skip-list suggestions

**Skip list → Suggestions** looks through the library for tracks you probably don't want.

**Kinds:**
- **Duplicates:** the same song by the same artist on more than one album. The copy on the original album is kept: the earliest, a studio album over a compilation, best-of, various-artists, deluxe, anniversary or remastered edition, and the album with more tracks when years tie. A single's copy is never the one kept when an album has the song.
- **Live, demos and alternate takes, remixes and edits, instrumentals and karaoke, interviews and commentary.**
- **Acoustic and unplugged:** shown, not ticked.
- **Often skipped** (iPods): at least 3 skips and more skips than plays. Not ticked.

**How it matches:**
- From folder and file names, and with Jellyfin from its titles, years and lengths. Copies whose lengths differ by more than 10 seconds aren't duplicates.
- "Remastered", "mono" and "bonus" tags are ignored when comparing titles. "Intro" and the like aren't duplicates, and "Live and Let Die" isn't live.
- A whole live or demo album is one row.
- Re-releases and best-ofs that are mostly songs from other albums are one row ("5 of 6 songs are on other albums (the rest stay)"); ticking it skips only the repeats. So are singles and EPs whose songs are all on albums. A B-side that's only on the single stays.

**Using them:** tick or untick (Tick All / Untick All per group), then **Skip** or **Skip on All Players**. **Not a problem** means that one is never suggested again.

---

## Playlists

- **From Jellyfin:** its playlists, plus **Favourites** (your favourited tracks, in album order) when that's on. "<user>'s Mix · " is dropped from mix names.
- **Plain players:** written as `.m3u8` (UTF-8) or `.m3u` in the playlist folder, with paths from the top of the drive. Only tracks actually on the player are listed. Playlists Music Sync wrote and no longer wants are removed; yours are left alone.
- **iPods:** in Apple's database. When plain Rockbox is on the iPod, `.m3u8` copies also go in `/Playlists` for it.
- **No Jellyfin:** the Favourites playlist is made from the favourites kept on the player.

---

## Plays and favourites

- **Where they come from:**
  - **iPods with Apple's firmware:** play counts and star ratings (five stars = favourite).
  - **Any player with Rockbox:** its play log (Settings → Playback Settings → Logging) and its Favourites playlist (adding a track favourites it; removing it un-favourites it).
  - **Players that keep them out of reach** (the Echo Nano's stock firmware) have none to collect; they only get the Favourites playlist.
- **With Jellyfin:** both ways. The player ends up with Jellyfin's count plus its own new plays, and those new plays are sent to Jellyfin after the player's record is saved, so nothing is counted twice. A favourite changed on either side since last time wins.
- **Without Jellyfin:** kept on the player, and sent to Jellyfin at the next sync once it's set up.
- The player page shows **Listens** and **Imported to Jellyfin at the last sync**.

---

## iPods with Apple's firmware

### Layout and signing

- Music goes in `iPod_Control/Music/F00…F49` with Apple-style random names, listed in Apple's database (iTunesDB) through libgpod. Podcasts go only in the Podcasts menu.
- **iPod classic and nano 3G/4G** only show music from a database signed with the iPod's FireWire ID. Music Sync reads the ID from the iPod's USB connection, and the model from the iPod or the player's **iPod model number** setting, and records them in the iPod's SysInfo for libgpod.
  - The log says what it recorded.
  - A sync that needs the model number says so and changes nothing until it's there.
  - A model of the wrong kind, or a first sync through a card reader, is refused with an explanation.
  - Moving storage between two classics just re-signs it for the new one.
- **Turning Keep lossless on or off** converts tracks to the other format, carrying their plays over.

### Extras

- **Cover art in Apple's menus,** made by libgpod from each album's cover: 320×320 on the classic's Now Playing, 200×200 on the video.
- **Gapless playback:** the gapless details are worked out for every MP3, and once for MP3s already on the iPod.
- **Lyrics:** the `.lrc` words go inside each MP3 for the Now Playing screen (press the centre button there to reach them). Tracks already on the iPod catch up 200 per sync, favourites and the most played first. The **New Lyrics** playlist holds the latest ones, so you can check them.
- **Sound Check:** from ReplayGain tags, or Jellyfin's loudness figure when there's no tag.
- **Smart playlists,** kept up to date by the iPod as you listen: Recently Added (last 30 days, newest 100), Most Played (top 25), Recently Played (last 2 weeks, latest 50), Never Played (100 at random), Not Heard in a While (not in 6 months, 100 at random). Your own smart playlists are left alone.
- **One genre per track:** tags often list several genres, and Apple's firmware would show each combination as a genre of its own. Each track shows the one of its genres that most music on the iPod shares. Your files keep their tags.

### Looking after it

- **Back-ups:** at the start of every sync, the iPod's database and Music Sync's records are backed up on this computer. The last 5 different copies are kept.
  - **Restore a Back-up** puts one back. Plays since the last sync are lost; the dialog says so.
  - The next sync then adds music added since, takes off what's gone, and makes every picture again.
- **Check iPod** changes nothing. It shows:
  - how the iPod is connected (kind, USB IDs, FireWire ID), its model, what the next sync will record, and whether the database is signed;
  - track counts, plays, favourites, skips, lyrics, gapless and smart playlists;
  - files to repair: missing, cut short, or stray;
  - the cover art: its database, its picture files, and (reading every picture, about a minute) tracks whose picture differs from the rest of their album;
  - the back-ups held.
  - Each problem says what fixes it.
- **Redo Cover Art:** a sync that also makes every track's picture again from your library, for pictures showing the wrong album. The music stays as it is.
- **Drives that drop out:**
  - Tracks whose file is shorter than it should be (cut off by a power loss, or emptied by a filesystem repair) are written again.
  - Stray files are removed.
  - Tracks written in a sync but gone by its end are left out of the database and written again next time.
  - If the drive goes away entirely, the log says so plainly, and the next sync adds what was written.

---

## Rockbox and RockWheel

- **Rockbox** is found at every sync by its `.rockbox` folder, with nothing to set. With it:
  - its play log and Favourites playlist are collected;
  - `.m3u8` copies of the playlists go on iPods;
  - `.lrc` files go on when "Lyrics files for Rockbox" is on;
  - the sync reminds you to update Rockbox's database afterwards.
  - Turning on **Settings → General Settings → Database → Auto Update** in Rockbox makes that automatic.
- **RockWheel** (a Rockbox build for the iPod video that plays from Apple's database) is recognised too, and shown on the player's page, which can also install, update and remove it (below). It records plays and ratings in Apple's own files, so Music Sync doesn't read its log (that would count plays twice), doesn't write Rockbox playlist copies (it shows Apple's), and doesn't ask you to update a database (it updates itself). See [rockwheel-tracking.md](rockwheel-tracking.md).
- In Rockbox, browse with **Database:** the Files view shows Apple's scrambled file names. The [Rockbox setup checklist](notes/ipod-rockbox-setup-checklist.md) has the recommended settings.

### Installing and updating RockWheel

An iPod Video's page has a **RockWheel** card. It shows what's on the iPod: RockWheel and its version (or "your own build"), Rockbox, or Apple's firmware only. It also shows the latest release from GitHub, and says when a newer one is out. It's only on iPod players that are a Video (5th or 5.5th generation), known from Rockbox's `rockbox-info.txt` or, with Apple's firmware, from the iPod's USB id. A fresh iPod is added as a player first (Add a player, as an iPod), then installed from its page.

| Button | What it does |
|---|---|
| **Update to RockWheel x.y.z** | Copies the newer release over the one on the iPod. Its settings, themes and library files stay. No password. |
| **Reinstall RockWheel x.y.z** | Copies the release again and checks every file: puts right a damaged one. |
| **Install RockWheel x.y.z** | On an iPod with Apple's firmware, or with Rockbox. See *A first install* below. |
| **Install from a File…** | Your own build: its `rockbox.zip` (from `make zip`). It's checked as a RockWheel build for the iPod Video before anything is written. |
| **Finish Installing RockWheel x** | Shown when an install or update was cut off (the cable came out, the computer slept). It copies the rest and checks it. One from your own build asks for the same file again. |
| **Uninstall RockWheel…** | Takes the bootloader off, so the iPod starts Apple's firmware. Optionally deletes the `.rockbox` folder too. Your music stays. |

The dialog says what it will do. You choose whether to keep the extra Rockbox games as they are, put them on or take them off. Then it shows each step with its progress, and can stop safely between files; a stopped install shows Finish next time. At the end the iPod is ejected, and it starts the new version when you unplug it.

**How the copy is made.** It's the way RockWheel's own app makes it, with the same names on the iPod, so either can finish what the other started:
- releases are downloaded by their exact version and checked against the release's checksums;
- the zip is checked before anything is written (every file under `.rockbox`, safe names, built for the iPod Video);
- the room is checked;
- each file is written under a temporary name and then renamed, with `rockbox.ipod` last, and a mark (`.rockbox/.install-incomplete`) stays until the end;
- every file is read back from the iPod (not from the computer's memory of it) and compared with the release. A file that differs is written once more; still wrong stops with an error.

**A first install** (Apple's firmware only, or Rockbox) also needs RockWheel's bootloader on the iPod's disk, beside Apple's firmware.
1. Your system asks for your password, so Music Sync can open the iPod's disk. The system's own dialog asks; Music Sync never sees the password.
2. It checks the iPod is a Windows-formatted iPod Video with Apple's firmware 1.3 or later. A Mac-formatted iPod, or one with older firmware, is refused with what to do (restore it in iTunes on Windows).
3. If a bootloader is there already (as with Rockbox), it's kept. If not, a copy of the iPod's whole firmware area is saved on the computer first, then the bootloader is written with ipodpatcher's own code (the tool Rockbox Utility and RockWheel's script use) and read back. If it doesn't read back right, the copy is written back and nothing has changed.
4. Then the files are copied as above. With Rockbox, its `.rockbox` folder is kept as `.rockbox-old-<date>`.

Your own build doesn't come with the bootloader, so a first install from a file takes it from RockWheel's latest release (the computer has to be online for that). Apple's firmware stays on the iPod: hold Menu while it starts to use it.

---

## Podcasts

**Player → Podcasts.**

- **Add a show:** search Apple's podcast directory (no account needed) or paste a feed address. Audio episodes only.
- **What it keeps:**
  - **Usual:** the newest N episodes when added (default 3), then every new one. An episode leaves when it's been fully played (on any player, or ticked played in the app), or after 30 days on the player without being started. One you've started stays until you finish it.
  - **Only keep the latest:** the show's newest N unplayed episodes. Older ones leave as new ones arrive.
- **At each sync:**
  - the feeds are checked;
  - played and unwanted episodes are removed;
  - new ones are downloaded **after the music**, converted only if needed, written, and their download deleted at once.
  - A feed that can't be read leaves that show as it is, with a warning.
- **Played anywhere means played everywhere:** it leaves your other players at their next sync and is never downloaded again.
- **iPods:** in the Podcasts menu, with the unplayed dot, resume position and show notes, skipped when shuffling.
- **Plain players:** `Podcasts/<Show>/<YYYY-MM-DD> - <Episode>.mp3`.
- A show's page lists its episodes with a **Played** tick, and **Remove From This Player**.

---

## The overview and new music

- **The overview** (when no player is open): players synced from this computer, plugged in and syncing; the library's tracks, artists, albums, size and how many are lossless; Jellyfin's favourites, playlists and tracks, and which address answered. **Refresh** counts again.
- **New music:** after each sync the library is recorded. At the interval you choose (Settings → Check for new music: hourly, daily (default), weekly or never), Music Sync works out what's new for each player since its own last sync, not counting what it skips. One notification covers all players ("New music since your last sync"), and only when something new has arrived since the last one. The counts show on the players list, each player's page and the overview.

---

## Plugging in, the tray and notifications

- **The tray icon** keeps Music Sync running (closing the window keeps it in the tray, unless you turn that off).
- **Plugging a player in** does what its "When it's plugged in" setting says (sync, ask with a notification, or nothing), as long as **Sync players when they're plugged in** is on in Settings. After a clean plug-in sync it's ejected if "Eject it when the sync finishes" is on.
- **Notifications:** syncing (click to watch), plugged in (when set to ask), won't all fit, in sync, stopped, failed, and new music.
- **One sync per player at a time;** different players can sync at once.
- **Quitting while a sync runs** asks first, and stops the syncs safely.

---

## Settings

- **Music source** and **Jellyfin:** see [Setting up](#setting-up).
- **Syncing:**
  - Sync players when they're plugged in.
  - Check for new music: hourly, daily, weekly or never.
  - Conversions at once: 0 means one per CPU thread.
  - Close to tray.
  - Start Music Sync when I log in.
- **Move settings:** Export Settings… and Import Settings… (below).
- The version number is at the bottom.

---

## Moving to another computer

**Settings → Move settings → Export Settings…** writes one `.musicsync-settings` file, readable only by you. It holds:
- the music source and NAS password, Jellyfin, and the players this computer knows;
- the all-players skip list, the shared played-podcasts list, dismissed suggestions;
- the records behind "last sync" and new music, and some caches.

**Import Settings…** on the other computer shows what's in the file and asks before replacing anything. The players' own settings travel on the players themselves. iPod database back-ups aren't included: copy the `ipod-backups` folder across if you want them (see [files-and-formats.md](files-and-formats.md)).
