# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The bootloader on the disk: checks, backup, write, read-back, restore,
on synthetic iPod Video images through the real helper."""

import hashlib
import json
import os
import stat
import sys

import pytest

import ipodimage
from musicsync.rockwheel import RockWheelError, disk, source


@pytest.fixture
def boot(tmp_path, monkeypatch):
    path = ipodimage.bootloader(tmp_path / "bootloader-ipodvideo.ipod")
    data = path.read_bytes()
    monkeypatch.setitem(source.KNOWN_VIDEO, hashlib.sha256(data).hexdigest(), hashlib.sha256(data[8:]).hexdigest())
    return path


def opened(path):
    return disk.Disk(os.open(path, os.O_RDWR))


def read(path):
    return path.read_bytes()


def test_info_and_check(tmp_path, helper):
    img = ipodimage.make(tmp_path / "a.img")
    with opened(img) as d:
        info = d.info()
        disk.check_for_install(info)
        assert info["target"] == "ipodvideo" and not info["has_bootloader"]
        assert d.payload_sha(info) is None


def test_install_on_fresh_image(tmp_path, helper, boot):
    img = ipodimage.make(tmp_path / "a.img")
    with opened(img) as d:
        assert disk.write_bootloader(d, boot, tmp_path / "backups", "SER1") == "written"
        info = d.info()
        assert info["has_bootloader"]
        assert d.payload_sha(info) == hashlib.sha256(read(boot)[8:]).hexdigest()
    [backup] = (tmp_path / "backups").glob("SER1-*.bin")
    meta = json.loads(backup.with_suffix(".json").read_text())
    assert meta["sha256"] == hashlib.sha256(backup.read_bytes()).hexdigest()
    assert meta["offset"] == ipodimage.FW_START * 512 and meta["size"] == backup.stat().st_size


def test_bootloader_there_already_kept(tmp_path, helper, boot):
    img = ipodimage.make(tmp_path / "a.img")
    with opened(img) as d:
        disk.write_bootloader(d, boot, tmp_path / "b", "S")
    before = read(img)
    with opened(img) as d:
        assert disk.write_bootloader(d, boot, tmp_path / "b", "S") == "there"
    assert read(img) == before


@pytest.mark.parametrize("kwargs, code", [
    ({"macpod": True}, "macpod"),
    ({"vers": ipodimage.VIDEO << 8 | 0x11}, "old-firmware"),
    ({"vers": 0xC0 << 8 | 0x12}, "not-video"),          # a nano (1st gen)
    ({"osos_first": False}, "unusual"),                  # Apple's firmware not the first image
])
def test_refused_unchanged(tmp_path, helper, boot, kwargs, code):
    img = ipodimage.make(tmp_path / "a.img", **kwargs)
    before = read(img)
    with opened(img) as d, pytest.raises(RockWheelError) as e:
        disk.write_bootloader(d, boot, tmp_path / "b", "S")
    assert e.value.code == code and not e.value.changed
    assert read(img) == before
    assert not (tmp_path / "b").exists()


def test_unknown_bootloader_refused(tmp_path, helper):
    img = ipodimage.make(tmp_path / "a.img")
    other = ipodimage.bootloader(tmp_path / "x.ipod", seed=3)
    before = read(img)
    with opened(img) as d, pytest.raises(RockWheelError) as e:
        disk.write_bootloader(d, other, tmp_path / "b", "S")
    assert e.value.code == "unknown-bootloader" and read(img) == before


def stand_in(tmp_path, helper, action):
    """A helper that runs the real one, then for add-bootloader writes junk
    over the bootloader's bytes (a write the disk got wrong)."""
    script = tmp_path / "corrupt-helper"
    script.write_text(f"""#!{sys.executable}
import json, os, subprocess, sys
fd = int(sys.argv[2])
r = subprocess.run([{helper!r}] + sys.argv[1:], pass_fds=(fd,))
if sys.argv[3] == {action!r} and r.returncode == 0:
    info = json.loads(subprocess.run([{helper!r}, "--fd", str(fd), "info"], pass_fds=(fd,),
                                     capture_output=True, text=True).stdout)
    os.pwrite(fd, b"junk" * 64, info["boot_offset"] or info["fw_start"] + 4096)
    os.fsync(fd)
sys.exit(r.returncode)
""")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def test_mismatch_restores_backup(tmp_path, helper, boot, monkeypatch):
    img = ipodimage.make(tmp_path / "a.img")
    before = read(img)
    monkeypatch.setenv("MUSICSYNC_IPODPATCHER", str(stand_in(tmp_path, helper, "add-bootloader")))
    with opened(img) as d, pytest.raises(RockWheelError) as e:
        disk.write_bootloader(d, boot, tmp_path / "b", "S")
    assert e.value.code == "bootloader-mismatch" and not e.value.changed
    assert read(img) == before


def test_uninstall(tmp_path, helper, boot):
    img = ipodimage.make(tmp_path / "a.img")
    apple = ipodimage.osos_bytes(img)
    with opened(img) as d:
        disk.write_bootloader(d, boot, tmp_path / "b", "S")
    with opened(img) as d:
        disk.remove_bootloader(d, tmp_path / "b", "S")
        assert not d.info()["has_bootloader"]
    assert ipodimage.osos_bytes(img) == apple     # (Apple's firmware as it was; the images stay where they moved)


def test_uninstall_nothing_there(tmp_path, helper):
    img = ipodimage.make(tmp_path / "a.img")
    with opened(img) as d, pytest.raises(RockWheelError) as e:
        disk.remove_bootloader(d, tmp_path / "b", "S")
    assert e.value.code == "no-bootloader"


def test_no_room_for_backup(tmp_path, helper, boot, monkeypatch):
    img = ipodimage.make(tmp_path / "a.img")
    before = read(img)
    monkeypatch.setattr(disk, "_free", lambda path: 1024)
    with opened(img) as d, pytest.raises(RockWheelError) as e:
        disk.write_bootloader(d, boot, tmp_path / "b", "S")
    assert e.value.code == "no-room-backup" and read(img) == before


def test_not_an_ipod(tmp_path, helper):
    img = tmp_path / "blank.img"
    img.write_bytes(bytes(1 << 20))
    with opened(img) as d, pytest.raises(RockWheelError) as e:
        d.info()
    assert e.value.code == "not-an-ipod"


def test_whole_disk_found():
    objects = {
        "/b/sdb": {disk.UDISKS + ".Block": {"Drive": ("o", "/d/ipod")},
                   disk.UDISKS + ".PartitionTable": {}},
        "/b/sdb2": {disk.UDISKS + ".Block": {"Drive": ("o", "/d/ipod")},
                    disk.UDISKS + ".Partition": {}},
        "/b/sda": {disk.UDISKS + ".Block": {"Drive": ("o", "/d/other")},
                   disk.UDISKS + ".PartitionTable": {}},
    }
    assert disk.whole_disk(objects, "/d/ipod") == "/b/sdb"
    assert disk.whole_disk(objects, "/d/none") is None


def wrecking(tmp_path, helper):
    """A helper whose add-bootloader writes junk over the firmware's
    directory and fails, leaving a disk that doesn't read as an iPod's."""
    script = tmp_path / "wrecking-helper"
    script.write_text(f"""#!{sys.executable}
import os, subprocess, sys
fd = int(sys.argv[2])
if sys.argv[3] == "add-bootloader":
    os.pwrite(fd, b"junk" * 1024, {ipodimage.FW_START * 512})
    os.fsync(fd)
    sys.exit(3)
sys.exit(subprocess.run([{helper!r}] + sys.argv[1:], pass_fds=(fd,)).returncode)
""")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def test_failed_write_unreadable_restored(tmp_path, helper, boot, monkeypatch):
    img = ipodimage.make(tmp_path / "a.img")
    before = read(img)
    monkeypatch.setenv("MUSICSYNC_IPODPATCHER", str(wrecking(tmp_path, helper)))
    with opened(img) as d, pytest.raises(RockWheelError) as e:
        disk.write_bootloader(d, boot, tmp_path / "b", "S")
    assert e.value.code == "bootloader-mismatch" and not e.value.changed
    assert read(img) == before


def test_read_back_drops_the_cache(tmp_path, helper, boot, monkeypatch):
    """The bootloader's bytes are read from the disk, not from the
    computer's cache of what the helper wrote."""
    img = ipodimage.make(tmp_path / "a.img")
    dropped = []
    real = os.posix_fadvise
    monkeypatch.setattr(os, "posix_fadvise", lambda fd, off, n, how: dropped.append(how) or real(fd, off, n, how))
    with opened(img) as d:
        disk.write_bootloader(d, boot, tmp_path / "b", "S")
        dropped.clear()
        d.payload_sha(d.info())
    assert os.POSIX_FADV_DONTNEED in dropped
