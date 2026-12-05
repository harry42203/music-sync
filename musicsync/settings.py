# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""This computer's settings: one plain-text config file (music-sync.cfg)
holding everything that isn't about a single player: where the music comes
from, conversion jobs, auto-sync, and the players this computer has seen (to
show them while unplugged). Each player's own profile lives on the player.
Jellyfin's connection (address, user and API key) is kept together in a
separate file only the user can read, jellyfin.cfg. Nothing is hard-coded."""

import configparser
import dataclasses
import os
import shutil
import time

from . import paths, system

CFG_FILE = "music-sync.cfg"
JELLYFIN_FILE = "jellyfin.cfg"   # private: address, user and API key together
NAS_FILE = "nas.cfg"             # private: the NAS password
HARMONIE_FILE = "harmonie.cfg"   # private: harmonie's addresses and API key


@dataclasses.dataclass
class KnownPlayer:
    id: str
    name: str = "Player"
    uuid: str = ""       # filesystem UUID / FAT volume serial
    label: str = ""
    size: int = 0
    ipod: bool = False
    last_seen: float = 0.0


@dataclasses.dataclass
class Settings:
    # Music source: "nas" (a network share) or "local" (a folder)
    source: str = ""
    local_path: str = ""
    nas_host: str = ""
    nas_share: str = ""
    nas_user: str = ""
    nas_folder: str = ""         # a folder inside the share ("" = the whole share)
    # Conversions run in parallel (0 = one per CPU thread)
    jobs: int = 0
    # Sync players when they're plugged in (the tray app)
    auto_sync: bool = True
    # Look for new music in the library every this many hours (0 = never)
    new_music_hours: int = 24
    # Set once the app has done its first-run setup (turning on start at login)
    set_up: bool = False
    # Closing the window keeps Music Sync running in the tray (off: closing quits it)
    close_to_tray: bool = True
    # Inside a Flatpak, start at login is kept by the desktop's portal, which
    # can't be asked: this is what was last asked for
    start_at_login: bool = True
    players: dict = dataclasses.field(default_factory=dict)   # {id: KnownPlayer}

    def source_text(self):
        if self.source == "local":
            return self.local_path or "no folder chosen"
        if self.source == "nas":
            user = f"{self.nas_user}@" if self.nas_user else ""
            folder = f"/{self.nas_folder.strip('/')}" if self.nas_folder.strip("/") else ""
            return f"smb://{user}{self.nas_host}/{self.nas_share}{folder}"
        return "not set up"

    def job_count(self):
        return self.jobs if self.jobs > 0 else (os.cpu_count() or 4)


def cfg_path():
    return os.path.join(paths.config_dir(), CFG_FILE)


# ------------------------------------------------------------------ reading and writing the cfg

def _bool(text, default=False):
    t = str(text).strip().lower()
    if t in ("yes", "true", "on", "1"):
        return True
    if t in ("no", "false", "off", "0"):
        return False
    return default


def _int(text, default=0):
    try:
        return int(str(text).strip())
    except ValueError:
        return default


def _float(text, default=0.0):
    try:
        return float(str(text).strip())
    except ValueError:
        return default


def parse(text):
    cp = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"),
                                   comment_prefixes=("#", ";"), strict=False)
    cp.optionxform = str      # keep keys as written
    cp.read_string(text)

    def get(section, key, default=""):
        return cp.get(section, key, fallback=default).strip()

    s = Settings(
        source=get("source", "type"), local_path=get("source", "folder"),
        nas_host=get("source", "nas_host"), nas_share=get("source", "nas_share"),
        nas_user=get("source", "nas_user"), nas_folder=get("source", "nas_folder"),
        jobs=_int(get("sync", "jobs", "0")), auto_sync=_bool(get("sync", "auto_sync", "yes"), True),
        new_music_hours=max(_int(get("sync", "new_music_hours", "24"), 24), 0),
        set_up=_bool(get("app", "set_up", "no")),
        close_to_tray=_bool(get("app", "close_to_tray", "yes"), True),
        start_at_login=_bool(get("app", "start_at_login", "yes"), True))
    if s.source not in ("nas", "local"):
        s.source = ""
    for section in cp.sections():
        if section.startswith("player "):
            pid = section[len("player "):].strip()
            if pid:
                s.players[pid] = KnownPlayer(
                    id=pid, name=get(section, "name", "Player"), uuid=get(section, "uuid"),
                    label=get(section, "label"), size=_int(get(section, "size", "0")),
                    ipod=_bool(get(section, "ipod", "no")), last_seen=_float(get(section, "last_seen", "0")))
    return s


def _value(v):
    if isinstance(v, bool):
        return "yes" if v else "no"
    v = str(v)
    if "\n" in v:
        raise ValueError("settings can't contain line breaks")
    return v


def render(s):
    """The cfg file's text (written out in full each time, with its comments)."""
    out = ["# Music Sync settings for this computer.",
           "# Each player's own settings (its profile) are kept on the player itself, in its",
           "# .musicsync folder. Everything here can be changed in the app or edited by hand.",
           "",
           "[source]",
           "# Where the music comes from: nas (a network share) or local (a folder)",
           f"type = {_value(s.source)}",
           "# A local folder",
           f"folder = {_value(s.local_path)}",
           "# A NAS share, read only by Music Sync itself over SMB (its password is kept",
           f"# in {NAS_FILE}, next to this file, readable only by you)",
           f"nas_host = {_value(s.nas_host)}",
           f"nas_share = {_value(s.nas_share)}",
           f"nas_user = {_value(s.nas_user)}",
           "# A folder inside the share, if the music isn't at its top",
           f"nas_folder = {_value(s.nas_folder)}",
           "",
           "# Jellyfin (optional) is set up in the app; its address, user and API key are",
           f"# kept together in {JELLYFIN_FILE}, next to this file, readable only by you.",
           "",
           "[sync]",
           "# Conversions run at once (0 = one per CPU thread)",
           f"jobs = {_value(s.jobs)}",
           "# Sync players as soon as they're plugged in",
           f"auto_sync = {_value(s.auto_sync)}",
           "# Check the library for new music every this many hours (0 = never)",
           f"new_music_hours = {_value(s.new_music_hours)}",
           "",
           "[app]",
           "# (whether to start at login is the autostart entry, in System Settings → Autostart)",
           f"set_up = {_value(s.set_up)}",
           "# Closing the window keeps Music Sync running in the tray (no: closing quits it)",
           f"close_to_tray = {_value(s.close_to_tray)}",
           "# (in a Flatpak only) start at login, as last asked of the desktop",
           f"start_at_login = {_value(s.start_at_login)}",
           ""]
    if s.players:
        out.append("# Players this computer has synced (shown while they're unplugged)")
    for pid, kp in sorted(s.players.items(), key=lambda kv: kv[1].name.lower()):
        out += [f"[player {pid}]",
                f"name = {_value(kp.name)}",
                f"uuid = {_value(kp.uuid)}",
                f"label = {_value(kp.label)}",
                f"size = {_value(kp.size)}",
                f"ipod = {_value(kp.ipod)}",
                f"last_seen = {kp.last_seen:.0f}",
                ""]
    return "\n".join(out)


def load():
    path = cfg_path()
    if not os.path.exists(path):
        return Settings()
    try:
        with open(path, encoding="utf-8") as f:
            return parse(f.read())
    except (OSError, ValueError, configparser.Error):
        # Unreadable or damaged: start afresh, keeping a copy of what was there
        try:
            shutil.copyfile(path, path + ".damaged")
        except OSError:
            pass
        return Settings()


def save(s):
    system.write_atomic(cfg_path(), render(s).encode("utf-8"))


# ------------------------------------------------------------------ Jellyfin (private)

def _jellyfin_path():
    return os.path.join(paths.config_dir(), JELLYFIN_FILE)


def _private(path, section):
    """One of the private files' values, as a function: get(key) -> its text
    ("" if the file isn't there, can't be read, or doesn't have it)."""
    cp = configparser.ConfigParser(interpolation=None)
    try:
        with open(path, encoding="utf-8") as f:
            cp.read_string(f.read())
    except (OSError, ValueError, configparser.Error):
        cp = configparser.ConfigParser(interpolation=None)
    return lambda key: cp.get(section, key, fallback="")


def _jellyfin_values():
    get = _private(_jellyfin_path(), "jellyfin")
    return tuple(get(key).strip() for key in ("local_url", "remote_url", "user", "api_key"))


def jellyfin():
    """Jellyfin's connection if it's set up, else None:
    {"urls": [local address, remote address] (whichever are set, local
    first), "user", "api_key"}. The sync uses whichever address answers."""
    local, remote, user, key = _jellyfin_values()
    urls = [u for u in (local, remote) if u]
    return {"urls": urls, "user": user, "api_key": key} if urls and user and key else None


def jellyfin_fields():
    """What's saved, for the settings form: (local, remote, user, has a key)."""
    local, remote, user, key = _jellyfin_values()
    return local, remote, user, bool(key)


def set_jellyfin(local_url, remote_url, user, api_key):
    """Save Jellyfin's connection: a local address (on the home network)
    and/or a remote one (from anywhere), the user and the API key. All empty
    forgets it."""
    values = [(v or "").strip() for v in (local_url, remote_url, user, api_key)]
    if not any(values):
        try:
            os.remove(_jellyfin_path())
        except FileNotFoundError:
            pass
        return
    for v in values:
        _value(v)
    local_url, remote_url, user, api_key = values
    text = ("# Jellyfin connection for Music Sync. Readable only by you; keep it private.\n"
            "# The local address is tried first, then the remote one.\n"
            "[jellyfin]\n"
            f"local_url = {local_url}\n"
            f"remote_url = {remote_url}\n"
            f"user = {user}\n"
            f"api_key = {api_key}\n")
    system.write_atomic(_jellyfin_path(), text.encode("utf-8"), private=True)


# ------------------------------------------------------------------ harmonie (private)

def _harmonie_path():
    return os.path.join(paths.config_dir(), HARMONIE_FILE)


def _harmonie_values():
    get = _private(_harmonie_path(), "harmonie")
    return tuple(get(key).strip() for key in ("local_url", "remote_url", "api_key"))


def harmonie():
    """harmonie's connection if it's set up, else None: {"urls": [local
    address, remote address] (whichever are set, local first), "api_key"
    ("" if harmonie has none)}."""
    local, remote, key = _harmonie_values()
    urls = [u for u in (local, remote) if u]
    return {"urls": urls, "api_key": key} if urls else None


def harmonie_fields():
    """What's saved, for the settings form: (local, remote, has a key)."""
    local, remote, key = _harmonie_values()
    return local, remote, bool(key)


def set_harmonie(local_url, remote_url, api_key):
    """Save harmonie's connection: a local and/or a remote address, and its
    API key if it has one. No address forgets it."""
    values = [(v or "").strip() for v in (local_url, remote_url, api_key)]
    if not (values[0] or values[1]):
        try:
            os.remove(_harmonie_path())
        except FileNotFoundError:
            pass
        return
    for v in values:
        _value(v)
    local_url, remote_url, api_key = values
    text = ("# harmonie connection for Music Sync. Readable only by you; keep it private.\n"
            "# The local address is tried first, then the remote one.\n"
            "[harmonie]\n"
            f"local_url = {local_url}\n"
            f"remote_url = {remote_url}\n"
            f"api_key = {api_key}\n")
    system.write_atomic(_harmonie_path(), text.encode("utf-8"), private=True)


# ------------------------------------------------------------------ the NAS password (private)

def _nas_path():
    return os.path.join(paths.config_dir(), NAS_FILE)


def nas_password():
    return _private(_nas_path(), "nas")("password")


def set_nas_password(password):
    if not password:
        try:
            os.remove(_nas_path())
        except FileNotFoundError:
            pass
        return
    _value(password)
    text = ("# The NAS password for Music Sync. Readable only by you; keep it private.\n"
            "[nas]\n"
            f"password = {password}\n")
    system.write_atomic(_nas_path(), text.encode("utf-8"), private=True)


# ------------------------------------------------------------------ players

def remember_player(s, prof, volume=None):
    kp = s.players.get(prof.id) or KnownPlayer(id=prof.id)
    kp.name, kp.ipod, kp.last_seen = prof.name, prof.ipod, time.time()
    if volume is not None:
        kp.uuid = volume.uuid or kp.uuid
        kp.label = volume.label or kp.label
        kp.size = volume.size or kp.size
    s.players[prof.id] = kp
    save(s)


def forget_player(s, pid):
    if s.players.pop(pid, None) is not None:
        save(s)
