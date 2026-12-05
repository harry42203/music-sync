# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The bootloader: written into, or taken out of, the iPod's firmware
partition, where Apple's firmware is.

That needs the whole disk, which only the system may hand out: UDisks'
Block.OpenDevice, after the system's own password dialog (Music Sync never
sees the password; the Flatpak's UDisks permission covers it). The open
disk goes to the helper (helper/musicsync-ipodpatcher), which does the
work with ipodpatcher's own code.

Around each write:
- the checks: a Windows-formatted iPod Video with Apple's firmware 1.3 or
  later, and a bootloader Music Sync knows;
- a backup of the whole firmware partition to the computer, read back and
  checked, before anything is written;
- the partition table and firmware read again just before writing, so a
  disk that changed meanwhile isn't written;
- after writing, the bootloader's bytes read back from the disk and
  compared with the file; if they differ, the backup is written back."""

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from .. import system
from . import TARGET, RockWheelError, source

UDISKS = "org.freedesktop.UDisks2"
NEEDED_FIRMWARE = 0x12          # Apple's firmware 1.3 for the Video: the main image's version's low byte
AUTH_TIMEOUT = 600              # (the password dialog may sit there a while)


def helper_path():
    """The helper: MUSICSYNC_IPODPATCHER (the tests, a build tree) or on PATH."""
    return os.environ.get("MUSICSYNC_IPODPATCHER") or shutil.which("musicsync-ipodpatcher") or \
        "musicsync-ipodpatcher"


def _free(path):
    return shutil.disk_usage(path).free


def _sha(data):
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------ opening the disk

def whole_disk(objects, drive_path):
    """The UDisks block object of a drive's whole disk (the one with the
    partition table), from GetManagedObjects' answer."""
    for path, ifaces in objects.items():
        blk = ifaces.get(f"{UDISKS}.Block")
        if blk and f"{UDISKS}.PartitionTable" in ifaces and (blk.get("Drive") or (None, ""))[1] == drive_path:
            return path
    return None


def open_whole_disk(vol):
    """Open the iPod's whole disk for reading and writing, for this process
    only (O_EXCL: nothing else may have it open, so its volume must be
    unmounted). The system asks for a password first. Returns the file
    descriptor."""
    try:
        from jeepney import DBusAddress, new_method_call
        from jeepney.io.blocking import open_dbus_connection
        from jeepney.wrappers import DBusErrorResponse, unwrap_msg
    except ImportError:
        raise RockWheelError("no-dbus", "The jeepney Python package (D-Bus) isn't installed.") from None
    try:
        with open_dbus_connection(bus="SYSTEM", enable_fds=True) as conn:
            objects = system._call(conn, f"/org/freedesktop/{UDISKS[14:]}", "org.freedesktop.DBus.ObjectManager",
                                   "GetManagedObjects")[0]
            block = whole_disk(objects, vol.drive_path)
            if block is None:
                raise RockWheelError("no-disk", "Couldn't find the iPod's disk. Is it still plugged in? "
                                                "Nothing was changed.")
            addr = DBusAddress(block, bus_name=UDISKS, interface=f"{UDISKS}.Block")
            msg = new_method_call(addr, "OpenDevice", "sa{sv}", ("rw", {"flags": ("i", os.O_EXCL)}))
            reply = conn.send_and_get_reply(msg, timeout=AUTH_TIMEOUT)
            try:
                return unwrap_msg(reply)[0].to_raw_fd()
            except DBusErrorResponse as e:
                name = e.name or ""
                if "NotAuthorized" in name:
                    raise RockWheelError("not-allowed", "The system's password wasn't given, so the iPod's "
                                                        "disk wasn't opened. Nothing was changed.") from None
                if "Busy" in name or "busy" in str(e.data).lower():
                    raise RockWheelError("busy", "Something else has the iPod's disk open (a file manager, "
                                                 "say). Close it and try again. Nothing was changed.") from None
                raise RockWheelError("open", f"Couldn't open the iPod's disk ({name} {e.data}). "
                                             "Nothing was changed.") from None
    except OSError as e:
        raise RockWheelError("open", f"Couldn't reach UDisks to open the iPod's disk ({e}). "
                                     "Nothing was changed.") from None


# ------------------------------------------------------------------ the open disk

class Disk:
    """An open iPod disk (a file descriptor this object owns)."""

    def __init__(self, fd):
        self.fd = fd

    def _run(self, *args):
        try:
            return subprocess.run([helper_path(), "--fd", str(self.fd), *args], pass_fds=(self.fd,),
                                  capture_output=True, text=True, timeout=300)
        except FileNotFoundError:
            raise RockWheelError("no-helper", "Music Sync's bootloader helper (musicsync-ipodpatcher) is "
                                              "missing: reinstall Music Sync. Nothing was changed.") from None

    def info(self):
        r = self._run("info")
        if r.returncode != 0:
            raise RockWheelError("not-an-ipod", "The disk doesn't read as an iPod's (no firmware partition "
                                                f"with Apple's firmware): {_last(r.stderr)}. Nothing was changed.")
        return json.loads(r.stdout)

    def read(self, offset, length):
        """Bytes from the disk itself: the computer's cache of the range is
        dropped first (what the helper wrote is flushed, so it can be), so a
        read-back reads what reached the iPod."""
        os.posix_fadvise(self.fd, offset, length, os.POSIX_FADV_DONTNEED)
        out, done = bytearray(), 0
        while done < length:
            chunk = os.pread(self.fd, min(8 << 20, length - done), offset + done)
            if not chunk:
                raise RockWheelError("read", "The iPod's disk ended early. Nothing was changed.")
            out += chunk
            done += len(chunk)
        return bytes(out)

    def payload_sha(self, info):
        """The SHA-256 of the bootloader's bytes on the disk, or None."""
        if not info["has_bootloader"] or info["boot_len"] <= 0:
            return None
        return _sha(self.read(info["boot_offset"], info["boot_len"]))

    def backup(self, dest_dir, serial, info):
        """The whole firmware partition into dest_dir, as <serial>-<date>.bin
        with a .json beside it (where it came from, its SHA-256), read back
        and checked. Returns the .bin's path."""
        size = info["fw_size"]
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        if _free(dest_dir) < size + (16 << 20):
            raise RockWheelError("no-room-backup", f"There's no room on the computer for a copy of the iPod's "
                                                   f"firmware ({size // (1 << 20)} MB) in {dest_dir}. "
                                                   "Nothing was changed.")
        data = self.read(info["fw_start"], size)
        name = f"{_safe(serial)}-{time.strftime('%Y%m%d-%H%M%S')}"
        path = dest_dir / f"{name}.bin"
        with open(path, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        digest = _sha(data)
        meta = {"serial": serial, "offset": info["fw_start"], "size": size, "sha256": digest,
                "sector_size": info["sector_size"], "osos_version": info["osos_version"],
                "had_bootloader": info["has_bootloader"], "made": time.strftime("%Y-%m-%d %H:%M:%S")}
        path.with_suffix(".json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        if source.sha256_file(path) != digest:
            raise RockWheelError("backup", f"The copy of the iPod's firmware in {path} didn't read back right. "
                                           "Nothing was changed on the iPod.")
        return path

    def restore(self, path):
        """Write a backup back where it came from, and check it."""
        meta = json.loads(Path(path).with_suffix(".json").read_text(encoding="utf-8"))
        data = Path(path).read_bytes()
        if _sha(data) != meta["sha256"]:
            raise RockWheelError("backup", f"The copy of the iPod's firmware in {path} is damaged.", changed=True)
        done = 0
        while done < len(data):
            done += os.pwrite(self.fd, data[done:done + (8 << 20)], meta["offset"] + done)
        os.fsync(self.fd)
        if _sha(self.read(meta["offset"], meta["size"])) != meta["sha256"]:
            raise RockWheelError("restore", f"Writing the iPod's firmware back from {path} didn't read back "
                                            "right. Restore the iPod in iTunes.", changed=True)

    def add_bootloader(self, file):
        return self._run("add-bootloader", str(file))

    def delete_bootloader(self):
        return self._run("delete-bootloader")

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _last(text):
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1].strip() if lines else "no details"


def _safe(serial):
    return "".join(c for c in (serial or "") if c.isalnum() or c in "-_")[:40] or "ipod"


def _same_disk(a, b):
    keys = ("sector_size", "fw_start", "fw_size", "osos_version", "osos_index", "has_bootloader", "nimages",
            "macpod")
    return all(a.get(k) == b.get(k) for k in keys)


# ------------------------------------------------------------------ the checks and the writes

def check_for_install(info):
    """Raise unless RockWheel's bootloader can go on this iPod."""
    if info["macpod"]:
        raise RockWheelError("macpod", "This iPod is Mac-formatted. RockWheel needs a Windows-formatted iPod: "
                                       "restore it in iTunes on Windows, then install. Nothing was changed.")
    if info["target"] != TARGET:
        what = info.get("modelstr") or "not an iPod Video"
        raise RockWheelError("not-video", f"This iPod is {what}: Music Sync installs RockWheel on the iPod Video "
                                          "(5th and 5.5th generation) only. Nothing was changed.")
    if info.get("osos_index") != 0:
        raise RockWheelError("unusual", "This iPod's firmware partition isn't laid out as ipodpatcher expects "
                                        "(Apple's firmware isn't its first image), so nothing is written to it. "
                                        "Restore it in iTunes, then install. Nothing was changed.")
    if info["osos_version"] & 0xFF < NEEDED_FIRMWARE:
        raise RockWheelError("old-firmware", "This iPod has Apple's firmware older than 1.3. Restore it in "
                                             "iTunes (which puts 1.3 on it), then install. Nothing was changed.")


def _info_or_none(d):
    try:
        return d.info()
    except RockWheelError:
        return None


def _check_after(d, before, backup, ok, what):
    """After a write (finished or failed): ok(info) or the backup goes back,
    as it does when the disk doesn't even read as an iPod's any more."""
    after = _info_or_none(d)
    if after is not None and ok(after):
        return
    d.restore(backup)
    again = _info_or_none(d)
    if again is None or not _same_disk(again, before):
        raise RockWheelError("restore", "The iPod's firmware partition didn't come back as it was. Restore the "
                                        "iPod in iTunes.", changed=True)
    raise RockWheelError("bootloader-mismatch", f"{what} didn't read back right, so the iPod's firmware was put "
                                                "back as it was. Nothing was changed. If it happens again, the "
                                                "iPod's storage may be failing.")


def write_bootloader(d, file, backups, serial):
    """Put RockWheel's bootloader on the iPod, unless one is there already.
    Returns "written" or "there"."""
    info = d.info()
    check_for_install(info)
    if info["has_bootloader"]:
        return "there"
    payload = source.check_bootloader(file)
    backup = d.backup(backups, serial, info)
    if not _same_disk(d.info(), info):
        raise RockWheelError("changed", "The iPod's disk changed while Music Sync was reading it. "
                                        "Nothing was changed: try again.")
    r = d.add_bootloader(file)
    if r.returncode == 2:          # (refused before writing)
        raise RockWheelError("refused", f"The bootloader wasn't written: {_last(r.stderr)}. Nothing was changed.")
    _check_after(d, info, backup, lambda a: a["has_bootloader"] and d.payload_sha(a) == payload,
                 "The bootloader")
    return "written"


def remove_bootloader(d, backups, serial):
    """Take the bootloader off, so the iPod starts Apple's firmware."""
    info = d.info()
    if info["macpod"] or info["target"] != TARGET:
        check_for_install(info)
    if not info["has_bootloader"]:
        raise RockWheelError("no-bootloader", "There's no bootloader on this iPod: it already starts Apple's "
                                              "firmware. Nothing was changed.")
    backup = d.backup(backups, serial, info)
    if not _same_disk(d.info(), info):
        raise RockWheelError("changed", "The iPod's disk changed while Music Sync was reading it. "
                                        "Nothing was changed: try again.")
    r = d.delete_bootloader()
    if r.returncode == 2:
        raise RockWheelError("refused", f"The bootloader wasn't removed: {_last(r.stderr)}. Nothing was changed.")
    _check_after(d, info, backup, lambda a: not a["has_bootloader"], "Taking the bootloader off")
