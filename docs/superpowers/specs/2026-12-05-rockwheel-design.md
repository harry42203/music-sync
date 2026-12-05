# RockWheel in Music Sync: design

Agreed with Harry on 5 Dec 2026. Version 0.6.0.

## Why

Harry runs RockWheel on his iPod Videos, sometimes the official release and sometimes builds from his own fork. RockWheel's own app runs on Linux since 30 Nov 2026, but he doesn't want two iPod management apps: Music Sync is the one. His fork has a feature that won't go upstream and will need controls in an app later. That isn't part of this work. This work makes Music Sync handle RockWheel in general, so the later feature has somewhere to go.

## Goals

- **Update** RockWheel on an iPod that runs it, to the official release or to a build of his own. A build can be a `rockbox.zip`, a build folder holding one, or a release folder.
- **Install** RockWheel on a fresh iPod Video: one restored by iTunes on Windows, so it's FAT32 with Apple's firmware 1.3. This writes the bootloader.
- **Install over plain Rockbox** on a Video. The bootloader stays, and the old `.rockbox` is moved aside, as RockWheel's script and app do.
- **Uninstall:** take the bootloader off, so the iPod starts Apple's firmware. Optionally delete `.rockbox` too.
- **Finish** an update or install that was cut off.
- **The extra games** (Rockbox's, from `rockbox-games.zip`): keep, add or remove.
- **Say when a newer release is out.**
- **The same from the command line.**

## Not in this work

- Last.fm (Harry doesn't want it).
- The iPod photo/color. He has none to test on, and it needs RockWheel's own bootloader logic. It's refused, with a line saying why.
- The iPod classic, which RockWheel doesn't support.
- Converting or formatting a Mac-formatted iPod. It's refused with what to do instead (restore it in iTunes on Windows), as RockWheel's Linux script does.
- Playlist folders (they come from Apple's Music or iTunes) and covers for sideloaded songs (Music Sync syncs through the iTunesDB, so nothing is sideloaded).
- The controls for his fork's feature.
- Windows. The server edition's connector will need this later, so it goes in the brief as a requirement.

## What would make it a failure

- An iPod left half-updated with nothing to say so, or an update reported done when its files aren't right.
- Writing to the wrong disk, or a bootloader write with no way back.
- Music Sync and RockWheel's own app disagreeing about an iPod. Both must read each other's marks and folder names, so either can finish what the other started.
- A rewrite of ipodpatcher. Its own code does the disk work.

## Approaches considered

1. **Do it as RockWheel's app does (picked).**
   - Releases are downloaded by exact tag and their checksums checked.
   - Archives are checked before anything is written, and so is the room.
   - Each file goes under a temporary name and is renamed, with `rockbox.ipod` last, and a mark is left until the end.
   - Everything is read back past the cache and compared.

   It's more code, but cut-off or bad copies get put right.
2. **A plain copy over the top** (`unzip -o`). It's far less code, but a cut-off copy leaves a mix of versions with no sign, and nothing is checked.
3. **Run RockWheel's engine** (`rw-core-cli`). Rejected: it's a test tool for its developer, not an interface that's kept stable.

For the bootloader, ipodpatcher's own C code (from RockWheel's 2.2.1 tag, files unchanged) is built into a small helper. The helper uses a new disk-I/O file that works on a disk Music Sync has already opened. That is the same kind of alternative back end as ipodpatcher's own Windows I/O files.

## How it works

### The files (Python, `musicsync/rockwheel/`)

- **`release.py`**
  - Asks GitHub's API for the latest release (`releases/latest`), kept for an hour.
  - Downloads by exact tag into the cache (`~/.cache/music-sync/rockwheel/<tag>/`).
  - Checks every file against `SHA256SUMS` and `SHA256SUMS-games`.
  - The bootloader must be one Music Sync knows by its SHA-256: Rockbox's v4.0 for the Video, as in RockWheel's app.
- **`source.py`:** a file or folder of Harry's own.
  - Takes `rockbox.zip` itself, or a folder with `rockbox.zip`, optional `rockbox-games.zip`, `bootloader-ipodvideo.ipod` and `SHA256SUMS`.
  - Checksums are checked when present.
- **`archive.py`:** the zip is read from its central directory. The whole archive is refused if any entry:
  - isn't a plain file or folder under `.rockbox/`;
  - has `..` in its path, an absolute path, a link, or encryption;
  - has a name FAT32 can't hold, or one that differs from another only in case;
  - takes it past 20,000 entries or 1 GiB.

  The firmware archive must also have `.rockbox/rockbox.ipod`, and a `rockbox-info.txt` with `Target: ipodvideo`.
- **`install.py`:** the copy, matching RockWheel's app.
  - **The plan:**
    - another Rockbox's `.rockbox` (no RockWheel marker file, no mark) is moved to `.rockbox-old-<stamp>`;
    - an unfinished mark is noted;
    - the current version is read;
    - the games action is decided.
  - **Room:** the archive's bytes, less those of the files it replaces, plus the largest replaced file, plus 40 MB.
  - **Copy:**
    - leftovers (`*.rw-new`, `._*`) are swept;
    - the mark `.rockbox/.install-incomplete` is written, in the app's text format;
    - each file is written as `name.rw-new`, flushed, then renamed;
    - the order is everything else, then `rockbox-info.txt`, then `rockbox.ipod`, then the games.
  - **Check:** every file is read back past the cache (O_DIRECT, or the page cache dropped where a file system can't do O_DIRECT) and its CRC32 and size compared. Wrong files are written once more and checked again; still wrong stops with an error.
  - **Finish:** the mark goes, leftovers are swept, and the disk is synced.
- **Games:** `.rockbox/no-extra-games` records "leave them off", as the app and script do.

### The disk (`musicsync/rockwheel/disk.py` and the C helper)

- The whole disk is opened through UDisks' `Block.OpenDevice` (read-write, O_EXCL) after the iPod's volume is unmounted.
  - The system's own password dialog asks first. Music Sync never sees the password.
  - The Flatpak already has the UDisks permission.
  - The file descriptor comes over D-Bus and is passed to the helper as fd 3.
- **`helper/musicsync-ipodpatcher`** has three commands:
  - `info` prints JSON from `read_partinfo`, `read_directory` and `getmodel`: Mac-formatted or not, the model, the main firmware's version, whether a bootloader is there, and where its bytes are;
  - `add-bootloader FILE`;
  - `delete-bootloader`.
- The steps around the write:
  - checks: a Video, not Mac-formatted, Apple's firmware at 1.3 or later (low byte at least 0x12);
  - when a bootloader is already there, the files are updated only;
  - a backup of the whole firmware partition goes to `~/.local/share/music-sync/rockwheel/firmware/<serial>-<stamp>.bin`, with a JSON file of where it came from and its SHA-256, after checking there's room;
  - the backup is read back and checked;
  - the partition table and USB serial are checked again just before writing;
  - after the write, `info` again must show the bootloader, with its bytes matching the file less its 8-byte header;
  - if they don't match, the backup is written back and checked.

### Flows

- **Update or reinstall** (a bootloader is there): files only, no password.
- **First install:**
  1. Files ready and room checked.
  2. Unmount, open the disk (password), read `info` and check it.
  3. Back up the firmware partition, then write the bootloader and check it.
  4. Close the disk, mount the volume, copy and check the files, finish, eject.

  If it's cut between the bootloader and the files, running Install again sees a bootloader and does the files only.
- **Install over Rockbox:** files only, with the old folder moved aside.
- **Uninstall:**
  1. Unmount, open the disk, check a bootloader is there.
  2. Back it up, run `delete-bootloader`, then check none is there.
  3. Mount the volume again. Delete `.rockbox` if asked, then eject.

### The app

The player page gets a RockWheel card, for iPod players that are a Video. That's known from `rockbox-info.txt`'s target, or USB 05ac:1209 with Apple's firmware.

- **RockWheel on it:**
  - the version, and "2.x.y is out" when a newer release exists;
  - Update to 2.x.y;
  - Install from a file…;
  - an Extra games switch;
  - Uninstall….

  A build that isn't a release version shows as "your own build (<version>)".
- **An unfinished mark:** "An update to X didn't finish", with Finish.
- **Plain Rockbox, or Apple's firmware only:** Install RockWheel, and Install from a file….
- **A dialog** shows the step, a progress bar and the result. Before a password is needed, it says the system will ask for one.
- Sync and the RockWheel jobs never run at once.

The job runs as `music-sync rockwheel … --events` in its own process, as Check iPod does.

A fresh iPod is added as a player first (Add a player, as an iPod), then installed from its page.

The release check asks GitHub only, with a User-Agent naming Music Sync and its version. With no network there's no note, and Install from a file still works.

### Command line

`music-sync rockwheel PLAYER status|install|uninstall`, with these options:
- `--file PATH`, `--tag TAG`;
- `--games keep|add|remove`;
- `--delete-files` (uninstall);
- `--dry-run`, `--events`.

### Tests

- **Unit tests:**
  - archive checks, versions, checksums;
  - plan and room;
  - copy and check, including faults injected at every write (as RockWheel's app's tests do), a cut-off run then finished, and a bad copy rewritten;
  - the mark readable both ways with the app's format;
  - sweeping.
- **The real 2.2.1 release files** when the network allows.
- **The helper, against ipodpatcher's own command-line tool:** both are built from the same sources. Each runs on a copy of a synthetic iPod Video disk image (MBR, firmware partition with Apple's stop sign and an image directory). The resulting images must be byte for byte the same, for add and for delete, and `info` must agree with `--list`.
- **On the device, by Harry:** the 30 GB 5.5G for a first install, an unplug during an update then Finish, his own build, and Uninstall. Then the 512 GB one for an update.

## Left to the builder

The exact wording and layout follow the app's existing pages. The helper's build goes in the Flatpak manifest (a module built with `make`) and in the PKGBUILD.
