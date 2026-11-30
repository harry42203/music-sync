# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Back-ups of an iPod's music database (Apple's firmware), on this computer.

The iPod's menus all come from its database (iPod_Control/iTunes/iTunesDB):
if that's damaged, the iPod shows no music. At the start of every sync Music
Sync keeps a copy of it, with the records of its own that go with it
(.musicsync/ipod-state.json and podcasts.json), in its data folder on this
computer; the last KEEP different ones are kept (a sync that changed nothing
adds none).

Restoring one puts those back on the iPod. Then:
- the plays, ratings and On-The-Go playlist made on the iPod since its last
  sync are deleted ("Play Counts" and "OTGPlaylistInfo"): Apple's firmware
  records them by each track's place in the database, so with another
  database they would land on the wrong tracks;
- the next sync puts back the music added since, takes off what has gone,
  and makes every track's picture again (the pictures' files have changed
  since, so the restored database's links to them aren't to be trusted).

The music files on the iPod aren't touched."""

import gzip
import hashlib
import json
import os
import shutil
import time

from . import __version__, paths, system

KEEP = 5
FOLDER = "ipod-backups"
DATABASE = "iPod_Control/iTunes/iTunesDB"
# Kept by Apple's firmware between syncs, by track position in the database
SINCE_LAST_SYNC = ("iPod_Control/iTunes/Play Counts", "iPod_Control/iTunes/OTGPlaylistInfo")
STATE = "ipod-state.json"
PODCASTS = "podcasts.json"
MAGIC = b"mhbd"   # how an iTunesDB starts


class BackupError(Exception):
    pass


def folder(pid):
    return os.path.join(paths.data_dir(), FOLDER, pid)


def _read_info(path):
    try:
        with open(os.path.join(path, "info.json"), encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) and "time" in info else None


def list_backups(pid):
    """This iPod's back-ups, newest first: [info] with "name", "time",
    "music" and "episodes" (tracks in the database), "size" (bytes)."""
    try:
        names = os.listdir(folder(pid))
    except OSError:
        return []
    out = []
    for name in names:
        if name.endswith(".part"):
            continue
        info = _read_info(os.path.join(folder(pid), name))
        if info is not None:
            out.append(dict(info, name=name))
    return sorted(out, key=lambda i: (i["time"], i["name"]), reverse=True)


def take(pid, mountpoint, state, music, episodes):
    """Back up the iPod's database as it is now (before a sync changes it),
    with Music Sync's records (state: its ipod-state.json as loaded). Returns
    the new back-up's name, or None when it's the same as the newest one."""
    with open(os.path.join(mountpoint, *DATABASE.split("/")), "rb") as f:
        data = f.read()
    digest = hashlib.sha1(data).hexdigest()
    have = list_backups(pid)
    if have and have[0].get("sha1") == digest:
        return None
    base = folder(pid)
    name = time.strftime("%Y-%m-%d %H.%M.%S")
    n = 2
    while os.path.exists(os.path.join(base, name)):
        name = time.strftime("%Y-%m-%d %H.%M.%S") + f" ({n})"
        n += 1
    part = os.path.join(base, name + ".part")
    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(part)
    try:
        with gzip.open(os.path.join(part, "iTunesDB.gz"), "wb", compresslevel=6) as f:
            f.write(data)
        with open(os.path.join(part, STATE), "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in state.items() if k != "pending"}, f, ensure_ascii=False,
                      separators=(",", ":"))
        pods = os.path.join(paths.device_dir(mountpoint), PODCASTS)
        if os.path.exists(pods):
            shutil.copyfile(pods, os.path.join(part, PODCASTS))
        info = {"time": time.time(), "music": music, "episodes": episodes, "size": len(data),
                "sha1": digest, "version": __version__}
        with open(os.path.join(part, "info.json"), "w", encoding="utf-8") as f:
            json.dump(info, f)
        os.rename(part, os.path.join(base, name))
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    prune(pid)
    return name


def prune(pid):
    """Keep the newest KEEP back-ups (and clear any left half-made)."""
    base = folder(pid)
    for name in os.listdir(base):
        if name.endswith(".part"):
            shutil.rmtree(os.path.join(base, name), ignore_errors=True)
    for info in list_backups(pid)[KEEP:]:
        shutil.rmtree(os.path.join(base, info["name"]), ignore_errors=True)


def restore(pid, name, mountpoint):
    """Put a back-up on the iPod (see the top of this file). Returns its info."""
    path = os.path.join(folder(pid), name)
    info = _read_info(path)
    if info is None or os.path.basename(name) != name:
        raise BackupError(f"There's no back-up called {name}.")
    try:
        with gzip.open(os.path.join(path, "iTunesDB.gz"), "rb") as f:
            data = f.read()
        with open(os.path.join(path, STATE), encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError, EOFError) as e:
        raise BackupError(f"The back-up from {name} can't be read ({e}).") from None
    damaged = (MAGIC and data[:4] != MAGIC) or hashlib.sha1(data).hexdigest() != info.get("sha1")
    if damaged or not isinstance(state, dict):
        raise BackupError(f"The back-up from {name} is damaged, so it wasn't used.")
    for rel in SINCE_LAST_SYNC:
        try:
            os.remove(os.path.join(mountpoint, *rel.split("/")))
        except FileNotFoundError:
            pass
    system.write_atomic(os.path.join(mountpoint, *DATABASE.split("/")), data)
    state.pop("pending", None)
    state["redo_art"] = True   # (see the top of this file)
    device = paths.device_dir(mountpoint)
    system.write_atomic(os.path.join(device, STATE),
                        json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    pods = os.path.join(path, PODCASTS)
    if os.path.exists(pods):
        with open(pods, "rb") as f:
            system.write_atomic(os.path.join(device, PODCASTS), f.read())
    system.flush_to_disk()
    return dict(info, name=name)
