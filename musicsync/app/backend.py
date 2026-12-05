# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The app's back end: everything the QML screens show and do. Syncs and
previews run as their own processes (`python -m musicsync sync … --events`),
so a failing sync can't take the app down and two players can sync at once."""

import dataclasses
import html
import json
import os
import subprocess
import sys
import threading
import time

from PySide6.QtCore import (Property, QAbstractListModel, QByteArray, QFileSystemWatcher, QModelIndex,
                            QObject, QProcess, QProcessEnvironment, QSocketNotifier, Qt, QTimer, QUrl,
                            Signal, Slot)

from .. import (__version__, backups, devices, engine, gpod, jellyfin as jf, library as library_mod, media,
                paths, podcasts, profile as profiles, settings as settings_mod, skiplist, suggest, system, transfer)
from ..run import done_around, fmt_time
from ..runner import human

PACKAGE_PARENT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _gb(n):
    return human(n) if n else ""


def _background(work):
    """Run something slow (the network, a big library) off the window's thread."""
    threading.Thread(target=work, daemon=True).start()


def _saved_dict(path):
    """A small JSON record the app keeps ({} if it's missing or damaged)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


class SyncProcess:
    """One running sync or preview of one player."""

    def __init__(self, backend, pid, mode, eject_after=False):
        self.backend, self.pid, self.mode, self.eject_after = backend, pid, mode, eject_after
        self.state = {"mode": mode, "phase": "starting", "progress": None, "plan": None, "summary": None,
                      "preview": None, "error": None, "log": [], "stage": None, "scanned": 0, "podcast": None,
                      "wontfit": None, "started": time.time()}
        self.buf = b""
        self.proc = QProcess()
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONPATH", PACKAGE_PARENT + os.pathsep + env.value("PYTHONPATH", ""))
        env.insert("PYTHONUNBUFFERED", "1")
        self.proc.setProcessEnvironment(env)
        self.proc.readyReadStandardOutput.connect(self.read)
        self.proc.finished.connect(self.done)
        self.proc.errorOccurred.connect(self.failed)
        args = ["-m", "musicsync", "preview" if mode == "preview" else "sync", pid, "--events"]
        if mode == "rebuild":
            args.append("--rebuild")
        elif mode == "art":
            args.append("--redo-art")
        self.proc.start(sys.executable, args)

    def stop(self):
        if self.proc.state() != QProcess.NotRunning:
            self.proc.write(b"stop\n")
            self.state["phase"] = "stopping"
            self.backend.changed(self.pid)

    def hangup(self):
        if self.proc.state() != QProcess.NotRunning:
            self.proc.write(b"hangup\n")

    def failed(self, error):
        """The sync's own process couldn't be started at all (which Qt
        doesn't report as it finishing): say so, rather than wait for ever."""
        if error == QProcess.ProcessError.FailedToStart:
            self.state["error"] = "Couldn't start the sync (its program didn't run)."
            self.done(1, None)

    def read(self):
        self.buf += bytes(self.proc.readAllStandardOutput())
        *lines, self.buf = self.buf.split(b"\n")
        for line in lines:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict):   # (anything else isn't one of the sync's events)
                self.handle(ev)
        self.backend.changed(self.pid)

    def handle(self, ev):
        st, kind = self.state, ev.get("event")
        if kind == "phase":
            phase = ev.get("phase")
            if phase and not (st["phase"] == "stopping" and phase == "syncing"):
                st["phase"] = phase
        elif kind == "scan":
            st["scanned"] = ev.get("tracks", 0)
        elif kind == "error":
            st["error"] = ev.get("message") or "The sync failed."
        elif kind == "plan":
            st["plan"] = ev
            st["log"] += ev.get("notes", [])
        elif kind == "progress":
            st["progress"] = ev
            st["log"] += ev.get("log", [])
            del st["log"][:-50]
        elif kind == "finishing":
            st["stage"] = ev.get("stage")
            if st["progress"] is not None:
                st["progress"]["pending"] = ev.get("pending")
        elif kind == "podcast":
            st["podcast"] = ev
        elif kind == "preview":
            st["preview"] = ev
        elif kind == "wontfit":
            # (the sync waits for answerWontFit)
            st["phase"], st["wontfit"] = "asking", ev
            self.backend.notify(f"{self.backend.player_name(self.pid)} won't all fit",
                                "Open Music Sync to choose: sync what fits, or don't sync.")
        elif kind == "summary":
            st["summary"] = ev
            # The summary has every note; add the ones that came after the plan's
            # (finishing: the cover art, Jellyfin, warnings while saving)
            st["log"] += ev.get("notes", [])[len((st["plan"] or {}).get("notes", [])):]
            del st["log"][:-50]
            st["stage"] = None

    def done(self, code, _status):
        self.read()
        st = self.state
        if st["phase"] not in ("finished", "stopped") and self.mode != "preview":
            st["phase"] = "failed" if st["error"] or code else "finished"
        if self.mode == "preview":
            st["phase"] = "failed" if st["error"] else "previewed"
        self.backend.sync_done(self, code)


class SkipRows(QAbstractListModel):
    """The skip list's rows (artists, and the albums and tracks of the ones
    that are open). Opening or closing one inserts or removes just its rows,
    and skipping updates the rows in place, so the list stays where it is."""

    ROLES = ("key", "level", "label", "sub", "skipState", "everywhere", "expandable", "expanded")

    def __init__(self):
        super().__init__()
        self.rows = []

    def roleNames(self):
        return {Qt.UserRole + i: QByteArray(name.encode()) for i, name in enumerate(self.ROLES)}

    def rowCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        i = role - Qt.UserRole
        return self.rows[index.row()].get(self.ROLES[i]) if 0 <= i < len(self.ROLES) else None

    def reset(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def update(self, rows):
        """Move to the new rows with the smallest change: rows put in or taken
        out in one block (an artist or album opened or closed), and the rest
        refreshed in place."""
        old = self.rows
        if len(rows) == len(old) and [r["key"] for r in rows] == [r["key"] for r in old]:
            self.rows = rows
            if rows:
                self.dataChanged.emit(self.index(0), self.index(len(rows) - 1))
            return
        keys_old = [r["key"] for r in old]
        keys_new = [r["key"] for r in rows]
        start = 0
        while start < min(len(old), len(rows)) and keys_old[start] == keys_new[start]:
            start += 1
        diff = len(rows) - len(old)
        if diff > 0 and keys_new[start + diff:] == keys_old[start:]:
            self.beginInsertRows(QModelIndex(), start, start + diff - 1)
            self.rows = rows
            self.endInsertRows()
        elif diff < 0 and keys_old[start - diff:] == keys_new[start:]:
            self.beginRemoveRows(QModelIndex(), start, start - diff - 1)
            self.rows = rows
            self.endRemoveRows()
        else:
            self.reset(rows)
            return
        if rows:
            self.dataChanged.emit(self.index(0), self.index(len(rows) - 1))


class Backend(QObject):
    playersChanged = Signal()
    syncsChanged = Signal()
    settingsChanged = Signal()
    skipChanged = Signal()
    skipLoading = Signal(bool)
    suggestionsReady = Signal("QVariantList", str)   # (rows, a note: e.g. Jellyfin couldn't be reached)
    _skipReady = Signal()                # (from the thread reading the library)
    _driveEvent = Signal()               # (from the thread watching the system's disk service)
    message = Signal(str, str)          # (kind: positive/warning/error/information, text)
    jellyfinTested = Signal(bool, str)
    nasTested = Signal(bool, str)
    settingsMoved = Signal(bool, str)    # export / import of the settings file: (ok, message)
    ejected = Signal(str, bool, str)
    askToSync = Signal(str, str)         # a player was plugged in that's set to ask first
    drivesChanged = Signal()             # a drive was plugged in, unplugged, mounted or unmounted
    showWindow = Signal()
    notifyRequested = Signal(str, str)   # a Plasma notification (title, text)
    overviewChanged = Signal()
    podcastSearchDone = Signal("QVariantList", str)          # (shows found, error)
    podcastEpisodesDone = Signal(str, "QVariantList", str)   # (feed, episodes, error)
    podcastChanged = Signal(str, bool, str)                  # (player id, ok, message)
    _podcastFetched = Signal(str, str, str, str, int, str)   # (from the thread reading a feed)
    ipodChecked = Signal(str, "QVariantMap")         # (player id, {"rows", "advice", "error"})
    ipodCheckProgress = Signal(str, int, int)        # (player id, pictures read, of)
    ipodRestored = Signal(str, bool, str)            # (player id, ok, message)
    rockwheelStatusReady = Signal(str, "QVariantMap")   # (player id, what's on it, or {"error"})
    rockwheelProgress = Signal(str, "QVariantMap")      # (player id, an event: phase, password or progress)
    rockwheelDone = Signal(str, bool, str)              # (player id, ok, message)

    def __init__(self):
        super().__init__()
        self.s = settings_mod.load()
        system.migrate_autostart()
        if not self.s.set_up:
            # First run: start at login (in the tray), as the app is meant to;
            # it can be turned off in Settings
            try:
                system.set_autostart(True)
            except (OSError, system.Unsupported):
                pass
            self.s.set_up = True
            settings_mod.save(self.s)
        self._players = []
        self._syncs = {}       # pid -> SyncProcess (running or last)
        self._ipod_tools = set()   # iPods being checked, restored or given RockWheel (by player id)
        self._rw_procs = {}        # a RockWheel job's process, by player id (to send it "stop")
        self._seen = None      # player ids connected at the last refresh
        self._skip = None      # (pid, SkipModel)
        self._skip_model = SkipRows()
        self._suggest_meta = None   # Jellyfin's details for the open skip list's suggestions
        self._overview = self._load_overview()
        self._overview_busy = False
        self._expanded = set()
        self._filter = ""
        self._settings_view = None
        self._syncs_view = {}
        self._skip_limit = 0
        self._drives = None
        self._awaiting = set()   # players plugged in, waiting to be mounted
        self._in_refresh = self._again = False
        self.refreshSoon.connect(self.refresh)
        self._skipReady.connect(lambda: self.rebuild_rows(reset=True))
        self._podcastFetched.connect(self._subscribe_now)
        # Players are noticed as they're plugged in, mounted, unmounted or
        # unplugged (no polling); a slow timer is only a safety net.
        self._pending = QTimer(self)
        self._pending.setSingleShot(True)
        self._pending.setInterval(400)    # (a drive's events come in a burst)
        self._pending.timeout.connect(self.refresh)
        self._watch_devices()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(60_000)
        self.refresh()
        QTimer.singleShot(500, self.refreshOverview)
        self.daily = QTimer(self)
        self.daily.timeout.connect(self.daily_check)
        self._window_shown = False
        self.daily.start(60 * 1000)   # (checks every minute whether it's time)

    # ------------------------------------------------------------------ overview (the front page)

    def _watch_devices(self):
        # The system's disk service says when drives come, go, mount or unmount
        self._driveEvent.connect(self._pending.start)
        if system.watch_drives(self._driveEvent.emit):
            return
        # (without it: watch the device folders and the mount table instead)
        self._dir_watch = QFileSystemWatcher(system.device_watch_dirs(), self)
        self._dir_watch.directoryChanged.connect(lambda _path: self._pending.start())
        self._mounts_file = None
        table = system.mount_table()
        if table:
            try:
                self._mounts_file = open(table)   # (kept open: changes to it are the signal)
                self._mounts_file.read()
                self._mount_notifier = QSocketNotifier(self._mounts_file.fileno(), QSocketNotifier.Exception, self)
                self._mount_notifier.activated.connect(self._mounts_changed)
            except OSError:
                self._mounts_file = None

    def _mounts_changed(self, *_):
        try:
            self._mounts_file.seek(0)
            self._mounts_file.read()     # (re-arms the notification)
        except (OSError, ValueError):
            pass
        self._pending.start()

    def _overview_path(self):
        return os.path.join(paths.cache_dir(), "overview.json")

    def _load_overview(self):
        return _saved_dict(self._overview_path())

    @Property("QVariantMap", notify=overviewChanged)
    def overview(self):
        return dict(self._overview, busy=self._overview_busy)

    @Slot()
    def refreshOverview(self):
        """Count the library and ask Jellyfin for its favourites and playlists
        (in the background; the last figures show meanwhile)."""
        if self._overview_busy:
            return
        self._overview_busy = True
        self.overviewChanged.emit()
        lib, source_text, nas = library_mod.open_library(self.s), self.s.source_text(), self.s.source == "nas"

        def work():
            try:
                gather()
            except Exception:  # noqa: BLE001 — the overview keeps its last figures; never stuck "checking"
                engine.log_error("the overview")
            finally:
                lib.close()
                self._overview_busy = False
                self.overviewChanged.emit()
                self.refresh_soon()

        def gather():
            out = {"source": source_text, "nas": nas, "time": time.time()}
            tracks = size = lossless = 0
            artists, albums = set(), set()
            library = []
            try:
                lib.check()
                for root, dirs, files in lib.walk():
                    dirs[:] = [d for d in dirs if not d.startswith(".")]
                    found = False
                    for name in files:
                        ext = os.path.splitext(name)[1].lower()
                        if name.startswith(".") or ext not in media.AUDIO_EXT:
                            continue
                        found = True
                        tracks += 1
                        path = lib.join(root, name)
                        library.append(lib.rel(path))
                        lossless += ext in media.LOSSLESS
                        try:
                            size += lib.size(path)
                        except OSError:
                            pass
                    rel = lib.rel(root) if root != lib.root else ""
                    if found and rel:
                        parts = rel.split("/")
                        artists.add(parts[0])
                        if len(parts) >= 2:
                            albums.add(rel)
                out.update(tracks=tracks, artists=len(artists), albums=len(albums), size=size,
                           sizeText=human(size), lossless=lossless, libraryError="")
            except OSError as e:
                if self._overview.get("tracks"):   # (the last figures stay on show)
                    out.update({k: self._overview.get(k) for k in
                                ("tracks", "artists", "albums", "size", "sizeText", "lossless")})
                out["libraryError"] = str(e)
            finally:
                lib.close()
            cfg = settings_mod.jellyfin()
            if cfg:
                try:
                    c = jf.connect(cfg)
                    uid = jf.user_id(c)
                    out.update(jellyfin=True, jfWhere=c["url"], jfUser=cfg["user"],
                               favourites=jf.count(c, uid, IncludeItemTypes="Audio", Recursive="true",
                                                   Filters="IsFavorite"),
                               playlists=jf.count(c, uid, IncludeItemTypes="Playlist", Recursive="true"),
                               jfTracks=jf.count(c, uid, IncludeItemTypes="Audio", Recursive="true"),
                               jfError="")
                except (OSError, ValueError, jf.JellyfinError, KeyError) as e:
                    out.update(jellyfin=True, jfError=str(getattr(e, "reason", None) or e))
            else:
                out.update(jellyfin=False)
            # New music since each player's last sync on this computer
            fresh = {}
            if library and not out.get("libraryError") and self.s.new_music_hours:
                for pid, kp in list(self.s.players.items()):
                    new = engine.new_since_sync(library, pid)
                    if new is not None:
                        fresh[pid] = {"name": kp.name, "tracks": len(new),
                                      "albums": len({r.rsplit("/", 1)[0] for r in new if "/" in r}),
                                      "summary": engine.describe_new(new),
                                      "albums_list": engine.new_albums(new)}
                out["newMusic"] = fresh
                self.notify_new_music(fresh)
            else:
                out["newMusic"] = self._overview.get("newMusic", {})
            self._overview = out
            try:
                system.write_atomic(self._overview_path(), json.dumps(out).encode())
            except OSError:
                pass
        _background(work)

    def notify_new_music(self, fresh):
        """One notification listing every player with new music since its
        last sync, e.g. "Echo Nano: 1 album (12 tracks) · iPod: 2 albums
        (25 tracks)". Sent when any player's count goes up, so the same news
        isn't repeated every day."""
        path = os.path.join(paths.cache_dir(), "new-music-told.json")
        told = _saved_dict(path)
        grew = any(info["tracks"] > told.get(pid, 0) for pid, info in fresh.items())
        if grew:
            self.notify("New music since your last sync", self.new_music_text(fresh))
        told = {pid: info["tracks"] for pid, info in fresh.items()}
        try:
            system.write_atomic(path, json.dumps(told).encode())
        except OSError:
            pass

    @staticmethod
    def new_music_text(fresh, most=4, markup=None):
        """The notification's text: each player's name, then its new albums
        one per line ("Sabrina Carpenter – Short n' Sweet · 12 tracks").
        Outside a Flatpak the names are in bold. In a Flatpak, notifications go
        through the desktop's notification portal, which shows plain text only:
        there it's plain lines, so no tags show up as text."""
        if markup is None:
            markup = not system.SANDBOXED
        esc = (lambda t: html.escape(t, quote=False)) if markup else (lambda t: t)
        blocks = []
        for info in sorted(fresh.values(), key=lambda info: info["name"].lower()):
            if not info["tracks"]:
                continue
            lines = [f"<b>{esc(info['name'])}</b>" if markup else info["name"]]
            albums = info.get("albums_list") or []
            for artist, album, n in albums[:most]:
                what = f"{artist} – {album}" if artist and album else (artist or "Loose tracks")
                lines.append(f"• {esc(what)} · {n} track{'s' if n != 1 else ''}")
            rest = albums[most:]
            if rest:
                t = sum(n for *_, n in rest)
                lines.append(f"• and {len(rest)} more album{'s' if len(rest) != 1 else ''} · {t:,} tracks")
            blocks.append(("<br>" if markup else "\n").join(lines))
        return ("<br><br>" if markup else "\n\n").join(blocks)

    @Slot(bool)
    def setWindowShown(self, shown):
        self._window_shown = shown
        if shown:
            self.daily_check()

    def daily_check(self):
        """While the window is on screen, every 10 minutes; while Music Sync
        is only in the tray, as often as the "Check for new music" setting
        says (never, if that's Never)."""
        if self._window_shown:
            every = 10 * 60
        elif self.s.new_music_hours:
            every = self.s.new_music_hours * 3600
        else:
            return
        if time.time() - (self._overview.get("time") or 0) >= every:
            self.refreshOverview()

    # ------------------------------------------------------------------ players

    @Property("QVariantList", notify=playersChanged)
    def players(self):
        return self._players

    @Slot()
    def refresh(self):
        """Bring the players list up to date. (Starting a sync refreshes too:
        a refresh asked for during one runs straight after it, not inside it.)"""
        if self._in_refresh:
            self._again = True
            return
        self._in_refresh = True
        try:
            self._refresh()
        finally:
            self._in_refresh = False
        if self._again:
            self._again = False
            self.refresh()

    def _refresh(self):
        try:
            vols = system.list_volumes()
            found = {p.profile.id: p for p in devices.find_players(self.s.players, vols)}
        except Exception:  # noqa: BLE001 — a bad drive shouldn't stop the app
            vols, found = [], {}
        drives = [(v.device, v.mountpoint, v.label) for v in vols]
        if drives != self._drives:
            self._drives = drives
            self.drivesChanged.emit()
        rows = []
        ids = list(dict.fromkeys(list(found) + list(self.s.players)))
        for pid in ids:
            p = found.get(pid)
            kp = self.s.players.get(pid)
            prof = p.profile if p else None
            mount = p.volume.mountpoint if p else ""
            total, used, free = system.space(mount) if mount else (0, 0, 0)
            info = engine.load_last_sync(mount or None, pid)
            sync = self._syncs.get(pid)
            fresh = (self._overview.get("newMusic") or {}).get(pid) or {}
            rows.append({
                "id": pid, "name": prof.name if prof else kp.name,
                "ipod": bool(prof.ipod if prof else kp.ipod),
                "connected": p is not None, "mounted": bool(mount), "mountpoint": mount,
                "device": p.volume.device if p else "", "drive": p.volume.title() if p else "",
                "known": kp is not None,
                "total": total, "used": used, "free": free,
                "totalText": _gb(total), "usedText": _gb(used), "freeText": _gb(free),
                "lastSync": engine.last_sync_text(info),
                "counts": (info or {}).get("counts") or {},
                "countsWhen": engine.when(info["time"]) if info and info.get("counts") else "",
                "busy": bool(sync and sync.proc.state() != QProcess.NotRunning),
                "rockbox": bool(mount and profiles.has_rockbox(mount)),
                "rockwheel": (profiles.rockwheel_version(mount) if mount and profiles.has_rockbox(mount) else ""),
                "newTracks": fresh.get("tracks", 0),
                "newSummary": fresh.get("summary", ""),
                "podcasts": len(prof.podcasts or []) if prof else 0,
            })
            if p and kp is None and mount:
                settings_mod.remember_player(self.s, p.profile, p.volume)
        rows.sort(key=lambda r: (not r["connected"], r["name"].lower()))
        if rows != self._players:        # (the screens only redraw when something changed)
            self._players = rows
            self.playersChanged.emit()
        now = {r["id"] for r in rows if r["connected"]}
        new = now - self._seen if self._seen is not None else set()
        self._seen = now
        for pid in new:
            self.plugged_in(found[pid])
        # Players plugged in while unmounted: carry on once they're mounted
        self._awaiting &= now
        for pid in list(self._awaiting):
            if found[pid].volume.mountpoint:
                self._awaiting.discard(pid)
                self._on_plug(found[pid])

    def plugged_in(self, p):
        """A player was just plugged in. Its profile is on the player, so if
        it isn't mounted yet it's mounted in the background (the window never
        waits for it) and the next refresh carries on from there."""
        if not self.s.auto_sync:
            return
        if p.volume.mountpoint:
            self._on_plug(p)
            return
        self._awaiting.add(p.profile.id)

        def work():
            try:
                system.mount(p.volume)
            except OSError:
                pass
            self.refresh_soon()   # (the mount's own event usually gets there first)
        _background(work)

    def _on_plug(self, p):
        """Sync it, ask, or do nothing, as its profile says."""
        prof, pid = p.profile, p.profile.id
        if prof.on_plug == "sync":
            self.start(pid, "sync", eject_after=prof.eject_after)   # (the app shows it at once)
            self.notify(f"Syncing {prof.name}", "Click to see how it's going.")
        elif prof.on_plug == "ask":
            self.askToSync.emit(pid, prof.name)
            self.notify(f"{prof.name} plugged in", "Open Music Sync to sync it.")

    def notify(self, title, text):
        self.notifyRequested.emit(title, text)

    # ------------------------------------------------------------------ syncs

    @Property("QVariantMap", notify=syncsChanged)
    def syncs(self):
        return self._syncs_view

    def _syncs_changed(self):
        self._syncs_view = {pid: sp.state for pid, sp in self._syncs.items()}
        self.syncsChanged.emit()

    def changed(self, pid):
        self._syncs_changed()

    @Slot(str, str)
    def start(self, pid, mode, eject_after=False):
        sp = self._syncs.get(pid)
        if sp and sp.proc.state() != QProcess.NotRunning:
            self.message.emit("information", "It's already syncing.")
            return
        if pid in self._ipod_tools:     # (a check, a restore or RockWheel: never with a sync)
            self.message.emit("information", "The iPod is busy (Check iPod, a restore or RockWheel): sync it "
                                             "once that's finished.")
            return
        self._syncs[pid] = SyncProcess(self, pid, mode, eject_after)
        self._syncs_changed()
        self.refresh()

    @Slot(str)
    def stop(self, pid):
        sp = self._syncs.get(pid)
        if sp:
            sp.stop()

    @Slot(str)
    def dismiss(self, pid):
        sp = self._syncs.get(pid)
        if sp and sp.proc.state() == QProcess.NotRunning:
            del self._syncs[pid]
            self._syncs_changed()

    def player_name(self, pid):
        return next((r["name"] for r in self._players if r["id"] == pid), "The player")

    @Slot(str, bool, bool)
    def answerWontFit(self, pid, fit, remember):
        """The music won't all fit: sync what fits, or don't sync; remember:
        do the same from now on without asking (saved in the player's profile)."""
        sp = self._syncs.get(pid)
        if sp is None or sp.proc.state() == QProcess.NotRunning or sp.state.get("phase") != "asking":
            return
        if remember:
            p = devices.find(pid, self.s.players)
            try:
                prof = devices.ready(p) if p is not None else None
                if prof is not None:
                    prof.when_full = "fit" if fit else "stop"
                    profiles.save(p.volume.mountpoint, prof)
            except (OSError, ValueError) as e:
                self.message.emit("error", f"Couldn't save the choice on the player: {e}")
        sp.proc.write(b"fit\n" if fit else b"nofit\n")
        sp.state["phase"] = "syncing" if fit else "stopping"
        self.changed(pid)

    def sync_done(self, sp, code):
        self._syncs_changed()
        self.refresh()
        if sp.mode == "preview":
            return
        self.refreshOverview()
        st = sp.state
        name = self.player_name(sp.pid)
        sm = st.get("summary") or {}
        if st["phase"] == "finished":
            written = sm.get("written", 0)
            text = f"{written:,} track(s) written" if written else "Nothing new"
            if sm.get("removed"):
                text += f", {sm['removed']:,} removed"
            if sm.get("left"):
                text += f", {sm['left']:,} left for lack of room"
            if sp.eject_after:
                self.eject(sp.pid)
                text += ". Ejecting it now."
            else:
                text += "."
            self.notify(f"{name} is in sync", text)
        elif st["phase"] == "stopped":
            self.notify(f"{name}: sync stopped", sm.get("halted") or "What was written is kept.")
        else:
            self.notify(f"{name}: sync failed", st.get("error") or "See Music Sync for details.")

    def quitting(self):
        """The app is closing: running syncs are stopped safely."""
        for sp in self._syncs.values():
            sp.stop()
        for sp in self._syncs.values():
            sp.proc.waitForFinished(120000)

    def _syncing(self):
        return self.anySyncing()

    syncing = Property(bool, _syncing, notify=syncsChanged)
    appVersion = Property(str, lambda self: __version__, constant=True)

    @Slot(result=bool)
    def anySyncing(self):
        return any(sp.proc.state() != QProcess.NotRunning for sp in self._syncs.values())

    # ------------------------------------------------------------------ iPod: Check iPod, back-ups

    def _run_tool(self, args, on_event, started=None):
        """`python -m musicsync ARGS --events` in a process of its own (libgpod
        stays out of the app, as in a sync), calling on_event(ev) for each of
        its events. started(proc), if given, gets the process, whose stdin
        then takes "stop". Returns (exit code, its last error line)."""
        env = dict(os.environ, PYTHONUNBUFFERED="1",
                   PYTHONPATH=PACKAGE_PARENT + os.pathsep + os.environ.get("PYTHONPATH", ""))
        proc = subprocess.Popen([sys.executable, "-m", "musicsync", *args, "--events"],
                                stdin=subprocess.PIPE if started else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                                **system.background_process_kwargs())
        if started:
            started(proc)
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict):
                on_event(ev)
        err = [ln for ln in proc.stderr.read().splitlines() if ln.strip()]
        return proc.wait(), (err[-1].removeprefix("error: ") if err else "")

    def _ipod_free(self, pid):
        """Whether nothing else is using the iPod (a sync, a check, a restore)."""
        sp = self._syncs.get(pid)
        return pid not in self._ipod_tools and not (sp and sp.proc.state() != QProcess.NotRunning)

    @Slot(str)
    def checkIpod(self, pid):
        """Check iPod (read only), reported by ipodChecked."""
        if not self._ipod_free(pid):
            self.ipodChecked.emit(pid, {"rows": [], "advice": [], "error": "The iPod is busy (syncing?)."})
            return
        self._ipod_tools.add(pid)

        def work():
            out = {"rows": [], "advice": [], "error": ""}

            def on(ev):
                if ev.get("event") == "progress":
                    self.ipodCheckProgress.emit(pid, ev.get("done", 0), ev.get("total", 0))
                elif ev.get("event") == "result":
                    out.update(rows=ev.get("rows", []), advice=ev.get("advice", []))
                elif ev.get("event") == "error":
                    out["error"] = ev.get("message", "")
            try:
                code, err = self._run_tool(["ipod-check", pid], on)
                if code and not out["error"]:
                    out["error"] = err or "The check didn't finish."
            except Exception as e:  # noqa: BLE001 — the page always gets an answer
                engine.log_error("Check iPod")
                out["error"] = f"The check couldn't run ({e})."
            self._ipod_tools.discard(pid)
            self.ipodChecked.emit(pid, out)
        _background(work)

    @Slot(str, result="QVariantList")
    def ipodBackups(self, pid):
        """The iPod's database back-ups on this computer, newest first."""
        def row(info):
            when = engine.when(info["time"])
            return {"name": info["name"], "when": when[:1].upper() + when[1:],
                    "detail": f"{info.get('music', 0):,} tracks"
                              + (f", {info['episodes']:,} podcast episodes" if info.get("episodes") else "")
                              + f" · made by Music Sync {info.get('version', '?')}"}
        return [row(info) for info in backups.list_backups(pid)]

    @Slot(str, str)
    def restoreIpod(self, pid, name):
        """Put a back-up of the database on the iPod; reported by ipodRestored."""
        if not self._ipod_free(pid):
            self.ipodRestored.emit(pid, False, "The iPod is busy (syncing?): try again once it's finished.")
            return
        self._ipod_tools.add(pid)

        def work():
            out = {"message": "", "error": ""}

            def on(ev):
                if ev.get("event") == "result":
                    out["message"] = ev.get("message", "")
                elif ev.get("event") == "error":
                    out["error"] = ev.get("message", "")
            try:
                code, err = self._run_tool(["ipod-restore", pid, name, "--yes"], on)
                if code and not out["error"]:
                    out["error"] = err or "The restore didn't finish."
            except Exception as e:  # noqa: BLE001
                engine.log_error("restoring an iPod back-up")
                out["error"] = f"The restore couldn't run ({e})."
            self._ipod_tools.discard(pid)
            ok = not out["error"]
            self.ipodRestored.emit(pid, ok, out["message"] if ok else out["error"])
            self.refresh_soon()
        _background(work)

    # ------------------------------------------------------------------ RockWheel

    @Slot(str)
    def rockwheelStatus(self, pid):
        """What's on the iPod (RockWheel, Rockbox or Apple's firmware) and the
        latest release, reported by rockwheelStatusReady."""
        def work():
            out = {}

            def on(ev):
                if ev.get("event") == "result":
                    out.update(ev.get("status") or {})
                elif ev.get("event") == "error":
                    out["error"] = ev.get("message", "")
            try:
                code, err = self._run_tool(["rockwheel", "status", pid], on)
                if code and "error" not in out:
                    out["error"] = err or "Couldn't read what's on the iPod."
            except Exception as e:  # noqa: BLE001 — the page always gets an answer
                engine.log_error("reading RockWheel's status")
                out["error"] = f"Couldn't read what's on the iPod ({e})."
            self.rockwheelStatusReady.emit(pid, out)
        _background(work)

    @Slot(str, str, str, str, str, bool)
    def rockwheelRun(self, pid, action, url, tag, games, delete_files):
        """Install (or update, or finish) RockWheel, from the latest release,
        the release tag, or a file (url); or uninstall it. Reported by
        rockwheelProgress and rockwheelDone."""
        if not self._ipod_free(pid):
            self.rockwheelDone.emit(pid, False, "The iPod is busy (syncing?): try again once it's finished.")
            return
        args = ["rockwheel", action, pid]
        if action == "install":
            if url:
                args += ["--file", self._local(url)]
            elif tag:
                args += ["--tag", tag]
            args += ["--games", games or "keep"]
        elif delete_files:
            args.append("--delete-files")
        self._ipod_tools.add(pid)

        def work():
            out = {"message": "", "error": ""}

            def on(ev):
                kind = ev.get("event")
                if kind in ("phase", "password", "progress"):
                    self.rockwheelProgress.emit(pid, ev)
                elif kind == "result":
                    out["message"] = ev.get("message", "")
                elif kind == "error":
                    out["error"] = ev.get("message", "")
            try:
                code, err = self._run_tool(args, on, started=lambda proc: self._rw_procs.__setitem__(pid, proc))
                if code and not out["error"]:
                    out["error"] = err or "RockWheel's install didn't finish."
            except Exception as e:  # noqa: BLE001
                engine.log_error("RockWheel")
                out["error"] = f"It couldn't run ({e})."
            finally:
                self._rw_procs.pop(pid, None)
                self._ipod_tools.discard(pid)
            ok = not out["error"]
            self.rockwheelDone.emit(pid, ok, out["message"] if ok else out["error"])
            self.refresh_soon()
        _background(work)

    @Slot(str)
    def rockwheelStop(self, pid):
        """Stop a RockWheel job safely (between files; a second run finishes it)."""
        proc = self._rw_procs.get(pid)
        if proc and proc.stdin:
            try:
                proc.stdin.write("stop\n")
                proc.stdin.flush()
            except OSError:
                pass

    # ------------------------------------------------------------------ eject

    @Slot(str)
    def eject(self, pid):
        p = devices.find(pid, self.s.players)
        if p is None:
            self.ejected.emit(pid, False, "It isn't plugged in.")
            return

        def work():
            ok, msg = system.eject(p.volume)
            self.ejected.emit(pid, ok, msg)
            self.refresh_soon()
        _background(work)

    refreshSoon = Signal()

    def refresh_soon(self):
        self.refreshSoon.emit()

    # ------------------------------------------------------------------ profiles

    @Slot(result="QVariantList")
    def presets(self):
        return [{"key": k, "name": v[0]} for k, v in profiles.PRESETS.items()]

    @Slot(str, result="QVariantMap")
    def ipodModelHint(self, text):
        """The note under the iPod model number in a player's settings (only
        the form is checked here: libgpod stays out of the app, and a sync or
        Check iPod says if it doesn't know the model)."""
        if not text.strip():
            return {"text": "Only needed if Music Sync asks for it. " + gpod.FIND_MODEL, "ok": True}
        number = gpod.model_number(text)
        if not number:
            return {"text": "That isn't a model number. " + gpod.FIND_MODEL, "ok": False}
        return {"text": f"Read as model {gpod.shown_model(number)}", "ok": True}

    @Slot(result="QVariantList")
    def freeDrives(self):
        return [{"device": v.device, "title": v.title(), "label": v.label, "size": _gb(v.size),
                 "fstype": v.fstype, "mounted": bool(v.mountpoint),
                 "ipodHint": bool(v.mountpoint and profiles.looks_like_ipod(v.mountpoint))}
                for v in devices.unconfigured_volumes()]

    @Slot(str, str, str, result="QVariantMap")
    def newProfile(self, device, preset, name):
        prof = profiles.new_profile(name or "Music player", preset)
        return profiles.to_dict(prof)

    @Slot(str, "QVariantMap", result=str)
    def createPlayer(self, device, data):
        vol = next((v for v in system.list_volumes() if v.device == device), None)
        if vol is None:
            return "That drive isn't plugged in any more."
        try:
            mountpoint = vol.mountpoint or system.mount(vol)
        except OSError as e:
            return str(e)
        if profiles.load(mountpoint):
            return "That drive is already set up as a player."
        prof = profiles.from_dict(dict(data))
        try:
            profiles.save(mountpoint, prof)
        except OSError as e:
            return f"Couldn't save the profile on the drive: {e}"
        settings_mod.remember_player(self.s, prof, vol)
        self.refresh()
        return ""

    @Slot(str, result="QVariantMap")
    def profileFor(self, pid):
        p = devices.find(pid, self.s.players)
        if p is None:
            return {}
        try:
            return profiles.to_dict(devices.ready(p))
        except (OSError, ValueError):
            return {}

    @Slot(str, "QVariantMap", result=str)
    def saveProfile(self, pid, data):
        p = devices.find(pid, self.s.players)
        if p is None:
            return "Plug the player in to change its settings (they're kept on the player)."
        try:
            current = devices.ready(p)
            # (the settings form doesn't edit podcasts: keep the player's own list)
            prof = profiles.from_dict(dict(data, id=pid, podcasts=current.podcasts))
            profiles.save(p.volume.mountpoint, prof)
        except (OSError, ValueError) as e:
            return str(e)
        settings_mod.remember_player(self.s, prof, p.volume)
        self.refresh()
        return ""

    @Slot(str)
    def forget(self, pid):
        settings_mod.forget_player(self.s, pid)
        self.refresh()

    # ------------------------------------------------------------------ settings

    def _settings_changed(self):
        self._settings_view = None
        self.settingsChanged.emit()

    @Property("QVariantMap", notify=settingsChanged)
    def settings(self):
        if self._settings_view is not None:
            return self._settings_view
        local, remote, user, has_key = settings_mod.jellyfin_fields()
        d = {k: v for k, v in dataclasses.asdict(self.s).items() if k != "players"}
        d.update(jf_local=local, jf_remote=remote, jf_user=user, jf_has_key=has_key,
                 source_text=self.s.source_text(), nas_has_password=bool(settings_mod.nas_password()),
                 sandboxed=system.SANDBOXED,
                 start_at_login=self._start_at_login(),
                 cpus=os.cpu_count() or 1)
        self._settings_view = d
        return d

    @Slot("QVariantMap")
    def saveSettings(self, data):
        for key in ("source", "local_path", "nas_host", "nas_share", "nas_user", "nas_folder"):
            if key in data:
                setattr(self.s, key, str(data[key]).strip())
        if "jobs" in data:
            self.s.jobs = int(data["jobs"])
        if "auto_sync" in data:
            self.s.auto_sync = bool(data["auto_sync"])
        if "close_to_tray" in data:
            self.s.close_to_tray = bool(data["close_to_tray"])
        if "new_music_hours" in data:
            self.s.new_music_hours = max(int(data["new_music_hours"]), 0)
        settings_mod.save(self.s)
        self._settings_changed()

    def _start_at_login(self):
        on = system.autostart_enabled()
        return self.s.start_at_login if on is None else on

    @Slot(bool)
    def setStartAtLogin(self, on):
        try:
            system.set_autostart(on)
            self.s.start_at_login = on
            settings_mod.save(self.s)
        except (OSError, system.Unsupported) as e:
            self.message.emit("error", str(e))
        if on and not self.s.close_to_tray:
            # Starting at login means it lives in the tray: closing goes back there
            self.s.close_to_tray = True
            settings_mod.save(self.s)
        self._settings_changed()

    @Slot(str, str, str, str)
    def saveJellyfin(self, local, remote, user, key):
        if not key:
            cfg = settings_mod.jellyfin()
            key = cfg["api_key"] if cfg else ""
        settings_mod.set_jellyfin(local, remote, user, key)
        self._settings_changed()

    @Slot()
    def forgetJellyfin(self):
        settings_mod.set_jellyfin("", "", "", "")
        self._settings_changed()

    @Slot(str, str, str, str)
    def testJellyfin(self, local, remote, user, key):
        if not key:
            cfg = settings_mod.jellyfin()
            key = cfg["api_key"] if cfg else ""
        cfg = {"urls": [u for u in (local.strip(), remote.strip()) if u], "user": user.strip(), "api_key": key}

        def work():
            ok, msg = jf.test(cfg)
            self.jellyfinTested.emit(ok, msg)
        _background(work)

    @Slot(str)
    def setNasPassword(self, password):
        settings_mod.set_nas_password(password)
        self._settings_changed()

    @Slot(str, str, str, str, str)
    def testNas(self, host, share, folder, user, password):
        """Try a NAS share (with the saved password if none is typed)."""
        lib = library_mod.Share(host, share, user, password or settings_mod.nas_password(), folder)
        s = self.s
        unsaved = bool(password) or s.source != "nas" or (host, share, folder, user) != (
            s.nas_host, s.nas_share, s.nas_folder, s.nas_user)

        def work():
            try:
                lib.check()
                ok, msg = True, f"Connected to {lib.describe()}"
                if unsaved:
                    msg += ". Click Save Music Source to sync from it."
            except library_mod.LibraryError as e:
                ok, msg = False, str(e)
            finally:
                lib.close()
            self.nasTested.emit(ok, msg)
        _background(work)

    # ------------------------------------------------------------------ podcasts

    def _edit_profile(self, pid, change):
        """Change a player's profile (kept on the player). "" or why it couldn't."""
        p = devices.find(pid, self.s.players)
        if p is None:
            return "Plug the player in to change its podcasts (they're kept on the player)."
        try:
            prof = change(devices.ready(p))
            profiles.save(p.volume.mountpoint, prof)
        except (OSError, ValueError) as e:
            return str(e)
        settings_mod.remember_player(self.s, prof, p.volume)
        self.refresh()
        return ""

    @Slot(str, result="QVariantList")
    def podcastSubs(self, pid):
        p = devices.find(pid, self.s.players)
        if p is None:
            return []
        try:
            prof = devices.ready(p)
        except (OSError, ValueError):
            return []
        on = podcasts.load_state(p.volume.mountpoint)["episodes"].values()
        out = []
        for sub in prof.podcasts:
            n = sum(1 for e in on if e.get("feed") == sub.get("feed"))
            out.append({"feed": sub.get("feed", ""), "title": sub.get("title") or sub.get("feed", ""),
                        "keep": int(sub.get("keep") or podcasts.DEFAULT_KEEP), "image": sub.get("image", ""),
                        "latestOnly": bool(sub.get("latest_only")), "how": podcasts.describe(sub),
                        "onPlayer": n})
        return out

    @Slot(str)
    def podcastSearch(self, term):
        def work():
            try:
                self.podcastSearchDone.emit(podcasts.search(term), "")
            except Exception as e:  # noqa: BLE001 — whatever went wrong, the page gets an answer
                self.podcastSearchDone.emit([], f"Couldn't search the podcast directory ({e})")
        _background(work)

    @Slot(str, str, str, str, int)
    def podcastSubscribe(self, pid, feed, title, image, keep):
        """Add a show (from the search, or a pasted feed address: read first,
        so a wrong address says so straight away)."""
        feed = feed.strip()

        def work():
            try:
                show = podcasts.fetch_feed(feed)
                self._podcastFetched.emit(pid, feed, title or show.title, image or show.image, keep, "")
            except Exception as e:  # noqa: BLE001 — whatever went wrong, the page gets an answer
                self._podcastFetched.emit(pid, feed, title, image, keep, f"Couldn't read that feed ({e})")
        _background(work)

    def _subscribe_now(self, pid, feed, title, image, keep, error):
        if error:
            self.podcastChanged.emit(pid, False, error)
            return
        err = self._edit_profile(pid, lambda prof: podcasts.subscribe(prof, feed, title, keep, image))
        self.podcastChanged.emit(pid, not err, err or f"Added {title}: its newest {keep} episode(s) go on at the "
                                                       "next sync, then each new one.")

    @Slot(str, str)
    def podcastUnsubscribe(self, pid, feed):
        err = self._edit_profile(pid, lambda prof: podcasts.unsubscribe(prof, feed))
        self.podcastChanged.emit(pid, not err, err or "Removed: its episodes leave the player at the next sync.")

    @Slot(str, str, int)
    def podcastSetKeep(self, pid, feed, keep):
        err = self._edit_profile(pid, lambda prof: podcasts.subscribe(prof, feed, keep=keep))
        if err:
            self.podcastChanged.emit(pid, False, err)

    @Slot(str, str, bool)
    def podcastSetLatestOnly(self, pid, feed, on):
        """Only keep a show's latest episodes on the player (or every new one)."""
        err = self._edit_profile(pid, lambda prof: podcasts.subscribe(prof, feed, latest_only=on))
        if err:
            self.podcastChanged.emit(pid, False, err)

    @Slot(str, str)
    def podcastEpisodes(self, pid, feed):
        """A show's episodes (in the background): played or not, and which are on the player."""
        p = devices.find(pid, self.s.players)
        mount = p.volume.mountpoint if p and p.volume.mountpoint else None

        def work():
            try:
                show = podcasts.fetch_feed(feed)
                played = podcasts.load_played()
                on = set(podcasts.load_state(mount)["episodes"]) if mount else set()
                out = []
                for ep in show.episodes[:300]:
                    t = time.localtime(ep.date)
                    bits = [f"{t.tm_mday} {time.strftime('%b %Y', t)}"] if ep.date else []
                    if ep.seconds:
                        bits.append(fmt_time(ep.seconds))
                    if ep.key in on:
                        bits.append("on the player")
                    out.append({"key": ep.key, "title": ep.title, "info": " · ".join(bits),
                                "played": ep.key in played, "onPlayer": ep.key in on})
            except Exception as e:  # noqa: BLE001 — whatever went wrong, the page gets an answer
                self.podcastEpisodesDone.emit(feed, [], f"Couldn't read the feed ({e})")
                return
            self.podcastEpisodesDone.emit(feed, out, "")
        _background(work)

    @Slot("QVariantList", bool)
    def podcastMarkPlayed(self, keys, played):
        try:
            podcasts.mark_played([str(k) for k in keys], played)
        except OSError as e:
            self.message.emit("error", f"Couldn't save that: {e}")

    # ------------------------------------------------------------------ moving settings

    @staticmethod
    def _local(url):
        return QUrl(url).toLocalFile() if str(url).startswith("file:") else str(url)

    @Slot(str)
    def exportSettings(self, url):
        try:
            dest, what = transfer.export(self._local(url))
            self.settingsMoved.emit(True, f"Saved {os.path.basename(dest)}: {what}")
        except transfer.TransferError as e:
            self.settingsMoved.emit(False, str(e))

    @Slot(str, result=str)
    def inspectSettings(self, url):
        """What's in a settings file ("" and an error message if it isn't one)."""
        try:
            return transfer.inspect(self._local(url))
        except transfer.TransferError as e:
            self.settingsMoved.emit(False, str(e))
            return ""

    @Slot(str)
    def importSettings(self, url):
        try:
            what = transfer.import_(self._local(url))
        except transfer.TransferError as e:
            self.settingsMoved.emit(False, str(e))
            return
        self.s = settings_mod.load()
        self._skip = None
        self._overview = self._load_overview()
        self._settings_changed()
        self.overviewChanged.emit()
        self.refresh()
        self.refreshOverview()
        self.settingsMoved.emit(True, f"Imported: {what}")

    # ------------------------------------------------------------------ skip list

    def _rows_model(self):
        return self._skip_model

    skipRows = Property(QObject, _rows_model, constant=True)

    @Slot(int, result="QVariantMap")
    def skipRow(self, i):
        rows = self._skip_model.rows
        return rows[i] if 0 <= i < len(rows) else {}

    @Slot(result="QVariantList")
    def skipKeys(self):
        return [r["key"] for r in self._skip_model.rows]

    @Property("QVariantMap", notify=skipChanged)
    def skipInfo(self):
        if not self._skip:
            return {}
        pid, model = self._skip
        on, skipped = model.counts()
        return {"player": pid, "name": model.name, "on": on, "skipped": skipped, "limit": self._skip_limit,
                "everywhere": len(model.everywhere.patterns), "own": len(model.own.patterns)}

    @Slot(str)
    def openSkipList(self, pid):
        p = devices.find(pid, self.s.players)
        if p is None:
            self.message.emit("error", "Plug the player in to change its skip list (it's kept on the player).")
            return
        try:
            prof = devices.ready(p)
        except (OSError, ValueError) as e:
            self.message.emit("error", str(e))
            return
        lib = library_mod.open_library(self.s)
        self._skip_limit = prof.track_limit
        self._skip, self._expanded, self._filter = None, set(), ""
        self._suggest_meta = None
        self._skip_model.reset([])
        self.skipChanged.emit()
        self.skipLoading.emit(True)

        def work():
            try:
                model = skiplist.SkipModel(lib, p.volume.mountpoint, prof.name)
            except Exception as e:  # noqa: BLE001 — whatever went wrong, the page stops waiting
                self.message.emit("error", f"Couldn't read the music library ({e}).")
                self.skipLoading.emit(False)
                return
            finally:
                lib.close()
            self._skip = (pid, model)
            self._skipReady.emit()
            self.skipLoading.emit(False)
        _background(work)

    def rebuild_rows(self, reset=False):
        if not self._skip:
            return
        _, m = self._skip
        rows = []
        f = self._filter.casefold()

        def row(key, level, label, sub, tracks, expandable):
            """Add a row; returns whether it's open (its own rows follow)."""
            text = json.dumps(key)
            is_open = text in self._expanded
            rows.append({"key": text, "level": level, "label": label, "sub": sub,
                         "skipState": m.state(tracks), "everywhere": m.everywhere_state(tracks),
                         "expandable": expandable, "expanded": is_open})
            return is_open

        def title(track):
            return os.path.splitext(track.rsplit("/", 1)[-1])[0]

        for artist, albums in m.tree.items():
            if f and f not in artist.casefold():
                continue
            tracks = m.tracks_of((artist,))
            sub = f"{len(tracks)} track(s)"
            if artist != skiplist.LOOSE:
                sub = f"{len(albums)} album(s) · {sub}"
            if not row([artist], 0, artist, sub, tracks, True):
                continue
            for album, alb_tracks in albums.items():
                if album == skiplist.NO_ALBUM:
                    for t in alb_tracks:
                        row([artist, album, t], 1, title(t), "", [t], False)
                elif row([artist, album], 1, album, f"{len(alb_tracks)} track(s)", alb_tracks, True):
                    for t in alb_tracks:
                        row([artist, album, t], 2, title(t), "", [t], False)
        if reset:
            self._skip_model.reset(rows)
        else:
            self._skip_model.update(rows)
        self.skipChanged.emit()

    @Slot(str)
    def toggleExpanded(self, key):
        if key in self._expanded:
            self._expanded.discard(key)
        else:
            self._expanded.add(key)
        self.rebuild_rows()

    @Slot(str)
    def filterSkip(self, text):
        self._filter = text.strip()
        self.rebuild_rows(reset=True)

    def _items(self, keys):
        return [tuple(json.loads(k)) for k in keys]

    @Slot("QVariantList", bool)
    def skip(self, keys, everywhere):
        if self._skip and keys:
            self._skip_change(lambda m: m.skip(self._items(keys), everywhere))

    def _skip_change(self, change):
        """Change the skip list (change(model)). If it can't be saved on the
        player (a read-only or unplugged drive), say why and show the list
        as it's saved."""
        model = self._skip[1]
        try:
            return change(model)
        except OSError as e:
            self.message.emit("error", system.save_error(e, "the skip list on the player"))
            try:
                model.own = skiplist.own_list(model.mountpoint, model.name)
                model.everywhere = skiplist.all_list()
                model.recount()
            except OSError:
                pass
            return None
        finally:
            self.rebuild_rows()

    @Slot("QVariantList", result=bool)
    def keepNeedsEverywhere(self, keys):
        return bool(self._skip and self._skip[1].needs_everywhere(self._items(keys)))

    @Slot("QVariantList", bool)
    def keep(self, keys, everywhere):
        if self._skip and keys:
            blocked = self._skip_change(lambda m: m.keep(self._items(keys), everywhere))
            if blocked:
                self.message.emit("warning", "Still skipped by hand-written pattern(s): " + ", ".join(blocked)
                                  + ". Change them with Edit as text.")

    @Slot(bool, result=str)
    def skipText(self, everywhere):
        return self._skip[1].edit_text(everywhere) if self._skip else ""

    @Slot(str, bool)
    def setSkipText(self, text, everywhere):
        if self._skip:
            self._skip_change(lambda m: m.set_text(text, everywhere))

    @Slot(str, bool, bool, result=int)
    def pasteSkip(self, text, everywhere, replace):
        if not self._skip:
            return 0
        return self._skip_change(lambda m: m.paste(text, everywhere, replace)) or 0

    # ------------------------------------------------------------------ skip-list suggestions

    @Slot()
    def loadSuggestions(self):
        """Duplicates, live versions and the rest (in the background: with
        Jellyfin set up, its titles, years and lengths are fetched once)."""
        if not self._skip:
            self.suggestionsReady.emit([], "")
            return
        pid, model = self._skip
        cache = self._suggest_meta

        def work():
            try:
                rows, note = find(cache)
            except Exception as e:  # noqa: BLE001 — whatever went wrong, the page gets an answer
                engine.log_error("skip list suggestions")
                rows, note = [], f"Couldn't work out the suggestions ({e})."
            self.suggestionsReady.emit(rows, note)

        def find(meta):
            note = ""
            if meta is None:
                cfg = settings_mod.jellyfin()
                meta = {}
                if cfg:
                    try:
                        meta = suggest.jellyfin_details(cfg, model.all)
                    except Exception:  # noqa: BLE001 — the names alone still work
                        note = "Jellyfin couldn't be reached, so these come from the file and folder names only."
                self._suggest_meta = meta
            sections = suggest.find(model.tree, meta, skipped=model.skipped, skips=suggest.load_skips(pid))
            rows = []
            for sec in sections:
                rows.append({"type": "section", "kind": sec["kind"], "title": sec["title"], "about": sec["about"],
                             "count": sum(1 for it in sec["items"] if not it.get("keep"))})
                last = None
                for it in sec["items"]:
                    rows.append({"type": "item", "kind": it["kind"], "keys": [json.dumps(k) for k in it["keys"]],
                                 "id": it["id"],
                                 "label": it["label"], "sub": it["sub"], "ticked": it["ticked"],
                                 "keep": bool(it.get("keep")), "newGroup": it.get("group") not in (None, last)})
                    last = it.get("group")
            return rows, note
        _background(work)

    @Slot("QVariantList", bool)
    def skipSuggested(self, keys, everywhere):
        self.skip(keys, everywhere)
        self.loadSuggestions()

    @Slot(str, str)
    def dismissSuggestion(self, kind, ident):
        try:
            suggest.dismiss([(kind, ident)])
        except OSError as e:
            self.message.emit("error", f"Couldn't save that: {e}")
        self.loadSuggestions()

    # ------------------------------------------------------------------ formatting helpers for QML

    @Slot(float, result=str)
    def size(self, n):
        return human(n or 0)

    @Slot(float, result=str)
    def doneAround(self, eta):
        """When a sync should be done ("17:05", "tomorrow 09:12", "Sat 16:14")."""
        return done_around(eta)

    @Slot(float, result=str)
    def duration(self, s):
        return fmt_time(s or 0)
