# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The jobs: status, install (update, over Rockbox, first install), uninstall,
on a folder standing in for the iPod's volume and an image for its disk."""

import hashlib
import os
import threading

import pytest
from test_rw_archive import make_zip

import ipodimage
from musicsync import system
from musicsync.rockwheel import MARK, MARKER, RockWheelError, jobs, release, source


@pytest.fixture
def boot(tmp_path, monkeypatch):
    path = ipodimage.bootloader(tmp_path / "bootloader-ipodvideo.ipod")
    data = path.read_bytes()
    monkeypatch.setitem(source.KNOWN_VIDEO, hashlib.sha256(data).hexdigest(), hashlib.sha256(data[8:]).hexdigest())
    return path


@pytest.fixture
def files(tmp_path, boot):
    d = tmp_path / "rel"
    d.mkdir()
    make_zip(d / "rockbox.zip", [MARKER, ".rockbox/codecs/mpa.codec"])
    os.link(boot, d / boot.name)
    return source.files_in(d, "v2.2.1")


class Rig:
    """A volume (a folder), its disk (an image), and the unmount/mount/eject
    the jobs ask of the system, recorded."""

    def __init__(self, tmp_path, monkeypatch, **image):
        self.root = tmp_path / "mnt"
        self.root.mkdir()
        self.image = ipodimage.make(tmp_path / "disk.img", **image)
        self.vol = system.Volume(device="/dev/sdz2", uuid="1234-ABCD", fstype="vfat", mountpoint=str(self.root))
        self.calls, self.opened = [], 0
        monkeypatch.setattr(jobs, "_unmount", self._unmount)
        monkeypatch.setattr(jobs, "_mount", self._mount)
        monkeypatch.setattr(jobs, "_eject", lambda vol: self.calls.append("eject") or (True, "Ejected."))
        monkeypatch.setattr(jobs, "backups_dir", lambda: tmp_path / "backups")
        monkeypatch.setattr(jobs, "_usb", lambda mount: {"vendor": 0x05AC, "product": 0x1209, "serial": ""})

    def _unmount(self, vol):
        self.calls.append("unmount")
        vol.mountpoint = ""

    def _mount(self, vol):
        self.calls.append("mount")
        vol.mountpoint = str(self.root)
        return vol.mountpoint

    def opener(self, vol):
        assert vol.mountpoint == "", "the disk is opened only while its volume is unmounted"
        self.opened += 1
        return os.open(self.image, os.O_RDWR)

    def info(self, helper):
        from musicsync.rockwheel import disk
        with disk.Disk(os.open(self.image, os.O_RDWR)) as d:
            return d.info()


def rockwheel_on(root, ver="2.2.0"):
    (root / MARKER).parent.mkdir(parents=True, exist_ok=True)
    (root / MARKER).write_bytes(b"x")
    (root / ".rockbox/rockbox-info.txt").write_text(f"Target: ipodvideo\nVersion: {ver}\nFeatures: covers_inbox\n")
    (root / ".rockbox/itunesdb.dat").write_bytes(b"db")


def run_install(rig, files, **kw):
    events = []
    out = jobs.install(rig.vol, files, games="keep", stop=threading.Event(), emit=events.append,
                       opener=rig.opener, **kw)
    return out, events


def test_status_states(tmp_path):
    root = tmp_path / "v"
    root.mkdir()
    s = jobs.status(str(root), usb_product=0x1209)
    assert (s["state"], s["target"], s["supported"]) == ("apple", "ipodvideo", True)
    assert jobs.status(str(root), usb_product=0x1261)["supported"] is False        # a classic
    (root / ".rockbox").mkdir()
    (root / ".rockbox/rockbox-info.txt").write_text("Target: ipodvideo\nVersion: abc\n")
    assert jobs.status(str(root))["state"] == "rockbox"
    rockwheel_on(root)
    s = jobs.status(str(root), latest=release.Release("v2.2.1"))
    assert (s["state"], s["version"], s["custom"], s["latest"], s["newer"]) == \
        ("rockwheel", "2.2.0", False, "2.2.1", True)
    (root / ".rockbox/rockbox-info.txt").write_text("Target: ipodvideo\nVersion: 9f3e2a1\nFeatures: covers_inbox\n")
    s = jobs.status(str(root), latest=release.Release("v2.2.1"))
    assert s["custom"] and not s["newer"]
    (root / MARK).write_text("To: 2.2.1\nFrom: 9f3e2a1\nStarted: x\n")
    assert jobs.status(str(root))["unfinished"] == {"to": "2.2.1", "from": "9f3e2a1", "tag": None}
    (root / ".rockbox/rockbox-info.txt").write_text("Target: ipod6g\nVersion: 2.2.0\nFeatures: covers_inbox\n")
    assert jobs.status(str(root))["supported"] is False


def test_update_files_only(tmp_path, monkeypatch, files, helper):
    rig = Rig(tmp_path, monkeypatch)
    rockwheel_on(rig.root)
    out, events = run_install(rig, files)
    assert rig.opened == 0 and rig.calls == ["eject"]
    assert not any(e["event"] == "password" for e in events)
    assert (rig.root / ".rockbox/itunesdb.dat").read_bytes() == b"db"
    assert out["bootloader"] == "not needed" and "2.2.1" in out["message"]


def test_first_install(tmp_path, monkeypatch, files, helper):
    rig = Rig(tmp_path, monkeypatch)
    out, events = run_install(rig, files)
    assert rig.opened == 1 and rig.calls == ["unmount", "mount", "eject"]
    assert [e for e in events if e["event"] == "password"]
    assert rig.info(helper)["has_bootloader"] and out["bootloader"] == "written"
    assert (rig.root / ".rockbox/rockbox.ipod").exists() and not (rig.root / MARK).exists()
    assert list((tmp_path / "backups").glob("1234-ABCD-*.bin"))


def test_over_rockbox_bootloader_kept(tmp_path, monkeypatch, files, helper, boot):
    rig = Rig(tmp_path, monkeypatch)
    from musicsync.rockwheel import disk
    with disk.Disk(os.open(rig.image, os.O_RDWR)) as d:
        disk.write_bootloader(d, boot, tmp_path / "pre", "x")
    (rig.root / ".rockbox").mkdir()
    (rig.root / ".rockbox/rockbox-info.txt").write_text("Target: ipodvideo\nVersion: v4.0\n")
    out, _ = run_install(rig, files)
    assert out["bootloader"] == "there" and out["moved_aside"]


def test_first_install_needs_a_bootloader_file(tmp_path, monkeypatch, files, helper):
    rig = Rig(tmp_path, monkeypatch)
    own = source.Files(files.firmware, None, None, "9f3e2a1", None)
    with pytest.raises(RockWheelError) as e:
        run_install(rig, own)
    assert e.value.code == "no-bootloader-file" and rig.opened == 0


def test_macpod_refused_volume_mounted_again(tmp_path, monkeypatch, files, helper):
    rig = Rig(tmp_path, monkeypatch, macpod=True)
    before = rig.image.read_bytes()
    with pytest.raises(RockWheelError) as e:
        run_install(rig, files)
    assert e.value.code == "macpod" and rig.calls == ["unmount", "mount"]
    assert rig.image.read_bytes() == before and not (rig.root / ".rockbox").exists()


def test_no_room_before_password(tmp_path, monkeypatch, files, helper):
    rig = Rig(tmp_path, monkeypatch)
    from musicsync.rockwheel import install
    monkeypatch.setattr(install.Fs, "free_bytes", lambda self: 1)
    with pytest.raises(RockWheelError) as e:
        run_install(rig, files)
    assert e.value.code == "no-room" and rig.opened == 0 and rig.calls == []


def test_dry_run_changes_nothing(tmp_path, monkeypatch, files, helper):
    rig = Rig(tmp_path, monkeypatch)
    before = rig.image.read_bytes()
    out, _ = run_install(rig, files, dry_run=True)
    assert rig.opened == 0 and rig.calls == [] and rig.image.read_bytes() == before
    assert not (rig.root / ".rockbox").exists()
    assert "bootloader" in out["message"].lower()


def test_unsupported_refused(tmp_path, monkeypatch, files, helper):
    rig = Rig(tmp_path, monkeypatch)
    with pytest.raises(RockWheelError) as e:
        jobs.install(rig.vol, files, games="keep", stop=threading.Event(), emit=lambda e: None,
                     opener=rig.opener, usb_product=0x1261)
    assert e.value.code == "unsupported"


def test_uninstall(tmp_path, monkeypatch, files, helper):
    rig = Rig(tmp_path, monkeypatch)
    run_install(rig, files)
    rig.calls.clear()
    out = jobs.uninstall(rig.vol, delete_files=True, emit=lambda e: None, opener=rig.opener)
    assert not rig.info(helper)["has_bootloader"]
    assert not (rig.root / ".rockbox").exists() and rig.calls == ["unmount", "mount", "eject"]
    assert "Apple's firmware" in out["message"]


def test_uninstall_keeps_files(tmp_path, monkeypatch, files, helper):
    rig = Rig(tmp_path, monkeypatch)
    run_install(rig, files)
    jobs.uninstall(rig.vol, delete_files=False, emit=lambda e: None, opener=rig.opener)
    assert (rig.root / ".rockbox/rockbox.ipod").exists()


def test_bootloader_only_download(tmp_path, boot):
    from test_rw_source import FakeNet
    srv = tmp_path / "srv" / "v2.2.1"
    srv.mkdir(parents=True)
    os.link(boot, srv / boot.name)
    (srv / "SHA256SUMS").write_text(f"{source.sha256_file(boot)}  {boot.name}\n")
    net = FakeNet(tmp_path / "srv")
    path = release.bootloader("v2.2.1", tmp_path / "cache", net=net)
    assert path.read_bytes() == boot.read_bytes()
    net.calls.clear()
    assert release.bootloader("v2.2.1", tmp_path / "cache", net=net) == path and net.calls == []


def test_mount_again_retries(monkeypatch):
    """After the bootloader's write the system rereads the disk's partitions,
    so mounting again can fail for a moment."""
    tries = []

    def flaky(vol):
        tries.append(1)
        if len(tries) < 3:
            raise OSError("not a filesystem yet")
        vol.mountpoint = "/run/media/x/IPOD"
        return vol.mountpoint
    monkeypatch.setattr(system, "mount", flaky)
    monkeypatch.setattr(jobs, "MOUNT_WAIT", 0.0)
    vol = system.Volume(device="/dev/sdz2")
    assert jobs._mount(vol) == "/run/media/x/IPOD" and len(tries) == 3
