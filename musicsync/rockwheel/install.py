# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Copying RockWheel onto the iPod and checking the copy: what RockWheel's
app does (core/src/install.rs), with the same names on the iPod.

- **Room first.** RockWheel's scripts' formula decides before anything is
  written.
- **Another Rockbox** (a .rockbox without RockWheel's marker file and
  without a mark) is renamed to .rockbox-old-<date>; RockWheel's own
  .rockbox is updated in place, so its settings and library files stay.
- **The mark** .rockbox/.install-incomplete names the version going on
  before any file is written, and goes only after the check. While it's
  there, Music Sync (and RockWheel's app) offer to finish.
- **Each file** is written under a temporary name (.rw-new), flushed to
  the disk and renamed over the old one, so a cut never leaves half of
  one; the next run sweeps what a cut left. rockbox-info.txt, then
  rockbox.ipod come last of the firmware, then the games.
- **The check** reads every file back past the computer's cache and
  compares its CRC32 and size with the zip's. A file that differs is
  written once more and checked again; still wrong stops with an error."""

import dataclasses
import errno
import mmap
import os
import shutil
import time
import zlib
from pathlib import Path

from . import GAMES_DECLINED, INFO_FILE, FIRMWARE_FILE, MARK, MARKER, ROOT, SPARE, TEMP_SUFFIX, \
    RockWheelError, version

MB = 1024 * 1024


# ------------------------------------------------------------------ the iPod's files

class Writer:
    """A file being written to the iPod: finish() flushes it to the disk."""

    def __init__(self, path):
        self._f = open(path, "wb")

    def write(self, b):
        return self._f.write(b)

    def finish(self):
        self._f.flush()
        os.fsync(self._f.fileno())
        self._f.close()

    def close(self):
        self._f.close()


class UncachedReader:
    """A file read back from the disk itself, not from the computer's memory
    of what was written: O_DIRECT where the file system allows it (vfat
    does), else with the file's cached pages dropped first. read() gives
    the next chunk (up to 1 MiB), b"" at the end."""

    CHUNK = MB

    def __init__(self, path):
        self._path, self._pos, self._buf = path, 0, None
        try:
            self._fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECT", 0))
            self._buf = mmap.mmap(-1, self.CHUNK)       # (page-aligned, as O_DIRECT needs)
        except OSError as e:
            if e.errno != errno.EINVAL:
                raise
            self._cached()

    def _cached(self):
        if self._buf is not None:
            os.close(self._fd)
            self._buf.close()
            self._buf = None
        self._fd = os.open(self._path, os.O_RDONLY)
        os.posix_fadvise(self._fd, 0, 0, os.POSIX_FADV_DONTNEED)

    def read(self, n=-1):
        if self._buf is not None:
            try:
                got = os.preadv(self._fd, [self._buf], self._pos)
                data = self._buf[:got]
            except OSError as e:
                if e.errno != errno.EINVAL:
                    raise
                self._cached()
                return self.read()
        else:
            data = os.pread(self._fd, self.CHUNK, self._pos)
        self._pos += len(data)
        return data

    def close(self):
        os.close(self._fd)
        if self._buf is not None:
            self._buf.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Fs:
    """The iPod's music volume, by paths relative to its top folder. The
    tests put faults in by subclassing it."""

    def __init__(self, root):
        self.root = Path(root)

    def _p(self, rel):
        return self.root / rel

    def stat(self, rel):
        """(is a folder, size), or None if it isn't there."""
        try:
            st = os.stat(self._p(rel))
        except FileNotFoundError:
            return None
        return os.path.isdir(self._p(rel)), st.st_size

    def create(self, rel):
        return Writer(self._p(rel))

    def rename(self, src, dst):
        os.replace(self._p(src), self._p(dst))

    def remove(self, rel):
        os.remove(self._p(rel))

    def makedirs(self, rel):
        os.makedirs(self._p(rel), exist_ok=True)

    def listdir(self, rel):
        with os.scandir(self._p(rel)) as it:
            return [(e.name, e.is_dir(follow_symlinks=False)) for e in it]

    def read_small(self, rel, limit=65536):
        try:
            with open(self._p(rel), "rb") as f:
                return f.read(limit)
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            return None

    def free_bytes(self):
        return shutil.disk_usage(self.root).free

    def open_uncached(self, rel):
        return UncachedReader(self._p(rel))

    def sync(self):
        os.sync()


def _is_file(fs, rel):
    s = fs.stat(rel)
    return s is not None and not s[0]


def sweep(fs, folder=ROOT):
    """Remove what a cut-off run (and a Mac) left in folder: *.rw-new and ._* files."""
    if not (s := fs.stat(folder)) or not s[0]:
        return
    stack = [folder]
    while stack:
        d = stack.pop()
        for name, is_dir in fs.listdir(d):
            path = f"{d}/{name}"
            if is_dir:
                stack.append(path)
            elif name.startswith("._") or name.endswith(TEMP_SUFFIX):
                try:
                    fs.remove(path)
                except FileNotFoundError:
                    pass


# ------------------------------------------------------------------ the mark

@dataclasses.dataclass
class Mark:
    """What .rockbox/.install-incomplete says: the version going on, the one
    before, the release's tag (none for one's own build), when it began."""
    to: str
    from_: str | None = None
    tag: str | None = None
    started: str = ""

    def render(self):
        s = ("# Music Sync: an install of RockWheel that hasn't finished.\n"
             "# Music Sync or RockWheel's app offers to finish it; it goes when done.\n"
             f"To: {self.to}\n")
        if self.from_:
            s += f"From: {self.from_}\n"
        if self.tag:
            s += f"Tag: {self.tag}\n"
        return s + f"Started: {self.started}\n"

    @classmethod
    def parse(cls, text):
        m = cls(to="")
        for line in text.splitlines():
            if line.startswith("#"):
                continue
            key, sep, value = line.partition(":")
            if not sep:
                continue
            value = value.strip()
            match key.strip():
                case "To":
                    m.to = value
                case "From":
                    m.from_ = value or None
                case "Tag":
                    m.tag = value or None
                case "Started":
                    m.started = value
        return m if m.to else None

    def applies_to(self, current):
        """Whether the iPod is still as this mark left it: its rockbox-info.txt
        says the old version, the new one, or nothing. Anything else means
        another tool installed since."""
        return current is None or current in (self.to, self.from_)


def read_mark(fs):
    fs = fs if isinstance(fs, Fs) else Fs(fs)
    raw = fs.read_small(MARK)
    return Mark.parse(raw.decode("utf-8", "replace")) if raw is not None else None


def installed_version(fs):
    raw = fs.read_small(INFO_FILE)
    return (version.read_info(raw.decode("utf-8", "replace"))["version"] or None) if raw is not None else None


def _now(fmt):
    return time.strftime(fmt, time.localtime())


# ------------------------------------------------------------------ the plan

@dataclasses.dataclass
class Plan:
    moving_aside: bool          # another Rockbox's .rockbox goes aside
    unfinished: Mark | None     # a mark from a run that didn't finish (and still applies)
    current: str | None         # rockbox-info.txt's version now
    games: str                  # "none", "copy" or "remove"
    files: int
    bytes: int


def plan(fs, firmware, games, choice):
    """What a run will do, decided before anything is written. choice is the
    extra games': "keep" (update them if they're on the iPod), "add" or
    "remove"."""
    rockbox = (s := fs.stat(ROOT)) is not None and s[0]
    mark = read_mark(fs) if rockbox else None
    current = installed_version(fs) if rockbox else None
    moving_aside = rockbox and not _is_file(fs, MARKER) and mark is None
    if games is None:
        action = "none"
    elif choice == "add":
        action = "copy"
    elif choice == "remove":
        action = "remove"
    else:   # as the scripts: any of its games on the iPod means they were added
        have = not moving_aside and any(_is_file(fs, e.name) for e in games.files if e.name.endswith(".rock"))
        action = "copy" if have else "none"
    files, size = len(firmware.files), firmware.total_bytes
    if action == "copy":
        files, size = files + len(games.files), size + games.total_bytes
    return Plan(moving_aside, mark if mark and mark.applies_to(current) else None, current, action, files, size)


@dataclasses.dataclass
class Space:
    need: int
    free: int

    @property
    def short_mb(self):
        return -(-max(0, self.need - self.free) // MB)


def space(fs, plan, firmware, games):
    """RockWheel's scripts' formula: the archive's bytes, less those of the
    files it replaces (none when the old folder goes aside), plus 40 MB.
    Writing under a temporary name keeps one old file beside its new copy
    until the rename, so the largest replaced file is added."""
    new = old = peak = 0
    for a in [firmware] + ([games] if plan.games == "copy" else []):
        for e in a.files:
            new += e.size
            if not plan.moving_aside and (s := fs.stat(e.name)) and not s[0]:
                old += s[1]
                peak = max(peak, s[1])
    return Space(max(0, new - old) + SPARE + peak, fs.free_bytes())


# ------------------------------------------------------------------ the run

@dataclasses.dataclass
class Outcome:
    files_written: int = 0
    bytes_written: int = 0
    moved_aside: str | None = None     # .rockbox-old-<date>, when another Rockbox went aside
    rewritten: list = dataclasses.field(default_factory=list)


def firmware_order(entries):
    """The firmware's files in the order they're written: everything else,
    then rockbox-info.txt, then rockbox.ipod."""
    rank = {INFO_FILE: 1, FIRMWARE_FILE: 2}
    return sorted(entries, key=lambda e: rank.get(e.name, 0))


class _Progress:
    def __init__(self, report, phase, total):
        self.report, self.p = report, {"phase": phase, "done": 0, "total": total, "file": ""}

    def tell(self):
        if self.report:
            self.report(dict(self.p))


def _write_failed(name, e):
    if e.errno == errno.ENOSPC:
        return RockWheelError("full", f"The iPod became full while writing {name}. The update isn't finished: "
                                      "free some space, then run it again to finish.", changed=True)
    return RockWheelError("write", f"Writing {name} to the iPod failed ({e.strerror or e}). The update isn't "
                                   "finished: connect the iPod again and run it again to finish.", changed=True)


def _stopped():
    return RockWheelError("stopped", "Stopped. The update isn't finished: run it again to finish it.", changed=True)


def _write_entry(fs, arc, entry, prog):
    prog.p["file"] = entry.name
    prog.tell()
    parent = entry.name.rpartition("/")[0]
    tmp = entry.name + TEMP_SUFFIX
    base = prog.p["done"]

    def moved(n):
        prog.p["done"] = base + n
        prog.tell()
    try:
        fs.makedirs(parent)
        w = fs.create(tmp)
        try:
            arc.extract(entry, w, moved)
            w.finish()
        except BaseException:
            w.close()
            raise
        fs.rename(tmp, entry.name)
    except OSError as e:
        try:
            fs.remove(tmp)            # (after a cut this fails too, and the next run sweeps it)
        except OSError:
            pass
        raise _write_failed(entry.name, e) from None
    prog.p["done"] = base + entry.size


def _free_old_name(fs):
    base = f".rockbox-old-{_now('%Y%m%d-%H%M%S')}"
    for name in [base] + [f"{base}-{i}" for i in range(2, 100)]:
        if fs.stat(name) is None:
            return name
    raise RockWheelError("write", "There's no free name for the old .rockbox folder. Nothing was changed.")


def _copy(fs, firmware, games, plan, to, tag, stop, report):
    out = Outcome()
    if stop.is_set():
        raise RockWheelError("stopped", "Stopped. Nothing was changed.")
    prog = _Progress(report, "copy", plan.bytes)
    try:
        sweep(fs)
        if plan.moving_aside:
            out.moved_aside = _free_old_name(fs)
            fs.rename(ROOT, out.moved_aside)
        fs.makedirs(ROOT)
        mark = Mark(to, None if plan.moving_aside else plan.current, tag, _now("%Y-%m-%d %H:%M:%S"))
        w = fs.create(MARK + TEMP_SUFFIX)
        w.write(mark.render().encode())
        w.finish()
        fs.rename(MARK + TEMP_SUFFIX, MARK)
        for d in firmware.dirs + (games.dirs if plan.games == "copy" else []):
            fs.makedirs(d)
    except OSError as e:
        raise _write_failed(ROOT, e) from None
    prog.tell()
    sets = [(firmware, firmware_order(firmware.files))]
    if plan.games == "copy":
        sets.append((games, games.files))
    for arc, entries in sets:
        for e in entries:
            if stop.is_set():
                raise _stopped()
            _write_entry(fs, arc, e, prog)
            out.files_written += 1
            out.bytes_written += e.size
    try:
        if plan.games == "copy" and fs.stat(GAMES_DECLINED):
            fs.remove(GAMES_DECLINED)
        elif plan.games == "remove":
            for e in games.files:
                if fs.stat(e.name):
                    fs.remove(e.name)
            w = fs.create(GAMES_DECLINED)
            w.finish()
        sweep(fs)
        fs.sync()
    except OSError as e:
        raise _write_failed(ROOT, e) from None
    return out


def _written(firmware, games, plan):
    files = [(firmware, e) for e in firmware_order(firmware.files)]
    if plan.games == "copy":
        files += [(games, e) for e in games.files]
    return files


def _check_files(fs, files, stop, report):
    """The files that don't read back as the zip has them."""
    prog = _Progress(report, "check", sum(e.size for _, e in files))
    prog.tell()
    bad = []
    for arc, e in files:
        if stop.is_set():
            raise _stopped()
        prog.p["file"] = e.name
        base, crc, size = prog.p["done"], 0, 0
        try:
            with fs.open_uncached(e.name) as f:
                while chunk := f.read():
                    crc, size = zlib.crc32(chunk, crc), size + len(chunk)
                    prog.p["done"] = base + min(size, e.size)
                    prog.tell()
        except FileNotFoundError:
            size = -1                 # (a file that isn't there is a wrong copy, not a failed read)
        except OSError as x:
            raise RockWheelError("read", f"Reading {e.name} back from the iPod failed ({x.strerror or x}). "
                                         "Connect it again and run it again to finish.", changed=True) from None
        if size != e.size or crc != e.crc32:
            bad.append((arc, e))
        prog.p["done"] = base + e.size
    return bad


def _check(fs, firmware, games, plan, stop, report):
    bad = _check_files(fs, _written(firmware, games, plan), stop, report)
    if not bad:
        return []
    prog = _Progress(report, "copy", sum(e.size for _, e in bad))
    for arc, e in bad:
        _write_entry(fs, arc, e, prog)
    try:
        sweep(fs)
        fs.sync()
    except OSError as x:
        raise _write_failed(ROOT, x) from None
    still = _check_files(fs, bad, stop, report)
    if still:
        raise RockWheelError("mismatch", f"{still[0][1].name} still differs from the release after being "
                                         "written twice: the iPod's storage may be failing. The update isn't "
                                         "finished.", changed=True)
    return [e.name for _, e in bad]


def _finish(fs):
    try:
        if fs.stat(MARK):
            fs.remove(MARK)
        sweep(fs)
        fs.sync()
    except OSError as e:
        raise _write_failed(MARK, e) from None


def check_room(fs, plan, firmware, games):
    """Raise "no-room" (nothing written) if the files won't fit."""
    room = space(fs, plan, firmware, games)
    if room.need > room.free:
        raise RockWheelError("no-room", f"The iPod needs {room.short_mb} MB more free space for RockWheel. Free "
                                        "some up (leave a few albums off) and try again. Nothing was changed.")


def run(fs, firmware, games, plan, *, to, tag, stop, progress=None):
    """Room, copy, check and finish. Raises RockWheelError: "no-room" (nothing
    written), or with changed=True a stop or a failure that a second run
    finishes."""
    check_room(fs, plan, firmware, games)
    out = _copy(fs, firmware, games, plan, to, tag, stop, progress)
    out.rewritten = _check(fs, firmware, games, plan, stop, progress)
    _finish(fs)
    return out
