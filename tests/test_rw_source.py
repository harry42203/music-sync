# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Where RockWheel's files come from: a release (by tag, checked against its
SHA256SUMS, kept by tag) or the person's own build."""

import hashlib
import json
import shutil

import pytest
from test_rw_archive import make_zip

import ipodimage
from musicsync.rockwheel import RockWheelError, release, source

KNOWN = "19dfa0e930689f5afdeaae18f4c56b472cbed9c6c3a7039bb32b646d8040298f"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class FakeNet:
    """GitHub, served from a folder laid out as releases/download/<tag>/<file>,
    and the API's answer for releases/latest."""

    def __init__(self, root, latest=None):
        self.root, self.latest, self.calls = root, latest, []

    def get(self, url, headers=None, limit=1 << 20):
        self.calls.append(url)
        if url.endswith("/releases/latest"):
            if self.latest is None:
                raise release.NetError("no network")
            if (headers or {}).get("If-None-Match") == '"e1"':
                return 304, {}, b""
            return 200, {"ETag": '"e1"'}, json.dumps(self.latest).encode()
        f = self.root / url.split("/releases/download/")[1]
        if not f.is_file():
            return 404, {}, b""
        return 200, {}, f.read_bytes()

    def download(self, url, dest, limit, progress=None):
        status, _, body = self.get(url, limit=limit)
        if status == 404:
            raise release.NotFound(url)
        dest.write_bytes(body)


@pytest.fixture
def known_bootloader(monkeypatch, tmp_path):
    """A synthetic bootloader file that source.check_bootloader knows."""
    path = ipodimage.bootloader(tmp_path / "bootloader-ipodvideo.ipod")
    data = path.read_bytes()
    monkeypatch.setitem(source.KNOWN_VIDEO, hashlib.sha256(data).hexdigest(),
                        hashlib.sha256(data[8:]).hexdigest())
    return path


@pytest.fixture
def served(tmp_path, known_bootloader):
    """A release v2.2.1 with its sums, and v2.2.0 with a wrong sum."""
    for tag in ("v2.2.1", "v2.2.0"):
        d = tmp_path / "srv" / tag
        d.mkdir(parents=True)
        make_zip(d / "rockbox.zip", ver=tag[1:])
        make_zip(d / "rockbox-games.zip", [".rockbox/rocks/games/a.rock"], firmware=False)
        shutil.copy(known_bootloader, d)
        (d / "SHA256SUMS").write_text(f"{sha(d / 'rockbox.zip')}  rockbox.zip\n"
                                      f"{sha(d / 'bootloader-ipodvideo.ipod')}  bootloader-ipodvideo.ipod\n")
        (d / "SHA256SUMS-games").write_text(f"{sha(d / 'rockbox-games.zip')}  rockbox-games.zip\n")
    bad = tmp_path / "srv" / "v2.2.0" / "SHA256SUMS"
    bad.write_text("0" * 64 + "  rockbox.zip\n" + bad.read_text().splitlines(True)[1])
    return tmp_path / "srv"


def test_download_checks_and_keeps(served, tmp_path):
    net = FakeNet(served)
    f = release.download("v2.2.1", tmp_path / "cache", net=net)
    assert f.version == "2.2.1" and f.tag == "v2.2.1"
    assert f.games and f.bootloader and f.firmware.name == "rockbox.zip"
    net.calls.clear()
    again = release.download("v2.2.1", tmp_path / "cache", net=net)
    assert again == f and net.calls == []


def test_download_damaged(served, tmp_path):
    with pytest.raises(RockWheelError) as e:
        release.download("v2.2.0", tmp_path / "cache", net=FakeNet(served))
    assert e.value.code == "damaged"
    assert not list((tmp_path / "cache").rglob("rockbox.zip"))


def test_download_bad_tag(served, tmp_path):
    with pytest.raises(RockWheelError) as e:
        release.download("../x", tmp_path / "cache", net=FakeNet(served))
    assert e.value.code == "bad-tag"


def test_latest_cached_an_hour(tmp_path):
    net = FakeNet(tmp_path, latest={"tag_name": "v2.2.1", "published_at": "2026-12-02T10:00:00Z"})
    r = release.latest(tmp_path / "cache", net=net, now=1000.0)
    assert (r.tag, r.version) == ("v2.2.1", "2.2.1")
    assert release.latest(tmp_path / "cache", net=net, now=1000.0 + 3599) == r
    assert len(net.calls) == 1
    assert release.latest(tmp_path / "cache", net=net, now=1000.0 + 3601) == r   # 304: still it
    assert len(net.calls) == 2


def test_latest_offline(tmp_path):
    assert release.latest(tmp_path / "cache", net=FakeNet(tmp_path), now=0.0) is None


def test_from_zip(tmp_path):
    f = source.from_path(make_zip(tmp_path / "rockbox.zip", ver="2.2.1-harry"))
    assert f.version == "2.2.1-harry" and f.tag is None and f.games is None and f.bootloader is None


def test_from_build_folder(tmp_path, known_bootloader):
    d = tmp_path / "build"
    d.mkdir()
    make_zip(d / "rockbox.zip", ver="abc1234")
    make_zip(d / "rockbox-games.zip", [".rockbox/rocks/games/a.rock"], firmware=False)
    shutil.copy(known_bootloader, d)
    f = source.from_path(d)
    assert f.version == "abc1234" and f.games == d / "rockbox-games.zip"
    assert f.bootloader == d / "bootloader-ipodvideo.ipod"


def test_from_folder_bad_sum(tmp_path):
    d = tmp_path / "rel"
    d.mkdir()
    make_zip(d / "rockbox.zip")
    (d / "SHA256SUMS").write_text("0" * 64 + "  rockbox.zip\n")
    with pytest.raises(RockWheelError) as e:
        source.from_path(d)
    assert e.value.code == "damaged"


def test_from_folder_without_zip(tmp_path):
    with pytest.raises(RockWheelError) as e:
        source.from_path(tmp_path)
    assert e.value.code == "no-zip"


def test_unknown_bootloader(tmp_path):
    path = ipodimage.bootloader(tmp_path / "bootloader-ipodvideo.ipod", seed=99)
    with pytest.raises(RockWheelError) as e:
        source.check_bootloader(path)
    assert e.value.code == "unknown-bootloader"


def test_real_bootloader_known(release_dir):
    import os
    assert source.check_bootloader(os.path.join(release_dir, "bootloader-ipodvideo.ipod")) == \
        "5f54e2e43005dd49e72903fbb7c8eb42980044cf9011746a6e69a202f32100ae"
    assert KNOWN in source.KNOWN_VIDEO
