# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""RockWheel's releases on GitHub: the latest one, and a release's files.

The latest is one request to GitHub's API (releases/latest, which leaves
out test builds), kept for an hour with its ETag. The request carries a
User-Agent naming Music Sync and its version, and nothing about the
computer, the iPod or the person.

Files are downloaded by the release's exact tag (releases/download/<tag>/…,
so a release published meanwhile can't mix in), checked against the
release's SHA256SUMS and SHA256SUMS-games, and kept by tag in the cache, so
a second run, or finishing a cut-off one, doesn't download them again."""

import json
import os
import re
import tempfile
import time
import typing
import urllib.error
import urllib.request
from pathlib import Path

from .. import __version__
from . import REPO, RockWheelError, source, version

API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD = f"https://github.com/{REPO}/releases/download"
CACHE_SECONDS = 3600
LIMIT_ZIP = 512 << 20          # the most a download may be
LIMIT_SMALL = 1 << 20
_TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class NetError(OSError):
    pass


class NotFound(NetError):
    pass


class Net:
    """The network, through urllib (the tests use a stand-in)."""

    headers: typing.ClassVar = {"User-Agent": f"Music Sync/{__version__}"}

    def get(self, url, headers=None, limit=LIMIT_SMALL):
        """(status, headers, body); a 304 is an answer, not an error."""
        req = urllib.request.Request(url, headers={**self.headers, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read(limit + 1)
                if len(body) > limit:
                    raise NetError(f"{url} is far bigger than expected")
                return r.status, dict(r.headers), body
        except urllib.error.HTTPError as e:
            if e.code in (304, 404):
                return e.code, dict(e.headers or {}), b""
            raise NetError(f"GitHub answered {e.code} for {url}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise NetError(f"couldn't reach GitHub ({getattr(e, 'reason', e)})") from None

    def download(self, url, dest, limit, progress=None):
        req = urllib.request.Request(url, headers=self.headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as out:
                done = 0
                while chunk := r.read(1 << 20):
                    done += len(chunk)
                    if done > limit:
                        raise NetError(f"{url} is far bigger than a RockWheel release's file")
                    out.write(chunk)
                    if progress:
                        progress(done)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(url) from None
            raise NetError(f"GitHub answered {e.code} for {url}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise NetError(f"couldn't download {url} ({getattr(e, 'reason', e)})") from None


class Release:
    def __init__(self, tag, published=""):
        self.tag, self.published = tag, published
        self.version = tag.removeprefix("v") if version.parse_tag(tag) else ""

    def __eq__(self, other):
        return isinstance(other, Release) and (self.tag, self.published) == (other.tag, other.published)

    def __repr__(self):
        return f"Release({self.tag!r})"


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def latest(cache_dir, *, net=None, now=None):
    """The latest release, or None if it can't be known (no network and
    nothing kept). Asks GitHub at most once an hour."""
    net, now = net or Net(), time.time() if now is None else now
    path = Path(cache_dir) / "rockwheel" / "latest.json"
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    rel = Release(kept["tag"], kept.get("published", "")) if kept.get("tag") else None
    if rel and 0 <= now - kept.get("checked", 0) < CACHE_SECONDS:
        return rel
    headers = {"Accept": "application/vnd.github+json"}
    if rel and kept.get("etag"):
        headers["If-None-Match"] = kept["etag"]
    try:
        status, got, body = net.get(API_LATEST, headers)
    except NetError:
        return rel
    if status == 304 and rel:
        _write_json(path, {**kept, "checked": now})
        return rel
    if status != 200:
        return rel
    try:
        data = json.loads(body)
        tag = str(data["tag_name"])
    except (ValueError, KeyError, TypeError):
        return rel
    rel = Release(tag, str(data.get("published_at") or ""))
    etag = next((v for k, v in got.items() if k.lower() == "etag"), "")
    _write_json(path, {"tag": tag, "published": rel.published, "etag": etag, "checked": now})
    return rel


def _fetch(net, tag, name, folder, limit, progress=None):
    """One file of the release into folder (under a temporary name until
    it's whole); NotFound if the release has none."""
    dest = folder / name
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=f".{name}.")
    os.close(fd)
    try:
        net.download(f"{DOWNLOAD}/{tag}/{name}", Path(tmp), limit, progress)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return dest


def download(tag, cache_dir, *, net=None, progress=None):
    """A release's files for the iPod Video, checked, from the cache when
    they're there already. progress(name, bytes so far)."""
    if not _TAG.fullmatch(tag or ""):
        raise RockWheelError("bad-tag", f"{tag!r} isn't a release tag (like v2.2.1).")
    net = net or Net()
    folder = Path(cache_dir) / "rockwheel" / tag
    verified = folder / "verified.json"
    try:
        kept = json.loads(verified.read_text(encoding="utf-8"))
        if all((folder / n).is_file() and source.sha256_file(folder / n) == h for n, h in kept.items()):
            return source.files_in(folder, tag)
    except (OSError, ValueError, AttributeError):
        pass
    folder.mkdir(parents=True, exist_ok=True)
    try:
        sums = source.read_sums(_fetch(net, tag, source.SUMS, folder, LIMIT_SMALL))
    except NotFound:
        raise RockWheelError("not-a-release", f"RockWheel has no release {tag}.") from None
    except NetError as e:
        raise RockWheelError("download", f"Couldn't download RockWheel {tag}: {e}.") from None
    names = [source.FIRMWARE_ZIP, source.BOOTLOADER]
    missing = [n for n in names if n not in sums]
    if missing:
        raise RockWheelError("not-in-release", f"RockWheel {tag} has no {missing[0]} for the iPod Video.")
    got = {}
    try:
        for name in names:
            path = _fetch(net, tag, name, folder, LIMIT_ZIP, progress and (lambda n, name=name: progress(name, n)))
            source.check_sum(path, sums, f"The download of {name}")
            got[name] = sums[name]
        try:
            games_sums = source.read_sums(_fetch(net, tag, source.SUMS_GAMES, folder, LIMIT_SMALL))
            if source.GAMES_ZIP in games_sums:
                path = _fetch(net, tag, source.GAMES_ZIP, folder, LIMIT_ZIP)
                source.check_sum(path, games_sums, f"The download of {source.GAMES_ZIP}")
                got[source.GAMES_ZIP] = games_sums[source.GAMES_ZIP]
        except NotFound:
            pass                       # (a release without the extra games)
    except NetError as e:
        raise RockWheelError("download", f"Couldn't download RockWheel {tag}: {e}.") from None
    except RockWheelError:
        for name in names + [source.GAMES_ZIP]:
            (folder / name).unlink(missing_ok=True)
        raise
    files = source.files_in(folder, tag)
    _write_json(verified, got)
    return files


def bootloader(tag, cache_dir, *, net=None):
    """Only a release's bootloader (for a first install from one's own build,
    which has none), checked against its SHA256SUMS and the known ones."""
    if not _TAG.fullmatch(tag or ""):
        raise RockWheelError("bad-tag", f"{tag!r} isn't a release tag (like v2.2.1).")
    folder = Path(cache_dir) / "rockwheel" / tag
    path = folder / source.BOOTLOADER
    try:
        source.check_bootloader(path)
        return path
    except (OSError, RockWheelError):
        pass
    net = net or Net()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        sums = source.read_sums(_fetch(net, tag, source.SUMS, folder, LIMIT_SMALL))
        if source.BOOTLOADER not in sums:
            raise RockWheelError("not-in-release", f"RockWheel {tag} has no bootloader for the iPod Video.")
        _fetch(net, tag, source.BOOTLOADER, folder, LIMIT_SMALL)
    except NotFound:
        raise RockWheelError("not-a-release", f"RockWheel has no release {tag}.") from None
    except NetError as e:
        raise RockWheelError("download", f"Couldn't download RockWheel's bootloader: {e}.") from None
    try:
        source.check_sum(path, sums, f"The download of {source.BOOTLOADER}")
        source.check_bootloader(path)
    except RockWheelError:
        path.unlink(missing_ok=True)
        raise
    return path
