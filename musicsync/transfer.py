# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Moving this computer's Music Sync settings to another install (another
computer, or from the Arch package to the Flatpak): one file holding the
cfg, the Jellyfin connection, the NAS password, the all-players skip list and
the records that let the app tell what's new since each player's last sync.
Each player's own profile and skip list are on the player, so they move with it."""

import json
import os
import re
import time

from . import __version__, paths, settings as settings_mod, skiplist, system

FORMAT = "music-sync-settings"
VERSION = 1
SUFFIX = ".musicsync-settings"

# What goes in the file, relative to the config / cache folders
CONFIG_FILES = (settings_mod.CFG_FILE, settings_mod.JELLYFIN_FILE, settings_mod.NAS_FILE, settings_mod.HARMONIE_FILE,
                skiplist.ALL_FILE,
                "podcasts-played.json", "skip-suggestions-dismissed.txt")
PRIVATE = {settings_mod.JELLYFIN_FILE, settings_mod.NAS_FILE, settings_mod.HARMONIE_FILE}
CACHE_FILES = ("new-music-told.json", "no-art.json", "m4a-codecs.json", "overview.json")
CACHE_FOLDERS = ("last-sync", "library")   # one <player id>.json each
_NAME = re.compile(r"^[A-Za-z0-9._-]+\.json$")


class TransferError(Exception):
    pass


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise TransferError(f"Couldn't read {path}: {e}") from None


def export(dest):
    """Write the settings file. It holds the Jellyfin API key and the NAS
    password, so it's readable only by the user."""
    s = settings_mod.load()
    on = system.autostart_enabled()
    if on is not None and on != s.start_at_login:
        s.start_at_login = on   # (carry over what this install really does at login)
    config = {}
    for name in CONFIG_FILES:
        if name == settings_mod.CFG_FILE:
            text = settings_mod.render(s)
        else:
            text = _read(os.path.join(paths.config_dir(), name))
        if text is not None:
            config[name] = text
    cache = {}
    for name in CACHE_FILES:
        text = _read(os.path.join(paths.cache_dir(), name))
        if text is not None:
            cache[name] = text
    for folder in CACHE_FOLDERS:
        try:
            names = sorted(os.listdir(os.path.join(paths.cache_dir(), folder)))
        except FileNotFoundError:
            continue
        for name in names:
            if _NAME.match(name):
                text = _read(os.path.join(paths.cache_dir(), folder, name))
                if text is not None:
                    cache[f"{folder}/{name}"] = text
    doc = {"format": FORMAT, "version": VERSION, "app_version": __version__,
           "exported": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "config": config, "cache": cache}
    try:
        system.write_atomic(dest, json.dumps(doc, indent=1).encode("utf-8"), private=True)
    except OSError as e:
        raise TransferError(f"Couldn't write {dest}: {e.strerror or e}") from None
    return dest, summary(doc)


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        raise TransferError(f"{path} doesn't exist") from None
    except (OSError, UnicodeDecodeError, ValueError):
        raise TransferError(f"{os.path.basename(path)} isn't a Music Sync settings file") from None
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise TransferError(f"{os.path.basename(path)} isn't a Music Sync settings file")
    if not isinstance(doc.get("version"), int) or doc["version"] > VERSION:
        raise TransferError("That settings file is from a newer Music Sync: update this one first")
    config, cache = doc.get("config"), doc.get("cache")
    if not isinstance(config, dict) or not isinstance(cache, dict) or settings_mod.CFG_FILE not in config:
        raise TransferError(f"{os.path.basename(path)} is incomplete")
    # Only the files Music Sync itself writes, nothing else
    for name, text in config.items():
        if name not in CONFIG_FILES or not isinstance(text, str):
            raise TransferError(f"{os.path.basename(path)} holds something unexpected ({name})")
    for name, text in cache.items():
        folder, _, base = name.rpartition("/")
        ok = (name in CACHE_FILES) if not folder else (folder in CACHE_FOLDERS and bool(_NAME.match(base)))
        if not ok or not isinstance(text, str):
            raise TransferError(f"{os.path.basename(path)} holds something unexpected ({name})")
    try:
        settings_mod.parse(config[settings_mod.CFG_FILE])
    except Exception:  # noqa: BLE001 — whatever is wrong with them, they can't be imported
        raise TransferError(f"The settings in {os.path.basename(path)} can't be read") from None
    return doc


def summary(doc):
    """A line saying what's in the file, e.g. 'music from smb://…, Jellyfin, 2 players'."""
    s = settings_mod.parse(doc["config"][settings_mod.CFG_FILE])
    parts = [f"music from {s.source_text()}"] if s.source else ["no music source"]
    if settings_mod.NAS_FILE in doc["config"]:
        parts.append("NAS password")
    if settings_mod.JELLYFIN_FILE in doc["config"]:
        parts.append("Jellyfin")
    if settings_mod.HARMONIE_FILE in doc["config"]:
        parts.append("harmonie")
    n = len(s.players)
    parts.append(f"{n} player{'' if n == 1 else 's'}")
    return ", ".join(parts)


def inspect(path):
    return summary(_load(path))


def import_(path):
    """Replace this install's settings with the file's. Returns the summary."""
    doc = _load(path)
    config, cache = doc["config"], doc["cache"]
    try:
        for name in CONFIG_FILES:
            target = os.path.join(paths.config_dir(), name)
            if name in config:
                system.write_atomic(target, config[name].encode("utf-8"), private=name in PRIVATE)
            elif name != settings_mod.CFG_FILE:
                try:
                    os.remove(target)   # (not set up where it came from: not here either)
                except FileNotFoundError:
                    pass
        for name, text in cache.items():
            system.write_atomic(os.path.join(paths.cache_dir(), *name.split("/")), text.encode("utf-8"))
    except OSError as e:
        raise TransferError(f"Couldn't save the settings: {e.strerror or e}") from None
    try:
        # Start at login as it was where the settings came from (in a Flatpak
        # that's the desktop's portal, which may ask once)
        system.set_autostart(settings_mod.load().start_at_login)
    except (OSError, system.Unsupported):
        pass
    return summary(doc)
