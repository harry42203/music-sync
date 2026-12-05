# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The sync engine: works out what a player should hold, makes room, and
finishes up (playlists, plays and favourites). Nothing in here knows about a
particular kind of player: everything comes from its profile. The iPod's
Apple layout is in ipodsync.py.

The library is only ever read. On the player, only files Music Sync wrote
itself (listed in .musicsync/files.txt) are ever changed or removed."""

import collections
import datetime
import json
import os
import shutil
import time
import traceback
import types

from . import jellyfin as jf, media, paths, plays, podcasts, profile as profiles, skiplist, system
from .context import C, HANGUP
from .library import same_time
from .names import natural_key, numbered_name, sanitize, title_name
from .runner import AUDIO_ACTIONS, Job, count_jobs

SYSTEM_DIRS = {"System Volume Information", "$RECYCLE.BIN", "LOST.DIR"}
PLAYER_AUDIO = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac"}
LEGACY_PLAYLIST_MANIFEST = ".nano-sync-playlists"   # written by nano-sync, before Music Sync
ROCKBOX_HINT = ("Rockbox: update its database to see the changes (Settings → General Settings → "
                "Database → Update Now, or turn on Auto Update).")


class PlayerGone(OSError):
    """The player's drive went away (unplugged, or it stopped responding)."""


def player_gone():
    """Whether the player's drive has gone since the sync started: its
    folder isn't there, or is no longer on the same filesystem."""
    if C.dest_dev is None:
        return False
    try:
        return os.stat(C.dest).st_dev != C.dest_dev
    except OSError:
        return True


class SyncError(Exception):
    """A problem that stops a sync before it starts, explained in plain words."""


def configure(prof, mountpoint, lib, jellyfin_cfg=None, jobs=0, harmonie_cfg=None):
    """Point the sync at one player, from a library (library.Folder or
    library.Share)."""
    C.prof = prof.effective()
    C.dest = mountpoint
    C.lib = lib
    C.src = lib.root
    C.stage = os.path.join(paths.cache_dir(), "stage", prof.id)
    C.cover_dir = C.stage + "-covers"
    C.jellyfin = jellyfin_cfg
    C.harmonie = harmonie_cfg
    C.jobs = jobs if jobs and jobs > 0 else (os.cpu_count() or 4)
    C.rockbox = profiles.has_rockbox(mountpoint)
    C.rockwheel = profiles.rockwheel_version(mountpoint) if C.rockbox else ""
    try:
        C.dest_dev = os.stat(mountpoint).st_dev
    except OSError:
        C.dest_dev = None
    C.lock = system.Lock(prof.id)


def tracks_plays():
    """Whether this player's plays and favourites are collected (Apple's
    firmware or Rockbox records them; the switch is on)."""
    return bool(C.prof.plays and (C.ipod or C.rockbox))


# ------------------------------------------------------------------ names
# (natural_key, loose, numbered_name, title_name and sanitize are in names.py)

def on_player(rel):
    """A path inside the music folder -> the path from the top of the player."""
    return f"{C.prof.music_dir}/{rel}" if C.prof.music_dir else rel


def full(card):
    """A path from the top of the player -> where it is on this computer."""
    return os.path.join(C.dest, *card.split("/"))


def lib_rel(path):
    return C.lib.rel(path)


# ------------------------------------------------------------------ the library

def _walk_error(err):
    # A folder that can't be read (e.g. a network blip) must stop the run;
    # otherwise its tracks would look deleted and be removed from the player.
    raise err


def walk_library():
    """(folder, its files in track order) for every folder in the library."""
    for root, dirs, files in C.lib.walk(onerror=_walk_error):
        dirs[:] = sorted((d for d in dirs if not d.startswith(".")), key=natural_key)
        yield root, sorted((f for f in files if not f.startswith(".")), key=natural_key)


def is_lossless(src, ext):
    if ext in media.LOSSLESS:
        return True
    return ext == ".m4a" and media.m4a_codec(src, C.lib) == "alac"


def choose_action(src, ext):
    """(what to do with a library file, the extension it gets) for a
    plain-folder player, or None if it isn't music."""
    prof = C.prof
    if ext not in media.AUDIO_EXT:
        return None
    if ext == ".mp3":
        return "mp3-copy", ".mp3"
    if is_lossless(src, ext):
        if prof.allow_lossless:
            return ("flac-copy" if ext == ".flac" else "flac-enc"), ".flac"
        return "mp3-enc", ".mp3"
    if not prof.keep_lossy:
        return "mp3-enc", ".mp3"
    if ext == ".m4a":
        return "m4a-copy", ".m4a"
    return "copy", ext                   # Ogg, Opus, raw AAC: exactly as they are


def lyrics_for(root, files, name):
    """The .lrc file next to a track in the library, if there is one."""
    stem = os.path.splitext(name)[0].lower()
    for f in files:
        if f.lower() == stem + ".lrc":
            return C.lib.join(root, f)
    return None


KEPT_FILE = "kept.json"   # (in the player's .musicsync folder: see wanted_filter)


def album_of(rel):
    """A library path's album, as the skip list has it: "Artist/Album" for
    "Artist/Album/…/track.flac", or None for a track not in an album folder."""
    parts = rel.split("/")
    return f"{parts[0]}/{parts[1]}" if len(parts) > 2 else None


def load_kept():
    """The tracks this player keeps (see wanted_filter)."""
    try:
        data = system.read_json(os.path.join(paths.device_dir(C.dest), KEPT_FILE))
    except (OSError, ValueError):
        return set()
    tracks = data.get("tracks") if isinstance(data, dict) else None
    return {t for t in tracks if isinstance(t, str)} if isinstance(tracks, list) else set()


def wanted_filter(p):
    """For players set to "only playlists and favourites": a test for
    whether a library path goes on it. As well as the tracks in Jellyfin's
    playlists and favourites:
    - with "Whole albums", every track of an album one of them is on (so
      favouriting one song of a new album brings the album);
    - with "Keep tracks", the tracks it got at earlier syncs, so taking a
      track out of a playlist or unfavouriting it leaves it on the player.
      What passes is kept from then on (save_kept): a track only goes once
      it's on the skip list (skipped tracks never get this far) or gone
      from the library.
    What passes, and why, is noted in p.listed ({library path: "list",
    "album" or "kept"})."""
    p.listed = {}
    if C.prof.scope != "playlists":
        return None
    if p.jf_lists is None:
        raise SyncError("This player only gets the tracks in your Jellyfin playlists and favourites, "
                        f"but Jellyfin couldn't be reached ({p.jf_error or 'not set up'}). "
                        "Nothing on the player was changed.")
    suffixes, albums = set(), set()
    for _, tracks in p.jf_lists:
        for path, *_ in tracks:
            parts = path.replace("\\", "/").split("/")
            for i in range(len(parts)):
                suffixes.add("/".join(parts[i:]))
            if C.prof.whole_albums:
                # (every pair of folders it's in: Jellyfin's path starts
                # wherever its library is, and one of them is Artist/Album)
                albums.update(f"{parts[i - 1]}/{parts[i]}" for i in range(1, len(parts) - 1))
    kept = load_kept() if C.prof.keep_listed else set()

    def wanted(rel):
        if rel in suffixes:
            why = "list"
        elif albums and album_of(rel) in albums:
            why = "album"
        elif rel in kept:
            why = "kept"
        else:
            return False
        p.listed[rel] = why
        return True
    return wanted


def save_kept(p):
    """After a sync's plan (not a preview's): with "Keep tracks", the tracks
    it gets now are kept from now on; without it, nothing is."""
    path = os.path.join(paths.device_dir(C.dest), KEPT_FILE)
    if C.prof.scope == "playlists" and C.prof.keep_listed:
        system.write_atomic(path, json.dumps({"tracks": sorted(p.listed)}, ensure_ascii=False,
                                             separators=(",", ":")).encode("utf-8"))
    elif os.path.exists(path):
        os.remove(path)


def removed_why():
    """Why music comes off a player, for its notes."""
    if C.prof.scope == "playlists":
        return "no longer wanted (gone from the library or from the playlists and favourites, or on the skip list)"
    return "no longer in the library or on the skip list"


def listed_notes(p):
    """What "Whole albums" and "Keep tracks" added, for the plan's notes."""
    why = collections.Counter(p.listed.values())
    notes = []
    if why["album"]:
        albums = len({album_of(rel) for rel, w in p.listed.items() if w == "album"})
        notes.append(("info", f"Whole albums: {why['album']:,} more track(s) from {albums:,} album(s) "
                              "with a track in a playlist or favourites"))
    if why["kept"]:
        notes.append(("info", f"Kept: {why['kept']:,} track(s) no longer in a playlist or favourites "
                              "(the skip list takes them off)"))
    return notes


def plan(skip, rebuild=False, progress=None, wanted=None):
    """Work out what a plain-folder player should hold.
    Returns (expected player paths, jobs, renames, stats, warnings,
    {library path: player path})."""
    prof = C.prof
    expected, expected_lower, candidates, warnings = set(), set(), [], []
    card_for = {}
    stats = collections.Counter()
    no_art = media.load_no_art() if prof.art != "none" else {}
    embed = prof.art in ("embedded", "both")
    skipped = skiplist.matcher(skip)
    cover_files = prof.art in ("cover", "both")
    for root, files in walk_library():
        entries = []
        for name in files:
            src = C.lib.join(root, name)
            rel = lib_rel(src)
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
            chosen = choose_action(src, ext)
            if chosen:
                action, out_ext = chosen
                entries.append((src, rel, action, os.path.splitext(rel)[0] + out_ext, name))
        if not entries:
            continue

        # Name them: "07 - Title.mp3", or just "Title.mp3". If two tracks in
        # one album share a title (FAT ignores case), those keep their numbers.
        names = [sanitize(numbered_name(out)) for *_, out, _ in entries]
        if prof.names == "title":
            titles = [sanitize(title_name(out)) for *_, out, _ in entries]
            clashes = collections.Counter(t.lower() for t in titles)
            names = [t if clashes[t.lower()] == 1 else n for t, n in zip(titles, names)]
        names = [on_player(n) for n in names]

        # The album's cover: its image in the library, or the art in its first
        # track. Tracks loose at the top or directly in an artist's folder each
        # keep their own art.
        folder_rel = lib_rel(root)
        loose_tracks = root == C.src or "/" not in folder_rel
        album_cover = None if loose_tracks else (media.art_source(root, files, C.lib.join) or entries[0][0])

        album_dir = None
        for (src, rel, action, out, name), card in zip(entries, names):
            if card.lower() in expected_lower:
                warnings.append(f"'{rel}' would overwrite '{card}', so it was left out")
                continue
            expected.add(card)
            expected_lower.add(card.lower())
            card_for[rel] = card
            album_dir = os.path.dirname(card)
            stats["tracks"] += 1
            if progress and stats["tracks"] % 50 == 0:
                progress(stats["tracks"])
            cover = None
            if embed and action != "copy":
                cover = src if loose_tracks else album_cover
                try:
                    if cover and same_time(no_art.get(cover), C.lib.mtime(cover)):
                        cover = None
                except OSError:
                    cover = None
            inner = card[len(prof.music_dir) + 1:] if prof.music_dir else card
            artist = inner.split("/", 1)[0] if "/" in inner else "(loose files)"
            dst = full(card)
            needs, rename = True, None
            if not rebuild:
                try:
                    needs = C.lib.mtime(src) > os.path.getmtime(dst)
                except FileNotFoundError:
                    # Already on the player under another name (the file
                    # names setting changed, say)? Rename it rather than
                    # converting it all over again.
                    for old in dict.fromkeys(on_player(sanitize(n)) for n in
                                             (out, numbered_name(out), title_name(out))):
                        old_path = full(old)
                        if old != card and os.path.exists(old_path) \
                                and C.lib.mtime(src) <= os.path.getmtime(old_path):
                            needs, rename = False, (old, card)
                            break
            candidates.append((Job(action, src, dst, card, artist, cover), needs, rename))

            if prof.lyrics:
                lrc = lyrics_for(root, files, name)
                if lrc:
                    lrc_card = os.path.splitext(card)[0] + ".lrc"
                    expected.add(lrc_card)
                    expected_lower.add(lrc_card.lower())
                    lrename = None
                    try:
                        lneeds = rebuild or C.lib.mtime(lrc) > os.path.getmtime(full(lrc_card))
                    except FileNotFoundError:
                        lneeds = True
                        old_lrc = os.path.splitext(rename[0])[0] + ".lrc" if rename else None
                        if old_lrc and os.path.exists(full(old_lrc)) \
                                and C.lib.mtime(lrc) <= os.path.getmtime(full(old_lrc)):
                            lneeds, lrename = False, (old_lrc, lrc_card)
                    candidates.append((Job("lyrics", lrc, full(lrc_card), lrc_card, artist), lneeds, lrename))

        # cover.jpg in each album folder
        if cover_files and album_dir and not loose_tracks:
            art_src = album_cover
            art_card = f"{album_dir}/{media.ART_NAME}"
            try:
                src_time = C.lib.mtime(art_src)
            except OSError:
                src_time = None
            if src_time is not None and not same_time(no_art.get(art_src), src_time):
                try:
                    needs = rebuild or src_time > os.path.getmtime(full(art_card))
                except FileNotFoundError:
                    needs = True
                expected.add(art_card)
                expected_lower.add(art_card.lower())
                artist = candidates[-1][0].artist if candidates else "(loose files)"
                candidates.append((Job("art", art_src, full(art_card), art_card, artist), needs, None))

    # Players that list files in the order they were written: an album with
    # any new or changed file is rewritten whole, so it stays in track order.
    redo = {os.path.dirname(j.dst) for j, needs, _ in candidates if needs} if prof.in_order else set()
    todo, renames = [], []
    for job, needs, rename in candidates:
        if needs or os.path.dirname(job.dst) in redo:
            todo.append(job)
        else:
            stats["uptodate" if job.action in AUDIO_ACTIONS else "extras_uptodate"] += 1
            if rename:
                renames.append(rename)
    stats["albums"] = len({os.path.dirname(j.dst) for j in todo})
    media.save_codecs()
    return expected, todo, renames, stats, warnings, card_for


def todo_text(p):
    """"12 track(s) in 2 album(s) and 2 other file(s)" and so on."""
    tracks, extras = count_jobs(p.todo)
    parts = []
    if tracks or not extras:
        parts.append(f"{tracks:,} track(s) in {p.stats['albums']:,} album(s)")
    if extras:
        parts.append(f"{extras:,} cover(s) and lyrics file(s)")
    return " and ".join(parts)


# ------------------------------------------------------------------ what Music Sync owns on the player

def manifest_path():
    return os.path.join(paths.device_dir(C.dest), paths.FILES_FILE)


def load_manifest():
    """The files Music Sync put on the player (paths from its top), or None
    if it hasn't recorded any yet. Includes playlists nano-sync recorded."""
    owned = None
    try:
        with open(manifest_path(), encoding="utf-8") as f:
            owned = {ln.rstrip("\n") for ln in f if ln.strip()}
    except OSError:
        pass
    legacy = os.path.join(C.dest, C.prof.playlist_dir, LEGACY_PLAYLIST_MANIFEST)
    try:
        with open(legacy, encoding="utf-8") as f:
            names = [ln.rstrip("\n") for ln in f if ln.strip()]
        owned = (owned or set()) | {f"{C.prof.playlist_dir}/{n}" for n in names
                                    if "/" not in n and n.lower().endswith((".m3u", ".m3u8"))}
    except OSError:
        pass
    return owned


def save_manifest(owned):
    folder = paths.device_dir(C.dest)
    os.makedirs(folder, exist_ok=True)
    system.hide(folder)
    system.write_atomic(manifest_path(), "".join(f + "\n" for f in sorted(owned)).encode("utf-8"))
    legacy = os.path.join(C.dest, C.prof.playlist_dir, LEGACY_PLAYLIST_MANIFEST)
    if os.path.exists(legacy):
        try:
            os.remove(legacy)
        except OSError:
            pass


def adopt_existing(expected):
    """First sync of a player Music Sync hasn't recorded files on: it owns
    the files already there under the names it would give them (and leaves
    everything else alone)."""
    return {card for card in expected if os.path.exists(full(card))}


def adopt_all():
    """For a player that was synced by nano-sync: everything that script
    would have written (music, covers and playlists outside hidden and system
    folders) becomes Music Sync's, so it's kept up to date or removed as before."""
    owned = set()
    for root, dirs, files in os.walk(C.dest):
        top = os.path.relpath(root, C.dest) == "."
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SYSTEM_DIRS
                   and not (top and d in ("iPod_Control", "Recordings"))]
        for name in files:
            stem, ext = os.path.splitext(name)
            ext = ext.lower()
            if ext in PLAYER_AUDIO or ext in (".m3u", ".m3u8") or ext == ".lrc" \
                    or (ext in media.IMAGE_EXT and stem.lower() in media.IMAGE_NAMES):
                owned.add(os.path.relpath(os.path.join(root, name), C.dest).replace(os.sep, "/"))
    return owned


def stale_files(owned, expected, keep=()):
    """Files Music Sync put on the player that don't belong any more. (FAT
    ignores case, so names are compared without it.)"""
    want = {e.lower() for e in expected} | {k.lower() for k in keep}
    return sorted(f for f in owned if f.lower() not in want)


def remove_part_files(owned):
    """Half-written files left by a sync that was cut off."""
    for folder in {os.path.dirname(full(f)) for f in owned}:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for n in names:
            if n.startswith(".part-"):
                try:
                    os.remove(os.path.join(folder, n))
                except OSError:
                    pass


def remove_empty_dirs(removed):
    """Folders left empty by removals (only ever ones Music Sync's files were in)."""
    folders = set()
    for card in removed:
        parts = card.split("/")[:-1]
        for i in range(len(parts), 0, -1):
            folders.add("/".join(parts[:i]))
    for folder in sorted(folders, key=lambda f: -f.count("/")):   # deepest first
        try:
            os.rmdir(full(folder))   # only succeeds if empty
        except OSError:
            pass


# ------------------------------------------------------------------ playlists

def m3u_bytes(entries, style=None):
    """entries: [(player path, title, artist, seconds)] -> the playlist file's
    bytes. Paths are written from the top of the player ("/Artist/Album/x.mp3"),
    which every player tested so far reads."""
    st = dict({"prefix": "/", "sep": "/", "newline": "\n", "bom": False, "header": True}, **(style or {}))
    lines = ["#EXTM3U"] if st["header"] else []
    for card, title, artist, secs in entries:
        if st["header"]:
            label = f"{artist} - {title}" if artist else title
            lines.append(f"#EXTINF:{secs},{label}")
        lines.append(st["prefix"] + card.replace("/", st["sep"]))
    text = st["newline"].join(lines) + st["newline"]
    return ("﻿" if st["bom"] else "").encode("utf-8") + text.encode("utf-8")


def build_playlists(lists, card_for, user=""):
    """{player path of the playlist: [(player path, title, artist, seconds)]},
    plus how many entries aren't on the player."""
    out, taken, missing = {}, set(), 0
    for name, tracks in lists:
        entries = []
        for path, title, artist, secs in tracks:
            card = jf.map_path(path, card_for)
            if card:
                entries.append((card, title, artist, secs))
            else:
                missing += 1
        base = sanitize(jf.playlist_title(name, user).replace("/", "_"))
        ext = C.prof.playlist_ext
        fname, n = base + ext, 2
        while fname.lower() in taken:   # two playlists left with the same name
            fname, n = f"{base} ({n}){ext}", n + 1
        taken.add(fname.lower())
        out[f"{C.prof.playlist_dir}/{fname}"] = entries
    return out, missing


def favourites_card():
    return f"{C.prof.playlist_dir}/{jf.FAVOURITES_NAME}{C.prof.playlist_ext}"


def write_playlists(p):
    """Write the playlists onto the player and remove the ones Music Sync
    made that aren't wanted any more (when the full set is known). Returns
    how many changed."""
    if p.built is None:
        return 0
    folder = full(C.prof.playlist_dir)
    os.makedirs(folder, exist_ok=True)
    if p.prune_playlists:
        for card in [f for f in p.owned if f.lower().endswith((".m3u", ".m3u8"))
                     and f.startswith(C.prof.playlist_dir + "/")]:
            if card not in p.built:
                try:
                    os.remove(full(card))
                except OSError:
                    pass
                p.owned.discard(card)
    written = 0
    for card, entries in p.built.items():
        # leave out tracks not on the player (yet), e.g. a failed or stopped one
        data = m3u_bytes([e for e in entries if os.path.exists(full(e[0]))])
        p.owned.add(card)
        try:
            with open(full(card), "rb") as f:
                if f.read() == data:
                    continue   # unchanged
        except OSError:
            pass
        system.write_atomic(full(card), data)
        written += 1
    return written


# ------------------------------------------------------------------ Jellyfin's side

def gather_jellyfin(p, want_lists, want_favs, want_library):
    """Fetch what's needed from Jellyfin, if it's set up; a failure only
    notes a warning (things on the player are then left as they are)."""
    p.jf_lists = None
    if not C.jellyfin or not (want_lists or want_favs or want_library):
        p.jf_error = None if C.jellyfin else "not set up"
        return
    try:
        cfg = jf.connect(C.jellyfin)
        p.jf_cfg, p.jf_uid = cfg, jf.user_id(cfg)
        p.jf_lists = jf.playlists(cfg, p.jf_uid, favourites=want_favs, others=want_lists)
        p.jf_where = cfg["url"]
    except (OSError, ValueError, jf.JellyfinError, KeyError) as e:
        p.jf_error = str(getattr(e, "reason", None) or e)
        p.notes.append(("warn", f"couldn't reach Jellyfin ({p.jf_error}); its playlists"
                                + (", plays and favourites" if want_library else "")
                                + " are synced next time"))


def gather_plays(p):
    """A plain-folder player with Rockbox: its new plays and Favourites
    changes go into the record kept on the player, then (with Jellyfin) both
    sides are brought into line."""
    state = p.state = plays.load_store()
    tracks = state["tracks"]
    by_card = {card.lower(): rel for rel, card in p.card_for.items()}
    log, p.rb_log = plays.read_rockbox_log(state)
    for when, path in log:
        rel = by_card.get(path.lower())
        if rel:
            tr = plays.StoredTrack(tracks.setdefault(rel, {}))
            tr.plays += 1
            tr.last_played = max(tr.last_played, int(when))
            p.rb_plays += 1
    now = plays.read_playlist_paths(full(favourites_card()), C.prof.playlist_dir)
    before = state.get("favs_written")
    if now is not None and before is not None:
        before = set(before)
        for path in now - before:
            rel = by_card.get(path)
            if rel and not tracks.setdefault(rel, {}).get("star"):
                tracks[rel]["star"] = True
                p.rb_favs += 1
        for path in before - now:
            rel = by_card.get(path)
            if rel and tracks.get(rel, {}).get("star"):
                tracks[rel]["star"] = False
                p.rb_favs += 1
    if p.rb_plays or p.rb_favs:
        bits = [f"{p.rb_plays:,} play(s)"] if p.rb_plays else []
        if p.rb_favs:
            bits.append(f"{p.rb_favs:,} favourite change(s)")
        p.notes.append(("info", "Since last sync in Rockbox: " + ", ".join(bits)))
    if p.jf_cfg is None:
        p.listens = _listens(tracks, p.card_for)
        return
    try:
        p.jf = jf.library(p.jf_cfg, p.jf_uid, set(p.card_for))
    except (OSError, ValueError, jf.JellyfinError, KeyError) as e:
        p.notes.append(("warn", f"couldn't get plays and favourites from Jellyfin ({e}); "
                                "they're synced next time"))
        return
    for rel in p.card_for:
        if rel in p.jf:
            entry = tracks.setdefault(rel, {})
            plays.reconcile_track(p, rel, plays.StoredTrack(entry), entry, p.jf[rel])
    plays.summary_note(p)
    p.listens = _listens(tracks, p.card_for)


def _listens(tracks, on_player):
    """The total plays of the music on a plain-folder player, from its record."""
    return sum(plays.StoredTrack(e).plays for rel, e in tracks.items() if rel in on_player)


def stored_favourites(p):
    """The Favourites playlist made from the favourites kept on the player."""
    entries = []
    for rel in sorted(p.card_for, key=natural_key):
        e = p.state["tracks"].get(rel)
        if e and e.get("star"):
            card = p.card_for[rel]
            title = os.path.splitext(title_name(card).rsplit("/", 1)[-1])[0]
            artist = rel.split("/", 1)[0] if "/" in rel else ""
            entries.append((card, title, artist, 0))
    return entries


# ------------------------------------------------------------------ the sync, step by step

def library_path(pid=None):
    """What the library held at a player's last finished sync (kept on this
    computer, for the daily "new music" check)."""
    return os.path.join(paths.cache_dir(), "library", f"{pid or C.prof.id}.json")


def save_library(p):
    """After a finished sync: the tracks the library held, and the skip list
    and setting it was synced with."""
    if not C.seen:
        return
    data = {"time": time.time(), "name": C.name, "scope": C.prof.scope,
            "skip": list(getattr(p, "skip", []) or []), "library": sorted(C.seen)}
    try:
        system.write_atomic(library_path(), json.dumps(data, ensure_ascii=False).encode("utf-8"))
    except OSError:
        pass


def new_since_sync(library, pid):
    """Tracks in the library now that weren't there at the player's last
    finished sync (and that its skip list doesn't leave out), or None if
    it hasn't been synced on this computer."""
    try:
        with open(library_path(pid), encoding="utf-8") as f:
            snap = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(snap, dict):
        return None
    before = set(snap.get("library") or [])
    skip = snap.get("skip") or []
    skipped = skiplist.matcher(skip)
    return sorted(rel for rel in library if rel not in before and not skipped(rel))


def new_albums(tracks):
    """[(artist, album, tracks)] for new library paths, by artist then album
    (album "" for tracks not in an album folder)."""
    count = collections.Counter()
    for rel in tracks:
        parts = rel.split("/")
        artist = parts[0] if len(parts) > 1 else ""
        album = parts[1] if len(parts) > 2 else ""
        count[(artist, album)] += 1
    in_order = sorted(count.items(), key=lambda kv: (natural_key(kv[0][0]), natural_key(kv[0][1])))
    return [(a, b, n) for (a, b), n in in_order]


def describe_new(tracks, most=3):
    """"1 Sabrina Carpenter album, 12 tracks and 1 John Mayer album, 13 tracks"
    for a list of new library paths (Artist/Album/track), the artists with
    the most new music first."""
    by_artist = collections.OrderedDict()
    for rel in tracks:
        parts = rel.split("/")
        artist = parts[0] if len(parts) > 1 else "loose"
        a = by_artist.setdefault(artist, {"albums": set(), "tracks": 0})
        a["tracks"] += 1
        if len(parts) > 2:
            a["albums"].add(parts[1])
    ranked = sorted(by_artist.items(), key=lambda kv: (-kv[1]["tracks"], kv[0].lower()))

    def one(artist, a):
        n, t = len(a["albums"]), a["tracks"]
        tracks_text = f"{t:,} track{'s' if t != 1 else ''}"
        if artist == "loose":
            return f"{tracks_text} not in an artist's folder"
        if n:
            return f"{n} {artist} album{'s' if n != 1 else ''}, {tracks_text}"
        return f"{t:,} {artist} track{'s' if t != 1 else ''}"
    parts = [one(artist, a) for artist, a in ranked[:most]]
    rest = ranked[most:]
    if rest:
        t = sum(a["tracks"] for _, a in rest)
        parts.append(f"{len(rest)} more artist{'s' if len(rest) != 1 else ''} ({t:,} track{'s' if t != 1 else ''})")
    if len(parts) > 1:
        return ", ".join(parts[:-1]) + " and " + parts[-1]
    return parts[0] if parts else ""


def new_state(mode):
    return types.SimpleNamespace(
        mode=mode, todo=[], renames=[], stats=collections.Counter(), notes=[], built=None,
        prune_playlists=False, stale=[], renamed=0, removed=0, playlists=0, owned=set(),
        expected=set(), card_for={}, stage=None, covers={}, written=[],
        listed={},   # (playlists-only players: see wanted_filter)
        # Jellyfin
        jf=None, jf_cfg=None, jf_uid=None, jf_lists=None, jf_error=None, jf_where=None,
        jf_pulled=0, jf_favs_in=0, outbox_plays=[], outbox_favs=[], commit=plays.new_commit(),
        # plays recorded on the player
        state=None, rb_plays=0, rb_favs=0, rb_log=None,
        # for the player's page: its music's total plays (None: the player doesn't count
        # them), and how many plays were sent to Jellyfin this sync (None: not set up)
        listens=None, jf_sent=None,
        # iPods: Jellyfin's loudness figures {library path: gain in dB}, and the
        # tracks that got lyrics this sync
        jf_gain={}, got_lyrics=[], backed_up=False)


def check_source():
    from .library import LibraryError
    if not C.src:
        raise SyncError("No music source is set up yet. Choose a NAS share or a music folder in Settings.")
    try:
        C.lib.check()
    except LibraryError as e:
        raise SyncError(str(e)) from None


def prepare(mode, progress=None):
    """Check everything's there, scan the library and fetch what's needed
    from Jellyfin. Raises SyncError with a plain explanation if something's
    missing. mode: "sync", "preview" or "rebuild"."""
    check_source()
    if not os.path.isdir(C.dest):
        raise SyncError(f"The {C.name} isn't connected.")
    C.seen = []
    if C.skip_override is not None:
        skip = C.skip_override
    else:
        skip = skiplist.patterns_for(C.dest, C.name, write=mode != "preview")
    if C.ipod:
        from . import ipodsync
        return ipodsync.prepare(mode, skip, progress)
    p = new_state(mode)
    prof = C.prof
    favs_from_player = tracks_plays()
    gather_jellyfin(p, want_lists=prof.playlists or prof.scope == "playlists",
                    want_favs=(prof.favourites and not favs_from_player) or prof.scope == "playlists",
                    want_library=favs_from_player)
    try:
        expected, todo, renames, stats, warnings, card_for = plan(
            skip, mode == "rebuild", progress, wanted_filter(p))
    except OSError as e:
        raise SyncError(f"Couldn't read part of the library ({e}). Check the music source and try "
                        "again. Nothing on the player was changed.") from None
    if not stats["tracks"] and not stats["skipped"] and not stats["not_listed"]:
        raise SyncError(f"Found no music in {C.src}, so nothing was changed.")
    if mode != "preview":
        save_kept(p)
    p.todo, p.renames, p.stats, p.card_for, p.expected = todo, renames, stats, card_for, expected
    p.skip = skip
    p.notes[:0] = [("warn", w) for w in warnings]
    p.notes += listed_notes(p)
    if prof.track_limit and stats["tracks"] > prof.track_limit:
        p.notes.append(("warn", f"{stats['tracks']:,} tracks is over this player's "
                                f"{prof.track_limit:,} limit; add more to the skip list"))

    # Plays and favourites recorded on the player (Rockbox)
    if favs_from_player:
        gather_plays(p)

    # Playlists
    lists = []
    if p.jf_lists is not None:
        lists = [(n, t) for n, t in p.jf_lists
                 if (n == jf.FAVOURITES_NAME and prof.favourites and not favs_from_player)
                 or (n != jf.FAVOURITES_NAME and prof.playlists)]
    built, missing = build_playlists(lists, card_for, (p.jf_cfg or {}).get("user", ""))
    if prof.favourites and favs_from_player:
        built = dict({favourites_card(): stored_favourites(p)}, **built)
    have_jf = p.jf_lists is not None or not (prof.playlists or (prof.favourites and not favs_from_player))
    if built or have_jf:
        p.built = built
        # Remove playlists no longer wanted only when the full set is known
        p.prune_playlists = have_jf
    if p.jf_lists is not None and lists:
        count = sum(len(v) for k, v in built.items())
        msg = f"{len(built)} playlist(s), {count:,} track(s)"
        if missing:
            msg += f" · {missing:,} not on this player (skip list, or not in the library)"
        p.notes.append(("info", msg))

    # What Music Sync owns on the player, and what no longer belongs
    owned = load_manifest()
    if owned is None:
        owned = adopt_existing(expected) | {c for c in (p.built or {}) if os.path.exists(full(c))}
    p.owned = owned
    renamed_from = {old for old, _ in renames}
    keep = set(p.built or {})
    if not p.prune_playlists:
        keep |= {f for f in owned if f.lower().endswith((".m3u", ".m3u8"))}
    p.stale = [f for f in stale_files(owned, expected, keep) if f not in renamed_from]
    from . import room
    room.check(p)
    podcasts.plan(p, mode)
    return p


def apply_changes(p):
    """Record what's about to be written, then rename files to their new
    names and remove the ones that no longer belong."""
    if C.ipod:
        from . import ipodsync
        ipodsync.apply(p)
        return
    # Written first, so a sync that's cut off still knows these are its files
    p.owned |= p.expected | {new for _, new in p.renames}
    save_manifest(p.owned)
    remove_part_files(p.owned)
    for old, new in p.renames:
        try:
            os.replace(full(old), full(new))
            p.renamed += 1
            p.owned.discard(old)
        except OSError as e:
            p.notes.append(("warn", f"couldn't rename {old}: {e}"))
    removed = []
    for card in p.stale:
        try:
            os.remove(full(card))
            p.removed += 1
            removed.append(card)
        except FileNotFoundError:
            removed.append(card)
        except OSError as e:
            p.notes.append(("warn", f"couldn't remove {card}: {e}"))
    p.owned -= set(removed)
    remove_empty_dirs(removed + [old for old, _ in p.renames])
    save_manifest(p.owned)
    podcasts.apply(p)
    if p.built:
        # The playlists folder is made before any music is written: a player
        # that lists by write order then shows it first.
        os.makedirs(full(C.prof.playlist_dir), exist_ok=True)
    if p.removed:
        p.notes.insert(0, ("info", f"Removed {p.removed:,} file(s) {removed_why()}"))
    if p.renamed:
        p.notes.insert(0, ("info", f"Renamed {p.renamed:,} file(s) already on the player"))
    p.notes.insert(0, ("info", f"{todo_text(p)} to write, {p.stats['uptodate']:,} already on the player"))


def finish(p):
    """Runs once the tracks are written (or the sync was stopped): playlists,
    plays and favourites, and making sure it has all reached the player."""
    try:
        if HANGUP.is_set():
            return
        if C.ipod:
            from . import ipodsync
            ipodsync.finish(p)
            return
        remove_test_playlists(p)
        p.stage = "Writing the playlists"
        try:
            p.playlists = write_playlists(p)
        except OSError as e:
            p.notes.append(("warn", f"couldn't write the playlists: {e}"))
        if p.state is not None:
            finish_plays(p)
        # Only files that made it onto the player stay on the list
        p.owned = {f for f in p.owned if os.path.exists(full(f))}
        save_manifest(p.owned)
    except Exception as e:  # noqa: BLE001 — show it, rather than lose it
        if isinstance(e, PlayerGone) or (isinstance(e, OSError) and player_gone()):
            # (its drive dropped out, or it was unplugged: nothing more can be saved on it)
            p.notes.append(("warn", f"The {C.name} went away before the sync could finish (its drive stopped "
                                    "responding, or it was unplugged), so "
                                    + ("Apple's database wasn't saved: the tracks written this time are added "
                                       "at the next sync." if C.ipod else "its records weren't saved.")))
        else:
            p.notes.append(("warn", f"couldn't finish the sync: {e} (details in {error_log()})"))
            log_error()
    finally:
        if C.ipod and getattr(p, "ipod", None) is not None:
            p.ipod.close()
        p.stage = f"Making sure everything has reached the {C.name}"
        system.flush_to_disk()
        p.stage = None
        shutil.rmtree(C.cover_dir, ignore_errors=True)


def finish_plays(p):
    """Save the plays and favourites kept on the player (with what was
    agreed with Jellyfin), clear Rockbox's counted log, then send Jellyfin
    the player's new plays and favourites."""
    state = p.state
    plays.apply_commit(state, p.commit)
    state["log"] = p.rb_log or state.get("log")
    fav = (p.built or {}).get(favourites_card())
    if fav is not None:
        state["favs_written"] = sorted(c.lower() for c, *_ in fav if os.path.exists(full(c)))
    p.stage = "Saving plays and favourites on the player"
    plays.save_store(state)
    if plays.clear_rockbox_log(p.rb_log):
        state["log"] = None
        plays.save_store(state)
    plays.send_to_jellyfin(p, lambda: plays.save_store(state))


# ------------------------------------------------------------------ records and logs

def error_log():
    return os.path.join(paths.cache_dir(), "errors.log")


def log_error(where=None):
    """Add the error being handled to the log (where: what was going on, if
    it wasn't a player's sync)."""
    try:
        os.makedirs(paths.cache_dir(), exist_ok=True)
        with open(error_log(), "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.datetime.now():%Y-%m-%d %H:%M:%S} · {where or C.name}\n")
            traceback.print_exc(file=f)
    except OSError:
        pass


LAST_SYNC_FILE = "last-sync.json"


def last_sync_path(on_device=True, pid=None):
    if on_device:
        return os.path.join(paths.device_dir(C.dest), LAST_SYNC_FILE)
    return os.path.join(paths.cache_dir(), "last-sync", f"{pid or C.prof.id}.json")


def player_counts(p):
    """What's on the player after a sync: songs, artists, albums (by the
    library's Artist/Album folders) and podcast episodes and shows; on a
    player that counts plays, its music's total plays ("listens") and the
    plays sent to Jellyfin this sync ("listens_sent")."""
    songs, artists, albums = 0, set(), set()
    kinds = {"mp3": 0, "lossless": 0, "other": 0}
    for rel, card in (getattr(p, "card_for", None) or {}).items():
        if not os.path.exists(full(card)):
            continue   # (not written: failed, stopped, or the player was full)
        songs += 1
        kinds[_file_kind(rel, card)] += 1
        parts = rel.split("/")
        if len(parts) > 1:
            artists.add(parts[0].lower())
        if len(parts) > 2:
            albums.add((parts[0].lower(), parts[1].lower()))
    pod = getattr(p, "pod", None)
    episodes = (pod.state if pod is not None else podcasts.load_state())["episodes"]
    counts = {"songs": songs, "artists": len(artists), "albums": len(albums), "episodes": len(episodes),
              "shows": len({e.get("feed") for e in episodes.values()}), **kinds}
    if getattr(p, "listens", None) is not None:
        counts["listens"] = p.listens
        if p.jf_sent is not None:
            counts["listens_sent"] = p.jf_sent
    return counts


def _file_kind(rel, card):
    """"mp3", "lossless" (FLAC, ALAC, WAV…) or "other" (AAC, Ogg, Opus) for a
    track as it is on the player."""
    ext = os.path.splitext(card)[1].lower()
    if ext == ".mp3":
        return "mp3"
    if ext in media.LOSSLESS:
        return "lossless"
    if ext == ".m4a":
        src_ext = os.path.splitext(rel)[1].lower()
        if src_ext in media.LOSSLESS:
            return "lossless"   # (converted to ALAC)
        if src_ext == ".m4a":
            try:
                return "lossless" if is_lossless(C.lib.join(C.lib.root, rel), ".m4a") else "other"
            except (OSError, ValueError):
                return "other"
    return "other"


def save_last_sync(p, r=None, stopped=False):
    written = r.written - r.extras if r else 0
    info = {"time": time.time(), "mode": p.mode, "written": written,
            "total": r.tracks_total if r else 0, "failed": len(r.failed) if r else 0,
            "removed": p.removed, "renamed": p.renamed, "stopped": stopped,
            "full": bool(r and r.full), "tracks": p.stats["uptodate"] + written,
            "halted": r.halted if r else None}
    try:
        info["counts"] = player_counts(p)
    except OSError:
        pass
    data = json.dumps(info).encode()
    for on_device in (True, False):
        try:
            system.write_atomic(last_sync_path(on_device), data)
        except OSError:
            pass
    return info


def load_last_sync(mountpoint=None, pid=None):
    """The last sync's record: from the player if it's connected, otherwise
    this computer's copy."""
    candidates = []
    if mountpoint:
        candidates.append(os.path.join(paths.device_dir(mountpoint), LAST_SYNC_FILE))
    if pid:
        candidates.append(last_sync_path(on_device=False, pid=pid))
    for path in candidates:
        try:
            info = system.read_json(path)
        except (OSError, ValueError):
            continue
        if isinstance(info, dict) and "time" in info:   # (anything else isn't a record)
            return info
    return None


def when(ts):
    t = datetime.datetime.fromtimestamp(ts)
    today = datetime.date.today()
    if t.date() == today:
        return t.strftime("today %H:%M")
    if t.date() == today - datetime.timedelta(days=1):
        return t.strftime("yesterday %H:%M")
    return f"{t.day} {t:%b %H:%M}"


def last_sync_text(info):
    if not info:
        return "never"
    if info.get("stopped"):
        return (f"{when(info['time'])} · {'player full' if info.get('full') else 'stopped early'} · "
                f"{info.get('written', 0):,} of {info.get('total', 0):,} written")
    parts = [when(info["time"])]
    if info.get("written"):
        parts.append(f"{info['written']:,} written")
    if info.get("removed"):
        parts.append(f"{info['removed']:,} removed")
    if not info.get("written") and not info.get("removed"):
        parts.append("nothing new")
    parts.append(f"{info['failed']} failed" if info.get("failed") else "no failures")
    return " · ".join(parts)


def after_sync_hint(p, r=None):
    """What to do on the player afterwards, if anything."""
    changed = (r and r.written) or p.removed or p.renamed
    if changed and C.rockbox and not C.rockwheel:   # (RockWheel updates its library itself)
        return ROCKBOX_HINT
    return None


# ------------------------------------------------------------------ playlist path-style test

TEST_STYLES = [
    ("Test 1 - relative",            {"prefix": "../"}),
    ("Test 2 - absolute",            {"prefix": "/"}),
    ("Test 3 - backslash relative",  {"sep": "\\", "prefix": "..\\"}),
    ("Test 4 - backslash absolute",  {"sep": "\\", "prefix": "\\"}),
    ("Test 5 - windows line ends",   {"newline": "\r\n"}),
    ("Test 6 - paths only",          {"header": False}),
    ("Test 7 - utf8 marker",         {"bom": True}),
]
TEST_RECORD = "playlist-test.txt"


def playlist_test():
    """Write one test playlist per path style, all pointing at the same
    tracks, to see on the player which style it understands. Returns
    (files written, the tracks they contain). The next sync removes them."""
    owned = load_manifest() or set()
    tracks = sorted(f for f in owned if os.path.splitext(f)[1].lower() in PLAYER_AUDIO)
    plain = next((t for t in tracks if t.isascii() and " " not in t), None) or \
        next((t for t in tracks if t.isascii()), None)
    fancy = next((t for t in tracks if not t.isascii()), None)
    if not plain:
        raise SyncError("There's no music on the player to test with yet: sync it first.")
    entries = [(plain, os.path.splitext(os.path.basename(plain))[0], "", 0)]
    if fancy:
        entries.append((fancy, os.path.splitext(os.path.basename(fancy))[0], "", 0))
    os.makedirs(full(C.prof.playlist_dir), exist_ok=True)
    made = []
    for name, style in TEST_STYLES:
        card = f"{C.prof.playlist_dir}/{name}.m3u"
        system.write_atomic(full(card), m3u_bytes(entries, style))
        made.append(card)
    card = f"{C.prof.playlist_dir}/Test 8 - m3u8.m3u8"
    system.write_atomic(full(card), m3u_bytes(entries))
    made.append(card)
    card = "Test 9 - top of drive.m3u"
    system.write_atomic(full(card), m3u_bytes(entries, {"prefix": ""}))
    made.append(card)
    system.write_atomic(os.path.join(paths.device_dir(C.dest), TEST_RECORD),
                        "".join(m + "\n" for m in made).encode("utf-8"))
    system.flush_to_disk()
    return made, [e[0] for e in entries]


def remove_test_playlists(p=None):
    record = os.path.join(paths.device_dir(C.dest), TEST_RECORD)
    try:
        with open(record, encoding="utf-8") as f:
            made = [ln.rstrip("\n") for ln in f if ln.strip()]
    except OSError:
        return
    for card in made:
        try:
            os.remove(full(card))
        except OSError:
            pass
    try:
        os.remove(record)
    except OSError:
        pass
