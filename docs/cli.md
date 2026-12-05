# The `music-sync` command line

Everything the app does can also be done from a terminal. The command line uses the same settings, profiles and records as the app, and the same lock, so the two never sync the same player at once.

**Running it:**
- **Flatpak:** `flatpak run --command=music-sync com.ballycon.MusicSync …`. In fish, an alias helps: `alias music-sync 'flatpak run --command=music-sync com.ballycon.MusicSync'` (add `funcsave music-sync` to keep it).
- **Arch package:** `music-sync …`
- **From the source folder:** `python -m musicsync …`

**PLAYER** is a player's name (or its id). It can be left out when only one player is plugged in.

---

## Players

### `music-sync players`
The players this computer knows, and which are plugged in.

### `music-sync devices`
Connected USB drives, to set one up as a player.

### `music-sync add DRIVE NAME [--preset P] [--set OPTION=VALUE ...]`
Sets a drive up as a player: writes its profile onto it and remembers it.
- `DRIVE`: a device, label or mount point (see `devices`).
- `--preset`: `custom`, `plain`, `copy-order`, `rockbox`, `ipod`, `echo-nano`, `ipod-video`, `ipod-classic` (see the [user guide](user-guide.md#presets)).
- `--set`: any profile option, repeatable.

```fish
music-sync add /run/media/harry/IPOD "iPod Classic" --preset ipod-classic --set ipod_model=MC297
```

### `music-sync show [PLAYER]`
A player's profile.

### `music-sync set PLAYER OPTION=VALUE [OPTION=VALUE ...]`
Changes profile options. The options and their values are the ones in the [user guide's Player settings tables](user-guide.md#player-settings), for example:

```fish
music-sync set "Echo Nano" track_limit=8192 names=title in_order=yes
music-sync set "iPod Classic" scope=playlists whole_albums=yes keep_listed=yes when_full=fit
```

Yes/no options take `yes`/`no` (also `true`/`false`, `on`/`off`, `1`/`0`).

### `music-sync eject PLAYER`
Unmounts the player and powers it off.

---

## Syncing

### `music-sync sync [PLAYER] [--rebuild | --redo-art] [--eject] [--events]`
Syncs a player.
- `--rebuild`: write everything again.
- `--redo-art`: iPod: make every track's picture in Apple's menus again. The music stays as it is.
- `--eject`: eject the player when it finishes.
- `--events`: report as JSON lines (for the app; see below).

In a terminal it prints progress lines with the time left and "done around". **Ctrl+C** stops safely. When the music won't all fit and the player is set to ask, it asks in the terminal. With no terminal it doesn't sync, and says how to set `when_full=fit`.

### `music-sync preview [PLAYER] [--details]`
What a sync would do, changing nothing. `--details` lists every file.

### `music-sync preview --drive DRIVE --preset P [--skip-list FILE]`
Previews a drive that isn't set up yet, with a preset and optionally a skip-list file. Read only.

### `music-sync playlist-test [PLAYER]`
Writes one test playlist per path style, all pointing at the same tracks, to see which the player understands. The next sync removes them.

---

## iPods

### `music-sync ipod-check [PLAYER] [--no-pictures] [--events]`
Checks an iPod's database, files, signature and cover art, and says what fixes each problem. Changes nothing. `--no-pictures` skips reading every picture, which is quicker. The last line counts the problems found.

### `music-sync ipod-restore PLAYER [BACKUP] [--yes] [--events]`
Without `BACKUP`, lists the iPod's database back-ups. With it, restores that one (asks first unless `--yes`). Plays since the last sync are lost. The next sync puts back music added since and remakes the cover art.

### `music-sync rockwheel status|install|uninstall [PLAYER] [options]`
RockWheel on an iPod Video player:

- `status`: what's on it (RockWheel and its version, Rockbox, or Apple's firmware), whether an install didn't finish, and RockWheel's latest release.
- `install`: updates RockWheel, installs it in place of Rockbox, or puts it on an iPod with Apple's firmware, which writes the bootloader after the system asks for your password. It finishes an install that was cut off. It ends by ejecting the iPod.
- `uninstall`: takes the bootloader off, so the iPod starts Apple's firmware (asks first unless `--yes` or `--events`).

| Option | |
|---|---|
| `--file PATH` | install your own build: a `rockbox.zip`, or a folder with one (a build folder, or a release's files downloaded by hand: its `rockbox-games.zip`, `bootloader-ipodvideo.ipod` and `SHA256SUMS` are used and checked when they're there) |
| `--tag TAG` | install this release (`v2.2.1`) instead of the latest |
| `--games keep\|add\|remove` | the extra Rockbox games (default `keep`: update them if they're on the iPod) |
| `--delete-files` | uninstall: delete the `.rockbox` folder too |
| `--dry-run` | say what it would do; change nothing (and ask for no password) |
| `--no-eject` | leave the iPod mounted at the end |
| `--events` | report as JSON lines (below) |

```fish
music-sync rockwheel status Video
music-sync rockwheel install Video
music-sync rockwheel install Video --file ~/src/rockwheel/build/rockbox.zip --dry-run
music-sync rockwheel uninstall Video --delete-files
```

The disk work needs `musicsync-ipodpatcher` (built from `helper/`, installed with the app). From a source folder, `make -C helper` and point `MUSICSYNC_IPODPATCHER` at it.

---

## Music source and Jellyfin

### `music-sync source --nas //HOST/SHARE[/FOLDER] --user USER`
### `music-sync source --local DIR`
Sets where the music comes from. `--nas` asks for the password and keeps it in a private file.

```fish
music-sync source --nas //10.0.0.3/Music --user NAS_USER
music-sync source --local ~/Music
```

### `music-sync jellyfin [--local URL] [--remote URL] [--user USER] [--test] [--forget]`
Sets up Jellyfin (asks for the API key), tests it, or forgets it.
- `--local`: its address on the home network.
- `--remote`: its address from anywhere.

```fish
music-sync jellyfin --local http://10.0.0.3:30013 --user harry42203
music-sync jellyfin --test
```

---

## Skip lists

### `music-sync skip [PLAYER] [--paste FILE|-] [--all-players] [--replace]`
Without options, prints the player's skip list.
- `--paste FILE`: add the patterns from a file (`-` reads them from what you paste in).
- `--all-players`: work on the list every player leaves out.
- `--replace`: replace the list instead of adding to it.

```fish
music-sync skip "Echo Nano" --paste ~/old/nano-skip-list.txt
```

---

## Podcasts

```
music-sync podcasts list|add|remove [FEED] [--player P] [--keep N] [--latest-only|--all-new]
music-sync podcasts search WORDS | episodes FEED | played KEY... | unplayed KEY...
```

- `list`: a player's shows.
- `add FEED`: subscribe a player.
  - `--keep N`: how many of the newest episodes to start with (or, with `--latest-only`, to keep).
  - `--latest-only`: only ever the newest N unplayed.
  - `--all-new`: every new episode (the usual), each leaving once played or after 30 days unstarted.
- `remove FEED`: unsubscribe. Its episodes come off at the next sync.
- `search WORDS`: Apple's podcast directory.
- `episodes FEED`: a show's episodes, with their keys.
- `played KEY…` / `unplayed KEY…`: mark episodes. Played counts on every player.

---

## Moving settings

### `music-sync export-settings FILE`
Saves this computer's settings to a file, readable only by you.

### `music-sync import-settings FILE [--yes]`
Replaces this computer's settings with an exported file (asks first unless `--yes`).

---

## Events (`--events`)

`sync`, `preview`, `ipod-check`, `ipod-restore` and `rockwheel` with `--events` print one JSON object per line on stdout. The app reads them; scripts can too. The `event` field says which:

| event | When | Main fields |
|---|---|---|
| `phase` | the phase changes | `phase`: `scanning`, `syncing`, `stopping`, `finishing`, `stopped`, `finished` |
| `scan` | while scanning the library | `tracks`: how many so far |
| `plan` | the plan is ready | counts, notes and warnings, the room estimate |
| `preview` | a preview's result | the lists |
| `wontfit` | the music won't all fit and the player asks | the text to show |
| `progress` | while writing | `elapsed`, `eta` (seconds, after 5 files and 60 s), done and total counts, now writing, converting, system figures |
| `podcast` | the podcasts stage | `n` of `of`, `episode`, `got`, `size` |
| `finishing` | finishing steps | `stage`, and `pending`: data still to reach the player |
| `summary` | at the end | counts, failures, notes, why it stopped, the after-sync hint |
| `result` | `ipod-check`, `ipod-restore` and `rockwheel` | `rows` (label, value, problem), or `message`; `rockwheel status`: `status`; `rockwheel install`: `message`, `bootloader` (`not needed`, `there`, `written`), `moved_aside`, `rewritten`, `ejected` |
| `phase` (`rockwheel`) | each step | `phase`: `download`, `disk`, `bootloader`, `copy`, `remove`, `eject`; `text` |
| `password` (`rockwheel`) | just before the system's password dialog | `text` |
| `progress` (`rockwheel`) | downloading, copying, checking | `phase`: `download`, `copy`, `check`; `done`, `total` (bytes; 0 when unknown), `file` |
| `error` | it couldn't sync | `message`, in plain words |
| `ejected` | after ejecting | `ok`, `message` |

**Control words on stdin** (one per line):
- `stop`: stop safely (`rockwheel`: between files; running it again finishes it).
- `hangup`: the app went away; stop safely.
- `fit` / `nofit`: the answer to `wontfit`.

The exact fields are in `musicsync/run.py` (`plan_event`, `progress_event`, `summary_event`).
