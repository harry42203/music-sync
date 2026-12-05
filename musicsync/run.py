# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Running a sync from start to finish, reporting as it goes.

Everything that happens is sent as an event (a dict) to emit(): the app
reads them as JSON lines from the sync's own process, and the command line
prints them as text. The sync stops safely when context.STOP is set (what's
written is kept and the databases and playlists are still saved), and at
once, without finishing, when context.HANGUP is set (the player was
unplugged)."""

import collections
import datetime
import os
import queue
import sys
import threading
import time

from . import engine, instantmix, media, mixes, podcasts, room, sounds, system
from .context import ANSWERS, C, HANGUP, STOP
from .runner import Runner, count_jobs, human

TICK = 0.5   # seconds between progress events


class Rate:
    """Rate of change of a counter, averaged over the last few seconds."""

    def __init__(self, window=3.0):
        self.window, self.samples = window, collections.deque()

    def add(self, value):
        if value is None:
            return
        now = time.monotonic()
        self.samples.append((now, value))
        while len(self.samples) > 2 and now - self.samples[0][0] > self.window:
            self.samples.popleft()

    def per_second(self):
        if len(self.samples) < 2:
            return None
        (t0, v0), (t1, v1) = self.samples[0], self.samples[-1]
        return max(0.0, (v1 - v0) / (t1 - t0)) if t1 > t0 else 0.0


def _close_ipod(p):
    """An iPod's database is open from the plan until it's saved: close it
    when the sync ends before that."""
    if getattr(p, "ipod", None) is not None:
        p.ipod.close()


def notes(p, since=0):
    return [{"kind": k, "text": t} for k, t in p.notes[since:]]


def ask_when_full(p, emit):
    """The music won't all fit: ask ("fit" or "stop"; None if the sync was
    stopped meanwhile). The app answers on stdin (see cli.listen_for_stop);
    the command line asks in the terminal."""
    emit({"event": "wontfit", **p.room.shortfall()[1]})
    ask = getattr(emit, "ask", None)
    if ask is not None:
        return "fit" if ask("Sync what fits?") else "stop"
    while not STOP.is_set():
        try:
            return ANSWERS.get(timeout=0.5)
        except queue.Empty:
            continue
    return None


# The time left is only worked out after this many files and seconds: from
# the first few it's mostly the time conversions take to get going
ETA_AFTER = (5, 60)


def done_around(eta, now=None):
    """When a sync with eta seconds left should be done: "17:05",
    "tomorrow 09:12", "Sat 16:14" (within a week) or "24 Nov 16:14"."""
    now = time.time() if now is None else now
    end, today = time.localtime(now + eta), time.localtime(now)
    days = (datetime.date(*end[:3]) - datetime.date(*today[:3])).days
    clock = time.strftime("%H:%M", end)
    if days <= 0:
        return clock
    if days == 1:
        return f"tomorrow {clock}"
    if days < 7:
        return time.strftime("%a ", end) + clock
    return f"{end.tm_mday} " + time.strftime("%b ", end) + clock


def plan_event(p):
    tracks, extras = count_jobs(p.todo)
    return {"event": "plan", "player": C.name, "source": C.src, "dest": C.dest,
            "tracks": tracks, "extras": extras, "albums": p.stats["albums"],
            "uptodate": p.stats["uptodate"], "skipped": p.stats["skipped"],
            "not_listed": p.stats["not_listed"], "removed": p.removed, "renamed": p.renamed,
            "playlists": len(p.built) if p.built is not None else None,
            "jobs": C.jobs, "notes": notes(p)}


def preview_event(p):
    """Everything the preview screen shows."""
    removals = list(p.stale) + list(getattr(p, "removed_tracks", []))
    return {"event": "preview", "player": C.name, "source": C.src,
            "write": [{"file": j.rel, "action": media.ACTION_TEXT.get(j.action, j.action)} for j in p.todo],
            "tracks": count_jobs(p.todo)[0], "extras": count_jobs(p.todo)[1],
            "albums": p.stats["albums"],
            "renames": [{"from": o, "to": n} for o, n in p.renames],
            "remove": removals, "uptodate": p.stats["uptodate"], "skipped": p.stats["skipped"],
            "not_listed": p.stats["not_listed"],
            "playlists": [{"name": os.path.basename(k), "tracks": len(v)} for k, v in (p.built or {}).items()],
            "podcasts": podcasts.preview(p), "notes": notes(p)}


class Watch:
    """The system figures on the sync screen: CPU use, write speed to the
    player, data waiting in memory."""

    def __init__(self, r):
        self.r = r
        self.dev = system.block_device(C.dest)
        self.write_rate = Rate()
        self.cpu_rate = Rate()
        self.ncpu = os.cpu_count() or 1

    def sample(self):
        self.write_rate.add(system.bytes_written(self.dev))
        self.cpu_rate.add(self.r.cpu_seconds())
        cpu = self.cpu_rate.per_second()
        total, used, free = system.space(C.dest)
        return {"cpu": None if cpu is None else min(100.0, cpu * 100 / self.ncpu),
                "write_speed": self.write_rate.per_second(),
                "pending": system.pending_writes(),
                "space_total": total, "space_used": used, "space_free": free}


def progress_event(r, p, watch, phase, started, seen_events):
    with r.lock:
        active = sorted(r.active.values(), key=lambda a: a[1])
        writing = r.writing
        ready = len(r.results)
        done, total = r.done, r.total
        fails = list(r.events)[seen_events:]
        state = {"done": done, "total": total, "written": r.written - r.extras,
                 "tracks_total": r.tracks_total, "extras": r.extras, "extras_total": r.extras_total,
                 "artists_done": r.artists_done, "artists_total": r.artists_total,
                 "failed": len(r.failed), "bytes": r.bytes, "halted": r.halted}
    elapsed = time.monotonic() - started
    eta = None
    if done >= ETA_AFTER[0] and elapsed >= ETA_AFTER[1] and done < total:
        eta = elapsed / done * (total - done)
    now = None
    if writing:
        job, n, m = writing
        parts = job.rel.split("/")
        now = {"artist": job.artist, "album": parts[-2] if len(parts) >= 2 else "",
               "file": parts[-1], "n": n, "of": m}
    ahead = [{"action": media.ACTION_TEXT.get(j.action, j.action), "file": j.rel.split("/")[-1]}
             for j, _ in active[:8]]
    ev = {"event": "progress", "phase": phase, "elapsed": elapsed, "eta": eta,
          "uptodate": p.stats["uptodate"], "skipped": p.stats["skipped"], "removed": p.removed,
          "now": now, "converting": ahead, "converting_more": max(0, len(active) - 8),
          "threads": len(active), "jobs": C.jobs, "ready": ready,
          "log": [{"kind": k, "text": t} for k, t in fails]}
    ev.update(state)
    ev.update(watch.sample())
    return ev, seen_events + len(fails)


def summary_event(p, r, phase, elapsed):
    _total, used, free = system.space(C.dest)
    return {"event": "summary", "phase": phase, "player": C.name, "elapsed": elapsed,
            "written": (r.written - r.extras) if r else 0, "tracks_total": r.tracks_total if r else 0,
            "extras": r.extras if r else 0, "extras_total": r.extras_total if r else 0,
            "bytes": r.bytes if r else 0, "on_player": p.stats["uptodate"] + ((r.written - r.extras) if r else 0),
            "space_used": used, "space_free": free, "renamed": p.renamed, "removed": p.removed,
            "playlists": len(p.built) if p.built is not None else None, "playlists_changed": p.playlists,
            "failed": [{"file": f, "error": e} for f, e in (r.failed if r else [])],
            "halted": r.halted if r else None, "hint": engine.after_sync_hint(p, r),
            "podcasts": _podcast_summary(p), "left": getattr(p, "left_for_room", 0), "notes": notes(p)}


def _podcast_summary(p):
    pod = getattr(p, "pod", None)
    if pod is None:
        return None
    return {"written": pod.written, "removed": pod.removed, "bytes": pod.bytes,
            "failed": [{"file": f, "error": e} for f, e in pod.failed]}


def finish_with_progress(p, emit):
    """Finishing (databases, playlists, Jellyfin, flushing) can take a while:
    report its current step and the data still to reach the player."""
    t = threading.Thread(target=engine.finish, args=(p,), daemon=True)
    t.start()
    while t.is_alive():
        t.join(TICK)
        emit({"event": "finishing", "stage": p.stage, "pending": system.pending_writes()})


def personal_mixes(p):
    """The Personal Mixes in Jellyfin, made again if this week's aren't yet
    (mixes.py), with harmonie and Jellyfin both set up"""
    if not (C.jellyfin and C.harmonie) or STOP.is_set() or HANGUP.is_set():
        return
    if not instantmix.settle(p):
        return
    p.stage = "Making the Personal Mixes"
    snd = None
    try:
        snd = sounds.open_sounds()
        made = mixes.update(C.jellyfin, snd, time.time())
        if made:
            p.notes.append(("info", f"made this week's Personal Mixes in Jellyfin: {', '.join(made)}."))
    except Exception as e:  # noqa: BLE001 — the sync is done: say so
        p.notes.append(("warn", f"couldn't make the Personal Mixes: {getattr(e, 'reason', None) or e}"))
        engine.log_error()
    finally:
        if snd:
            snd.close()


def sync(mode, emit):
    """One sync (mode "sync" or "rebuild") or preview ("preview"). Returns
    the exit status: 0 finished, 1 something failed or it stopped early,
    2 it couldn't start."""
    if not C.lock.acquire():
        emit({"event": "error", "message": f"The {C.name} is already syncing."})
        return 2
    try:
        return _sync(mode, emit)
    finally:
        C.lib.close()
        C.lock.release()


def _sync(mode, emit):
    emit({"event": "phase", "phase": "scanning", "player": C.name, "source": C.src})
    try:
        p = engine.prepare(mode, progress=lambda n: emit({"event": "scan", "tracks": n}))
    except engine.SyncError as e:
        emit({"event": "error", "message": str(e)})
        return 2
    if mode == "preview":
        emit(preview_event(p))
        _close_ipod(p)
        return 0
    # the library's sound from harmonie, while the music is copied (see
    # instantmix.py): used at the end, for Instant Mix and the mixes
    p.harmonie = instantmix.start(C.harmonie)
    if getattr(p, "room", None) is not None and not p.room.fits:
        # It won't all fit: sync what fits, or nothing (see room.py)
        choice = C.prof.when_full
        if choice == "ask":
            choice = ask_when_full(p, emit)
        if choice is None:
            emit({"event": "phase", "phase": "stopped"})
            emit({"event": "error", "message": "Stopped before anything was written."})
            _close_ipod(p)
            return 1
        if choice != "fit":
            emit({"event": "error", "message": p.room.shortfall()[0] + " Nothing on the player was changed: "
                                               "add more to the skip list, or choose Sync What Fits."})
            _close_ipod(p)
            return 2
        room.trim(p)
    started = time.monotonic()
    try:
        engine.apply_changes(p)
    except OSError as e:
        emit({"event": "error", "message": f"Couldn't change the {C.name}: {e}"})
        _close_ipod(p)
        return 1
    emit(plan_event(p))
    r = None
    phase = "syncing"
    if p.todo and not STOP.is_set() and not HANGUP.is_set():
        r = Runner(p.todo, p)
        watch = Watch(r)
        seen = 0
        emit({"event": "phase", "phase": "syncing"})
        r.start()
        try:
            while not r.finished():
                if (STOP.is_set() or HANGUP.is_set()) and not r.stop.is_set():
                    phase = "stopping"
                    emit({"event": "phase", "phase": "stopping"})
                    r.cancel()
                ev, seen = progress_event(r, p, watch, phase, started, seen)
                emit(ev)
                time.sleep(TICK)
            ev, seen = progress_event(r, p, watch, phase, started, seen)
            emit(ev)
        finally:
            r.cleanup()
    # Podcasts after the music (downloaded just in time, deleted once on the player)
    if not STOP.is_set() and not HANGUP.is_set() and not (r and r.halted):
        try:
            podcasts.write(p, emit)
        except Exception as e:  # noqa: BLE001 — the music is done: report it and finish as usual
            p.notes.append(("warn", f"couldn't add the podcasts: {e} (details in {engine.error_log()})"))
            engine.log_error()
    unfinished = bool(r and r.done < r.total) or (STOP.is_set() and r is None and bool(p.todo))
    stopped = HANGUP.is_set() or bool(r and r.halted) or (STOP.is_set() and unfinished)
    if HANGUP.is_set():
        emit({"event": "phase", "phase": "stopped"})
        _close_ipod(p)
        system.flush_to_disk()
        engine.save_last_sync(p, r, stopped=True)
        return 1
    emit({"event": "phase", "phase": "finishing"})
    finish_with_progress(p, emit)
    personal_mixes(p)
    elapsed = time.monotonic() - started
    phase = "stopped" if stopped else "finished"
    engine.save_last_sync(p, r, stopped=stopped)
    if not stopped:
        engine.save_library(p)
    emit(summary_event(p, r, phase, elapsed))
    emit({"event": "phase", "phase": phase})
    return 1 if (stopped or (r and r.failed)) else 0


# ------------------------------------------------------------------ as text, for the command line

def fmt_time(s):
    s = int(s)
    if s >= 3600:
        return f"{s // 3600}h {s % 3600 // 60:02d}m"
    if s >= 60:
        return f"{s // 60}m {s % 60:02d}s"
    return f"{s}s"


class TextOutput:
    """Prints the events as plain text (for scripts, and the terminal)."""

    def __init__(self, out, details=False, verbose_every=30):
        self.out, self.details, self.every = out, details, verbose_every
        self.last, self.last_stage = 0.0, None

    def ask(self, question):
        """A yes/no question in the terminal (no, if there's nobody to answer)."""
        if not sys.stdin.isatty():
            self.say("(Not asked, as nothing can answer here. To sync what fits without asking: "
                     "music-sync set PLAYER when_full=fit)")
            return False
        try:
            return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            return False

    def say(self, *lines):
        try:
            for line in lines:
                print(line, file=self.out, flush=True)
        except OSError:
            HANGUP.set()

    def __call__(self, ev):
        kind = ev["event"]
        if kind == "phase" and ev["phase"] == "scanning":
            self.say(f"{ev['player']}: scanning {ev['source']} …")
        elif kind == "phase" and ev["phase"] == "stopping":
            self.say("Stopping safely (the file being written is finished first) …")
        elif kind == "error":
            self.say(f"error: {ev['message']}")
        elif kind == "wontfit":
            self.say(ev["text"])
        elif kind == "plan":
            for n in ev["notes"]:
                self.say(("warning: " if n["kind"] == "warn" else "") + n["text"])
        elif kind == "progress":
            for item in ev["log"]:
                self.say(("FAILED: " if item["kind"] == "fail" else "") + item["text"])
            if time.monotonic() - self.last >= self.every:
                self.last = time.monotonic()
                pct = ev["done"] * 100 // max(ev["total"], 1)
                eta = f", about {fmt_time(ev['eta'])} left (done around {done_around(ev['eta'])})" \
                    if ev.get("eta") else ""
                self.say(f"[{ev['done']}/{ev['total']}] {pct}%{eta}")
        elif kind == "podcast":
            if ev["got"] == 0:
                self.say(f"Podcast {ev['n']}/{ev['of']}: {ev['episode']}")
        elif kind == "finishing":
            if ev["stage"] and ev["stage"] != self.last_stage:
                self.last_stage = ev["stage"]
                self.say(ev["stage"] + " …")
        elif kind == "preview":
            self.preview(ev)
        elif kind == "summary":
            self.summary(ev)

    def preview(self, ev):
        self.say("Preview: nothing has been changed.", "")
        extras = f" and {ev['extras']:,} cover(s)/lyrics" if ev["extras"] else ""
        self.say(f"  Write      {ev['tracks']:,} track(s) in {ev['albums']:,} album(s){extras}",
                 f"  Rename     {len(ev['renames']):,} file(s) to their new names",
                 f"  Remove     {len(ev['remove']):,} file(s) or track(s) no longer wanted",
                 f"  Keep       {ev['uptodate']:,} track(s) already on the player",
                 f"  Skip       {ev['skipped']:,} file(s) on the skip list")
        if ev["not_listed"]:
            self.say(f"  Not listed {ev['not_listed']:,} track(s) not in a playlist or favourites")
        if ev["playlists"]:
            self.say(f"  Playlists  {len(ev['playlists'])}")
        for n in ev["notes"]:
            if n["kind"] == "warn":
                self.say(f"  warning: {n['text']}")
            else:
                self.say(f"  {n['text']}")
        if self.details:
            pod = ev.get("podcasts") or {"add": [], "remove": []}
            lines = ([f"remove    {r}" for r in ev["remove"]]
                     + [f"episode - {e['show']}: {e['title']}" for e in pod["remove"]]
                     + [f"episode + {e['show']}: {e['title']}" for e in pod["add"]]
                     + [f"rename    {r['from']}  →  {r['to']}" for r in ev["renames"]]
                     + [f"write     {w['file']}  ({w['action']})" for w in ev["write"]]
                     + [f"playlist  {pl['name']}  ({pl['tracks']} tracks)" for pl in ev["playlists"]])
            if lines:
                self.say("", "Details:", "", *lines)

    def summary(self, ev):
        self.say(("Stopped" if ev["phase"] == "stopped" else "Finished") + f" after {fmt_time(ev['elapsed'])}.")
        extras = f", {ev['extras']:,} cover(s)/lyrics" if ev["extras_total"] else ""
        self.say(f"  Synced     {ev['written']:,} of {ev['tracks_total']:,} track(s){extras}, {human(ev['bytes'])}",
                 f"  On player  {ev['on_player']:,} tracks · {human(ev['space_used'])} used, "
                 f"{human(ev['space_free'])} free")
        if ev["renamed"]:
            self.say(f"  Renamed    {ev['renamed']:,} file(s)")
        if ev["removed"]:
            self.say(f"  Removed    {ev['removed']:,} file(s)")
        if ev["playlists"] is not None:
            self.say(f"  Playlists  {ev['playlists']} on the player ({ev['playlists_changed']} updated)")
        for n in ev["notes"]:
            if n["kind"] == "warn":
                self.say(f"  warning: {n['text']}")
            elif n["kind"] == "done":
                self.say(f"  {n['text']}")
        if ev["hint"]:
            self.say("", ev["hint"])
        if ev["halted"]:
            self.say("", ev["halted"])
        if ev["failed"]:
            self.say("", f"{len(ev['failed'])} track(s) failed; sync again to retry:")
            for f in ev["failed"]:
                self.say(f"  ✗ {f['file']}", f"      {f['error']}")
