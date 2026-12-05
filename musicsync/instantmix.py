# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""RockWheel's Instant Mix file (.rockbox/instant_mix.dat), written at the end
of a sync to an iPod running RockWheel: for each of its songs harmonie
analysed, the songs on it that sound most like it, and (version 2) its
styles, tempo and danceability, for mixes that keep to a genre and for the
Daily Mixes RockWheel makes.

While the music is copied, the library's sound is brought up to date from
harmonie (sounds.py), and harmonie is asked to scan for new music, so what
was added since the last sync is analysed by the next one. A song on the iPod
is matched to harmonie's by its place in the library, as this sync wrote it,
so each song harmonie analysed is found.

The layout, little-endian, as RockWheel reads it (apps/instant_mix_file.c);
version 1, without the last two sections, is what RockWheel's own
tools/instant_mix.py writes, and RockWheel reads both:

  header   16 numbers of 4 bytes: magic "RWIM", version, the header's size,
           songs, alike listed for each, then where tracks, index, rows and
           paths start and the paths' size, when it was made, the CRC-32 of
           all after the header; then (version 2) where sounds and styles
           start, the styles' size and how many there are
  tracks   per song: its path's place in paths, its title key, its artist's
           number, 0
  index    per song: its path's hash, its number; in order of hash
  rows     per song, `alike` of: a song's number and how alike (65535 the
           same), the most alike first; 0xFFFF after the last
  paths    each song's path on the iPod, ended by a 0
  sounds   per song: its three likeliest styles' numbers (0xFFFF none) and
           their likelihoods (255 certain), its danceability (255 the
           most), its tempo in tenths of a beat a minute
  styles   their names ("Rock---Shoegaze", as Discogs has them), each ended
           by a 0
"""

import os
import re
import struct
import threading
import time
import unicodedata
import zlib

from . import harmonie, jellyfin as jf, sounds as sounds_mod, system
from .context import C, HANGUP, STOP

FILE = ".rockbox/instant_mix.dat"
MAGIC = 0x4D495752          # "RWIM"
VERSION = 2
HEADER = struct.Struct("<IIIIIIIIIIIIIIII")
TRACK = struct.Struct("<IIHH")
INDEX = struct.Struct("<II")
ALIKE = struct.Struct("<HH")
SOUND = struct.Struct("<HHHBBBBH")
NO_TRACK = 0xFFFF
NO_ARTIST = 0xFFFF
NO_STYLE = 0xFFFF
MAX_TRACKS = 0xFFFE
ALIKE_PER_SONG = 60         # enough to keep to a genre and still have a choice
REFRESH_SECONDS = 15 * 60   # the most a sync spends asking harmonie
WAIT_AT_END = 60            # how long the end of a sync waits for it


# -- as RockWheel compares paths and songs (its tools/instant_mix.py) -------

def fnv1a(data):
    h = 0x811C9DC5
    for b in data:
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def path_hash(ipod_path):
    """of the path as the iPod gives it, A to Z as a to z"""
    return fnv1a(ipod_path.encode("utf-8").lower())


def norm(text):
    if not text:
        return ""
    text = unicodedata.normalize("NFC", str(text)).casefold()
    return re.sub(r"\s+", " ", text).strip()


def title_key(artist, title):
    """the same song in two files, never played close together; 0 for none"""
    t = norm(title)
    if not t:
        return 0
    return fnv1a((norm(artist) + "\0" + t).encode("utf-8")) or 1


# -- the file ---------------------------------------------------------------

def build(songs, alike, k=ALIKE_PER_SONG, made=None):
    """The file's bytes. songs: [(ipod path, artist, title, sound)], a sound
    being {"styles": [(style, p)], "bpm", "dance"} or None; alike: for each
    song, [(its number in songs, score)], the most alike first."""
    n = len(songs)
    if n > MAX_TRACKS:
        raise ValueError(f"{n} songs: the file holds {MAX_TRACKS} at most")
    styles = {}
    paths = bytearray()
    artists = {}
    track_recs, sound_recs, index = bytearray(), bytearray(), []
    for t, (ipod_path, artist, title, sound) in enumerate(songs):
        a = norm(artist)
        artist_id = min(artists.setdefault(a, len(artists)), NO_ARTIST) if a else NO_ARTIST
        track_recs += TRACK.pack(len(paths), title_key(artist, title), artist_id, 0)
        index.append((path_hash(ipod_path), t))
        paths += ipod_path.encode("utf-8") + b"\0"
        ids, ps = [NO_STYLE] * 3, [0] * 3
        if sound:
            for j, (style, p) in enumerate(sound.get("styles", [])[:3]):
                ids[j] = styles.setdefault(style, len(styles))
                ps[j] = max(0, min(255, round(p * 255)))
            dance = max(0, min(255, round((sound.get("dance") or 0) * 255)))
            bpm = max(0, min(0xFFFF, round((sound.get("bpm") or 0) * 10)))
        else:
            dance = bpm = 0
        sound_recs += SOUND.pack(*ids, *ps, dance, bpm)
    index.sort()
    index_recs = b"".join(INDEX.pack(h, t) for h, t in index)
    rows = bytearray()
    for t in range(n):
        lst = alike[t][:k]
        for o, score in lst:
            rows += ALIKE.pack(o, max(0, min(65535, round(score * 65535))))
        rows += ALIKE.pack(NO_TRACK, 0) * (k - len(lst))
    style_blob = b"".join(s.encode("utf-8") + b"\0" for s in sorted(styles, key=styles.get))

    tracks_off = HEADER.size
    index_off = tracks_off + len(track_recs)
    rows_off = index_off + len(index_recs)
    paths_off = rows_off + len(rows)
    sounds_off = paths_off + len(paths)
    styles_off = sounds_off + len(sound_recs)
    body = bytes(track_recs) + index_recs + bytes(rows) + bytes(paths) + bytes(sound_recs) + style_blob
    header = HEADER.pack(MAGIC, VERSION, HEADER.size, n, k, tracks_off, index_off, rows_off, paths_off,
                         len(paths), int(made if made is not None else time.time()) & 0xFFFFFFFF,
                         zlib.crc32(body) & 0xFFFFFFFF, sounds_off, styles_off, len(style_blob), len(styles))
    return header + body


def same_but_time(a, b):
    """Two files alike but for when they were made (header's 11th number)"""
    if not a or not b or len(a) != len(b) or len(a) < HEADER.size:
        return False
    return a[:40] == b[:40] and a[44:] == b[44:]


def songs_for(on_ipod, snd):
    """What goes in the file for this iPod: (songs, alike), as build() takes
    them. on_ipod: {library path: the iPod's track (.path, .artist, .title)};
    snd: a sounds.Sounds."""
    tracks = snd.tracks()
    lookup = {rel: rel for rel in on_ipod}
    number, songs, taken = {}, [], set()
    for tid in sorted(tracks):
        t = tracks[tid]
        rel = jf.map_path(t["rel"], lookup)
        if not rel or rel in taken:
            continue
        taken.add(rel)
        tr = on_ipod[rel]
        number[tid] = len(songs)
        songs.append(("/" + tr.path.lstrip("/"), tr.artist or t["artist"], tr.title or t["title"],
                      {"styles": t["styles"], "bpm": t["bpm"], "dance": t["dance"]}))
        if len(songs) >= MAX_TRACKS:
            break
    lists = snd.all_alike()
    alike = []
    for tid in sorted(number, key=number.get):
        alike.append([(number[o], s) for o, s in lists.get(tid, []) if o in number][:ALIKE_PER_SONG])
    return songs, alike


# -- in a sync ---------------------------------------------------------------

class Updater(threading.Thread):
    """Brings the library's sound up to date from harmonie while the music is
    copied, and asks harmonie to scan for new music."""

    def __init__(self, cfg, seconds=REFRESH_SECONDS):
        super().__init__(daemon=True)
        self.cfg, self.seconds = cfg, seconds
        self.enough = threading.Event()
        self.error = None          # why harmonie couldn't help, if it couldn't
        self.waiting = None        # tracks whose lists are still to come
        self.where = None

    def run(self):
        snd = None
        try:
            c = harmonie.connect(self.cfg)
            self.where = c["url"]
            try:
                harmonie.start_scan(c)
            except (harmonie.HarmonieError, OSError, ValueError):
                pass   # (a scan is a help, not a need)
            snd = sounds_mod.open_sounds()
            stop = _Either(self.enough, STOP, HANGUP)
            _, self.waiting = snd.refresh(c, seconds=self.seconds, stop=stop)
        except (harmonie.HarmonieError, OSError, ValueError) as e:
            self.error = str(getattr(e, "reason", None) or e)
        except Exception as e:  # noqa: BLE001 — a sync isn't failed for this: said in its notes
            self.error = f"{type(e).__name__}: {e}"
        finally:
            if snd:
                snd.close()


class _Either:
    """is_set() when any of the events is"""

    def __init__(self, *events):
        self.events = events

    def is_set(self):
        return any(e.is_set() for e in self.events)


def start(cfg):
    """At the start of a sync, if harmonie is set up: the Updater, running."""
    if not cfg:
        return None
    u = Updater(cfg)
    u.start()
    return u


def settle(p):
    """Let the Updater finish what it's doing (up to WAIT_AT_END), and say in
    the sync's notes if harmonie couldn't be asked. True if there's sound to
    use."""
    u = getattr(p, "harmonie", None)
    if u is None:
        return False
    if getattr(u, "settled", False):
        return os.path.exists(sounds_mod.path())
    u.settled = True
    # a short sync leaves it little time: it goes on a while, then stops
    # where it is (all it got so far is kept)
    u.join(WAIT_AT_END)
    if u.is_alive():
        u.enough.set()
        u.join(30)
    if u.error:
        p.notes.append(("info", f"couldn't reach harmonie ({u.error}): Instant Mix and the "
                                "mixes use what was known at the last sync."))
    elif u.waiting:
        p.notes.append(("info", f"{u.waiting:,} song(s) are still to be compared by harmonie: "
                                "they'll be in Instant Mix after the next sync or two."))
    return os.path.exists(sounds_mod.path())


def write(p, on_ipod):
    """At the end of a sync to a RockWheel iPod, once Apple's database is
    saved: the Instant Mix file for the songs now on it. Unchanged files
    aren't written again."""
    if not C.rockwheel or not settle(p):
        return
    p.stage = "Writing Instant Mix"
    snd = sounds_mod.open_sounds()
    try:
        songs, alike = songs_for(on_ipod, snd)
    finally:
        snd.close()
    if not songs:
        return
    data = build(songs, alike)
    dest = os.path.join(C.dest, FILE)
    try:
        with open(dest, "rb") as f:
            if same_but_time(f.read(), data):
                return
    except OSError:
        pass
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    system.write_atomic(dest, data)
    p.mix_songs = len(songs)
