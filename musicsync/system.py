# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The platform layer: everything that depends on the operating system lives
here, so the rest of Music Sync (the sync engine, profiles, skip lists,
Jellyfin, the app's screens) never needs to know which one it's on.

Linux is complete. The Windows parts that are simple are filled in; the rest
say plainly that they aren't available there yet (a Windows version means
finishing this file, not changing the others)."""

import copy
import dataclasses
import errno
import json
import os
import shutil
import subprocess
import threading

from . import paths

WINDOWS = paths.WINDOWS
LINUX = not WINDOWS and os.name == "posix"


class Unsupported(RuntimeError):
    """Something this computer's system can't do (yet)."""


# ------------------------------------------------------------------ files

def write_atomic(path, data, private=False):
    """Write a whole file or nothing (a full player can't be left with half a
    file). private: readable only by the user."""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, ".part-" + os.path.basename(path))
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0),
                     0o600 if private else 0o644)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        if private and not WINDOWS:
            os.chmod(path, 0o600)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


_json_cache = {}


def read_json(path):
    """A JSON file's contents, read again only when the file has changed
    (callers get their own copy, so they can change it freely)."""
    try:
        st = os.stat(path)
    except OSError:
        _json_cache.pop(path, None)
        raise
    key = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _json_cache.get(path)
    if hit is None or hit[0] != key:
        with open(path, encoding="utf-8") as f:
            hit = (key, json.load(f))
        if len(_json_cache) > 128:
            _json_cache.clear()
        _json_cache[path] = hit
    return copy.deepcopy(hit[1])


def hide(folder):
    """Dot folders are hidden on Linux already; on Windows set the hidden attribute."""
    if WINDOWS:
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(folder, 0x2)   # FILE_ATTRIBUTE_HIDDEN
        except (OSError, AttributeError):
            pass


def flush_to_disk():
    """Make sure everything written has reached the drives."""
    if hasattr(os, "sync"):
        os.sync()


def space(path):
    """(total, used, free) bytes of the drive holding path."""
    try:
        u = shutil.disk_usage(path)
        return u.total, u.used, u.free
    except OSError:
        return 0, 0, 0


def free_space(path):
    """Free bytes on the drive holding path, or None if it can't be told."""
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None


def probe_dir(path, timeout=30):
    """Try to list a folder (a network share can hang). Returns how many
    entries it has, or None if it can't be read in time."""
    result = {}

    def probe():
        try:
            result["n"] = len(os.listdir(path))
        except OSError:
            pass
    t = threading.Thread(target=probe, daemon=True)
    t.start()
    t.join(timeout)
    return result.get("n")


# ------------------------------------------------------------------ one sync per player

class Lock:
    """Held while a player is syncing, so only one sync per player runs at a
    time (two different players can sync side by side)."""

    def __init__(self, name):
        self.path = os.path.join(paths.runtime_dir(), f"{paths.APP}-{name}.lock")
        self.fh = None

    def acquire(self):
        fh = open(self.path, "a+")
        try:
            if WINDOWS:
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        self.fh = fh
        return True

    def release(self):
        fh, self.fh = self.fh, None
        if fh:
            try:
                fh.seek(0)
                fh.truncate()
                fh.close()
            except OSError:
                pass

    def holder(self):
        """PID of the sync holding the lock, or None if nobody is."""
        if self.acquire():
            self.release()
            return None
        try:
            with open(self.path) as f:
                return int(f.read().strip() or 0) or None
        except (OSError, ValueError):
            return None


# ------------------------------------------------------------------ processes

def background_process_kwargs():
    """Popen arguments so a child (ffmpeg) isn't hit by Ctrl+C meant for us."""
    if WINDOWS:
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


# ------------------------------------------------------------------ system figures for the sync screen

_CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100


def cpu_seconds(pids):
    """CPU time used by the conversions: the running ones (pids) plus every
    finished child. None where the system can't tell."""
    if not LINUX:
        return None
    import resource
    total = 0.0
    for pid in pids:
        try:
            with open(f"/proc/{pid}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            total += (int(fields[11]) + int(fields[12])) / _CLK_TCK
        except (OSError, IndexError, ValueError):
            pass
    ru = resource.getrusage(resource.RUSAGE_CHILDREN)
    return total + ru.ru_utime + ru.ru_stime


def block_device(path):
    """The drive holding path ('sdb1'), for its write counter; None if unknown."""
    if not LINUX:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    sys_path = f"/sys/dev/block/{os.major(st.st_dev)}:{os.minor(st.st_dev)}"
    return os.path.basename(os.path.realpath(sys_path)) if os.path.exists(sys_path) else None


SYS = "/sys"   # the kernel's device list (tests point this at a stand-in)


def _read_sys(folder, name):
    with open(os.path.join(folder, name), encoding="ascii", errors="replace") as f:
        return f.read().strip()


def usb_device(path):
    """The USB device a mounted drive is on, from the kernel's device list:
    {"vendor": 0x05ac, "product": 0x1261, "serial": "000A27…"} (serial is ""
    if it gives none). None if it isn't on USB, or this isn't Linux."""
    if not LINUX:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    devices = os.path.join(SYS, "devices") + os.sep
    node = os.path.realpath(os.path.join(SYS, "dev", "block", f"{os.major(st.st_dev)}:{os.minor(st.st_dev)}"))
    # (from the partition up through the disk and the USB interface to the
    # USB device itself, the first one with a vendor and product id)
    while node.startswith(devices):
        try:
            vendor, product = int(_read_sys(node, "idVendor"), 16), int(_read_sys(node, "idProduct"), 16)
        except (OSError, ValueError):
            node = os.path.dirname(node)
            continue
        try:
            serial = _read_sys(node, "serial")
        except OSError:
            serial = ""
        return {"vendor": vendor, "product": product, "serial": serial}
    return None


def save_error(e, what):
    """Why something couldn't be saved on a player, in plain words."""
    if e.errno == errno.EROFS:
        return (f"Couldn't save {what}: the player's drive has gone read-only. Linux does that when it "
                "finds an error on the drive: eject it, check it for errors, then plug it in again.")
    if e.errno == errno.ENOSPC:
        return f"Couldn't save {what}: the player is full."
    if e.errno in (errno.EIO, errno.ENODEV, errno.ENXIO):
        return f"Couldn't save {what}: the player stopped responding (was it unplugged?)."
    return f"Couldn't save {what}: {e.strerror or e}"


def bytes_written(dev):
    """Bytes the drive has had written to it since it was plugged in."""
    if not dev:
        return None
    try:
        with open(f"/sys/class/block/{dev}/stat") as f:
            return int(f.read().split()[6]) * 512
    except (OSError, IndexError, ValueError):
        return None


def pending_writes():
    """Bytes in memory still waiting to reach the drives, or None."""
    if not LINUX:
        return None
    total = 0
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith(("Dirty:", "Writeback:")):
                    total += int(line.split()[1]) * 1024
    except OSError:
        return None
    return total


# ------------------------------------------------------------------ the system's disk service (UDisks)
#
# On Linux, drives are listed, mounted and ejected through UDisks over D-Bus:
# the same service the desktop's own device notifier uses. It works the same
# on every distribution and inside a Flatpak (which can't run lsblk or
# udisksctl), and needs no password for the user's own removable drives.

SANDBOXED = os.path.exists("/.flatpak-info")   # running as a Flatpak

UDISKS = "org.freedesktop.UDisks2"
_BLOCK, _FS, _DRIVE = (f"{UDISKS}.Block", f"{UDISKS}.Filesystem", f"{UDISKS}.Drive")


def _dbus(bus="SYSTEM"):
    try:
        from jeepney.io.blocking import open_dbus_connection
    except ImportError:
        raise Unsupported("the jeepney Python package (D-Bus) isn't installed") from None
    try:
        return open_dbus_connection(bus=bus)
    except OSError as e:
        raise OSError(f"couldn't reach the system's D-Bus ({e})") from None


def _call(conn, path, interface, method, signature=None, args=(), bus_name=UDISKS, timeout=60):
    """A D-Bus method call; an error reply is raised as OSError (with the
    error's name, e.g. org.freedesktop.UDisks2.Error.NotMounted)."""
    from jeepney import DBusAddress, new_method_call
    from jeepney.wrappers import DBusErrorResponse, unwrap_msg
    addr = DBusAddress(path, bus_name=bus_name, interface=interface)
    reply = conn.send_and_get_reply(new_method_call(addr, method, signature, args), timeout=timeout)
    try:
        return unwrap_msg(reply)
    except DBusErrorResponse as e:
        raise OSError(" ".join([e.name] + [str(x) for x in (e.data or [])])) from None


def _val(props, key, default=None):
    """A property's value (jeepney gives (signature, value) pairs)."""
    v = props.get(key)
    return default if v is None else v[1]


def _text(raw):
    """A UDisks byte string (NUL-terminated) as text."""
    return bytes(raw or b"").rstrip(b"\0").decode("utf-8", "replace")


def _udisks_volumes():
    with _dbus() as conn:
        objects = _call(conn, "/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager",
                        "GetManagedObjects")[0]
    drives = {path: ifaces[_DRIVE] for path, ifaces in objects.items() if _DRIVE in ifaces}
    vols = []
    for path, ifaces in objects.items():
        blk, fs = ifaces.get(_BLOCK), ifaces.get(_FS)
        if blk is None or fs is None or _val(blk, "HintIgnore", False):
            continue
        drive = drives.get(_val(blk, "Drive", "/"))
        if drive is None:
            continue
        external = (_val(drive, "Removable", False) or _val(drive, "MediaRemovable", False)
                    or _val(drive, "ConnectionBus", "") in ("usb", "sdio", "ieee1394"))
        if not external:
            continue
        mounts = [_text(m) for m in _val(fs, "MountPoints", [])]
        vols.append(Volume(
            device=_text(_val(blk, "PreferredDevice") or _val(blk, "Device")),
            label=_val(blk, "IdLabel", ""), uuid=_val(blk, "IdUUID", ""), fstype=_val(blk, "IdType", ""),
            size=int(_val(blk, "Size", 0) or 0), mountpoint=mounts[0] if mounts else "",
            model=(_val(drive, "Model", "") or "").strip(), vendor=(_val(drive, "Vendor", "") or "").strip(),
            removable=True, object_path=path, drive_path=_val(blk, "Drive", "")))
    vols.sort(key=lambda v: v.device)
    return vols


def watch_drives(callback):
    """Call callback() (from a background thread) whenever a drive appears,
    goes, or is mounted or unmounted. Returns False if it can't watch (then
    the caller checks now and then instead)."""
    try:
        from jeepney import MatchRule
        from jeepney.bus_messages import message_bus
        conn = _dbus()
    except (Unsupported, OSError):
        return False
    # (the bus filters on UDisks' name; the signals then arrive from its unique
    # name, so the local filter below goes by path instead)
    rules = [MatchRule(type="signal", sender=UDISKS, interface="org.freedesktop.DBus.ObjectManager",
                       path="/org/freedesktop/UDisks2"),
             MatchRule(type="signal", sender=UDISKS, interface="org.freedesktop.DBus.Properties",
                       member="PropertiesChanged", path_namespace="/org/freedesktop/UDisks2/block_devices")]
    try:
        for rule in rules:
            conn.send_and_get_reply(message_bus.AddMatch(rule))
    except Exception:  # noqa: BLE001 — watching is a nicety; checking now and then still works
        conn.close()
        return False

    def run():
        queue_rule = MatchRule(type="signal", path_namespace="/org/freedesktop/UDisks2")
        try:
            with conn.filter(queue_rule, bufsize=64) as queue:
                while True:
                    conn.recv_until_filtered(queue)
                    callback()
        except Exception:  # noqa: BLE001 — the bus went away (logging out)
            pass
    threading.Thread(target=run, daemon=True).start()
    return True


def device_watch_dirs():
    """Folders that change when a drive is plugged in or unplugged (the
    fallback when the disk service can't be watched)."""
    if LINUX:
        return [d for d in ("/dev/disk/by-uuid", "/dev/disk/by-label") if os.path.isdir(d)]
    return []


def mount_table():
    """A file that signals (as an exceptional condition) when anything is
    mounted or unmounted, or None."""
    return "/proc/self/mounts" if LINUX and os.path.exists("/proc/self/mounts") else None


# ------------------------------------------------------------------ drives

@dataclasses.dataclass
class Volume:
    device: str            # /dev/sdc2, or E: on Windows
    label: str = ""
    uuid: str = ""         # filesystem UUID; for FAT/exFAT the volume serial (same on Linux and Windows)
    fstype: str = ""
    size: int = 0
    mountpoint: str = ""
    model: str = ""
    vendor: str = ""
    removable: bool = True
    object_path: str = ""  # (UDisks: the filesystem's and its drive's objects)
    drive_path: str = ""

    def title(self):
        """How it's shown in the list of devices."""
        bits = [b for b in (self.vendor.strip(), self.model.strip()) if b]
        name = " ".join(bits) or "USB drive"
        label = f" “{self.label}”" if self.label else ""
        return f"{name}{label}"


def list_volumes():
    """Removable / USB storage with a filesystem, mounted or not."""
    if WINDOWS:
        return _windows_volumes()
    try:
        return _udisks_volumes()
    except (Unsupported, OSError):
        return []


def _windows_volumes():
    import ctypes
    k32 = ctypes.windll.kernel32
    vols = []
    system_drive = os.environ.get("SystemDrive", "C:").upper()
    mask = k32.GetLogicalDrives()
    for i in range(26):
        if not mask & (1 << i):
            continue
        letter = f"{chr(65 + i)}:"
        root = letter + "\\"
        kind = k32.GetDriveTypeW(root)
        if kind not in (2, 3) or letter.upper() == system_drive:   # removable or fixed, not the system drive
            continue
        name = ctypes.create_unicode_buffer(261)
        fs = ctypes.create_unicode_buffer(261)
        serial = ctypes.c_uint32()
        if not k32.GetVolumeInformationW(root, name, 261, ctypes.byref(serial), None, None, fs, 261):
            continue
        total = ctypes.c_ulonglong()
        k32.GetDiskFreeSpaceExW(root, None, ctypes.byref(total), None)
        vols.append(Volume(device=letter, label=name.value,
                           uuid=f"{serial.value >> 16:04X}-{serial.value & 0xFFFF:04X}",
                           fstype=fs.value.lower(), size=total.value, mountpoint=root, removable=kind == 2))
    return vols


def mount(vol):
    """Mount a volume the way the desktop does (UDisks: no password needed for
    the user's own removable drives). Returns its mount point, or raises
    OSError with the reason."""
    if vol.mountpoint or WINDOWS:
        return vol.mountpoint
    try:
        with _dbus() as conn:
            where = _call(conn, vol.object_path, _FS, "Mount", "a{sv}", ({},))[0]
    except Unsupported as e:
        raise OSError(f"can't mount the player: {e}") from None
    except OSError as e:
        if "AlreadyMounted" in str(e) or "already mounted" in str(e).lower():
            for v in list_volumes():
                if v.object_path == vol.object_path and v.mountpoint:
                    vol.mountpoint = v.mountpoint
                    return v.mountpoint
        raise OSError(f"couldn't mount the player ({str(e)[:200]})") from None
    vol.mountpoint = where
    return where


def eject(vol, power_off=True):
    """Unmount (and by default power off) so it's safe to unplug.
    Returns (ok, message)."""
    flush_to_disk()
    if WINDOWS:
        letter = vol.device.rstrip("\\")
        ps = ("(New-Object -comObject Shell.Application).Namespace(17)"
              f".ParseName('{letter}').InvokeVerb('Eject')")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
        return (r.returncode == 0,
                "Ejected. It's safe to unplug the player." if r.returncode == 0 else (r.stderr or "").strip())
    try:
        with _dbus() as conn:
            try:
                _call(conn, vol.object_path, _FS, "Unmount", "a{sv}", ({},))
            except OSError as e:
                msg = str(e)
                if "NotMounted" not in msg and "not mounted" not in msg.lower():
                    if "busy" in msg.lower():
                        return False, "Couldn't eject: something is still using the player (a Dolphin window, say)."
                    return False, f"Couldn't eject the player ({msg[:160]})."
            vol.mountpoint = ""
            if not power_off:
                return True, "Unmounted. It's safe to unplug the player."
            if vol.drive_path and vol.drive_path != "/":
                try:
                    _call(conn, vol.drive_path, _DRIVE, "PowerOff", "a{sv}", ({},))
                except OSError:
                    pass   # unmounted is what matters; powering off is a nicety
    except (Unsupported, OSError) as e:
        return False, f"Couldn't eject the player ({e})."
    return True, "Ejected. It's safe to unplug the player."


# ------------------------------------------------------------------ starting at login

AUTOSTART = """[Desktop Entry]
Type=Application
Name=Music Sync
Comment=Syncs music players when they're plugged in
Exec=music-sync-app --hidden
Icon=com.ballycon.MusicSync
Terminal=false
NoDisplay=true
X-KDE-autostart-phase=2
"""


def _autostart_file():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "autostart", f"{paths.APP_ID}.desktop")


def autostart_enabled():
    """Whether Music Sync starts (in the tray) at login. The autostart entry
    is the record, so turning it off in System Settings → Autostart shows
    here too. None inside a Flatpak, where the portal keeps it and can't be
    asked (the app remembers what it last asked for)."""
    if SANDBOXED:
        return None
    if WINDOWS:
        return False
    try:
        with open(_autostart_file(), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return False
    lines = {ln.strip().lower() for ln in text.splitlines()}
    return "hidden=true" not in lines and "x-kde-autostart-enabled=false" not in lines


def migrate_autostart():
    """Before 0.2.0 the autostart entry was called music-sync.desktop: carry it
    over to the app-ID name (on or off as it was), so there's only ever one."""
    if SANDBOXED or WINDOWS:
        return
    old = os.path.join(os.path.dirname(_autostart_file()), "music-sync.desktop")
    try:
        with open(old, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return
    if "music-sync-app" not in text:
        return   # (someone else's entry)
    try:
        lines = {ln.strip().lower() for ln in text.splitlines()}
        on = "hidden=true" not in lines and "x-kde-autostart-enabled=false" not in lines
        if on and not os.path.exists(_autostart_file()):
            write_atomic(_autostart_file(), AUTOSTART.encode("utf-8"))
        os.remove(old)   # (off: no entry is how "off" is kept now)
    except OSError:
        pass


def set_autostart(on):
    if WINDOWS:
        raise Unsupported("starting at login isn't available on Windows yet")
    if SANDBOXED:
        _portal_autostart(on)
        return
    path = _autostart_file()
    if on:
        write_atomic(path, AUTOSTART.encode("utf-8"))
    else:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


def _portal_autostart(on):
    """Inside a Flatpak: ask the desktop's Background portal to start Music
    Sync (in the tray) at login, or not. Plasma may ask the user once."""
    options = {"reason": ("s", "Music Sync syncs your music players as soon as they're plugged in."),
               "autostart": ("b", bool(on)),
               "commandline": ("as", ["music-sync-app", "--hidden"]),
               "dbus-activatable": ("b", False)}
    try:
        with _dbus("SESSION") as conn:
            _call(conn, "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Background",
                  "RequestBackground", "sa{sv}", ("", options), bus_name="org.freedesktop.portal.Desktop")
    except Unsupported as e:
        raise OSError(str(e)) from None
