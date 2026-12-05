# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""RockWheel's archives: what may be written from one, and versions."""

import io
import os
import zipfile

import pytest

from musicsync.rockwheel import archive, version

INFO = "Target: ipodvideo\nTarget id: 15\nVersion: {v}\nFeatures: covers_inbox:lcd_color\n"


def make_zip(path, names=(), *, target="ipodvideo", ver="2.2.1", firmware=True, extra=()):
    """A firmware archive with rockbox.ipod and rockbox-info.txt, plus names
    (each a file holding its own name), plus extra ZipInfo/bytes pairs."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(".rockbox/", b"")
        if firmware:
            z.writestr(".rockbox/rockbox.ipod", b"firmware" * 100)
            z.writestr(".rockbox/rockbox-info.txt", INFO.format(v=ver).replace("ipodvideo", target))
        for n in names:
            z.writestr(n, n.encode())
        for zi, data in extra:
            z.writestr(zi, data)
    return path


def test_release_shape_opens(tmp_path):
    a = archive.Archive.open(make_zip(tmp_path / "rockbox.zip", [".rockbox/codecs/mpa.codec"]), firmware=True)
    assert a.info["target"] == "ipodvideo" and a.info["version"] == "2.2.1"
    assert "covers_inbox" in a.info["features"]
    assert {e.name for e in a.files} == {".rockbox/rockbox.ipod", ".rockbox/rockbox-info.txt",
                                         ".rockbox/codecs/mpa.codec"}
    assert a.dirs == [".rockbox"]
    assert a.total_bytes == sum(e.size for e in a.files)


def test_real_release_opens(release_dir):
    a = archive.Archive.open(os.path.join(release_dir, "rockbox.zip"), firmware=True)
    assert a.info["target"] == "ipodvideo" and version.parse(a.info["version"])
    g = archive.Archive.open(os.path.join(release_dir, "rockbox-games.zip"), firmware=False)
    assert all(e.name.startswith(".rockbox/rocks/") for e in g.files)


def test_extract_matches(tmp_path):
    a = archive.Archive.open(make_zip(tmp_path / "r.zip"), firmware=True)
    e = next(e for e in a.files if e.name.endswith("rockbox.ipod"))
    out, seen = io.BytesIO(), []
    a.extract(e, out, seen.append)
    assert out.getvalue() == b"firmware" * 100 and seen[-1] == e.size


def symlink():
    zi = zipfile.ZipInfo(".rockbox/link")
    zi.external_attr = 0o120777 << 16
    return zi


@pytest.mark.parametrize("names, extra, code", [
    (["../evil"], (), "bad-entry"),
    (["/etc/evil"], (), "bad-entry"),
    ([".rockbox/../x"], (), "bad-entry"),
    (["outside.txt"], (), "bad-entry"),
    ([".rockbox/a.txt", ".rockbox/A.TXT"], (), "bad-entry"),
    ([".rockbox/a:b"], (), "bad-entry"),
    ([".rockbox/con.txt"], (), "bad-entry"),
    ([".rockbox/x.rw-new"], (), "bad-entry"),
    ([".rockbox/.install-incomplete"], (), "bad-entry"),
    ([".rockbox/trailing."], (), "bad-entry"),
    ([], ((symlink(), b"/etc/passwd"),), "bad-entry"),
])
def test_refuses_entries(tmp_path, names, extra, code):
    with pytest.raises(archive.ArchiveError) as e:
        archive.Archive.open(make_zip(tmp_path / "r.zip", names, extra=extra), firmware=True)
    assert e.value.code == code


def test_refuses_other_target(tmp_path):
    with pytest.raises(archive.ArchiveError) as e:
        archive.Archive.open(make_zip(tmp_path / "r.zip", target="ipod6g"), firmware=True)
    assert e.value.code == "wrong-target"
    assert "ipod6g" in str(e.value)


def test_refuses_no_firmware(tmp_path):
    with pytest.raises(archive.ArchiveError) as e:
        archive.Archive.open(make_zip(tmp_path / "r.zip", firmware=False), firmware=True)
    assert e.value.code == "no-firmware"


def test_refuses_not_a_zip(tmp_path):
    p = tmp_path / "r.zip"
    p.write_bytes(b"not a zip")
    with pytest.raises(archive.ArchiveError) as e:
        archive.Archive.open(p, firmware=True)
    assert e.value.code == "damaged"


def test_refuses_too_many(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "MAX_ENTRIES", 5)
    with pytest.raises(archive.ArchiveError) as e:
        archive.Archive.open(make_zip(tmp_path / "r.zip", [f".rockbox/{i}" for i in range(5)]), firmware=True)
    assert e.value.code == "too-big"


def test_versions():
    assert version.parse("2.2.1") == (2, 2, 1)
    assert version.parse("2.2") == (2, 2, 0)
    assert version.parse("v2.2.1") is None and version.parse("2.2.1-test3") is None
    assert version.parse("abc1234") is None and version.parse("") is None
    assert version.parse_tag("v2.2.1") == (2, 2, 1)
    assert version.is_newer("2.2.1", "2.2.0")
    assert not version.is_newer("2.2", "2.2.0")
    assert not version.is_newer("2.2.1", "abc1234")
    assert not version.is_newer("2.2.0", "2.2.1")


def test_read_info():
    i = version.read_info(INFO.format(v="2.2.1"))
    assert i == {"target": "ipodvideo", "version": "2.2.1", "features": ["covers_inbox", "lcd_color"]}
    assert version.read_info("junk")["target"] == ""
