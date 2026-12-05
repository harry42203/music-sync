# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The copy onto the iPod and its check, on folders, with faults injected."""

import errno
import os
import threading
import zipfile

import pytest
from test_rw_archive import make_zip

from musicsync.rockwheel import GAMES_DECLINED, MARK, MARKER, RockWheelError, archive, install

GAME = ".rockbox/rocks/games/sokoban.rock"
APP_MARK = ("# The RockWheel app: an install that hasn't finished.\n"
            "# The installer offers to finish it; it removes this file when done.\n"
            "To: 2.2.1\nFrom: 2.2.0\nTag: v2.2.1\nStarted: 2026-12-05 17:00:00\n")


@pytest.fixture
def zips(tmp_path):
    fw = make_zip(tmp_path / "rockbox.zip", [MARKER, ".rockbox/codecs/mpa.codec", ".rockbox/themes/a.cfg"])
    games = make_zip(tmp_path / "rockbox-games.zip", [GAME], firmware=False)
    with archive.Archive.open(fw, firmware=True) as f, archive.Archive.open(games, firmware=False) as g:
        yield f, g


def ipod(tmp_path, *, rockwheel=None, rockbox=False, games=False):
    root = tmp_path / "ipod"
    (root / ".rockbox").mkdir(parents=True)
    if rockwheel:
        (root / MARKER).parent.mkdir(parents=True)
        (root / MARKER).write_bytes(b"old")
        (root / ".rockbox/rockbox-info.txt").write_text(f"Target: ipodvideo\nVersion: {rockwheel}\n")
        (root / ".rockbox/rockbox.ipod").write_bytes(b"old firmware")
        (root / ".rockbox/config.cfg").write_text("theme: mine\n")
        (root / ".rockbox/itunesdb.dat").write_bytes(b"library")
    elif rockbox:
        (root / ".rockbox/rockbox-info.txt").write_text("Target: ipodvideo\nVersion: v4.0\n")
        (root / ".rockbox/config.cfg").write_text("rockbox\n")
    else:
        (root / ".rockbox").rmdir()
    if games:
        (root / GAME).parent.mkdir(parents=True)
        (root / GAME).write_bytes(b"old game")
    return root


def run(root, fw, games=None, choice="keep", fs=None, stop=None, events=None):
    fs = fs or install.Fs(root)
    plan = install.plan(fs, fw, games, choice)
    return install.run(fs, fw, games, plan, to=fw.info["version"], tag="v2.2.1",
                       stop=stop or threading.Event(), progress=(events.append if events is not None else None))


def same_as_zip(root, a):
    with zipfile.ZipFile(a.path) as z:
        return all((root / e.name).read_bytes() == z.read(e.name) for e in a.files)


class Recording(install.Fs):
    def __init__(self, root):
        super().__init__(root)
        self.renames = []

    def rename(self, src, dst):
        self.renames.append(dst)
        super().rename(src, dst)


class Faulty(install.Fs):
    """Fails the nth write to the iPod (a file made, a block written, a
    rename, a removal, a folder made), as an unplugged cable would."""

    def __init__(self, root, n):
        super().__init__(root)
        self.n, self.count = n, 0

    def _tick(self):
        self.count += 1
        if self.count == self.n:
            raise OSError(errno.EIO, "Input/output error")

    def create(self, rel):
        self._tick()
        f = super().create(rel)
        write, tick = f.write, self._tick

        def faulty_write(b):
            tick()
            return write(b)
        f.write = faulty_write
        return f

    def rename(self, src, dst):
        self._tick()
        super().rename(src, dst)

    def remove(self, rel):
        self._tick()
        super().remove(rel)

    def makedirs(self, rel):
        self._tick()
        super().makedirs(rel)


def test_fresh_copy_and_check(tmp_path, zips):
    fw, _ = zips
    root = ipod(tmp_path)
    events = []
    out = run(root, fw, events=events)
    assert same_as_zip(root, fw) and not (root / MARK).exists()
    assert out.files_written == len(fw.files) and out.rewritten == []
    assert {e["phase"] for e in events} == {"copy", "check"}
    assert events[-1]["done"] == events[-1]["total"]


def test_order(tmp_path, zips):
    fw, games = zips
    root = ipod(tmp_path, rockwheel="2.2.0", games=True)
    fs = Recording(root)
    run(root, fw, games, fs=fs)
    assert fs.renames[-3:] == [".rockbox/rockbox-info.txt", ".rockbox/rockbox.ipod", GAME]


def test_update_keeps_other_files(tmp_path, zips):
    fw, _ = zips
    root = ipod(tmp_path, rockwheel="2.2.0")
    run(root, fw)
    assert (root / ".rockbox/config.cfg").read_text() == "theme: mine\n"
    assert (root / ".rockbox/itunesdb.dat").read_bytes() == b"library"
    assert same_as_zip(root, fw)
    assert not list(root.glob(".rockbox-old-*"))


def test_other_rockbox_moved_aside(tmp_path, zips):
    fw, _ = zips
    root = ipod(tmp_path, rockbox=True)
    out = run(root, fw)
    assert out.moved_aside and (root / out.moved_aside / "config.cfg").read_text() == "rockbox\n"
    assert not (root / ".rockbox/config.cfg").exists() and same_as_zip(root, fw)


def test_no_room_writes_nothing(tmp_path, zips, monkeypatch):
    fw, _ = zips
    root = ipod(tmp_path, rockwheel="2.2.0")
    before = sorted(p.relative_to(root) for p in root.rglob("*"))
    monkeypatch.setattr(install.Fs, "free_bytes", lambda self: 10 * 1024 * 1024)
    with pytest.raises(RockWheelError) as e:
        run(root, fw)
    assert e.value.code == "no-room" and not e.value.changed
    assert "MB more free space" in str(e.value)
    assert sorted(p.relative_to(root) for p in root.rglob("*")) == before


def test_space_formula(tmp_path, zips):
    fw, _ = zips
    root = ipod(tmp_path, rockwheel="2.2.0")
    fs = install.Fs(root)
    plan = install.plan(fs, fw, None, "keep")
    old = len(b"old firmware") + len(b"old") + len("Target: ipodvideo\nVersion: 2.2.0\n")
    largest = max(len(b"old firmware"), len("Target: ipodvideo\nVersion: 2.2.0\n"))
    assert install.space(fs, plan, fw, None).need == fw.total_bytes - old + largest + 40 * 1024 * 1024


def test_cut_at_every_write_then_finish(tmp_path, zips):
    fw, games = zips
    n = 1
    while True:
        root = ipod(tmp_path / str(n), rockwheel="2.2.0", games=True)
        try:
            run(root, fw, games, fs=Faulty(root, n))
        except RockWheelError as e:
            assert e.code in ("write", "full") and e.changed
            unfinished = install.read_mark(root)
            assert unfinished is None or unfinished.to == "2.2.1"
            run(root, fw, games)                     # Finish
            assert same_as_zip(root, fw) and same_as_zip(root, games)
            assert not (root / MARK).exists()
            assert not [p for p in root.rglob("*") if p.name.endswith(".rw-new")]
            assert (root / ".rockbox/itunesdb.dat").read_bytes() == b"library"
            n += 1
            continue
        break
    assert n > len(fw.files) + len(games.files)      # (every write was cut once)


class BadOnce(install.Fs):
    """Reads one file back wrong, times times."""

    def __init__(self, root, name, times):
        super().__init__(root)
        self.name, self.times = name, times

    def open_uncached(self, rel):
        f = super().open_uncached(rel)
        if rel == self.name and self.times:
            self.times -= 1
            f.read = lambda n=-1, read=f.read: bytes(len(read(n)))
        return f


def test_bad_copy_rewritten_once(tmp_path, zips):
    fw, _ = zips
    root = ipod(tmp_path)
    plan_fs = BadOnce(root, ".rockbox/rockbox.ipod", 1)
    out = run(root, fw, fs=plan_fs)
    assert out.rewritten == [".rockbox/rockbox.ipod"] and not (root / MARK).exists()


def test_bad_twice_stops(tmp_path, zips):
    fw, _ = zips
    root = ipod(tmp_path)
    with pytest.raises(RockWheelError) as e:
        run(root, fw, fs=BadOnce(root, ".rockbox/rockbox.ipod", 2))
    assert e.value.code == "mismatch" and (root / MARK).exists()


def test_mark_both_ways():
    m = install.Mark.parse(APP_MARK)
    assert (m.to, m.from_, m.tag) == ("2.2.1", "2.2.0", "v2.2.1")
    again = install.Mark.parse(m.render())
    assert (again.to, again.from_, again.tag, again.started) == (m.to, m.from_, m.tag, m.started)
    assert [ln for ln in m.render().splitlines() if not ln.startswith("#")] == APP_MARK.splitlines()[2:]
    assert m.applies_to(None) and m.applies_to("2.2.0") and m.applies_to("2.2.1")
    assert not m.applies_to("2.1.0")
    assert install.Mark.parse("# only comments\n") is None


def test_unfinished_seen_and_finished(tmp_path, zips):
    fw, _ = zips
    root = ipod(tmp_path, rockwheel="2.2.0")
    (root / MARK).write_text(APP_MARK)
    fs = install.Fs(root)
    plan = install.plan(fs, fw, None, "keep")
    assert plan.unfinished.to == "2.2.1" and not plan.moving_aside
    run(root, fw)
    assert not (root / MARK).exists()


@pytest.mark.parametrize("had, choice, action", [
    (False, "keep", "none"), (True, "keep", "copy"), (False, "add", "copy"), (True, "remove", "remove")])
def test_games(tmp_path, zips, had, choice, action):
    fw, games = zips
    root = ipod(tmp_path, rockwheel="2.2.0", games=had)
    fs = install.Fs(root)
    assert install.plan(fs, fw, games, choice).games == action
    run(root, fw, games, choice)
    assert (root / GAME).exists() == (action == "copy")
    assert (root / GAMES_DECLINED).exists() == (action == "remove")


def test_sweep(tmp_path, zips):
    fw, _ = zips
    root = ipod(tmp_path, rockwheel="2.2.0")
    (root / ".rockbox/codecs").mkdir()
    (root / ".rockbox/codecs/x.codec.rw-new").write_bytes(b"half")
    (root / ".rockbox/._config.cfg").write_bytes(b"mac")
    run(root, fw)
    assert not (root / ".rockbox/codecs/x.codec.rw-new").exists()
    assert not (root / ".rockbox/._config.cfg").exists()


def test_stopped_keeps_mark(tmp_path, zips):
    fw, _ = zips
    root = ipod(tmp_path, rockwheel="2.2.0")
    stop = threading.Event()
    events = []

    def progress(ev):
        events.append(ev)
        if ev["done"] > 0:
            stop.set()
    fs = install.Fs(root)
    plan = install.plan(fs, fw, None, "keep")
    with pytest.raises(RockWheelError) as e:
        install.run(fs, fw, None, plan, to="2.2.1", tag=None, stop=stop, progress=progress)
    assert e.value.code == "stopped" and (root / MARK).exists()


def test_uncached_read(tmp_path):
    p = tmp_path / "f"
    p.write_bytes(os.urandom(3 * 1024 * 1024 + 17))
    with install.Fs(tmp_path).open_uncached("f") as f:
        assert b"".join(iter(lambda: f.read(1 << 20), b"")) == p.read_bytes()
