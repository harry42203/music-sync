# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Plays and favourites, on every player that records them: Apple's firmware
(its database) and Rockbox (its play log, and its Favourites playlist).

With Jellyfin set up they're synced both ways: each side gets the other's
new plays, and a favourite changed on either side since last time wins. A
play is only ever sent once (the agreed counts are saved before anything is
sent, and updated as each play goes). Without Jellyfin they're simply kept
on the player."""

import hashlib
import os
import posixpath
import re
import time
import urllib.error

from . import jellyfin as jf, paths, system
from .context import C, HANGUP

ROCKBOX_LOG = ".rockbox/playback.log"
# A play logged by Rockbox counts if at least half the track (or 4 minutes) played.
PLAYED_SHARE, PLAYED_MS = 0.5, 240_000
FIVE_STARS = 100
PLAYS_FILE = "plays.json"   # plain-folder players: the plays and favourites kept on the player


def norm_path(line, base=""):
    """A path from a Rockbox playlist or log -> a path from the top of the
    drive, without the leading "/" ("Music/Artist/Album/07 - Song.mp3")."""
    path = re.sub(r"^/<[^>]*>", "", line.strip().replace("\\", "/"))
    if not path.startswith("/"):
        path = posixpath.normpath(posixpath.join(base, path))
    return path.lstrip("/")


def read_rockbox_log(state):
    """Plays in Rockbox's play log (Settings → Playback Settings → Logging)
    not yet counted: [(time, path on the player)], plus the log's size and
    checksum to record once they're saved."""
    try:
        with open(os.path.join(C.dest, ROCKBOX_LOG), "rb") as f:
            data = f.read()
    except OSError:
        return [], None
    done = state.get("log") or {}
    start = 0
    n = done.get("bytes", 0)
    if n and len(data) >= n and hashlib.sha1(data[:n]).hexdigest() == done.get("sha1"):
        start = n   # counted last time (the log couldn't be cleared then)
    plays = []
    for line in data[start:].decode("utf-8", "replace").splitlines():
        parts = line.split(":", 3)
        if len(parts) != 4 or not all(p.isdigit() for p in parts[:3]):
            continue
        stamp, elapsed, length = (int(p) for p in parts[:3])
        if length <= 0 or (elapsed < length * PLAYED_SHARE and elapsed < PLAYED_MS):
            continue   # skipped, not played
        # Rockbox's clock has no time zone: its timestamp is local wall time
        when = time.mktime(time.gmtime(stamp)) if stamp else time.time()
        plays.append((when, norm_path(parts[3])))
    return plays, {"bytes": len(data), "sha1": hashlib.sha1(data).hexdigest()}


def clear_rockbox_log(counted):
    """Once its plays are saved: empty the log (unless more was added since)."""
    if not counted:
        return False
    log = os.path.join(C.dest, ROCKBOX_LOG)
    try:
        if os.path.getsize(log) == counted["bytes"]:
            with open(log, "w"):
                pass
            return True
    except OSError:
        pass
    return False


def read_playlist_paths(path, base):
    """Paths (from the top of the drive, lower case) in a playlist on the
    player as it is now, or None if there isn't one."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    return {norm_path(ln, base).lower() for ln in lines if ln.strip() and not ln.startswith("#")}


def reconcile_track(p, rel, tr, entry, j):
    """Bring one track's plays and favourite into line between the player
    and Jellyfin. tr has .plays, .rating (100 = favourite) and .last_played;
    entry holds what both agreed last time ("plays", "fav").

    Plays: the player ends up with Jellyfin's count plus its own new plays,
    and those new plays are sent to Jellyfin after the player's record is
    saved. Favourites: a change on either side since last time wins."""
    item, jplays, jfav, jlast = j[:4]
    agreed = entry.get("plays")
    if agreed is None:
        agreed = min(tr.plays, jplays)
    new_here = max(0, tr.plays - agreed)
    if tr.plays != jplays + new_here:
        p.jf_pulled += max(0, jplays - agreed)
        tr.plays = jplays + new_here
    if jlast > tr.last_played:
        tr.last_played = jlast
    p.commit["plays"][rel] = jplays
    if new_here:
        p.outbox_plays.append((rel, item, new_here, tr.last_played or int(time.time())))

    here = tr.rating >= FIVE_STARS
    last = entry.get("fav")
    if last is None:              # new to the sync: a favourite on either side counts
        last = jfav
        want = here or jfav
    elif here != last and jfav == last:
        want = here               # changed on the player
    elif jfav != last and here == last:
        want = jfav               # changed in Jellyfin
    else:
        want = here
    if want != here:
        tr.rating = FIVE_STARS if want else 0
        p.jf_favs_in += 1
    if want != jfav:
        p.outbox_favs.append((rel, item, want))
    else:
        p.commit["favs"][rel] = want


def new_commit():
    return {"tracks": {}, "removed": [], "plays": {}, "favs": {}}


def apply_commit(state, pend):
    """Record what was agreed (and which tracks came and went) in the state."""
    tracks = state["tracks"]
    for rel, entry in pend.get("tracks", {}).items():
        tracks[rel] = dict(tracks.get(rel, {}), **entry)
    for rel, genre in pend.get("genres", {}).items():
        if rel in tracks:
            tracks[rel]["genre"] = genre
    for rel, fields in pend.get("fields", {}).items():   # (iPods: gapless, lyrics, Sound Check)
        if rel in tracks:
            tracks[rel].update(fields)
    for rel in pend.get("removed", []):
        tracks.pop(rel, None)
    for rel, n in pend.get("plays", {}).items():
        if rel in tracks:
            tracks[rel]["plays"] = n
    for rel, fav in pend.get("favs", {}).items():
        if rel in tracks:
            tracks[rel]["fav"] = fav
    if "playlists" in pend:
        state["playlists"] = pend["playlists"]
    if "log" in pend:
        state["log"] = pend["log"]
    for key in ("smart", "new_lyrics"):   # (iPods: smart playlists made; the New Lyrics playlist)
        if key in pend:
            state[key] = pend[key]
    if pend.get("redo_art") is False:   # (iPods: the cover art was made again after a restore)
        state.pop("redo_art", None)


def send_to_jellyfin(p, save):
    """Send the player's new plays and favourite changes to Jellyfin, after
    its own record is saved (so a play is only ever sent once). save()
    records progress on the player."""
    if p.jf is not None:
        p.jf_sent = 0
    if p.jf is None or not (p.outbox_plays or p.outbox_favs) or HANGUP.is_set():
        return
    cfg, uid, tracks = p.jf_cfg, p.jf_uid, p.state["tracks"]
    sent = favs = 0
    p.stage = "Sending plays and favourites to Jellyfin"
    try:
        for rel, item, n, when in p.outbox_plays:
            for _ in range(n):
                jf.add_play(cfg, uid, item, when)
                tracks[rel]["plays"] = tracks[rel].get("plays", 0) + 1
                sent += 1
                if sent % 25 == 0:
                    save()
        for rel, item, fav in p.outbox_favs:
            jf.set_favourite(cfg, uid, item, fav)
            tracks[rel]["fav"] = fav
            favs += 1
    except (OSError, urllib.error.URLError) as e:
        p.notes.append(("warn", f"Jellyfin stopped answering ({e}); the rest is sent next sync"))
    finally:
        save()
        p.jf_sent = sent
    if sent or favs:
        p.notes.append(("done", f"Sent {sent:,} play(s) and {favs:,} favourite change(s) to Jellyfin"))


def summary_note(p):
    bits = []
    sending = sum(n for _, _, n, _ in p.outbox_plays)
    if sending:
        bits.append(f"{sending:,} play(s) to send")
    if p.jf_pulled:
        bits.append(f"{p.jf_pulled:,} play(s) from Jellyfin added to the {C.name}")
    if p.outbox_favs or p.jf_favs_in:
        bits.append(f"{len(p.outbox_favs) + p.jf_favs_in:,} favourite change(s)")
    if bits:
        p.notes.append(("info", "Jellyfin: " + ", ".join(bits)))


# ------------------------------------------------------------------ plain-folder players

class StoredTrack:
    """A track's plays and favourite as kept on a plain-folder player
    (the same shape as an iPod database track, for reconcile_track)."""

    def __init__(self, entry):
        self.e = entry

    plays = property(lambda self: self.e.get("count", 0),
                     lambda self, n: self.e.__setitem__("count", max(int(n), 0)))
    rating = property(lambda self: FIVE_STARS if self.e.get("star") else 0,
                      lambda self, v: self.e.__setitem__("star", v >= FIVE_STARS))
    last_played = property(lambda self: self.e.get("last", 0),
                           lambda self, t: self.e.__setitem__("last", int(t)))


def store_path():
    return os.path.join(paths.device_dir(C.dest), PLAYS_FILE)


def load_store():
    """{tracks: {library path: {count, star, last, plays (agreed with
    Jellyfin), fav (agreed)}}, log: Rockbox's log as counted, favs_written:
    the Favourites playlist as last written}."""
    import json
    try:
        with open(store_path(), encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    state.setdefault("tracks", {})
    return state


def save_store(state):
    import json
    system.write_atomic(store_path(), json.dumps(state, ensure_ascii=False, separators=(",", ":"))
                        .encode("utf-8"))
