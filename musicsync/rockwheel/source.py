# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The files for an install: what a run copies and writes, checked before
anything on the iPod changes.

They come from a release (release.py) or from a build of one's own: a
rockbox.zip itself, or a folder with one in it (a build folder after
`make zip`, or a release's files downloaded by hand). A folder may also
hold rockbox-games.zip, bootloader-ipodvideo.ipod and SHA256SUMS
(and SHA256SUMS-games), which are checked when they're there."""

import dataclasses
import hashlib
import os
from pathlib import Path

from . import RockWheelError, archive

FIRMWARE_ZIP = "rockbox.zip"
GAMES_ZIP = "rockbox-games.zip"
BOOTLOADER = "bootloader-ipodvideo.ipod"
SUMS, SUMS_GAMES = "SHA256SUMS", "SHA256SUMS-games"

# The bootloaders Music Sync writes on an iPod Video, by the SHA-256 of the
# .ipod file: that of its payload (the file less its 8-byte header, the
# bytes on the iPod). As RockWheel's app's table (core/src/bootloaders.rs).
KNOWN_VIDEO = {
    # Rockbox's bootloader v4.0, the one Rockbox Utility installs
    "19dfa0e930689f5afdeaae18f4c56b472cbed9c6c3a7039bb32b646d8040298f":
        "5f54e2e43005dd49e72903fbb7c8eb42980044cf9011746a6e69a202f32100ae",
}


@dataclasses.dataclass(frozen=True)
class Files:
    firmware: Path               # rockbox.zip
    games: Path | None           # rockbox-games.zip, if there is one
    bootloader: Path | None      # bootloader-ipodvideo.ipod, if there is one
    version: str                 # rockbox-info.txt's Version in rockbox.zip
    tag: str | None              # the release's tag; None for one's own build


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def read_sums(path):
    """A SHA256SUMS file as {file name: hash}."""
    sums = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            digest, _, name = line.strip().partition(" ")
            name = name.strip().lstrip("*")
            if len(digest) == 64 and name:
                sums[name] = digest.lower()
    return sums


def check_sum(path, sums, what):
    """Raise if path's SHA-256 isn't what sums says (when sums lists it)."""
    want = sums.get(os.path.basename(path))
    if want and sha256_file(path) != want:
        raise RockWheelError("damaged", f"{what} is damaged: its checksum doesn't match {SUMS}. "
                                        "Nothing was changed on the iPod.")


def check_bootloader(path):
    """The payload's SHA-256 of a bootloader file Music Sync knows; raises
    for any other file (a bootloader is only written if it's a known one)."""
    file_sha = sha256_file(path)
    payload = KNOWN_VIDEO.get(file_sha)
    if payload is None:
        raise RockWheelError("unknown-bootloader",
                             f"{path} isn't a bootloader Music Sync knows (Rockbox's v4.0 for the iPod Video), "
                             "so it won't be written. Nothing was changed on the iPod.")
    with open(path, "rb") as f:
        if hashlib.sha256(f.read()[8:]).hexdigest() != payload:
            raise RockWheelError("damaged", f"{path} is damaged. Nothing was changed on the iPod.")
    return payload


def files_in(folder, tag=None):
    """The files in a folder: rockbox.zip, and the others if they're there,
    checked against the folder's sums and the known bootloaders."""
    folder = Path(folder)
    firmware = folder / FIRMWARE_ZIP
    if not firmware.is_file():
        raise RockWheelError("no-zip", f"There's no {FIRMWARE_ZIP} in {folder}. Pick the rockbox.zip itself, or "
                                       "the folder that has it (a build folder after `make zip`).")
    sums = read_sums(folder / SUMS) if (folder / SUMS).is_file() else {}
    sums.update(read_sums(folder / SUMS_GAMES) if (folder / SUMS_GAMES).is_file() else {})
    games = folder / GAMES_ZIP if (folder / GAMES_ZIP).is_file() else None
    boot = folder / BOOTLOADER if (folder / BOOTLOADER).is_file() else None
    for p in (firmware, games, boot):
        if p:
            check_sum(p, sums, p.name)
    if boot:
        check_bootloader(boot)
    with archive.Archive.open(firmware, firmware=True) as a:
        ver = a.info["version"]
    if games:
        archive.Archive.open(games, firmware=False).close()
    return Files(firmware, games, boot, ver, tag)


def from_path(path):
    """One's own build: a rockbox.zip, or a folder holding one."""
    path = Path(path)
    if path.is_dir():
        return files_in(path)
    if not path.is_file():
        raise RockWheelError("no-zip", f"{path} isn't there any more.")
    with archive.Archive.open(path, firmware=True) as a:
        ver = a.info["version"]
    return Files(path, None, None, ver, None)
