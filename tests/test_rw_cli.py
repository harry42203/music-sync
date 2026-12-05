# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""`music-sync rockwheel`: status and a dry run, as the app reads them (--events)."""

import json
import types

import pytest
from test_rw_archive import make_zip

from musicsync import cli, system
from musicsync.rockwheel import RockWheelError, jobs, release


@pytest.fixture
def player(tmp_path, monkeypatch):
    root = tmp_path / "ipod"
    root.mkdir()
    vol = system.Volume(device="/dev/sdz2", uuid="1234-ABCD", fstype="vfat", mountpoint=str(root))
    p = types.SimpleNamespace(volume=vol, profile=types.SimpleNamespace(name="Video", ipod=True, id="x"))
    monkeypatch.setattr(cli, "_open_ipod", lambda s, a: p)
    monkeypatch.setattr(cli, "listen_for_stop", lambda: None)   # (the app's stdin; and signals stay pytest's)
    monkeypatch.setattr(cli, "stop_handlers", lambda: None)
    monkeypatch.setattr(cli.settings_mod, "load", lambda: types.SimpleNamespace(players={}))
    monkeypatch.setattr(jobs, "_usb", lambda mount: {"product": 0x1209, "serial": ""})
    monkeypatch.setattr(release, "latest", lambda cache, **kw: release.Release("v2.2.1", "2026-12-02"))
    return root


def events(capsys):
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]


def test_status_events(player, capsys):
    cli.main(["rockwheel", "status", "Video", "--events"])
    [ev] = events(capsys)
    assert ev["event"] == "result" and ev["status"]["state"] == "apple"
    assert ev["status"]["latest"] == "2.2.1" and ev["status"]["supported"]


def test_status_text(player, capsys):
    cli.main(["rockwheel", "status", "Video"])
    out = capsys.readouterr().out
    assert "Apple's firmware" in out and "2.2.1" in out


def test_install_dry_run_from_file(player, tmp_path, capsys, monkeypatch):
    def offline(tag, cache, **kw):
        raise RockWheelError("download", "Couldn't download RockWheel's bootloader: offline.")
    monkeypatch.setattr(release, "bootloader", offline)
    z = make_zip(tmp_path / "rockbox.zip", ver="9f3e2a1")
    with pytest.raises(SystemExit) as e:
        cli.main(["rockwheel", "install", "Video", "--file", str(z), "--dry-run", "--events"])
    assert e.value.code == 2                 # a first install needs the bootloader: from the release, offline here
    assert events(capsys)[-1]["event"] == "error"


def test_update_dry_run(player, tmp_path, capsys):
    (player / ".rockbox").mkdir()
    (player / ".rockbox/rockbox-info.txt").write_text("Target: ipodvideo\nVersion: 2.2.0\nFeatures: covers_inbox\n")
    z = make_zip(tmp_path / "rockbox.zip", ver="9f3e2a1")
    cli.main(["rockwheel", "install", "Video", "--file", str(z), "--dry-run", "--events"])
    ev = events(capsys)[-1]
    assert ev["event"] == "result" and "dry run" in ev["message"] and "9f3e2a1" in ev["message"]
