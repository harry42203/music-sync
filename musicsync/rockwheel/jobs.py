# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The RockWheel jobs, step by step: what's on an iPod, an install (an
update, over Rockbox, or a first install), and an uninstall.

- **An update** (RockWheel's .rockbox is on the iPod, so the bootloader
  is too) copies the files: no password.
- **Otherwise** the system is asked to open the iPod's disk (its password
  dialog), with the volume unmounted meanwhile. The bootloader is written
  if there isn't one, then the volume is mounted again and the files
  copied.
- **Everything that can refuse** (the model, the room, the files)
  refuses before the password or any write. Each job ends by ejecting the
  iPod, which then starts the new version.

emit(event) gets dicts, as `music-sync rockwheel --events` prints them:
- {"event": "phase", "phase": "disk" | "bootloader" | "copy" | "check" | "remove" | "eject", "text"};
- {"event": "password", "text"}, just before the system's dialog;
- {"event": "progress", "phase": "copy" | "check", "done", "total", "file"}."""

import contextlib
import os
import shutil
import time
from pathlib import Path

from .. import paths, profile as profiles, system
from . import INFO_FILE, ROOT, TARGET, USB_PRODUCT, RockWheelError, archive, disk, version
from . import install as installer

MB = 1024 * 1024
PASSWORD = "Your system will ask for your password, to let Music Sync open the iPod's disk."


def backups_dir():
    """Where copies of iPods' firmware partitions are kept."""
    return Path(paths.data_dir()) / "rockwheel" / "firmware"


def _unmount(vol):
    ok, msg = system.eject(vol, power_off=False)
    if not ok:
        raise RockWheelError("busy", f"{msg} Nothing was changed.")


MOUNT_TRIES, MOUNT_WAIT = 10, 1.0


def _mount(vol):
    """Mount the volume again. Writing the disk makes the system reread its
    partitions as it's closed, so the first tries can fail for a moment."""
    for attempt in range(MOUNT_TRIES):
        try:
            return system.mount(vol)
        except OSError as e:
            if attempt == MOUNT_TRIES - 1:
                raise RockWheelError("mount", f"The iPod's volume didn't mount again ({e}). Unplug it and plug "
                                              "it in again.", changed=True) from None
            time.sleep(MOUNT_WAIT)
    return vol.mountpoint


def _eject(vol):
    return system.eject(vol)


def _usb(mount):
    return system.usb_device(mount) or {}


def _why(target):
    if target == "ipod6g":
        return "RockWheel doesn't run on the iPod classic."
    if target in ("ipodcolor", "ipodphoto"):
        return "Music Sync doesn't install RockWheel on the iPod photo."
    if not target:
        return "This isn't an iPod Video (or Music Sync can't tell which iPod it is)."
    return f"RockWheel runs on the iPod Video only (this is a {target})."


# ------------------------------------------------------------------ status

def status(mount, *, usb_product=None, latest=None):
    """What's on the iPod, for the player page and `music-sync rockwheel status`:
    - state: "rockwheel", "rockbox" (another Rockbox) or "apple" (no .rockbox);
    - version: RockWheel's or Rockbox's; custom: not a release version (one's own build);
    - target, supported, why (why not, when not);
    - unfinished: {"to", "from", "tag"} when an install didn't finish;
    - latest: the latest release's version (when known), latest_tag;
    - newer: a newer release than RockWheel's version on it."""
    raw = None
    with contextlib.suppress(OSError):
        with open(os.path.join(mount, INFO_FILE), encoding="utf-8", errors="replace") as f:
            raw = f.read(65536)
    info = version.read_info(raw or "")
    rw = profiles.rockwheel_version(mount)
    if rw:
        state = "rockwheel"
    elif raw is not None:
        state = "rockbox"
    else:
        state = "apple"
    if usb_product is None and state == "apple":
        usb_product = _usb(mount).get("product")
    target = info["target"] if state != "apple" else (TARGET if usb_product == USB_PRODUCT else "")
    ver = (rw if rw and rw != "?" else info["version"]) or None
    mark = installer.read_mark(mount)
    unfinished = None
    if mark and mark.applies_to(info["version"] or None):
        unfinished = {"to": mark.to, "from": mark.from_, "tag": mark.tag}
    lat = latest.version if latest and latest.version else None
    return {
        "state": state, "version": ver, "custom": state == "rockwheel" and version.parse(ver or "") is None,
        "target": target, "supported": target == TARGET, "why": "" if target == TARGET else _why(target),
        "unfinished": unfinished, "latest": lat, "latest_tag": latest.tag if latest and lat else None,
        "newer": state == "rockwheel" and bool(lat) and version.is_newer(lat, ver or ""),
    }


def _supported(vol, usb_product):
    if not vol.mountpoint:
        raise RockWheelError("not-mounted", "The iPod isn't mounted. Nothing was changed.")
    st = status(vol.mountpoint, usb_product=usb_product)
    if not st["supported"]:
        raise RockWheelError("unsupported", f"{st['why']} Nothing was changed.")
    return st


def _serial(vol):
    return _usb(vol.mountpoint).get("serial") or vol.uuid or "ipod"


def _describe(st, plan, files, need_disk):
    lines = []
    if need_disk:
        lines.append("Open the iPod's disk (the system asks for a password), check Apple's firmware, back up "
                     "its firmware area to this computer and write RockWheel's bootloader, unless one is there.")
    if plan.moving_aside:
        lines.append("Move the other Rockbox's .rockbox folder aside, to .rockbox-old-<date>.")
    lines.append(f"Copy {plan.files} files ({-(-plan.bytes // MB)} MB) of RockWheel {files.version}, then read "
                 "them back to check them.")
    if plan.games == "copy":
        lines.append("Put the extra games on.")
    elif plan.games == "remove":
        lines.append("Take the extra games off.")
    return "\n".join(lines + ["Nothing was changed (a dry run)."])


# ------------------------------------------------------------------ install

def install(vol, files, *, games="keep", stop, emit, opener=None, usb_product=None, dry_run=False,
                  eject=True):
    """Install RockWheel from files (source.Files): an update, an install
    over Rockbox, or a first install. Returns {"message", "bootloader":
    "not needed" | "there" | "written", "moved_aside", "rewritten", "ejected"}."""
    st = _supported(vol, usb_product)
    need_disk = st["state"] != "rockwheel"
    with contextlib.ExitStack() as stack:
        fw = stack.enter_context(archive.Archive.open(files.firmware, firmware=True))
        g = stack.enter_context(archive.Archive.open(files.games, firmware=False)) if files.games else None
        fs = installer.Fs(vol.mountpoint)
        plan = installer.plan(fs, fw, g, games)
        installer.check_room(fs, plan, fw, g)
        if need_disk and not files.bootloader:
            raise RockWheelError("no-bootloader-file", "This iPod needs RockWheel's bootloader, which isn't with "
                                                       "these files. Nothing was changed.")
        if dry_run:
            return {"message": _describe(st, plan, files, need_disk), "bootloader": None, "moved_aside": None,
                    "rewritten": [], "ejected": False}
        boot = "not needed"
        if need_disk:
            serial = _serial(vol)
            emit({"event": "phase", "phase": "disk", "text": "Opening the iPod's disk"})
            emit({"event": "password", "text": PASSWORD})
            _unmount(vol)
            try:
                with disk.Disk(opener(vol) if opener else disk.open_whole_disk(vol)) as d:
                    emit({"event": "phase", "phase": "bootloader", "text": "Checking Apple's firmware and the "
                                                                          "bootloader"})
                    boot = disk.write_bootloader(d, files.bootloader, backups_dir(), serial)
            finally:
                _mount(vol)
            fs = installer.Fs(vol.mountpoint)
            plan = installer.plan(fs, fw, g, games)
        emit({"event": "phase", "phase": "copy", "text": f"Copying RockWheel {files.version}"})
        out = installer.run(fs, fw, g, plan, to=files.version, tag=files.tag, stop=stop,
                          progress=lambda p: emit({"event": "progress", **p}))
    done = {"there": "on an iPod that already had a bootloader", "written": "with its bootloader"}.get(boot, "")
    msg = f"RockWheel {files.version} is on the iPod{' ' + done if done else ''}."
    if out.moved_aside:
        msg += f" The other Rockbox's folder is now {out.moved_aside}."
    ejected = False
    if eject:
        emit({"event": "phase", "phase": "eject", "text": "Ejecting"})
        ejected, emsg = _eject(vol)
        msg += " Unplug it: it starts RockWheel." if ejected else f" {emsg}"
    return {"message": msg, "bootloader": boot, "moved_aside": out.moved_aside, "rewritten": out.rewritten,
            "ejected": ejected}


# ------------------------------------------------------------------ uninstall

def uninstall(vol, *, delete_files, emit, opener=None, usb_product=None, dry_run=False, eject=True):
    """Take the bootloader off (so the iPod starts Apple's firmware), and
    the .rockbox folder too if delete_files."""
    _supported(vol, usb_product)
    if dry_run:
        lines = ["Open the iPod's disk (the system asks for a password), back up its firmware area to this "
                 "computer and take the bootloader off."]
        if delete_files:
            lines.append("Delete the .rockbox folder (RockWheel, its settings and its library files).")
        return {"message": "\n".join(lines + ["Nothing was changed (a dry run)."]), "ejected": False}
    serial = _serial(vol)
    emit({"event": "phase", "phase": "disk", "text": "Opening the iPod's disk"})
    emit({"event": "password", "text": PASSWORD})
    _unmount(vol)
    try:
        with disk.Disk(opener(vol) if opener else disk.open_whole_disk(vol)) as d:
            emit({"event": "phase", "phase": "bootloader", "text": "Taking the bootloader off"})
            disk.remove_bootloader(d, backups_dir(), serial)
    finally:
        _mount(vol)
    msg = "The bootloader is off: the iPod starts Apple's firmware."
    if delete_files:
        emit({"event": "phase", "phase": "remove", "text": "Deleting the .rockbox folder"})
        try:
            shutil.rmtree(os.path.join(vol.mountpoint, ROOT))
            system.flush_to_disk()
        except OSError as e:
            raise RockWheelError("write", f"The bootloader is off, but deleting .rockbox failed ({e.strerror or e})."
                                          " Delete it in a file manager.", changed=True) from None
        msg += " Its .rockbox folder is deleted."
    else:
        msg += " Its .rockbox folder is still there (RockWheel's settings and library files)."
    ejected = False
    if eject:
        emit({"event": "phase", "phase": "eject", "text": "Ejecting"})
        ejected, emsg = _eject(vol)
        msg += "" if ejected else f" {emsg}"
    return {"message": msg, "ejected": ejected}
