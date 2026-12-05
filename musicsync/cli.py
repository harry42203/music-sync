# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Music Sync's command line: everything the app does, for scripts and the
terminal.

  music-sync players                 players this computer knows, and which are plugged in
  music-sync devices                 connected USB drives (to set one up as a player)
  music-sync add DRIVE NAME [--preset P] [--set option=value ...]
  music-sync show PLAYER             a player's profile
  music-sync set PLAYER option=value ...
  music-sync sync [PLAYER] [--rebuild | --redo-art] [--eject] [--events]
  music-sync preview [PLAYER] [--details]
  music-sync preview --drive DRIVE --preset P [--skip-list FILE]   (a drive not set up yet; read only)
  music-sync ipod-check [PLAYER] [--no-pictures]   check the iPod: database, files, cover art (changes nothing)
  music-sync ipod-restore PLAYER [BACKUP] [--yes]   list the iPod's database back-ups, or restore one
  music-sync rockwheel status|install|uninstall [PLAYER] [--file PATH | --tag TAG] [--games keep|add|remove]
                     [--delete-files] [--dry-run] [--no-eject] [--yes] [--events]
                                     RockWheel on an iPod Video: what's on it, install or update it, take it off
  music-sync playlist-test [PLAYER]  test playlists in every path style
  music-sync eject PLAYER
  music-sync source --nas //HOST/SHARE[/FOLDER] --user USER | --local DIR   (asks for the NAS password)
  music-sync jellyfin [--local URL] [--remote URL] [--user USER] [--test] [--forget]
  music-sync skip [PLAYER] [--paste FILE|-] [--all-players] [--replace]
  music-sync podcasts list|add|remove [FEED] [--player P] [--keep N] [--latest-only|--all-new]
                                                                    a player's podcasts
  music-sync podcasts search WORDS | episodes FEED | played KEY... | unplayed KEY...
  music-sync export-settings FILE    save this computer's settings (to move them to another install)
  music-sync import-settings FILE [--yes]   replace this computer's settings with an exported file
PLAYER is a player's name (or id); it can be left out when only one is plugged in."""

import argparse
import dataclasses
import getpass
import json
import os
import signal
import sys
import threading
import time
import typing

from . import (context, devices, engine, jellyfin as jf, library, podcasts, profile as profiles, run,
               settings as settings_mod, skiplist, system, transfer)
from .runner import human


def fail(msg, code=2) -> typing.NoReturn:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def pick_player(s, name):
    found = devices.find_players(s.players)
    if name:
        p = devices.find(name, s.players)
        if p:
            return p
        known = [kp.name for kp in s.players.values()]
        if any(n.casefold() == name.casefold() for n in known):
            fail(f"{name} isn't plugged in.")
        fail(f"there's no player called {name}" + (f" (known: {', '.join(known)})" if known else "") + ".")
    if len(found) == 1:
        return found[0]
    if not found:
        fail("no player is plugged in.")
    fail("more than one player is plugged in; say which: " + ", ".join(p.profile.name for p in found))


def ready(p):
    """The player's profile, read from the player (mounting it if needed)."""
    try:
        return devices.ready(p)
    except (OSError, ValueError) as e:
        fail(str(e))


def find_drive(name):
    """The connected USB drive with this device, label or mount point."""
    vol = next((v for v in system.list_volumes() if name in (v.device, v.label, v.mountpoint)), None)
    if not vol:
        fail(f"no USB drive {name} (see `music-sync devices`).")
    return vol


def open_player(s, name):
    """The plugged-in player, mounted and configured for syncing."""
    p = pick_player(s, name)
    prof = ready(p)
    settings_mod.remember_player(s, prof, p.volume)
    engine.configure(prof, p.volume.mountpoint, library.open_library(s), settings_mod.jellyfin(),
                     s.job_count())
    return p


# ------------------------------------------------------------------ option values

def parse_value(field, text):
    if field.type in (bool, "bool"):
        t = text.strip().lower()
        if t not in ("yes", "no", "true", "false", "on", "off", "1", "0"):
            raise ValueError(f"{field.name} is yes or no")
        return t in ("yes", "true", "on", "1")
    if field.type in (int, "int"):
        return int(text)
    if field.type in (list, "list"):
        return json.loads(text)
    return text


def apply_settings(prof, pairs):
    fields = {f.name: f for f in dataclasses.fields(profiles.Profile)}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        key = key.strip().replace("-", "_")
        if not sep or key not in fields or key in ("id", "version"):
            fail(f"unknown setting '{key}'. Settings: " + ", ".join(k for k in fields if k not in ("id", "version")))
        try:
            setattr(prof, key, parse_value(fields[key], value))
        except ValueError as e:
            fail(f"{key}: {e}")
    return profiles.from_dict(profiles.to_dict(prof))


# ------------------------------------------------------------------ commands

def cmd_players(s, a):
    found = {p.profile.id: p for p in devices.find_players(s.players)}
    ids = list(dict.fromkeys(list(found) + list(s.players)))
    if not ids:
        print("No players yet. Plug one in and see `music-sync devices`.")
        return
    for pid in ids:
        p = found.get(pid)
        kp = s.players.get(pid)
        name = p.profile.name if p else kp.name
        kind = "iPod" if (p.profile.ipod if p else kp.ipod) else "plain folders"
        where = f"plugged in at {p.volume.mountpoint or p.volume.device}" if p else "not plugged in"
        info = engine.load_last_sync(p.volume.mountpoint if p and p.volume.mountpoint else None, pid)
        print(f"{name}  ({kind}, {where})  last sync: {engine.last_sync_text(info)}")


def cmd_devices(s, a):
    vols = system.list_volumes()
    if not vols:
        print("No USB drives found.")
        return
    players = {p.volume.device: p for p in devices.find_players(s.players)}
    for v in vols:
        p = players.get(v.device)
        state = f"player: {p.profile.name}" if p else "not set up"
        print(f"{v.device}  {v.title()}  {human(v.size)}  {v.fstype}  "
              f"{v.mountpoint or 'not mounted'}  ({state})")


def cmd_add(s, a):
    vol = find_drive(a.drive)
    try:
        mountpoint = vol.mountpoint or system.mount(vol)
    except OSError as e:
        fail(str(e))
    if profiles.load(mountpoint):
        fail(f"{vol.title()} is already set up as a player (change it with `music-sync set`).")
    preset = a.preset or ("ipod" if profiles.looks_like_ipod(mountpoint) else "custom")
    if preset not in profiles.PRESETS:
        fail("presets: " + ", ".join(profiles.PRESETS))
    prof = apply_settings(profiles.new_profile(a.name, preset), a.set or [])
    profiles.save(mountpoint, prof)
    settings_mod.remember_player(s, prof, vol)
    print(f"Set up {prof.name} on {vol.title()} ({profiles.PRESETS[preset][0]}).")


def cmd_show(s, a):
    p = pick_player(s, a.player)
    prof = ready(p)
    for k, v in profiles.to_dict(prof).items():
        print(f"{k} = {json.dumps(v) if isinstance(v, (list, dict)) else v}")


def cmd_set(s, a):
    p = pick_player(s, a.player)
    prof = apply_settings(ready(p), a.pairs)
    profiles.save(p.volume.mountpoint, prof)
    settings_mod.remember_player(s, prof, p.volume)
    print(f"Saved {prof.name}'s settings on the player.")


def stop_handlers():
    """Ctrl+C (or "stop" from the app) stops safely; a second Ctrl+C, or
    being told to shut down (the player unplugged), stops at once."""
    def on_int(*_):
        if context.STOP.is_set():
            context.HANGUP.set()
        context.STOP.set()

    def on_term(*_):
        context.HANGUP.set()
        context.STOP.set()
    signal.signal(signal.SIGINT, on_int)
    signal.signal(signal.SIGTERM, on_term)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, on_term)


def listen_for_stop():
    """The app sends "stop" (stop safely) or "hangup" (at once) on stdin."""
    def read():
        for line in sys.stdin:
            cmd = line.strip().lower()
            if cmd == "stop":
                context.STOP.set()
            elif cmd == "hangup":
                context.HANGUP.set()
                context.STOP.set()
            elif cmd in ("fit", "nofit"):   # (the music won't all fit: see room.py)
                context.ANSWERS.put("fit" if cmd == "fit" else "stop")
    threading.Thread(target=read, daemon=True).start()


def emit_json(ev):
    try:
        sys.stdout.write(json.dumps(ev, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except (OSError, ValueError):
        context.HANGUP.set()


def cmd_sync(s, a, mode=None):
    mode = mode or ("rebuild" if a.rebuild else "art" if getattr(a, "redo_art", False) else "sync")
    p = open_player(s, a.player)
    if mode == "art" and not context.C.ipod:
        fail(f"{context.C.name} isn't an iPod: --redo-art is for the pictures in Apple's menus")
    stop_handlers()
    if getattr(a, "events", False):
        listen_for_stop()
        emit = emit_json
    else:
        emit = run.TextOutput(sys.stdout, details=getattr(a, "details", False),
                              verbose_every=30 if not sys.stdout.isatty() else 10)
    code = run.sync(mode, emit)
    if mode != "preview" and code == 0 and getattr(a, "eject", False):
        ok, msg = system.eject(p.volume)
        emit({"event": "ejected", "ok": ok, "message": msg}) if getattr(a, "events", False) else print(msg)
    sys.exit(code)


def cmd_preview(s, a):
    if a.drive:
        trial_preview(s, a)
    else:
        cmd_sync(s, a, mode="preview")


def trial_preview(s, a):
    """A preview for a drive that isn't set up as a player yet, with a
    preset and (optionally) a skip list file: nothing is written anywhere on
    the drive."""
    vol = find_drive(a.drive)
    if not vol.mountpoint:
        fail(f"{vol.title()} isn't mounted (open it in Dolphin first).")
    prof = profiles.load(vol.mountpoint) or profiles.new_profile(vol.label or "Player", a.preset or "custom")
    if a.preset and a.preset not in profiles.PRESETS:
        fail("presets: " + ", ".join(profiles.PRESETS))
    if a.preset:
        prof = dataclasses.replace(profiles.new_profile(prof.name, a.preset), id=prof.id)
    engine.configure(prof, vol.mountpoint, library.open_library(s), settings_mod.jellyfin(),
                     s.job_count())
    if a.skip_list:
        with open(os.path.expanduser(a.skip_list), encoding="utf-8-sig") as f:
            context.C.skip_override = skiplist.parse_patterns(f.read())
    stop_handlers()
    emit = emit_json if a.events else run.TextOutput(sys.stdout, details=a.details)
    sys.exit(run.sync("preview", emit))


def _events_or_fail(a, msg):
    """An error, as a JSON line for the app (--events) or on stderr."""
    if getattr(a, "events", False):
        print(json.dumps({"event": "error", "message": msg}), flush=True)
        sys.exit(2)
    fail(msg)


def _open_ipod(s, a):
    """The plugged-in iPod (Apple's firmware), configured and locked (not
    while it's syncing)."""
    if a.player and devices.find(a.player, s.players) is None:
        kp = s.players.get(a.player) or next((v for v in s.players.values()
                                              if v.name.casefold() == a.player.casefold()), None)
        if kp:
            _events_or_fail(a, f"{kp.name} isn't plugged in.")
    p = open_player(s, a.player)   # (other problems: on stderr, which the app shows)
    if not p.profile.ipod:
        _events_or_fail(a, f"{p.profile.name} isn't set up as an iPod with Apple's firmware.")
    if not context.C.lock.acquire():
        _events_or_fail(a, f"{p.profile.name} is syncing; try again once the sync has finished.")
    return p


def cmd_ipod_check(s, a):
    _open_ipod(s, a)
    from . import ipodsync

    def progress(n, total):
        if a.events:
            print(json.dumps({"event": "progress", "done": n, "total": total}), flush=True)
        elif n % 2000 == 0:
            print(f"  reading the pictures: {n:,} of {total:,}", flush=True)

    if not a.events and not a.no_pictures:
        print("Checking (reading every picture takes about a minute) …", flush=True)
    rows, advice = ipodsync.check(pictures=not a.no_pictures, progress=progress)
    if a.events:
        print(json.dumps({"event": "result", "rows": [{"label": lb, "value": v, "problem": bad}
                                                      for lb, v, bad in rows], "advice": advice}), flush=True)
        return
    for label, value, problem in rows:
        print(f"{'!' if problem else ' '} {label:<20} {value}")
    problems = sum(1 for _label, _value, problem in rows if problem)
    found = f"{problems} problem(s) found (marked !)." if problems else "No problems found."
    print("\n" + "\n".join([found, *advice, "Nothing was changed."]))


def _backup_line(info):
    when = time.strftime("%a %d %b %Y %H:%M", time.localtime(info["time"]))
    return (f"{info['name']}   {when} · {info.get('music', 0):,} track(s), {info.get('episodes', 0):,} "
            f"episode(s)")


def cmd_ipod_restore(s, a):
    from . import backups
    if not a.backup:
        kp = devices.find(a.player, s.players) if a.player else None
        pid = kp.profile.id if kp else next((k for k, v in s.players.items()
                                             if a.player.casefold() in (k.casefold(), v.name.casefold())), None)
        if pid is None:
            fail(f"there's no player called {a.player}.")
        have = backups.list_backups(pid)
        if not have:
            print("No back-ups of this iPod's database yet (one is made at the start of each sync).")
            return
        print("Back-ups of the iPod's database on this computer (newest first):\n")
        for info in have:
            print("  " + _backup_line(info))
        print("\nRestore one with: music-sync ipod-restore PLAYER \"NAME\"")
        return
    p = _open_ipod(s, a)
    if not a.yes and not a.events:
        print("Restoring puts that copy of the database back on the iPod. Plays, ratings and the On-The-Go "
              "playlist made on the iPod since its last sync are lost. The next sync puts back what's "
              "changed since and makes the cover art again.")
        if input("Restore it? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing was changed.")
            return
    try:
        info = backups.restore(p.profile.id, a.backup, p.volume.mountpoint)
    except (backups.BackupError, OSError) as e:
        _events_or_fail(a, str(e))
    msg = (f"Restored the iPod's database from {time.strftime('%a %d %b %H:%M', time.localtime(info['time']))} "
           f"({info.get('music', 0):,} tracks). Sync it now: that puts back what's changed since and makes "
           "the cover art again.")
    print(json.dumps({"event": "result", "message": msg}) if a.events else msg, flush=True)


# ------------------------------------------------------------------ RockWheel

def _rw_status_text(st):
    on = {"rockwheel": f"RockWheel {st['version'] or '?'}" + (" (your own build)" if st["custom"] else ""),
          "rockbox": f"Rockbox {st['version'] or ''}".rstrip(),
          "apple": "Apple's firmware (no .rockbox folder)"}[st["state"]]
    lines = [f"On it:      {on}"]
    if not st["supported"]:
        lines.append(f"            {st['why']}")
    if st["unfinished"]:
        lines.append(f"Unfinished: an install of {st['unfinished']['to']} didn't finish: "
                     "`music-sync rockwheel install` finishes it")
    if st["latest"]:
        lines.append(f"Latest:     RockWheel {st['latest']}" + (" (newer)" if st["newer"] else ""))
    else:
        lines.append("Latest:     unknown (GitHub couldn't be reached)")
    return "\n".join(lines)


def cmd_rockwheel(s, a):
    from . import paths
    from .rockwheel import RockWheelError, jobs, release, source
    p = _open_ipod(s, a)
    vol, events = p.volume, a.events
    cache = paths.cache_dir()

    def emit(ev):
        if events:
            emit_json(ev)
        elif ev["event"] in ("phase", "password"):
            print(ev["text"] + ("" if ev["event"] == "password" else " …"), flush=True)
        elif ev["event"] == "progress" and ev.get("total"):
            step = max(1, ev["total"] // 10)
            if ev["done"] // step != emit.last.get(ev["phase"], -1):
                emit.last[ev["phase"]] = ev["done"] // step
                print(f"  {ev['phase']}: {100 * ev['done'] // ev['total']}%", flush=True)
    emit.last = {}

    try:
        latest = release.latest(cache)
        st = jobs.status(vol.mountpoint, latest=latest)
        if a.action == "status":
            if events:
                emit_json({"event": "result", "status": st})
            else:
                print(_rw_status_text(st))
            return
        stop_handlers()
        if events:
            listen_for_stop()
        if a.action == "uninstall":
            if not (a.yes or events or a.dry_run):
                print("This takes RockWheel's bootloader off, so the iPod starts Apple's firmware"
                      + (", and deletes the .rockbox folder." if a.delete_files else "."))
                if input("Go ahead? [y/N] ").strip().lower() not in ("y", "yes"):
                    print("Nothing was changed.")
                    return
            out = jobs.uninstall(vol, delete_files=a.delete_files, emit=emit, dry_run=a.dry_run,
                                 eject=not a.no_eject)
        else:
            if a.file:
                files = source.from_path(os.path.expanduser(a.file))
            else:
                tag = a.tag or (latest.tag if latest else None)
                if not tag:
                    raise RockWheelError("download", "Couldn't find RockWheel's latest release (is the computer "
                                                     "online?). Nothing was changed.")
                emit({"event": "phase", "phase": "download", "text": f"Getting RockWheel {tag}"})
                files = release.download(tag, cache, progress=lambda name, n: emit(
                    {"event": "progress", "phase": "download", "done": n, "total": 0, "file": name}))
            if files.bootloader is None and st["state"] != "rockwheel":
                if not latest:
                    raise RockWheelError("download", "This iPod needs RockWheel's bootloader, from RockWheel's "
                                                     "latest release, and GitHub couldn't be reached. Nothing was "
                                                     "changed.")
                files = dataclasses.replace(files, bootloader=release.bootloader(latest.tag, cache))
            out = jobs.install(vol, files, games=a.games, stop=context.STOP, emit=emit, dry_run=a.dry_run,
                               eject=not a.no_eject)
    except RockWheelError as e:
        _events_or_fail(a, str(e))
    if events:
        emit_json({"event": "result", **out})
    else:
        print(out["message"])


def cmd_playlist_test(s, a):
    open_player(s, a.player)
    try:
        made, entries = engine.playlist_test()
    except engine.SyncError as e:
        fail(str(e))
    print("Wrote these test playlists to the player:\n")
    for m in made:
        print("  " + m)
    print("\nEach one contains:")
    for i, e in enumerate(entries, 1):
        print(f"  {i}. {e}")
    print("\nEject the player, open each test playlist on it, and note which ones play. "
          "The next sync removes them.")


def cmd_eject(s, a):
    p = pick_player(s, a.player)
    ok, msg = system.eject(p.volume)
    print(msg)
    sys.exit(0 if ok else 1)


def cmd_source(s, a):
    if a.local:
        s.source, s.local_path = "local", os.path.abspath(os.path.expanduser(a.local))
    elif a.nas:
        share = a.nas.replace("\\", "/").removeprefix("smb:").strip("/")
        host, _, rest = share.partition("/")
        name, _, folder = rest.partition("/")
        if not host or not name:
            fail("give the share as //HOST/SHARE (or //HOST/SHARE/FOLDER)")
        s.source, s.nas_host, s.nas_share, s.nas_folder = "nas", host, name, folder
        s.nas_user = a.user if a.user is not None else s.nas_user
        ask = getpass.getpass if sys.stdin.isatty() else input
        password = ask(f"NAS password for {s.nas_user or 'guest'}@{host} (Enter to keep the saved one): ")
        if password:
            settings_mod.set_nas_password(password)
    else:
        print(f"Music source: {s.source_text()}")
        return
    settings_mod.save(s)
    lib = library.open_library(s)
    try:
        lib.check()
        print(f"Music source: {s.source_text()} (connected)")
    except library.LibraryError as e:
        print(f"Music source: {s.source_text()}, but: {e}")
    finally:
        lib.close()


def cmd_jellyfin(s, a):
    local, remote, user, has_key = settings_mod.jellyfin_fields()
    if a.forget:
        settings_mod.set_jellyfin("", "", "", "")
        print("Forgot Jellyfin.")
        return
    if a.local is not None or a.remote is not None or a.user is not None:
        local = a.local if a.local is not None else local
        remote = a.remote if a.remote is not None else remote
        user = a.user if a.user is not None else user
        if not (local or remote) or not user:
            fail("Jellyfin needs a local or a remote address, and a user.")
        key = getpass.getpass("Jellyfin API key (Enter to keep the saved one): ") if has_key \
            else getpass.getpass("Jellyfin API key: ")
        if not key:
            cfg = settings_mod.jellyfin()
            key = cfg["api_key"] if cfg else ""
        if not key:
            fail("an API key is needed (Jellyfin: Dashboard → API Keys).")
        settings_mod.set_jellyfin(local, remote, user, key)
        print("Saved.")
    cfg = settings_mod.jellyfin()
    if not cfg:
        print("Jellyfin isn't set up.")
        return
    print(f"Jellyfin: {' or '.join(cfg['urls'])} as {cfg['user']}")
    if a.test or a.local is not None or a.remote is not None:
        _ok, msg = jf.test(cfg)
        print(msg)


def cmd_skip(s, a):
    """Show a skip list, or paste patterns into it."""
    mountpoint = prof = None
    if a.player or not a.all_players or devices.find_players(s.players):
        p = pick_player(s, a.player)
        prof = ready(p)
        mountpoint = p.volume.mountpoint
    if a.all_players:
        if mountpoint:
            skiplist.sync_all_players(mountpoint)
        plist, where = skiplist.all_list(), "all players"
    else:
        plist, where = skiplist.own_list(mountpoint, prof.name), prof.name
    if not a.paste:
        print(f"Skip list for {where} ({plist.path}):")
        for pat in plist.patterns:
            print("  " + pat)
        return
    if a.paste == "-":
        if sys.stdin.isatty():
            print("Paste the skip list, then press Ctrl+D:", file=sys.stderr)
        text = sys.stdin.read()
    else:
        with open(os.path.expanduser(a.paste), encoding="utf-8-sig") as f:
            text = f.read()
    added = skiplist.import_text(plist, text, a.replace)
    if a.all_players and mountpoint:
        skiplist.sync_all_players(mountpoint)   # (otherwise each player gets it at its next sync)
    print(f"{'Replaced the list with' if a.replace else 'Added'} {added} new pattern(s) for {where} "
          f"({len(plist.patterns)} in all).")


def cmd_podcasts(s, a):
    if a.what == "search":
        try:
            found = podcasts.search(" ".join(a.args))
        except podcasts.PodcastError as e:
            fail(f"couldn't search the podcast directory ({e})")
        for show in found:
            print(f"{show['title']}  ·  {show['author']}  ({show['episodes']} episodes)\n    {show['feed']}")
        if not found:
            print("No shows found.")
        return
    if a.what == "episodes":
        if not a.args:
            fail("give the show's feed address")
        try:
            show = podcasts.fetch_feed(a.args[0])
        except podcasts.PodcastError as e:
            fail(f"couldn't read the feed ({e})")
        played = podcasts.load_played()
        print(show.title)
        for ep in show.episodes:
            day = time.strftime("%Y-%m-%d", time.localtime(ep.date)) if ep.date else "undated   "
            print(f"  {ep.key}  {day}  {'played  ' if ep.key in played else '        '}{ep.title}")
        return
    if a.what in ("played", "unplayed"):
        if not a.args:
            fail("give the episode key(s) (see `music-sync podcasts episodes FEED`)")
        podcasts.mark_played(a.args, played=a.what == "played")
        print(f"Marked {len(a.args)} episode(s) {a.what}; players catch up at their next sync.")
        return
    p = pick_player(s, a.player)
    prof = ready(p)
    if a.what == "list":
        if not prof.podcasts:
            print(f"{prof.name} has no podcasts.")
        for sub in prof.podcasts:
            print(f"{sub.get('title') or sub['feed']}  ({podcasts.describe(sub)})\n    {sub['feed']}")
        state = podcasts.load_state(p.volume.mountpoint)
        if state["episodes"]:
            print(f"\nOn the player ({len(state['episodes'])} episode(s)):")
            for e in sorted(state["episodes"].values(), key=lambda e: (e.get("show", ""), -e.get("date", 0))):
                print(f"  {e.get('show', '')}: {e.get('title', '')}")
        return
    if not a.args:
        fail("give the show's feed address")
    feed = a.args[0]
    if a.what == "add":
        try:
            show = podcasts.fetch_feed(feed)
        except podcasts.PodcastError as e:
            fail(f"couldn't read the feed ({e})")
        podcasts.subscribe(prof, feed, show.title, a.keep, show.image, a.latest_only)
        sub = next(sub for sub in prof.podcasts if sub.get("feed") == feed)
        msg = f"{show.title} on {prof.name}: {podcasts.describe(sub).lower()}."
    else:
        if not any(sub.get("feed") == feed for sub in prof.podcasts):
            fail(f"{prof.name} isn't subscribed to {feed}")
        podcasts.unsubscribe(prof, feed)
        msg = f"Took that show off {prof.name}: its episodes leave at the next sync."
    profiles.save(p.volume.mountpoint, prof)
    settings_mod.remember_player(s, prof, p.volume)
    print(msg)


def cmd_export_settings(s, a):
    dest = a.file if a.file.endswith(transfer.SUFFIX) else a.file + transfer.SUFFIX
    try:
        dest, what = transfer.export(os.path.abspath(os.path.expanduser(dest)))
    except transfer.TransferError as e:
        fail(str(e))
    print(f"Saved {dest} ({what}).\nIt holds your Jellyfin API key and NAS password: keep it private.")


def cmd_import_settings(s, a):
    path = os.path.abspath(os.path.expanduser(a.file))
    try:
        what = transfer.inspect(path)
        if not a.yes:
            answer = input(f"Replace this computer's Music Sync settings with {what}? [y/N] ")
            if answer.strip().lower() not in ("y", "yes"):
                return
        transfer.import_(path)
    except transfer.TransferError as e:
        fail(str(e))
    print(f"Imported: {what}. (If the app is open, quit it and start it again.)")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="music-sync", description="Sync your music library to your players.",
                                 epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("players").set_defaults(fn=cmd_players)
    sub.add_parser("devices").set_defaults(fn=cmd_devices)
    x = sub.add_parser("add")
    x.add_argument("drive", help="device, label or mount point (see `music-sync devices`)")
    x.add_argument("name")
    x.add_argument("--preset", help="custom, " + ", ".join(k for k in profiles.PRESETS if k != "custom"))
    x.add_argument("--set", action="append", metavar="OPTION=VALUE")
    x.set_defaults(fn=cmd_add)
    x = sub.add_parser("show")
    x.add_argument("player", nargs="?")
    x.set_defaults(fn=cmd_show)
    x = sub.add_parser("set")
    x.add_argument("player")
    x.add_argument("pairs", nargs="+", metavar="OPTION=VALUE")
    x.set_defaults(fn=cmd_set)
    x = sub.add_parser("sync")
    x.add_argument("player", nargs="?")
    y = x.add_mutually_exclusive_group()
    y.add_argument("--rebuild", action="store_true", help="write everything again")
    y.add_argument("--redo-art", action="store_true",
                   help="iPod: make every track's picture in Apple's menus again (the music stays as it is)")
    x.add_argument("--eject", action="store_true", help="eject the player when it finishes")
    x.add_argument("--events", action="store_true", help="report as JSON lines (for the app)")
    x.set_defaults(fn=cmd_sync)
    x = sub.add_parser("preview")
    x.add_argument("player", nargs="?")
    x.add_argument("--details", action="store_true", help="list every file")
    x.add_argument("--drive", help="preview a drive that isn't set up yet (changes nothing on it)")
    x.add_argument("--preset", help="with --drive: the preset to try")
    x.add_argument("--skip-list", metavar="FILE", help="with --drive: a skip list file to try")
    x.add_argument("--events", action="store_true")
    x.set_defaults(fn=cmd_preview)
    for name, fn in (("playlist-test", cmd_playlist_test), ("eject", cmd_eject)):
        x = sub.add_parser(name)
        x.add_argument("player", nargs="?")
        x.set_defaults(fn=fn)
    x = sub.add_parser("rockwheel", help="RockWheel on an iPod Video: status, install or update, uninstall")
    x.add_argument("action", choices=("status", "install", "uninstall"))
    x.add_argument("player", nargs="?")
    y = x.add_mutually_exclusive_group()
    y.add_argument("--file", metavar="PATH", help="install: your own build (a rockbox.zip, or a folder with one)")
    y.add_argument("--tag", help="install: this release (like v2.2.1) instead of the latest")
    x.add_argument("--games", choices=("keep", "add", "remove"), default="keep",
                   help="install: the extra games (keep: as they are)")
    x.add_argument("--delete-files", action="store_true", help="uninstall: delete the .rockbox folder too")
    x.add_argument("--dry-run", action="store_true", help="say what it would do; change nothing")
    x.add_argument("--no-eject", action="store_true", help="don't eject the iPod at the end")
    x.add_argument("--yes", action="store_true", help="uninstall: don't ask first")
    x.add_argument("--events", action="store_true", help="report as JSON lines (for the app)")
    x.set_defaults(fn=cmd_rockwheel)
    x = sub.add_parser("ipod-check", help="check an iPod: database, files and cover art (changes nothing)")
    x.add_argument("player", nargs="?")
    x.add_argument("--no-pictures", action="store_true", help="don't read every picture (quicker)")
    x.add_argument("--events", action="store_true", help="report as JSON lines (for the app)")
    x.set_defaults(fn=cmd_ipod_check)
    x = sub.add_parser("ipod-restore", help="list an iPod's database back-ups, or restore one")
    x.add_argument("player")
    x.add_argument("backup", nargs="?", help="the back-up's name, as listed")
    x.add_argument("--yes", action="store_true", help="don't ask first")
    x.add_argument("--events", action="store_true", help="report as JSON lines (for the app)")
    x.set_defaults(fn=cmd_ipod_restore)
    x = sub.add_parser("source")
    g = x.add_mutually_exclusive_group()
    g.add_argument("--nas", metavar="//HOST/SHARE")
    g.add_argument("--local", metavar="DIR")
    x.add_argument("--user")
    x.set_defaults(fn=cmd_source)
    x = sub.add_parser("jellyfin")
    x.add_argument("--local", metavar="URL", help="address on the home network")
    x.add_argument("--remote", metavar="URL", help="address from anywhere")
    x.add_argument("--user")
    x.add_argument("--test", action="store_true")
    x.add_argument("--forget", action="store_true")
    x.set_defaults(fn=cmd_jellyfin)
    x = sub.add_parser("skip")
    x.add_argument("player", nargs="?")
    x.add_argument("--paste", metavar="FILE", help="add the patterns from a file (- to paste them in)")
    x.add_argument("--all-players", action="store_true", help="the list every player leaves out")
    x.add_argument("--replace", action="store_true", help="replace the list instead of adding to it")
    x.set_defaults(fn=cmd_skip)
    x = sub.add_parser("podcasts", help="podcasts: search, subscribe a player, mark episodes played")
    x.add_argument("what", choices=("list", "search", "add", "remove", "episodes", "played", "unplayed"))
    x.add_argument("args", nargs="*", help="search words, a feed address, or episode keys")
    x.add_argument("--player", help="which player (list, add, remove)")
    x.add_argument("--keep", type=int, help="add: how many of its newest episodes to start with "
                                            "(with --latest-only: to keep)")
    y = x.add_mutually_exclusive_group()
    y.add_argument("--latest-only", dest="latest_only", action="store_true", default=None,
                   help="add: only keep the show's latest episodes")
    y.add_argument("--all-new", dest="latest_only", action="store_false",
                   help="add: every new episode (the usual), each leaving once played or not started in 30 days")
    x.set_defaults(fn=cmd_podcasts)
    x = sub.add_parser("export-settings", help="save this computer's settings to a file, to import elsewhere")
    x.add_argument("file")
    x.set_defaults(fn=cmd_export_settings)
    x = sub.add_parser("import-settings", help="replace this computer's settings with an exported file")
    x.add_argument("file")
    x.add_argument("--yes", action="store_true", help="don't ask first")
    x.set_defaults(fn=cmd_import_settings)
    a = ap.parse_args(argv)
    a.fn(settings_mod.load(), a)
