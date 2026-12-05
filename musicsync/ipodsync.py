# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Syncing an iPod with Apple's firmware: files in Apple's layout, listed in
its database (via libgpod), with cover art, playlists, Sound Check, and plays
and favourites both ways. Rockbox, if it's on the iPod too, plays the same
files from its own database: its play log and Favourites playlist are merged
into Apple's database first, so everything is synced from one place.

What Music Sync knows about the iPod is kept on the iPod itself
(.musicsync/ipod-state.json):
  tracks: {library path: {path on the iPod, source time, cover time, plays
           and favourite as last agreed with Jellyfin}}
  playlists: database playlists Music Sync made; rockbox_favs: the
  Favourites playlist as last written for Rockbox; log: how much of Rockbox's
  play log has been counted; pending: a database write in progress."""

import collections
import concurrent.futures
import datetime
import json
import os
import random
import shutil
import string

from . import (backups, engine, genres, gpod, instantmix, ipodcheck, jellyfin as jf, media, mp3info, paths, plays, podcasts, room,
               runner, skiplist, suggest, system)
from .context import C, HANGUP, STOP
from .gpod import FIVE_STARS, ITUNESDB, SPL, GpodError, IpodDB
from .library import same_time
from .runner import AUDIO_ACTIONS, Job

STATE_FILE = "ipod-state.json"

# Lyrics for tracks already on the iPod: this many each sync (favourites and
# the most played first), so they're all done over a few syncs
LYRICS_PER_SYNC = 200
NEW_LYRICS = "New Lyrics"   # the tracks that got lyrics at the last sync that gave any

# Smart playlists, made in Apple's database and kept up to date by the iPod
# itself as you listen: (name, rules (all must match), (most tracks, which
# first)). Rules: (field, test, value, units of time or 0); every one is
# music only (not podcasts).
SMART_PLAYLISTS = [
    ("Recently Added", [(SPL.DATE_ADDED, SPL.IN_THE_LAST, 30, SPL.DAY)], (100, SPL.RECENTLY_ADDED)),
    ("Most Played", [(SPL.PLAYCOUNT, SPL.MORE_THAN, 0, 0)], (25, SPL.MOST_PLAYED)),
    ("Recently Played", [(SPL.LAST_PLAYED, SPL.IN_THE_LAST, 2, SPL.WEEK)], (50, SPL.RECENTLY_PLAYED)),
    ("Never Played", [(SPL.PLAYCOUNT, SPL.IS, 0, 0)], (100, SPL.RANDOM)),
    ("Not Heard in a While", [(SPL.PLAYCOUNT, SPL.MORE_THAN, 0, 0),
                              (SPL.LAST_PLAYED, SPL.NOT_IN_THE_LAST, 6, SPL.MONTH)], (100, SPL.RANDOM)),
]
MUSIC_ONLY = (SPL.MEDIA_KIND, SPL.HAS, SPL.MUSIC, 0)
LEGACY_STATE = "iPod_Control/nano-sync/state.json"   # where nano-sync kept it


def state_path():
    return os.path.join(paths.device_dir(C.dest), STATE_FILE)


def load_state(move=True):
    """move: bring nano-sync's record over to .musicsync (not for a preview,
    which changes nothing)."""
    path = state_path()
    legacy = os.path.join(C.dest, *LEGACY_STATE.split("/"))
    if not os.path.exists(path) and os.path.exists(legacy) and not move:
        path = legacy
    elif not os.path.exists(path) and os.path.exists(legacy):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copyfile(legacy, path)   # (moved once the copy is safely there)
        try:
            os.remove(legacy)
            os.rmdir(os.path.dirname(legacy))
        except OSError:
            pass
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    state.setdefault("tracks", {})
    state.setdefault("playlists", [])
    return state


def save_state(state):
    system.write_atomic(state_path(), json.dumps(state, ensure_ascii=False, separators=(",", ":"))
                        .encode("utf-8"))


def db_fingerprint():
    try:
        st = os.stat(os.path.join(C.dest, ITUNESDB))
        return [st.st_size, st.st_mtime_ns]
    except OSError:
        return None


def settle_pending(state, save=True):
    """If the last sync stopped between saving the database and recording that
    it had (it saves a note first), finish recording it now, so nothing is
    counted twice. If the database wasn't saved, the note is dropped and those
    changes are simply worked out again."""
    pend = state.pop("pending", None)
    if pend is None:
        return
    if db_fingerprint() != pend.get("db"):
        plays.apply_commit(state, pend)
    if save:
        save_state(state)


def new_path(used, dirs, ext):
    """A new file name like iTunes uses: iPod_Control/Music/F12/KCDI.mp3."""
    while True:
        name = "".join(random.choice(string.ascii_uppercase) for _ in range(4))
        path = f"iPod_Control/Music/F{random.randrange(dirs):02d}/{name}{ext}"
        if path.lower() not in used and not os.path.exists(engine.full(path)):
            used.add(path.lower())
            return path


def choose_action(src, ext):
    """(what to do with a library file, the extension it gets on the iPod)."""
    prof = C.prof
    if ext == ".mp3":
        return "mp3-copy", ".mp3"
    if engine.is_lossless(src, ext):
        return ("alac", ".m4a") if prof.allow_lossless else ("mp3-enc", ".mp3")
    if ext in (".m4a", ".aac") and prof.keep_lossy:
        return "m4a-copy", ".m4a"         # AAC: Apple's firmware plays it as it is
    return "mp3-enc", ".mp3"              # Ogg, Opus (Apple's firmware can't play them)


def plan(skip, db, state, rebuild=False, progress=None, wanted=None, redo_art=None):
    """Like engine.plan(), for Apple's layout. Returns (jobs, library paths
    to remove, stats, warnings, {library path: path on the iPod}, lyrics
    files expected, {library path: old path} for tracks changing format)."""
    stats = collections.Counter()
    todo, warnings, card_for, seen, lrcs, repath = [], [], {}, set(), set(), {}
    catch_up = []   # tracks already on the iPod whose lyrics are new: ((favourite, plays), where, n, job)
    embed = C.prof.ipod_lyrics
    known = state["tracks"]
    used = set(db.by_path) | {e["path"].lower() for e in known.values() if e.get("path")}
    no_art = media.load_no_art()
    skipped = skiplist.matcher(skip)
    for root, files in engine.walk_library():
        tracks = []
        for name in files:
            src = C.lib.join(root, name)
            rel = engine.lib_rel(src)
            ext = os.path.splitext(name)[1].lower()
            if ext not in media.AUDIO_EXT:
                continue
            C.seen.append(rel)
            if skipped(rel):
                stats["skipped"] += 1
                continue
            if wanted and not wanted(rel):
                stats["not_listed"] += 1
                continue
            tracks.append((src, rel, name) + choose_action(src, ext))
        if not tracks:
            continue
        # The album's cover: its image in the library, or the art in its
        # first track. Tracks loose at the top or directly in an artist's
        # folder each keep their own art.
        folder_rel = engine.lib_rel(root)
        loose = root == C.src or "/" not in folder_rel
        album_cover = None if loose else (media.art_source(root, files, C.lib.join) or tracks[0][0])
        for src, rel, name, action, ext in tracks:
            cover = src if loose else album_cover
            try:
                cover_time = C.lib.mtime(cover)
            except OSError:
                cover, cover_time = None, 0
            if cover and same_time(no_art.get(cover), cover_time):
                cover, cover_time = None, 0
            seen.add(rel)
            stats["tracks"] += 1
            if progress and stats["tracks"] % 50 == 0:
                progress(stats["tracks"])
            entry = known.get(rel) or {}
            path = entry.get("path")
            needs = True
            if path and os.path.splitext(path)[1].lower() != ext:
                # a different format now (lossless allowed, say): a new file,
                # which takes over the old one's plays and rating
                old = path
                path = os.path.splitext(path)[0] + ext
                if path.lower() in used or os.path.exists(engine.full(path)):
                    path = new_path(used, db.musicdirs, ext)
                used.add(path.lower())
                repath[rel] = old
            elif path and not rebuild:
                try:
                    needs = (not intact(db.get(path), engine.full(path))
                             or C.lib.mtime(src) > entry.get("mtime", 0)
                             or cover_time > entry.get("art", 0))
                except OSError:
                    needs = True
            if not path:
                path = new_path(used, db.musicdirs, ext)
            card_for[rel] = path
            shown = engine.sanitize(engine.numbered_name(os.path.splitext(rel)[0] + ext))
            artist = shown.split("/", 1)[0] if "/" in shown else "(loose files)"
            lrc = engine.lyrics_for(root, files, name) if embed or C.prof.lyrics else None
            job = Job(action, src, engine.full(path), shown, artist, cover,
                      lrc if embed and ext == ".mp3" else None)   # (the words go inside the MP3)
            if needs:
                todo.append(job)
            else:
                stats["uptodate"] += 1
                if redo_art is not None:
                    redo_art[rel] = (path, cover)   # (its picture is made again; see redo_art)
                if job.lyrics and lyrics_due(entry, job.lyrics):
                    tr = db.get(path)
                    rank = (tr.rating >= FIVE_STARS, tr.plays) if tr else (False, 0)
                    catch_up.append((rank, len(todo), len(catch_up), job))
            if C.prof.lyrics and C.rockbox:
                if lrc:
                    # next to the music file, where Rockbox looks for it
                    lrc_card = os.path.splitext(path)[0] + ".lrc"
                    lrcs.add(lrc_card)
                    try:
                        lneeds = needs or rebuild or C.lib.mtime(lrc) > os.path.getmtime(engine.full(lrc_card))
                    except OSError:
                        lneeds = True
                    if lneeds:
                        todo.append(Job("lyrics", lrc, engine.full(lrc_card), shown[:-len(ext)] + ".lrc", artist))
    # Lyrics for tracks already on the iPod: a few hundred each sync, written
    # again from the library with their lyrics inside (favourites first, then
    # the most played), each in its place in its album
    catch_up.sort(key=lambda c: c[0], reverse=True)
    chosen = catch_up[:LYRICS_PER_SYNC]
    for _rank, where, _n, job in sorted(chosen, key=lambda c: (c[1], c[2]), reverse=True):
        todo.insert(where, job)
    stats["uptodate"] -= len(chosen)
    stats["lyrics_now"], stats["lyrics_later"] = len(chosen), len(catch_up) - len(chosen)
    removed = sorted(rel for rel in known if rel not in seen)
    media.save_codecs()
    stats["albums"] = len({os.path.dirname(j.src) for j in todo})
    return todo, removed, stats, warnings, card_for, lrcs, repath


def back_up(p):
    """A copy of the iPod's database as it is before this sync, on this
    computer (see backups.py). A failure is only a warning."""
    tracks = p.ipod.tracks()
    episodes = sum(1 for tr in tracks if podcasts.is_episode(tr))
    try:
        if backups.take(C.prof.id, C.dest, p.state, len(tracks) - episodes, episodes):
            p.backed_up = True
    except OSError as e:
        p.notes.append(("warn", f"couldn't back up the iPod's database on this computer ({e})"))


def lyrics_due(entry, lrc):
    """Whether a track on the iPod is waiting for the lyrics in this .lrc
    file (it hasn't had them, or the file has changed since)."""
    try:
        when = C.lib.mtime(lrc)
    except OSError:
        return False
    done = entry.get("lyrics")
    return done is None or (when > done and not same_time(when, done))


def orphans(db, state, keep):
    """Files in iPod_Control/Music that nothing refers to (e.g. left by a sync
    that was cut off before it could save the database)."""
    known = set(db.by_path) | {e["path"].lower() for e in state["tracks"].values() if e.get("path")}
    known |= {k.lower() for k in keep}
    music = os.path.join(C.dest, "iPod_Control", "Music")
    found = []
    try:
        folders = sorted(os.listdir(music))
    except OSError:
        return found
    for folder in folders:
        full = os.path.join(music, folder)
        if not os.path.isdir(full):
            continue
        for name in sorted(os.listdir(full)):
            rel = f"iPod_Control/Music/{folder}/{name}"
            if os.path.isfile(os.path.join(full, name)) and rel.lower() not in known:
                found.append(rel)
    return found


def merge_rockbox(p):
    """Rockbox's plays and favourites go into the iPod's database first, so
    from there everything is synced from one place. (Not with RockWheel: it
    records plays and ratings in Apple's own Play Counts, which are read with
    the database, so its play log would count them twice.)"""
    if C.rockwheel:
        return
    db, state = p.ipod, p.state
    log, p.rb_log = plays.read_rockbox_log(state)
    for when, path in log:
        tr = db.get(path)
        if tr and not podcasts.is_episode(tr):   # (episodes: see podcasts.py)
            tr.plays += 1
            tr.last_played = max(tr.last_played, int(when))
            p.rb_plays += 1
    # Favourites: tracks added to the Favourites playlist in Rockbox get five
    # stars; tracks taken out of it lose them
    now = plays.read_playlist_paths(engine.full(engine.favourites_card()), C.prof.playlist_dir)
    before = state.get("rockbox_favs")
    if now is not None and before is not None:
        before = set(before)
        for path in now - before:
            tr = db.get(path)
            if tr and tr.rating < FIVE_STARS:
                tr.rating = FIVE_STARS
                p.rb_favs += 1
        for path in before - now:
            tr = db.get(path)
            if tr and tr.rating >= FIVE_STARS:
                tr.rating = 0
                p.rb_favs += 1


def prepare(mode, skip, progress=None):
    """Open the iPod's database, plan, and gather plays, favourites and
    playlists from Rockbox and Jellyfin."""
    preview = mode == "preview"
    prof = C.prof
    try:
        db = IpodDB(C.dest, prof.ipod_model, create="memory" if preview else True)
    except GpodError as e:
        raise engine.SyncError(str(e)) from None
    try:
        p = engine.new_state(mode)
        state = load_state(move=not preview)
        settle_pending(state, save=not preview)
        p.ipod, p.state = db, state
        if not preview and not db.created:
            back_up(p)
        engine.gather_jellyfin(p, want_lists=prof.playlists or prof.scope == "playlists",
                               want_favs=prof.scope == "playlists", want_library=prof.plays or prof.sound_check)
        # (after a back-up was restored, the next sync makes the cover art again: see backups.py)
        p.redo_art = {} if mode == "art" or (state.get("redo_art") and not preview) else None
        try:
            todo, removed, stats, warnings, card_for, lrcs, repath = plan(
                skip, db, state, mode == "rebuild", progress, engine.wanted_filter(p), p.redo_art)
        except OSError as e:
            raise engine.SyncError(f"Couldn't read part of the library ({e}). Check the music source "
                                   "and try again. Nothing on the iPod was changed.") from None
        if not stats["tracks"] and not stats["skipped"] and not stats["not_listed"]:
            raise engine.SyncError(f"Found no music in {C.src}, so nothing was changed.")
        if not preview:
            engine.save_kept(p)
        p.notes += engine.listed_notes(p)
        p.todo, p.stats, p.card_for, p.removed_tracks, p.repath = todo, stats, card_for, removed, repath
        p.skip = skip
        p.expected = set(lrcs)
        p.notes[:0] = [("warn", w) for w in warnings]
        if db.created:
            p.notes.append(("info", "Set up a new music database on the iPod"))
        if C.rockwheel:
            p.notes.append(("info", f"RockWheel {C.rockwheel} is on this iPod: it plays from Apple's database "
                                    "(no Rockbox playlist copies), with its plays and ratings in Apple's Play Counts"))
        if db.identity.changes and not preview:
            p.notes.append(("info", "Recording " + db.identity.changes_text() + " in its SysInfo, for "
                                    "libgpod" + (" to sign its database with" if db.identity.signed else "")))
        if p.redo_art:
            albums = len({cover for _path, cover in p.redo_art.values() if cover})
            why = ", as the database was restored from a back-up" if mode != "art" else ""
            p.notes.append(("info", f"Cover art: every track's picture is made again from the library{why} "
                                    f"({albums:,} album covers; a few minutes)"))
        elif state.get("redo_art"):
            p.notes.append(("info", "The database was restored from a back-up: the next sync makes every "
                                    "track's picture again"))
        if stats["lyrics_now"]:
            later = stats["lyrics_later"]
            p.notes.append(("info", f"Lyrics: adding them to {stats['lyrics_now']:,} track(s) already on the iPod "
                                    "(favourites and the most played first)"
                                    + (f"; {later:,} more over the next syncs" if later else "")))
        if not db.artwork:
            p.notes.append(("warn", "libgpod doesn't recognise this iPod's model, so Apple's firmware "
                                    "won't show cover art" + (" (Rockbox still will)" if C.rockbox else "")
                                    + ". Enter its model number in its player settings: on the iPod, "
                                      "Settings → About shows it"))
        need = gpod.COVER_SIZE.get(db.identity.generation, 0) if db.artwork else 0
        if prof.art_size < need:
            p.notes.append(("warn", f"Album art is made {prof.art_size} px across, smaller than this iPod's "
                                    f"{need} px Now Playing picture, so it looks soft: set Art size to {need} "
                                    "in its player settings, then Redo Cover Art"))
        if prof.track_limit and stats["tracks"] > prof.track_limit:
            p.notes.append(("warn", f"{stats['tracks']:,} tracks is over this player's "
                                    f"{prof.track_limit:,} limit; add more to the skip list"))
        p.remove_files = []
        owned = engine.load_manifest()
        p.owned = owned if owned is not None else engine.adopt_existing(p.expected)
        keep_lists = {f for f in p.owned if f.lower().endswith((".m3u", ".m3u8"))}
        p.stale = engine.stale_files(p.owned, p.expected, keep_lists) + orphans(db, state, p.owned | p.expected)
        audio = sum(1 for job in todo if job.action in AUDIO_ACTIONS)
        room.check(p, art_each=gpod.ART_BYTES.get(db.identity.generation, 0) if db.artwork else 0,
                   on_ipod=True, tracks_after=stats["uptodate"] + audio)

        if prof.plays:
            merge_rockbox(p)
            stock = sum(tr.recent_plays for tr in db.tracks() if not podcasts.is_episode(tr))
            if stock or p.rb_plays or p.rb_favs:
                bits = []
                if stock:
                    bits.append(f"{stock:,} play(s) on the iPod" if C.rockwheel
                                else f"{stock:,} play(s) on Apple's firmware")
                if p.rb_plays:
                    bits.append(f"{p.rb_plays:,} play(s) in Rockbox")
                if p.rb_favs:
                    bits.append(f"{p.rb_favs:,} favourite change(s) in Rockbox")
                p.notes.append(("info", "Since last sync: " + ", ".join(bits)))
        if p.jf_cfg is not None and (prof.plays or prof.sound_check):
            try:
                found = jf.library(p.jf_cfg, p.jf_uid, set(card_for))
            except (OSError, ValueError, jf.JellyfinError, KeyError) as e:
                what = "plays and favourites" if prof.plays else "loudness figures (for Sound Check)"
                p.notes.append(("warn", f"couldn't get {what} from Jellyfin ({e}); they're synced next time"))
            else:
                p.jf = found if prof.plays else None
                p.jf_gain = {rel: j[4] for rel, j in found.items() if j[4] is not None}
        if p.jf_lists is not None and prof.playlists:   # (what the preview shows)
            lists = [(n, t) for n, t in p.jf_lists if n != jf.FAVOURITES_NAME]
            p.built, _ = engine.build_playlists(lists, card_for, p.jf_cfg["user"])
        podcasts.plan(p, mode)
        return p
    except BaseException:
        db.close()
        raise


def apply(p):
    """Remove what's gone from the library and bring the tracks already on the
    iPod into line with Jellyfin (in memory; saved by finish)."""
    db, state = p.ipod, p.state
    p.owned |= p.expected
    engine.save_manifest(p.owned)
    for card in p.stale:
        try:
            os.remove(engine.full(card))
            p.removed += 1
        except FileNotFoundError:
            pass
        except OSError as e:
            p.notes.append(("warn", f"couldn't remove {card}: {e}"))
        p.owned.discard(card)
    for rel in p.removed_tracks:
        entry = state["tracks"].get(rel, {})
        tr = db.get(entry.get("path", ""))
        if tr:
            db.remove(tr)
        if entry.get("path"):
            p.remove_files.append(entry["path"])
        p.commit["removed"].append(rel)
        p.removed += 1
    if p.jf is not None:
        for rel, entry in state["tracks"].items():
            tr = db.get(entry.get("path", ""))
            if tr and rel in p.jf and rel not in p.commit["removed"] and rel not in p.repath:
                plays.reconcile_track(p, rel, tr, entry, p.jf[rel])
        plays.summary_note(p)
    podcasts.apply(p)
    if p.removed:
        p.notes.insert(0, ("info", f"Removed {p.removed:,} track(s) and file(s) {engine.removed_why()}"))
    p.notes.insert(0, ("info", f"{engine.todo_text(p)} to write, {p.stats['uptodate']:,} already on the iPod"))


def finish(p):
    """Add what was written to the iPod's database, rebuild the playlists, save
    the database, then send plays and favourites to Jellyfin."""
    db, state = p.ipod, p.state
    if db is None or db.db is None:
        return
    prof = C.prof
    pend = p.commit
    p.stage = f"Adding {len(p.written):,} track(s) to Apple's database"
    vanished = []
    for job, meta in p.written:
        rel = engine.lib_rel(job.src)
        path = os.path.relpath(job.dst, C.dest).replace(os.sep, "/")
        if not os.path.exists(job.dst):
            # Written, but gone from the iPod since (its drive dropped out, or
            # lost what was written): left out of the database, so the next
            # sync writes it again, rather than the whole save failing
            vanished.append(job)
            continue
        if not prof.sound_check:
            meta = dict(meta, gain=None)
        tr = db.get(path)
        new = tr is None
        if new:
            tr = db.add(path, meta)
            old = db.get(p.repath.get(rel, ""))
            if old is not None:
                # the same track in a new format: it keeps its history
                tr.plays, tr.rating, tr.last_played = old.plays, old.rating, old.last_played
                db.remove(old)
                p.remove_files.append(p.repath[rel])
                new = False
        else:
            db.update(tr, meta)
        cover = p.covers.get(job.cover) if job.cover else None
        db.set_cover(tr, cover)
        try:
            art = C.lib.mtime(job.cover) if cover else 0
            pend["tracks"][rel] = {"path": path, "mtime": C.lib.mtime(job.src), "art": art}
        except OSError:
            pend["tracks"][rel] = {"path": path, "mtime": 0, "art": 0}
        entry = pend["tracks"][rel]
        entry["genre"] = meta.get("genre", "")   # (the tag as it is, for one_genre_each)
        entry["sc"] = "tag" if meta.get("gain") is not None else "none"   # (see jellyfin_sound_check)
        if "gapless" in meta:
            entry["gapless"] = bool(meta["gapless"])
        entry["lyrics"] = None   # (when the lyrics went in: the .lrc file's time; None: still to come)
        if job.lyrics and meta.get("lyrics") is not None:
            try:
                entry["lyrics"] = C.lib.mtime(job.lyrics)
            except OSError:
                pass
            if meta["lyrics"]:
                p.got_lyrics.append(rel)
        if p.jf is not None and rel in p.jf and (new or rel in p.repath):
            plays.reconcile_track(p, rel, tr, state["tracks"].get(rel, {}), p.jf[rel])
    if vanished:
        p.notes.append(("warn", f"{len(vanished):,} track(s) written this sync were gone from the iPod "
                                f"by the end (e.g. {vanished[0].rel}): its drive may have dropped out. "
                                "They're written again at the next sync."))
        if engine.player_gone():
            raise engine.PlayerGone()
    if p.redo_art:
        redo_art(p, db)
    elif p.redo_art is not None and not (STOP.is_set() or HANGUP.is_set()):
        pend["redo_art"] = False   # (every track was written this sync, so its picture is new anyway)

    # Playlists: Favourites (the five-star tracks) and Jellyfin's, for both
    # Apple's firmware (in the database) and Rockbox (.m3u8 files)
    on_ipod = {}
    for rel, entry in list(state["tracks"].items()) + list(pend["tracks"].items()):
        if rel not in pend["removed"] and entry.get("path"):
            tr = db.get(entry["path"])
            if tr:
                on_ipod[rel] = tr
    one_genre_each(p, on_ipod)
    record_skips(on_ipod)
    jellyfin_sound_check(p, on_ipod)
    fill_gapless(p, on_ipod)
    p.listens = sum(tr.plays for tr in on_ipod.values() if not podcasts.is_episode(tr))
    wanted = {}
    if prof.favourites:
        wanted[jf.FAVOURITES_NAME] = [on_ipod[rel] for rel in sorted(on_ipod, key=engine.natural_key)
                                      if on_ipod[rel].rating >= FIVE_STARS]
    if prof.ipod_lyrics:
        new_lyrics(p, on_ipod, wanted)
    smart = SMART_PLAYLISTS if prof.smart_playlists else []
    pend["smart"] = db.set_smart_playlists([(name, [MUSIC_ONLY, *rules], limit) for name, rules, limit in smart],
                                           state.get("smart", []))
    jf_lists = p.jf_lists is not None or not prof.playlists   # (otherwise Jellyfin's are left as they are)
    if p.jf_lists is not None and prof.playlists:
        lookup = {rel: rel for rel in on_ipod}
        taken = {jf.FAVOURITES_NAME.lower(), NEW_LYRICS.lower()} | {name.lower() for name, _r, _l in smart}
        for name, tracks in p.jf_lists:
            if name == jf.FAVOURITES_NAME:
                continue
            title = engine.sanitize(jf.playlist_title(name, p.jf_cfg["user"]).replace("/", "_"))
            base, n = title, 2
            while title.lower() in taken:
                title, n = f"{base} ({n})", n + 1
            taken.add(title.lower())
            wanted[title] = [on_ipod[r] for r in (jf.map_path(path, lookup) for path, *_ in tracks) if r]
    managed = state.get("playlists", [])
    db.set_playlists(wanted, managed if jf_lists else [m for m in managed if m in wanted])
    pend["playlists"] = sorted(set(wanted) | (set() if jf_lists else set(managed)))
    pend["log"] = p.rb_log or state.get("log")

    # Save the database. A note goes on the iPod first, so if the sync is cut
    # off between the two, the next sync knows whether the save happened.
    podcasts.save_with_ipod_db(p)
    pend["db"] = db_fingerprint()
    state["pending"] = pend
    save_state(state)
    p.stage = ("Saving Apple's database and making its cover art (this can take a few "
               "minutes after a big sync)")
    try:
        db.write()
    except GpodError as e:
        state.pop("pending", None)
        save_state(state)
        p.notes.append(("warn", str(e)))
        return
    state.pop("pending", None)
    plays.apply_commit(state, pend)
    save_state(state)
    for path in p.remove_files:
        try:
            os.remove(engine.full(path))
        except OSError:
            pass
    # Rockbox's plays are in the database now: clear its log
    if plays.clear_rockbox_log(p.rb_log):
        state["log"] = None
        save_state(state)

    # RockWheel's Instant Mix file, for the songs now on the iPod (after the
    # database: it names the songs as the database has them)
    try:
        instantmix.write(p, on_ipod)
    except Exception as e:  # noqa: BLE001 — the music is done: say so and finish as usual
        p.notes.append(("warn", f"couldn't write Instant Mix: {e} (details in {engine.error_log()})"))
        engine.log_error()

    # Rockbox's copies of the playlists, if it's installed (not New Lyrics:
    # it's for checking the lyrics on Apple's Now Playing screen; not for
    # RockWheel, which shows the playlists in Apple's database)
    if C.rockbox and not C.rockwheel:
        p.stage = "Writing the playlists for Rockbox"
        p.built = {f"{prof.playlist_dir}/{name}{prof.playlist_ext}":
                   [(tr.path, tr.title, tr.artist, tr.seconds) for tr in tracks]
                   for name, tracks in wanted.items() if name != NEW_LYRICS}
        p.prune_playlists = jf_lists
        try:
            p.playlists = engine.write_playlists(p)
            favs = p.built.get(engine.favourites_card())
            state["rockbox_favs"] = sorted(path.lower() for path, *_ in favs) if favs is not None else None
            save_state(state)
        except OSError as e:
            p.notes.append(("warn", f"couldn't write the Rockbox playlists: {e}"))
    p.owned = {f for f in p.owned if os.path.exists(engine.full(f))}
    engine.save_manifest(p.owned)

    plays.send_to_jellyfin(p, lambda: save_state(state))


def redo_art(p, db):
    """Make every track's picture in Apple's menus again from the library
    (sync mode "art"). The tracks written this sync already have new ones.
    With no picture left from before, libgpod starts its picture files
    afresh, so pictures that went wrong in them (another album's art on a
    track) are replaced, not carried over."""
    tracks = {rel: v for rel, v in p.redo_art.items() if rel not in p.commit["removed"]}
    sources = sorted({cover for _path, cover in tracks.values() if cover and cover not in p.covers})
    os.makedirs(C.cover_dir, exist_ok=True)

    def make(src):
        if STOP.is_set() or HANGUP.is_set():
            return src, None
        try:
            return src, runner.make_cover(src, runner.run_ffmpeg)
        except Exception:  # noqa: BLE001 — an unreadable cover: those tracks go without
            return src, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=C.jobs) as pool:
        for n, (src, out) in enumerate(pool.map(make, sources), 1):
            p.covers[src] = out
            p.stage = f"Making the cover art again ({n:,} of {len(sources):,} albums)"
    media.save_no_art()
    if STOP.is_set() or HANGUP.is_set():
        p.notes.append(("warn", "the cover art wasn't made again (the sync was stopped); the pictures "
                                "are as they were"))
        return
    for path, cover in tracks.values():
        tr = db.get(path)
        if tr is not None:
            db.set_cover(tr, p.covers.get(cover) if cover else None)
    p.notes.append(("done", f"Made the cover art again for {len(tracks):,} track(s)"))
    p.commit["redo_art"] = False


def record_skips(on_ipod):
    """The iPod's skip counts, recorded on this computer for the skip list's
    suggestions ("Often skipped")."""
    try:
        suggest.save_skips(C.prof.id, {rel: (tr.skips, tr.plays) for rel, tr in on_ipod.items()
                                       if tr.skips and not podcasts.is_episode(tr)})
    except OSError:
        pass


def jellyfin_sound_check(p, on_ipod):
    """Sound Check for the tracks without a ReplayGain tag, from Jellyfin's
    loudness scan (its Audio Normalization task; the same -18 LUFS reference
    as ReplayGain). Kept up to date if Jellyfin's figure changes; a track
    whose file has its own tag keeps that."""
    if not C.prof.sound_check or not p.jf_gain:
        return
    state, pend = p.state, p.commit
    fields = pend.setdefault("fields", {})
    changed = 0
    for rel, tr in on_ipod.items():
        gain = p.jf_gain.get(rel)
        if gain is None or podcasts.is_episode(tr):
            continue
        sc = (pend["tracks"].get(rel) or state["tracks"].get(rel, {})).get("sc")
        if sc == "tag" or (sc is None and tr.soundcheck):   # (no record: put there before 0.5.0, from its tag)
            continue
        value = gpod.sound_check(gain)
        if tr.soundcheck != value:
            tr.soundcheck = value
            changed += 1
        if sc != "jf":
            fields.setdefault(rel, {})["sc"] = "jf"
    if changed:
        p.notes.append(("done", f"Sound Check: set {changed:,} track(s) without ReplayGain tags from "
                                "Jellyfin's loudness scan"))


def fill_gapless(p, on_ipod):
    """The gapless details for MP3s put on the iPod before Music Sync 0.5.0,
    read from the files on the iPod (once; only their start and end)."""
    state, pend = p.state, p.commit
    fields = pend.setdefault("fields", {})
    waiting = [(rel, tr) for rel, tr in on_ipod.items()
               if tr.path.lower().endswith(".mp3") and not podcasts.is_episode(tr)
               and "gapless" not in (pend["tracks"].get(rel) or state["tracks"].get(rel, {}))]
    done = found = 0
    for rel, tr in waiting:
        if STOP.is_set() or HANGUP.is_set():
            break   # (the rest next time)
        if done % 100 == 0:
            p.stage = f"Reading the gapless playback details of the tracks on the iPod ({done:,} of {len(waiting):,})"
        g = mp3info.gapless(engine.full(tr.path))
        tr.set_gapless(g)
        fields.setdefault(rel, {})["gapless"] = bool(g)
        done += 1
        found += bool(g)
    if done:
        rest = "" if found == done else (f"; the other {done - found:,} were made by an encoder that doesn't "
                                         "record what gapless playback needs")
        p.notes.append(("done", f"Gapless playback: set up {found:,} of the {done:,} track(s) already on the "
                                f"iPod{rest}"))


def new_lyrics(p, on_ipod, wanted):
    """The New Lyrics playlist: the tracks that got lyrics at this sync (or,
    if none did, at the last sync that gave any), to check them on the iPod."""
    got = sorted((rel for rel in p.got_lyrics if rel in on_ipod), key=engine.natural_key)
    if got:
        p.commit["new_lyrics"] = got
        names = [f"{on_ipod[rel].artist} – {on_ipod[rel].title}" for rel in got[:5]]
        more = f" and {len(got) - 5:,} more" if len(got) > 5 else ""
        p.notes.append(("done", f"Lyrics: put in {len(got):,} track(s) ({', '.join(names)}{more}); they're in "
                                f"the {NEW_LYRICS} playlist on the iPod"))
    else:
        got = [rel for rel in p.state.get("new_lyrics", []) if rel in on_ipod]
    if got:
        wanted[NEW_LYRICS] = [on_ipod[rel] for rel in got]


def one_genre_each(p, on_ipod):
    """Give every track on the iPod one genre (see genres.py). The tags'
    genres are kept in the iPod's record, so the choice is made again from
    them on every sync as the music on the iPod changes."""
    state, pend = p.state, p.commit
    tags = {}
    for rel, tr in on_ipod.items():
        if podcasts.is_episode(tr):
            continue
        entry = pend["tracks"].get(rel) or state["tracks"].get(rel, {})
        if "genre" in entry:
            tags[rel] = entry["genre"]
        else:
            # (put there before Music Sync 0.4.6: the database has the tag as it was)
            tags[rel] = pend.setdefault("genres", {})[rel] = tr.genre
    changed = 0
    for rel, genre in genres.choose(tags).items():
        if on_ipod[rel].genre != genre:
            on_ipod[rel].genre = genre
            changed += 1
    if changed:
        p.notes.append(("info", f"Gave {changed:,} track(s) one genre each (Apple's firmware shows one per track)"))


def intact(tr, full):
    """Whether a track's file is on the iPod whole: there, and not shorter
    than the database says (a file cut short when the iPod lost power or was
    unplugged mid-write, or emptied by a filesystem check, is written again)."""
    if tr is None:
        return False
    try:
        size = os.path.getsize(full)
    except OSError:
        return False
    return not tr.size or size >= tr.size


def check(pictures=True, progress=None):
    """Check iPod (read only: nothing is changed): ([(label, what was found,
    whether it's a problem)], [what fixes the problems]). pictures: also read
    every picture (about a minute); progress(n, total) meanwhile."""
    rows = [("iPod", C.dest, False)]
    try:
        rows.append(("libgpod", getattr(gpod.gpod().lib, "_name", "loaded"), False))
    except GpodError as e:
        return rows + [("libgpod", str(e), True)], ["Reinstall Music Sync: libgpod comes with it."]
    try:
        db = IpodDB(C.dest, C.prof.ipod_model, create=False)
    except GpodError as e:
        rows.append(("Database", str(e), os.path.exists(os.path.join(C.dest, ITUNESDB))))
        try:
            rows += ipodcheck.check_identity(gpod.identify(C.dest, C.prof.ipod_model), None)
        except GpodError as e2:
            rows.append(("Model", str(e2), True))
        return rows, ipodcheck.advice(rows)
    try:
        state = load_state(move=False)
        tracks = db.tracks()
        music = [tr for tr in tracks if not podcasts.is_episode(tr)]
        mp3s = [tr for tr in music if tr.path.lower().endswith(".mp3")]
        skipped = [tr for tr in music if tr.skips]
        rows += ipodcheck.check_identity(db.identity, gpod.database_signature(C.dest))
        rows += [
            ("Cover art", "yes" if db.artwork else "no (libgpod doesn't know this model)", not db.artwork),
            ("Tracks", f"{len(music):,} music, {len(tracks) - len(music):,} podcast episode(s); "
                       f"{len(state['tracks']):,} put there by Music Sync; {db.in_master:,} in the main list",
             False)]
        try:
            saved = datetime.datetime.fromtimestamp(os.path.getmtime(os.path.join(C.dest, ITUNESDB)))
            rows.append(("Saved", f"{saved:%a %d %b %Y %H:%M}", False))
        except OSError:
            pass
        rows += [
            ("Plays", f"{sum(tr.plays for tr in music):,} in total, "
                      f"{sum(tr.recent_plays for tr in music):,} new since the last sync", False),
            ("Favourites", f"{sum(1 for tr in music if tr.rating >= FIVE_STARS):,} (five stars)", False),
            ("Skips", f"{sum(tr.skips for tr in skipped):,} on {len(skipped):,} track(s)" if skipped
             else "none counted (yet)", False),
            ("Lyrics", f"{sum(1 for tr in music if tr.lyrics):,} track(s)", False),
            ("Gapless playback", f"{sum(1 for tr in mp3s if tr.gapless):,} of {len(mp3s):,} MP3s", False),
            ("Smart playlists", ", ".join(state.get("smart") or []) or "none", False)]
        if db.repaired:
            rows.append(("File types", f"{db.repaired:,} track(s) missing theirs (put right by the next sync)", False))
        rows += ipodcheck.check_files(C.dest, db, state, engine.load_manifest() or set())
        log, _ = plays.read_rockbox_log({})
        if C.rockwheel:
            rows.append(("RockWheel", f"{C.rockwheel}: plays from Apple's database, with its plays and ratings in "
                                      "Apple's Play Counts", False))
        elif os.path.exists(os.path.join(C.dest, plays.ROCKBOX_LOG)):
            rows.append(("Rockbox", f"{len(log):,} play(s) in its log", False))
        if pictures and db.artwork:
            folder_of = {e["path"].lower(): os.path.dirname(rel) for rel, e in state["tracks"].items()
                         if e.get("path")}
            rows += ipodcheck.check_art(C.dest, music, folder_of, progress)
        have = backups.list_backups(C.prof.id)
        rows.append(("Back-ups", f"{len(have):,} on this computer, the newest from "
                                 f"{datetime.datetime.fromtimestamp(have[0]['time']):%a %d %b %Y %H:%M}"
                     if have else "none yet (one is made at the start of each sync)", False))
        return rows, ipodcheck.advice(rows)
    finally:
        db.close()


__all__ = ["AUDIO_ACTIONS", "apply", "check", "finish", "prepare"]
