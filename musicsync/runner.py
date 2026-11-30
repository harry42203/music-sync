# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The work itself: tracks are converted in parallel into a working folder on
the computer, while a single writer copies each finished album onto the
player, in track order."""

import collections
import concurrent.futures as cf
import errno
import functools
import hashlib
import os
import shutil
import subprocess
import threading
import time

from . import media, mp3info, system
from .context import C

# lyrics: for an iPod track, the .lrc file in the library whose words go in the MP3
Job = collections.namedtuple("Job", "action src dst rel artist cover lyrics", defaults=(None, None))
AUDIO_ACTIONS = {"mp3-enc", "mp3-copy", "flac-copy", "flac-enc", "alac", "m4a-copy", "copy"}


def human(n):
    """A size in bytes as text: "512 B", "3.4 MB", "1.2 TB"."""
    if n < 1000:
        return f"{n:.0f} B"
    for unit in ("KB", "MB", "GB"):
        n /= 1000
        if n < 1000:
            return f"{n:.1f} {unit}"
    return f"{n / 1000:.1f} TB"


def albums(todo):
    """The jobs by album, in the plan's order. On an iPod the files of an
    album are spread over F00…F49, so albums are the library's folders."""
    groups = collections.OrderedDict()
    for job in todo:
        groups.setdefault(os.path.dirname(job.src) if C.ipod else os.path.dirname(job.dst), []).append(job)
    return list(groups.values())


def count_jobs(todo):
    """(tracks, other files: covers and lyrics) in a list of jobs."""
    extra = sum(1 for j in todo if j.action not in AUDIO_ACTIONS)
    return len(todo) - extra, extra


class Cancelled(Exception):
    pass


FFMPEG = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]


def cover_path(src):
    """Where this sync keeps the small JPEG made from an album's cover."""
    return os.path.join(C.cover_dir, hashlib.sha1(src.encode()).hexdigest() + ".jpg")


def make_cover(src, ffmpeg):
    """An album's cover (an image in the library, or the art inside a track)
    as a small plain JPEG at cover_path(src). Returns that path, or None when
    there's no art (remembered, so it isn't looked for again). ffmpeg(args)
    runs ffmpeg."""
    out = cover_path(src)
    with C.lib.local(src) as local:
        stream = 0 if os.path.splitext(src)[1].lower() in media.IMAGE_EXT else media.picture_stream(local)
        if stream is None:
            media.remember_no_art(src, C.lib)
            return None
        ffmpeg(media.cover_args(local, stream, C.prof.art_size, out))
    return out


def run_ffmpeg(args):
    """ffmpeg on its own (outside a Runner, which tracks its ffmpegs so Stop can end them)."""
    r = subprocess.run([*FFMPEG, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, text=True, timeout=300, check=False,
                       **system.background_process_kwargs())
    if r.returncode != 0:
        raise RuntimeError(" ".join(r.stderr.split())[:300] or f"ffmpeg exited with code {r.returncode}")


def add_lyrics(mp3, lrc):
    """Puts a .lrc file's words in an MP3 (a copy on this computer, never the
    library's file). True if it did; False if there are no words to put in
    (an instrumental) or the MP3's tag is a kind this doesn't change; None if
    the .lrc file couldn't be read (tried again next time)."""
    try:
        with C.lib.local(lrc) as local, open(local, "rb") as f:
            text = mp3info.lrc_text(f.read(1 << 20))
    except Exception:  # noqa: BLE001 — (the track still goes on, without them)
        return None
    if not text:
        return False
    try:
        return mp3info.set_lyrics(mp3, text)
    except OSError:
        return None


class NoArt(Exception):
    """The album has no cover image and its first track has no art inside."""


# Write errors that mean the player can't take any more, so the sync stops at
# once (with this message) instead of failing every track after it.
DRIVE_ERRORS = {
    errno.ENOSPC: "The player is full, so the sync stopped. Finished albums are on it; add more "
                  "to the skip list to make room.",
    errno.EROFS: "The player's drive went read-only, so the sync stopped. Systems do this when they "
                 "find an error in the drive's filesystem: eject it and check the drive for errors.",
    errno.EIO: "The player's drive stopped responding (input/output error), so the sync stopped.",
    errno.ENODEV: "The player was disconnected, so the sync stopped.",
    errno.ENXIO: "The player was disconnected, so the sync stopped.",
}


class Runner:
    def __init__(self, todo, sink=None):
        # The plan lists each album's tracks in track order; keep that order.
        # On an iPod the files of an album are spread over F00…F49, so albums
        # are the library's folders. sink: the sync's state (p), which collects
        # what was written for the iPod's database and album covers.
        self.ipod = C.ipod
        self.sink = sink
        self.cover_lock = threading.Lock()
        self.cover_locks = {}
        self.cover_cache = sink.covers if sink is not None and hasattr(sink, "covers") else {}
        self.albums = albums(todo)
        self.total = len(todo)
        self.lock = threading.Lock()
        self.cv = threading.Condition(self.lock)
        self.stop = threading.Event()
        self.active = {}     # job id -> (job, start time), conversions in progress
        self.procs = {}      # pid -> Popen, for CPU figures and cancelling
        self.results = {}    # job id -> (status, staged path or error, details)
        self.outstanding = 0  # submitted but not yet written to the player
        self.writing = None   # (job, n, album size) being written right now
        self.done = 0
        self.written = 0      # files written, covers and lyrics included
        self.extras = 0       # covers and lyrics written
        self.tracks_total, self.extras_total = count_jobs(todo)
        self.full = False     # stopped because the player ran out of space
        self.halted = None    # why the player stopped taking writes (see DRIVE_ERRORS)
        self.reserve = (C.prof.reserve_mb if C.prof else 0) << 20
        # Room still to come after the music (see room.py): on an iPod, its
        # database and the cover art libgpod makes for each track written
        room = getattr(sink, "room", None)
        self.art_each = room.art_each if room else 0
        self.keep_extra = room.extra if room and room.on_ipod else 0
        self.art_written = 0   # tracks written whose picture is still to be made
        self.bytes = 0
        self.failed = []
        self.events = collections.deque(maxlen=200)
        artists = collections.Counter(j.artist for j in todo)
        self.artist_left = artists
        self.artists_total = len(artists)
        self.artists_done = 0
        self.started = None
        self.executor = None
        self.threads = []

    # -- lifecycle

    def start(self):
        shutil.rmtree(C.stage, ignore_errors=True)
        os.makedirs(C.stage, exist_ok=True)
        os.makedirs(C.cover_dir, exist_ok=True)
        self.started = time.monotonic()
        self.executor = cf.ThreadPoolExecutor(max_workers=C.jobs)
        self.threads = [threading.Thread(target=self._dispatch, daemon=True),
                        threading.Thread(target=self._write, daemon=True)]
        for t in self.threads:
            t.start()

    def finished(self):
        return self.started is not None and not self.threads[1].is_alive()

    def cleanup(self):
        """Always runs at the end, however the run ended: stops anything still
        going (conversions included), waits for the file being written to the
        player to finish, and deletes the working folder."""
        if self.started is not None and not self.finished():
            self.cancel()
        for t in self.threads:
            t.join()
        if self.executor:
            self.executor.shutdown(wait=True, cancel_futures=True)
        media.save_no_art()
        shutil.rmtree(C.stage, ignore_errors=True)

    def cancel(self):
        self.stop.set()
        with self.cv:
            self.cv.notify_all()
        if self.executor:
            self.executor.shutdown(wait=False, cancel_futures=True)
        with self.lock:
            procs = list(self.procs.values())
        for p in procs:
            try:
                p.terminate()
            except (ProcessLookupError, OSError):
                pass

    # -- converting (many at once, into the working folder)

    def _room_for(self, size):
        """Whether an album of this many tracks may start converting now
        (not too far ahead of the writer), or the run is stopping."""
        return self.stop.is_set() or self.outstanding == 0 or self.outstanding + size <= C.ahead

    def _converted(self, ids):
        """Whether these jobs have all been converted, or the run is stopping."""
        return self.stop.is_set() or all(i in self.results for i in ids)

    def _dispatch(self):
        jid = 0
        for album in self.albums:
            with self.cv:
                self.cv.wait_for(functools.partial(self._room_for, len(album)))
                if self.stop.is_set():
                    return
                self.outstanding += len(album)
            for job in album:
                try:
                    self.executor.submit(self._convert, jid, job)
                except RuntimeError:  # executor shut down (cancelled)
                    return
                jid += 1

    def _ffmpeg(self, args):
        p = subprocess.Popen(
            [*FFMPEG, *args],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
            **system.background_process_kwargs())
        with self.lock:
            self.procs[p.pid] = p
        try:
            _, err = p.communicate()
        finally:
            with self.lock:
                self.procs.pop(p.pid, None)
        if self.stop.is_set():
            raise Cancelled
        if p.returncode != 0:
            msg = " ".join(err.split())[:300]
            raise RuntimeError(msg or f"ffmpeg exited with code {p.returncode}")

    def _cover(self, src):
        """An album's cover as a small plain JPEG, made once per album (kept
        until the sync has finished: the iPod's database is made from them),
        or None if it has no art."""
        if not src:
            return None
        with self.cover_lock:
            lock = self.cover_locks.setdefault(src, threading.Lock())
        with lock:
            if src in self.cover_cache:
                return self.cover_cache[src]
            try:
                out = make_cover(src, self._ffmpeg)
            except Cancelled:
                raise
            except Exception:  # noqa: BLE001 — an unreadable image: the album goes without
                out = None
            self.cover_cache[src] = out
            return out

    def _convert(self, jid, job):
        if self.stop.is_set():
            return
        with self.lock:
            self.active[jid] = (job, time.monotonic())
        staged = os.path.join(C.stage, f"{jid}{os.path.splitext(job.dst)[1]}")
        meta = None
        try:
            if job.action == "art":
                ext = os.path.splitext(job.src)[1].lower()
                with C.lib.local(job.src) as local:
                    stream = 0 if ext in media.IMAGE_EXT else media.picture_stream(local)
                    if stream is None:
                        raise NoArt
                    self._ffmpeg(media.cover_args(local, stream, C.prof.art_size, staged))
            elif job.action in ("copy", "lyrics"):
                C.lib.copy_to(job.src, staged)
            else:
                cover = self._cover(job.cover) if job.cover else None
                with C.lib.local(job.src) as local:
                    rate = media.audio_info(local)[1] if job.action == "alac" else 0
                    self._ffmpeg(media.audio_args(job.action, local, staged, cover, C.prof.quality, rate))
                    if self.ipod and job.action in AUDIO_ACTIONS:
                        meta = media.probe_meta(staged)
                        if meta.get("gain") is None and C.prof.sound_check and job.action != "mp3-copy":
                            # (a converted or remuxed file may lose the tag; a copied MP3 keeps its ID3 tags)
                            meta["gain"] = media.track_gain(local)
            if self.ipod and job.action in AUDIO_ACTIONS:
                meta = self._ipod_extras(job, staged, meta)
            result = ("ok", staged, meta)
        except Cancelled:
            self._discard(staged)
            with self.lock:
                self.active.pop(jid, None)
            return
        except NoArt:
            self._discard(staged)
            result = ("none", None, None)
        except Exception as e:  # noqa: BLE001 — report any failure, keep going
            self._discard(staged)
            result = ("fail", str(e) or e.__class__.__name__, None)
        with self.cv:
            self.active.pop(jid, None)
            self.results[jid] = result
            self.cv.notify_all()

    @staticmethod
    def _ipod_extras(job, staged, meta):
        """For an MP3 going on the iPod: its lyrics (from the .lrc file next to
        it in the library) put in the file, and its gapless details read for
        the database."""
        mp3 = staged.lower().endswith(".mp3")
        lyrics = add_lyrics(staged, job.lyrics) if mp3 and job.lyrics else False
        if meta is None:
            meta = media.probe_meta(staged)
        elif lyrics:
            meta["size"] = os.path.getsize(staged)
        if mp3:
            meta["lyrics"] = lyrics
            meta["gapless"] = mp3info.gapless(staged)
        return meta

    # -- writing (one album at a time, in track order, onto the player)

    def _write(self):
        jid = 0
        for album in self.albums:
            ids = list(range(jid, jid + len(album)))
            jid += len(album)
            with self.cv:
                self.cv.wait_for(functools.partial(self._converted, ids))
                if self.stop.is_set():
                    return
            if (self.reserve or self.keep_extra or self.art_each) and not self._album_fits(ids, album):
                return
            # Clear the album's old copies first, so its files are recreated
            # in order (some players list files by the order they were written).
            for job in album:
                try:
                    os.remove(job.dst)
                except OSError:
                    pass
            for n, (i, job) in enumerate(zip(ids, album), 1):
                if self.stop.is_set():
                    return
                with self.lock:
                    self.writing = (job, n, len(album))
                    status, value, meta = self.results.pop(i)
                error, size, full = None, 0, False
                if status == "ok":
                    folder = os.path.dirname(job.dst)
                    tmp = os.path.join(folder, ".part-" + os.path.basename(job.dst))
                    try:
                        os.makedirs(folder, exist_ok=True)
                        shutil.copyfile(value, tmp)
                        os.replace(tmp, job.dst)
                        size = os.path.getsize(job.dst)
                    except OSError as e:
                        self._discard(tmp)
                        error = str(e)
                        full = DRIVE_ERRORS.get(e.errno)
                    finally:
                        self._discard(value)
                elif status == "none":
                    media.remember_no_art(job.src, C.lib)   # no art to be had; don't look again
                else:
                    error = value
                with self.cv:
                    self.done += 1
                    self.outstanding -= 1
                    if error and not full:   # (a full or failing drive is reported on its own)
                        self.failed.append((job.rel, error))
                        self.events.append(("fail", f"{job.rel} — {error}"))
                    elif status == "ok":
                        self.written += 1
                        self.bytes += size
                        if job.action not in AUDIO_ACTIONS:
                            self.extras += 1
                        else:
                            if job.cover:
                                self.art_written += 1
                            if self.ipod and self.sink is not None:
                                self.sink.written.append((job, meta))
                    self.artist_left[job.artist] -= 1
                    if self.artist_left[job.artist] == 0:
                        self.artists_done += 1
                    self.cv.notify_all()
                if full:
                    # Out of space, or the drive stopped taking writes: stop here
                    # rather than fail every track after it.
                    with self.lock:
                        self.full = full == DRIVE_ERRORS[errno.ENOSPC]
                        self.halted = full
                        self.writing = None
                        self.events.append(("fail", f"{full} ({error})"))
                    self.cancel()
                    return
        with self.lock:
            self.writing = None

    def _album_fits(self, ids, album):
        """Whether a whole album fits while keeping the space-kept-free
        buffer (and, on an iPod, room for its database and the pictures of
        the tracks written). If not, stop before touching it (so no album is
        left half written): finishing then still has room for them."""
        need = self.art_each * sum(1 for job in album if job.action in AUDIO_ACTIONS and job.cover)
        keep = self.reserve + self.keep_extra + self.art_each * self.art_written
        for i, job in zip(ids, album):
            status, value, _ = self.results[i]
            try:
                if status == "ok":
                    need += os.path.getsize(value)
                need -= os.path.getsize(job.dst)   # (an old copy it replaces)
            except OSError:
                pass
        free = system.free_space(C.dest)
        if free is None or free - need >= keep:
            return True   # (if it can't tell, a real out-of-space error still stops it)
        with self.lock:
            self.full = True
            kept = f"it keeps {human(self.reserve)} free" if self.reserve else ""
            if keep > self.reserve:
                kept += (" and " if kept else "it needs ") + f"{human(keep - self.reserve)} for Apple's database " \
                        "and cover art"
            self.halted = (f"The {C.name} is nearly full, so the sync stopped with {human(free)} "
                           f"left{f' ({kept})' if kept else ''}. Finished albums are on it; add more to the "
                           "skip list to make room.")
            self.writing = None
            self.events.append(("fail", self.halted))
        self.cancel()
        return False

    @staticmethod
    def _discard(path):
        try:
            os.remove(path)
        except (OSError, TypeError):
            pass

    def cpu_seconds(self):
        """CPU time used by the conversions so far, or None if unknown."""
        with self.lock:
            pids = list(self.procs)
        return system.cpu_seconds(pids)
