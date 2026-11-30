# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Where Music Sync keeps its files, on Linux and on Windows."""

import os
import sys
import tempfile

APP = "music-sync"
APP_ID = "com.ballycon.MusicSync"   # the app's ID (its desktop entry, icon and Flatpak)
WINDOWS = sys.platform == "win32"

# On each player: a small hidden folder at the top of the drive holding its
# profile and skip list, so any computer that syncs it uses the same setup.
DEVICE_DIR = ".musicsync"
PROFILE_FILE = "profile.json"
SKIP_FILE = "skip.txt"
FILES_FILE = "files.txt"   # the files Music Sync put on the player (plain-folder players)


def config_dir():
    """Settings for this computer: music source, Jellyfin, known players."""
    if WINDOWS:
        base = os.environ.get("APPDATA") or os.path.expanduser("~\\AppData\\Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, APP)


def cache_dir():
    """Working files: conversions in progress, covers, logs."""
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
        return os.path.join(base, APP, "cache")
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, APP)


def data_dir():
    """Things kept for good on this computer (back-ups of iPod databases)."""
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
        return os.path.join(base, APP, "data")
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, APP)


def runtime_dir():
    """Lock files for syncs in progress (and the app's single-instance socket).
    In a Flatpak each copy gets its own XDG_RUNTIME_DIR; the folder Flatpak
    shares between all copies of the app is $XDG_RUNTIME_DIR/app/<app id>."""
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    if os.environ.get("FLATPAK_ID"):
        shared = os.path.join(base, "app", os.environ["FLATPAK_ID"])
        if os.path.isdir(shared):
            return shared
    return base


def instance_socket():
    """Where the running app listens, so starting it again shows its window."""
    if os.environ.get("FLATPAK_ID"):
        return os.path.join(runtime_dir(), APP + ".sock")
    return APP   # (Qt puts a bare name in the temp folder, or a named pipe on Windows)


def device_dir(mountpoint):
    return os.path.join(mountpoint, DEVICE_DIR)
