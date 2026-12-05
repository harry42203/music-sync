# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The library's sound, as harmonie analysed it, kept on this computer: for
each track its styles, tempo and danceability, and the tracks that sound
most like it. Instant Mix (instantmix.py) and the Personal Mixes (mixes.py)
are made from it, so a sync needs harmonie only to bring it up to date, and
works from what's here when harmonie can't be reached.

harmonie gives each track's alike tracks one request at a time, so the copy
is brought up to date bit by bit (refresh()): every track's details at
once, which is quick, then the alike lists harmonie hasn't been asked for
yet, as many as the time allowed takes; the rest at the next sync.

When music is added to or removed from harmonie, older tracks' lists may no
longer be their most alike. A new track's own list says which older ones it
joins, and it's added to those at once. But that isn't all of them: in real
music, a track can be among another's most alike without the other being
among its own (a song near many others, as some are). So every list fetched
before the change is due again, and is asked for again, the oldest first,
with the time left once the new tracks' lists are here. Until then it's
still a good list, missing only some of the newest music."""

import json
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import harmonie, paths

FILE = "sounds.sqlite"
KEEP = 200           # alike tracks kept for each track, the most alike first
WORKERS = 4          # requests to harmonie at once
SCHEMA = 2


def path():
    return os.path.join(paths.cache_dir(), FILE)


class Sounds:
    """The copy: open() it, refresh() it from harmonie, read it."""

    def __init__(self, file):
        self.db = sqlite3.connect(file, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS tracks(
                id INTEGER PRIMARY KEY, rel TEXT, artist TEXT, album TEXT, title TEXT,
                bpm REAL, dance REAL, styles TEXT,
                listed INTEGER DEFAULT 0,    -- 1: its alike list is here
                fetched REAL DEFAULT 0);     -- when it was asked for
            CREATE TABLE IF NOT EXISTS alike(
                id INTEGER, other INTEGER, score REAL, PRIMARY KEY(id, other)) WITHOUT ROWID;
        """)
        got = self.db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        if got and int(got[0]) != SCHEMA:
            # made by another version of this module: start afresh
            self.db.executescript("DROP TABLE tracks; DROP TABLE alike; DELETE FROM meta;")
            self.__init__(file)
            return
        self.db.execute("INSERT OR REPLACE INTO meta VALUES ('schema', ?)", (str(SCHEMA),))
        self.db.commit()

    def close(self):
        self.db.close()

    # -- reading ------------------------------------------------------------

    def tracks(self):
        """{id: {"rel", "artist", "album", "title", "bpm", "dance",
        "styles": [(style, p)]}} for every track."""
        out = {}
        for tid, rel, artist, album, title, bpm, dance, styles in self.db.execute(
                "SELECT id, rel, artist, album, title, bpm, dance, styles FROM tracks"):
            out[tid] = {"rel": rel, "artist": artist, "album": album, "title": title,
                        "bpm": bpm, "dance": dance, "styles": [tuple(s) for s in json.loads(styles or "[]")]}
        return out

    def alike(self, tid):
        """[(id, score)], the most alike first"""
        return self.db.execute("SELECT other, score FROM alike WHERE id=? ORDER BY score DESC",
                               (tid,)).fetchall()

    def all_alike(self):
        """{id: [(other, score)], the most alike first} for every listed track"""
        out = {}
        for tid, other, score in self.db.execute("SELECT id, other, score FROM alike ORDER BY id, score DESC"):
            out.setdefault(tid, []).append((other, score))
        return out

    def _changed(self):
        got = self.db.execute("SELECT value FROM meta WHERE key='changed'").fetchone()
        return float(got[0]) if got else 0.0

    def missing(self):
        """How many tracks wait for their alike lists: not asked for yet, or
        asked for before the music last changed"""
        return self.db.execute("SELECT COUNT(*) FROM tracks WHERE listed=0 OR fetched<?",
                               (self._changed(),)).fetchone()[0]

    # -- bringing it up to date ---------------------------------------------

    def refresh(self, cfg, seconds=600, progress=None, stop=None):
        """Bring the copy up to date from harmonie (cfg: harmonie.connect()'s),
        for as long as seconds allows. Returns (tracks, still waiting)."""
        deadline = time.monotonic() + seconds
        remote = harmonie.tracks(cfg)
        ids = {t["id"] for t in remote}
        with self.db:
            for t in remote:
                self.db.execute(
                    "INSERT INTO tracks(id, rel, artist, album, title, bpm, dance, styles) "
                    "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET rel=excluded.rel, "
                    "artist=excluded.artist, album=excluded.album, title=excluded.title, "
                    "bpm=excluded.bpm, dance=excluded.dance, styles=excluded.styles",
                    (t["id"], t["relative_path"], t["artist"], t["album"], t["title"], t["bpm"],
                     t["danceability"], json.dumps(t["styles"][:8])))
            gone = [tid for (tid,) in self.db.execute("SELECT id FROM tracks")
                    if tid not in ids]
            if gone:
                self._forget(gone)
            if gone or self.db.execute("SELECT 1 FROM tracks WHERE listed=0 LIMIT 1").fetchone():
                # the music changed: every list asked for before now is due again
                self.db.execute("INSERT OR REPLACE INTO meta VALUES ('changed', ?)", (repr(time.time()),))

        # the new tracks' lists first, then those due again, the oldest first
        todo = [tid for (tid,) in self.db.execute(
            "SELECT id FROM tracks WHERE listed=0 OR fetched<? ORDER BY listed, fetched, id",
            (self._changed(),))]
        lock = threading.Lock()
        done = 0

        def fetch(tid):
            if (stop and stop.is_set()) or time.monotonic() > deadline:
                return tid, None
            return tid, harmonie.similar(cfg, tid, harmonie.MAX_SIMILAR)

        with ThreadPoolExecutor(WORKERS) as pool:
            for tid, matches in pool.map(fetch, todo):
                if matches is None:
                    continue
                with lock, self.db:
                    self._add(tid, [(o, s) for o, s in matches if o in ids])
                done += 1
                if progress:
                    progress(done, len(todo))
        return len(ids), self.missing()

    def _add(self, tid, matches):
        """A track's own list, and the track in the lists of older ones it's
        among the most alike to (see the module's note)."""
        self.db.execute("DELETE FROM alike WHERE id=?", (tid,))
        self.db.executemany("INSERT OR REPLACE INTO alike VALUES (?,?,?)",
                            [(tid, o, s) for o, s in matches[:KEEP]])
        listed = {o for (o,) in self.db.execute(
            "SELECT id FROM tracks WHERE listed=1 AND id IN (%s)" % ",".join("?" * len(matches)),
            [o for o, _ in matches])} if matches else set()
        for o, s in matches:
            if o not in listed:
                continue   # (its own list, still to come, will hold this one)
            if self.db.execute("SELECT 1 FROM alike WHERE id=? AND other=?", (o, tid)).fetchone():
                continue   # (already there: its own list, asked for since, has it)
            # in only above the list's last: below it, others not in the
            # list may come first (it's due again anyway)
            count, low = self.db.execute("SELECT COUNT(*), MIN(score) FROM alike WHERE id=?", (o,)).fetchone()
            if count and s > low:
                self.db.execute("INSERT OR REPLACE INTO alike VALUES (?,?,?)", (o, tid, s))
                if count >= KEEP:
                    self.db.execute("DELETE FROM alike WHERE id=? AND other=(SELECT other FROM alike "
                                    "WHERE id=? ORDER BY score ASC LIMIT 1)", (o, o))
        self.db.execute("UPDATE tracks SET listed=1, fetched=? WHERE id=?", (time.time(), tid))

    def _forget(self, gone):
        """Tracks harmonie no longer has: out of the copy and of every list
        (the lists they were in are due again, as after any change)"""
        q = ",".join("?" * len(gone))
        self.db.execute(f"DELETE FROM tracks WHERE id IN ({q})", gone)
        self.db.execute(f"DELETE FROM alike WHERE id IN ({q}) OR other IN ({q})", gone + gone)

def open_sounds(file=None):
    file = file or path()
    os.makedirs(os.path.dirname(file), exist_ok=True)
    return Sounds(file)
