# RockWheel in Music Sync: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Music Sync updates, installs, finishes and uninstalls RockWheel on iPod Video players, from the official release or from Harry's own builds.

**Architecture:**
- A `musicsync/rockwheel/` package does the files side in Python, matching RockWheel's app (`core/src/install.rs`, `archive.rs`, `source.rs`) file for file and mark for mark.
- The disk side is ipodpatcher's own C code from RockWheel 2.2.1, vendored unchanged. It's built into a small helper that takes a disk Music Sync opened through UDisks.
- The app and the CLI run it as `music-sync rockwheel … --events` in its own process.

**Tech stack:**
- Python 3.11, jeepney (D-Bus, fd passing), zipfile, zlib.crc32.
- C (ipodpatcher) with make.
- PySide6/Kirigami QML.
- pytest for the new tests.

**Spec:** `docs/superpowers/specs/2026-12-05-rockwheel-design.md`

## Global constraints

- **On-iPod names identical to RockWheel's app:**
  - `.rockbox/.install-incomplete`, whose body is the app's `Mark::render` format: two comment lines, then `To:`, `From:`, `Tag:`, `Started:`;
  - `.rw-new` as the temporary suffix;
  - `.rockbox/no-extra-games`;
  - `.rockbox-old-YYYYMMDD-HHMMSS` (then `-2`…`-99`);
  - the RockWheel marker `.rockbox/wps/iClassic-Square/About Backdrop.bmp`.
- **Room** = new bytes − bytes of the files they replace (0 when moving aside) + the largest replaced file + 40 MiB.
- **Write order:** everything else, then `.rockbox/rockbox-info.txt`, then `.rockbox/rockbox.ipod`, then the games.
- **Archive limits:** 20,000 entries, 1 GiB in total, 240-character names. Every entry is under `.rockbox/`.
- **Video only:** `Target: ipodvideo`. The known bootloader file's SHA-256 is `19dfa0e930689f5afdeaae18f4c56b472cbed9c6c3a7039bb32b646d8040298f`, and its payload's (the file less its 8-byte header) is `5f54e2e43005dd49e72903fbb7c8eb42980044cf9011746a6e69a202f32100ae`.
- **Apple's firmware** must be 1.3 or later: the main (osos) image's version, low byte at least 0x12.
- **Releases** come from `ssarkisy/RockWheel`:
  - the latest from `https://api.github.com/repos/ssarkisy/RockWheel/releases/latest`, cached for 3,600 s;
  - files from `https://github.com/ssarkisy/RockWheel/releases/download/<tag>/<file>`.
- **No password handling:** UDisks `OpenDevice` brings up the system's own dialog.
- **Errors in plain words,** each saying whether anything was changed.
- **Ruff** passes (`ruff check musicsync tests`).

## Review focus

1. **The iPod unplugged mid-copy:** the next run sees the mark and finishes. This is a test in Task 4 that injects a fault at every write and then runs again.
2. **A build for another player, or with no `rockbox.ipod`:** refused before anything is written (Task 2).
3. **Not enough room:** refused with the MB needed, and nothing written (Task 4).
4. **A Mac-formatted iPod, a non-Video, or Apple's firmware older than 1.3:** refused before any write, and the disk is byte for byte unchanged (Task 5).
5. **A bootloader that doesn't read back right:** the backup is written back and the disk ends up as it started (Task 5, with a helper stand-in that corrupts the write).

---

### Task 1: The ipodpatcher helper

**Files:**
- Create: `helper/ipodpatcher/` with these files copied unchanged from RockWheel at tag v2.2.1 (`f6cc432f`), `utils/ipodpatcher/`:
  - `ipodpatcher.c`, `ipodpatcher.h`, `ipodio.h`, `parttypes.h`;
  - `fat32format.c`, `arc4.c`, `arc4.h`, `ipodpatcher_aupd.c`;
  - `ipodio-posix.c` and `main.c` (used only to build the reference tool for the tests).
- Create: `helper/ipodpatcher/VENDORED`, giving the tag, the commit and each file's SHA-256.
- Create: `helper/ipodio-fd.c`, the `ipodio.h` interface on fd 3 (taken from `ipodio-posix.c`'s Linux parts).
- Create: `helper/musicsync-ipodpatcher.c`, `helper/Makefile`.
- Test: `tests/test_helper.py`, `tests/ipodimage.py` (the synthetic disk images).

**Interfaces:**
- Produces: the executable `musicsync-ipodpatcher` with three commands:
  - `info` prints one JSON object: `{"sector_size", "macpod", "model", "modelstr", "target", "osos_version", "has_bootloader", "fw_start", "boot_offset", "boot_len", "nimages"}`;
  - `add-bootloader FILE`;
  - `delete-bootloader`.

  The disk is fd 3. Exit 0 on success; 2 if the disk can't be read as an iPod; 3 if the write failed.
- Produces: `tests/ipodimage.make(path, *, macpod=False, osos_version=0x00010300|0x12, model=0x5)`, which writes a disk image with an MBR, a firmware partition with Apple's stop sign, and a directory holding an `osos` image.

- [ ] **Step 1:** Write `test_info_matches_list`. On an image, the helper's `info` and the reference tool's `--list` agree on the model and on whether there's a bootloader.
- [ ] **Step 2:** Write `test_add_same_as_ipodpatcher`. Copy the image twice. Run the reference `ipodpatcher IMG --add-bootloader BOOT` on one and the helper on the other, through fd 3. The files must be byte for byte equal, and `info` must say `has_bootloader: true`.
- [ ] **Step 3:** Write `test_delete_same_as_ipodpatcher`, the same for delete.
- [ ] **Step 4:** Write `test_macpod_info`. A Mac-formatted image gives `macpod: true` and the helper's add exits 2 without changing a byte.
- [ ] **Step 5:** Run them and see them fail (no helper yet).
- [ ] **Step 6:** Write `ipodio-fd.c` and `musicsync-ipodpatcher.c`. `ipod_open` takes fd 3 (BLKSSZGET for the sector size, falling back to 512, as `ipodio-posix.c` does), and `ipod_reopen_rw` checks the fd was opened read-write. Then the Makefile: targets `musicsync-ipodpatcher` and `ipodpatcher-ref`, with `-Wall -W`.
- [ ] **Step 7:** Run `make -C helper && pytest tests/test_helper.py -v`. All pass.
- [ ] **Step 8:** Commit.

### Task 2: Versions and archives

**Files:**
- Create: `musicsync/rockwheel/__init__.py` (the constants from Global constraints, and `class RockWheelError(Exception)` with `code: str`).
- Create: `musicsync/rockwheel/version.py`, `musicsync/rockwheel/archive.py`.
- Test: `tests/test_rw_archive.py`.

**Interfaces:**
- `version.parse(text) -> tuple[int, int, int] | None`: `N.N` or `N.N.N` digits only.
- `version.parse_tag(tag) -> tuple | None`.
- `version.read_info(text) -> dict`, with keys `target`, `version`, `features: list[str]`.
- `version.is_newer(latest: str, installed: str) -> bool`.
- `archive.Entry(name: str, size: int, crc32: int)`.
- `archive.Archive.open(path, *, firmware: bool) -> Archive`, with `.files: list[Entry]`, `.dirs: list[str]`, `.total_bytes: int`, `.info: dict | None` and `.extract(entry, out, progress)`.
- `archive.ArchiveError(RockWheelError)`.

- [ ] **Step 1:** Write the tests:
  - `test_release_zip_opens`: 2.2.1's `rockbox.zip` from `tests/data` if it's there, otherwise built by a fixture. Expect target `ipodvideo` and version `2.2.1`.
  - `test_refuses` for each of: `../x`, `/abs`, `.rockbox/a` together with `.rockbox/A`, a name outside `.rockbox/`, an encrypted entry, a symlink entry, `a:b` (FAT32), no `rockbox.ipod`, and `Target: ipod6g`. Each raises `ArchiveError` with its own `code`.
  - `test_is_newer`: `("2.2.1", "2.2.0")` is True, `("2.2", "2.2.0")` is False, and `("2.2.1", "abc123")` is False.
- [ ] **Step 2:** Run them and see them fail.
- [ ] **Step 3:** Implement, reading only the central directory (`zipfile.ZipFile.infolist`).
- [ ] **Step 4:** Run the tests. They pass.
- [ ] **Step 5:** Commit.

### Task 3: Where the files come from

**Files:**
- Create: `musicsync/rockwheel/release.py`, `musicsync/rockwheel/source.py`.
- Test: `tests/test_rw_source.py`.

**Interfaces:**
- `release.Release(tag: str, version: str, published: str)`.
- `release.latest(cache_dir, *, fetch=None) -> Release | None`. It returns None with no network, and keeps the answer for an hour with its ETag.
- `release.download(tag, cache_dir, *, fetch=None, progress=None) -> source.Files`.
- `source.Files(firmware: Path, games: Path | None, bootloader: Path | None, version: str, tag: str | None)`.
- `source.from_path(path) -> Files`.
- `source.check_bootloader(path) -> str`. It returns the payload's SHA-256, and raises `RockWheelError("unknown-bootloader")` for a file it doesn't know.

- [ ] **Step 1:** Write the tests:
  - `test_download_checks_sums`, with a stand-in `fetch` serving a release folder. A wrong sum raises `damaged`. A second call uses the cache: no fetch calls.
  - `test_latest_cached`.
  - `test_from_zip`, `test_from_build_folder` and `test_from_release_folder_bad_sum`.
  - `test_unknown_bootloader`.
- [ ] **Step 2:** Run them and see them fail.
- [ ] **Step 3:** Implement with `urllib.request`. The User-Agent is `Music Sync/<version>`, and downloads are capped at 512 MiB per file.
- [ ] **Step 4:** Run the tests. They pass.
- [ ] **Step 5:** Commit.

### Task 4: The copy and the check

**Files:**
- Create: `musicsync/rockwheel/install.py`.
- Test: `tests/test_rw_install.py`.

**Interfaces:**
- `install.Fs(root)`: `stat`, `create`, `rename`, `remove`, `makedirs`, `listdir`, `free_bytes`, `open_uncached`, `sync`. Tests subclass it to inject faults.
- `install.Mark(to, from_, tag, started)`, with `.render() -> str`, `Mark.parse(text) -> Mark | None` and `.applies_to(current) -> bool`.
- `install.read_mark(root) -> Mark | None`.
- `install.plan(fs, firmware, games, choice: "keep" | "add" | "remove") -> Plan`. A Plan has `moving_aside`, `unfinished`, `current`, `games: "none" | "copy" | "remove"`, `files` and `bytes`.
- `install.space(fs, plan, firmware, games) -> Space(need, free)`.
- `install.run(fs, firmware, games, plan, *, to, tag, stop: threading.Event, progress) -> Outcome`. An Outcome has `files_written`, `moved_aside` and `rewritten`. `progress` receives `{"phase": "copy" | "check", "done", "total", "file"}`.

- [ ] **Step 1:** Write the tests:
  - `test_fresh_copy_and_check`;
  - `test_order`: the recorded renames end with info, then the firmware, then the games;
  - `test_update_keeps_other_files` (`config.cfg` and `itunesdb.dat` are untouched);
  - `test_other_rockbox_moved_aside`;
  - `test_no_room_writes_nothing`;
  - `test_cut_at_every_write_then_finish`: for N in 1..all operations, fail at N, then run again and check;
  - `test_bad_copy_rewritten_once` and `test_bad_twice_errors`;
  - `test_mark_matches_app_format`: render, then compare with the app's text from `install.rs`;
  - `test_games_keep_add_remove`;
  - `test_sweep`.
- [ ] **Step 2:** Run them and see them fail.
- [ ] **Step 3:** Implement as in `install.rs`. `open_uncached` uses O_DIRECT with an mmap-aligned buffer. On EINVAL it uses fsync then `posix_fadvise(DONTNEED)`, then reads.
- [ ] **Step 4:** Run the tests. They pass.
- [ ] **Step 5:** Commit.

### Task 5: The disk

**Files:**
- Create: `musicsync/rockwheel/disk.py`.
- Test: `tests/test_rw_disk.py`.

**Interfaces:**
- `disk.open_whole_disk(volume) -> int`. This is UDisks `Block.OpenDevice("rw", {"flags": O_EXCL})` on the volume's drive's whole-disk block. The volume must be unmounted first.
- `disk.Disk(fd)` has these methods:
  - `.info() -> dict` (the helper's JSON);
  - `.payload_sha() -> str | None`;
  - `.backup(dest_dir, serial) -> Path`;
  - `.restore(path)`;
  - `.add_bootloader(file)`;
  - `.delete_bootloader()`.
- `disk.check_for_install(info) -> None`. It raises `RockWheelError` with code `macpod`, `not-video` or `old-firmware`.
- `disk.write_bootloader(d, file, backups, serial) -> None`, which backs up, writes, checks, and restores on a mismatch.

- [ ] **Step 1:** Write the tests, on image files opened `os.open(…, O_RDWR)` and the real helper:
  - `test_install_on_fresh_image`;
  - `test_refuse_macpod_unchanged`, `test_refuse_old_firmware_unchanged` and `test_refuse_not_video`;
  - `test_mismatch_restores_backup`, with the helper path pointed at a stand-in that writes junk;
  - `test_uninstall`.
- [ ] **Step 2:** Run them and see them fail.
- [ ] **Step 3:** Implement. `open_whole_disk` uses jeepney with `enable_fds=True`. The whole-disk block is the Block whose `Drive` matches and which has the `PartitionTable` interface. The helper is found by the `MUSICSYNC_IPODPATCHER` environment variable, else on `PATH`.
- [ ] **Step 4:** Run the tests. They pass.
- [ ] **Step 5:** Commit.

### Task 6: Jobs and the command line

**Files:**
- Create: `musicsync/rockwheel/jobs.py`.
- Modify: `musicsync/cli.py` (the `rockwheel` subcommand).
- Test: `tests/test_rw_jobs.py`.

**Interfaces:**
- `jobs.status(mount, *, latest=None) -> dict`, with keys:
  - `state`: `"rockwheel" | "rockbox" | "apple" | "unsupported"`;
  - `version`, `custom: bool`, `target`;
  - `unfinished: {"to", "from"} | None`;
  - `latest: str | None`, `newer: bool`;
  - `games: bool`, `why: str`.
- `jobs.install(player, files, *, games, stop, emit, opener=disk.open_whole_disk, dry_run=False) -> dict`.
- `jobs.uninstall(player, *, delete_files, emit, opener=…, dry_run=False) -> dict`.
- `emit(dict)` receives events:
  - `{"event": "phase", "phase", "text"}`;
  - `{"event": "progress", "phase", "done", "total", "file"}`;
  - `{"event": "password"}`;
  - `{"event": "result", "message"}`;
  - `{"event": "error", "message"}`.
- CLI: `music-sync rockwheel PLAYER {status,install,uninstall} [--file PATH] [--tag TAG] [--games keep|add|remove] [--delete-files] [--dry-run] [--events]`.

- [ ] **Step 1:** Write the tests:
  - `test_status_states`, on folders laid out as each state;
  - `test_install_files_only_when_bootloader_there`, with an opener stand-in returning an image that has the bootloader. Expect no bootloader write and the files copied;
  - `test_first_install`;
  - `test_dry_run_changes_nothing`.
- [ ] **Step 2:** Run them and see them fail.
- [ ] **Step 3:** Implement. The volume is unmounted and mounted again with `system`'s UDisks calls, and ejected at the end with `system.eject`.
- [ ] **Step 4:** Run the tests. They pass.
- [ ] **Step 5:** Commit.

### Task 7: The app

**Files:**
- Modify: `musicsync/app/backend.py`. Add:
  - `rockwheelStatus(pid) -> QVariantMap` (runs in the background and reports by `rockwheelStatusReady(pid, map)`);
  - `rockwheelRun(pid, action, path, games)`;
  - `rockwheelStop(pid)`;
  - the signals `rockwheelProgress(pid, map)` and `rockwheelDone(pid, ok, message)`.

  Add the RockWheel job to `_ipod_free`.
- Modify: `musicsync/app/qml/PlayerPage.qml` (the RockWheel card).
- Create: `musicsync/app/qml/RockWheelDialog.qml`.

- [ ] **Step 1:** Add the card and dialog with the states from the spec's "The app". Install from a file uses the existing file chooser (a zip, or a folder).
- [ ] **Step 2:** Run it offscreen (`QT_QPA_PLATFORM=offscreen`). The QML must load without errors, and the card's states must be checked with stand-in status maps.
- [ ] **Step 3:** Commit.

### Task 8: Packaging, docs, version

**Files:**
- Modify: `packaging/flatpak/com.ballycon.MusicSync.yml` (a `musicsync-ipodpatcher` module, built with make) and `packaging/arch/PKGBUILD`.
- Modify: `pyproject.toml` (the `musicsync.rockwheel` package, version 0.6.0), `musicsync/__init__.py` and the metainfo (0.6.0 release notes).
- Modify the docs:
  - `docs/user-guide.md`, `docs/cli.md`, `docs/files-and-formats.md`;
  - `docs/architecture.md`, `docs/building.md` (the helper, pytest), `docs/troubleshooting.md`;
  - `CHANGELOG.md` and `docs/server-brief.md` (the RockWheel requirement).
- Modify: the project's tracking doc (RockWheel 2.2.1 checked; Music Sync now installs it).

- [ ] **Step 1:** Make the changes. Then run `ruff check musicsync tests`, `pytest -q`, and `appstreamcli validate` on the metainfo if it's available.
- [ ] **Step 2:** Commit, push the branch, and open a pull request.
