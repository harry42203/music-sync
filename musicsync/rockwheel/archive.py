# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""rockbox.zip and rockbox-games.zip: what they hold, read from the zip's
central directory, and each file's bytes.

As in RockWheel's app (core/src/archive.rs): every entry must be a plain
file or folder under .rockbox/, with a name that is safe on FAT32. Anything
else (a path with .., an absolute path, a link, an encrypted entry, two
names that differ only in case) refuses the whole archive, before anything
is written from it."""

import dataclasses
import zipfile

from . import FIRMWARE_FILE, INFO_FILE, MARK, ROOT, TARGET, TEMP_SUFFIX, RockWheelError, version

# Limits well above a release (542 entries, 117 MB in 2.2.1) that keep a
# damaged or hostile archive from filling the iPod
MAX_ENTRIES = 20_000
MAX_TOTAL = 1 << 30
MAX_NAME = 240
_FAT_UNSAFE = set('<>:"\\|?*')
_DEVICES = {"con", "prn", "aux", "nul"} | {f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10)}


class ArchiveError(RockWheelError):
    pass


@dataclasses.dataclass(frozen=True)
class Entry:
    name: str        # "/"-separated, starting with .rockbox/
    size: int
    crc32: int       # from the central directory


def check_name(name):
    """Why an entry's name mustn't be written, or None if it may."""
    if len(name) > MAX_NAME:
        return "is too long"
    if name.rstrip("/").casefold() == MARK.casefold():
        return "is the installer's own mark"
    if not name.startswith(ROOT + "/"):
        return "is outside .rockbox"
    rest = name[len(ROOT) + 1:].removesuffix("/")
    if not rest:
        return None
    for part in rest.split("/"):
        if part in ("", ".", ".."):
            return "has an empty, . or .. part"
        if any(c in _FAT_UNSAFE or ord(c) < 32 or ord(c) == 127 for c in part):
            return "has a character FAT can't hold"
        if part.endswith((" ", ".")):
            return "has a part ending in a space or a dot"
        if part.startswith("._") or part.casefold().endswith(TEMP_SUFFIX):
            return "has a name the installer keeps for itself"
        if part.split(".")[0].casefold() in _DEVICES:
            return "has a name Windows keeps for a device"
    return None


class Archive:
    """One zip, opened and checked. Use Archive.open."""

    def __init__(self, path, zf, files, dirs, total, info):
        self.path, self._zip, self._infos = path, zf, {}
        self.files, self.dirs, self.total_bytes, self.info = files, dirs, total, info

    @classmethod
    def open(cls, path, *, firmware):
        """Open and check a zip. firmware: it must also hold .rockbox/rockbox.ipod,
        with a rockbox-info.txt that names the iPod Video."""
        try:
            zf = zipfile.ZipFile(path)
        except zipfile.BadZipFile as e:
            raise ArchiveError("damaged", f"{path} isn't a zip file, or is damaged ({e})") from None
        except OSError as e:
            raise ArchiveError("open", f"Couldn't open {path} ({e.strerror or e})") from None
        try:
            return cls._check(path, zf, firmware)
        except BaseException:
            zf.close()
            raise

    @classmethod
    def _check(cls, path, zf, firmware):
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ArchiveError("too-big", f"{path} has far more files than a RockWheel release")
        files, dirs, seen, total, by_name = [], [], set(), 0, {}
        for zi in infos:
            name = zi.filename

            def bad(why, name=name):
                return ArchiveError("bad-entry", f"{path} has an entry {name!r} that {why}, so nothing "
                                                 "was written from it")
            if not zi.flag_bits & 0x800 and not name.isascii():
                raise bad("isn't named in UTF-8")
            why = check_name(name)
            if why:
                raise bad(why)
            if zi.flag_bits & 0x1:
                raise bad("is encrypted")
            if (zi.external_attr >> 16) & 0o170000 == 0o120000:
                raise bad("is a link")
            key = name.rstrip("/").casefold()     # FAT folds case: these would be one file
            if key in seen:
                raise bad("appears twice")
            seen.add(key)
            if zi.is_dir():
                dirs.append(name.rstrip("/"))
                continue
            total += zi.file_size
            if total > MAX_TOTAL:
                raise ArchiveError("too-big", f"{path} is far bigger than a RockWheel release")
            files.append(Entry(name, zi.file_size, zi.CRC))
            by_name[name] = zi
        folders = {d.casefold() for d in dirs}
        for f in files:
            if f.name.casefold() in folders:
                raise ArchiveError("bad-entry", f"{path} has {f.name!r} as both a file and a folder")
        info = None
        if firmware:
            if FIRMWARE_FILE not in by_name:
                raise ArchiveError("no-firmware", f"{path} has no .rockbox/rockbox.ipod: it isn't a RockWheel "
                                                  "build (a build folder's `make zip` makes rockbox.zip)")
            raw = zf.read(by_name[INFO_FILE])[:65536] if INFO_FILE in by_name else b""
            info = version.read_info(raw.decode("utf-8", "replace"))
            if info["target"] != TARGET:
                said = f"for another player ({info['target']})" if info["target"] else "not marked for any player"
                raise ArchiveError("wrong-target", f"{path} is {said}: Music Sync installs RockWheel for the "
                                                   "iPod Video (ipodvideo) only")
        a = cls(path, zf, files, dirs, total, info)
        a._infos = by_name
        return a

    def extract(self, entry, out, progress=None):
        """Write entry's bytes to the file object out, calling progress(bytes
        so far) as it goes. The zip's CRC is checked at the end."""
        done = 0
        try:
            with self._zip.open(self._infos[entry.name]) as src:
                while chunk := src.read(1 << 20):
                    out.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done)
        except (zipfile.BadZipFile, EOFError) as e:
            raise ArchiveError("damaged", f"{entry.name} in {self.path} is damaged ({e})") from None

    def close(self):
        self._zip.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
