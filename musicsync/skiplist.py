# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Skip lists: what to leave off a player.

Each player has its own list (on the player, .musicsync/skip.txt), and there
is one list every player leaves out ("skip on all players"), kept on this
computer and copied onto each player at sync so another computer picks it up
(the newer copy wins).

A list is plain text, one pattern per line, matched against the path inside
the music library ("Artist/Album/07 - Song.flac"); * matches anything
(including /). Lines starting with # are ignored. The app writes plain
patterns for whole artists, albums or single tracks, and never removes
patterns written by hand."""

import collections
import fnmatch
import os
import re
import time

from . import media, paths, system
from .names import natural_key

ALL_FILE = "skip-all.txt"
LOOSE = "(loose files)"
NO_ALBUM = ""

TEMPLATE = """\
# Music Sync skip list for {name}: one pattern per line, matched against the
# path inside the music library. * matches anything (including /). Lines
# starting with # are ignored. Edit it by hand or with the app's skip list.
#
# Square brackets are pattern characters, so use * in their place
# (or wrap them as [[] and []]).
#
# Examples:
#   Pink Floyd/The Dark Side of the Moon (2011 Remaster)/*
#   Radiohead/*/Creep (Live*).flac
"""
ALL_TEMPLATE = TEMPLATE.replace("for {name}", "for every player")
CHANGED = re.compile(r"^# changed: (\d+(?:\.\d+)?)\s*$")


def glob_escape(text):
    """Make a name match literally in a pattern."""
    return re.sub(r"([*?\[\]])", r"[\1]", text)


def player_file(mountpoint):
    return os.path.join(paths.device_dir(mountpoint), paths.SKIP_FILE)


def host_all_file():
    return os.path.join(paths.config_dir(), ALL_FILE)


def player_all_file(mountpoint):
    return os.path.join(paths.device_dir(mountpoint), ALL_FILE)


def _parse_lines(lines):
    """A skip list's lines -> (its comment header, its patterns, when it was
    last changed). Comments further down, between patterns, aren't kept."""
    header, patterns, changed = [], [], 0.0
    for line in lines:
        m = CHANGED.match(line)
        if m:
            changed = float(m.group(1))
        elif line.startswith("#") or not line.strip():
            if not patterns:
                header.append(line)
        else:
            patterns.append(line)
    return header, patterns, changed


class PatternFile:
    """One skip list file: its comment header, its patterns and (for the
    all-players list) when it was last changed."""

    def __init__(self, path, template):
        self.path, self.template = path, template
        self.header, self.patterns, self.changed = [], [], 0.0
        self.exists = False
        self.read()

    def read(self):
        self.header, self.patterns, self.changed = [], [], 0.0
        try:
            with open(self.path, encoding="utf-8-sig") as f:
                lines = f.read().splitlines()
            self.exists = True
        except OSError:
            self.exists = False
            self.header = self.template.splitlines()
            return
        self.header, self.patterns, self.changed = _parse_lines(lines)

    def text(self, stamp=True):
        lines = list(self.header)
        while lines and not lines[-1].strip():
            lines.pop()
        if stamp and self.changed:
            lines.append(f"# changed: {self.changed:.0f}")
        return "\n".join(lines + self.patterns) + "\n"

    def save(self, touch=True):
        if touch:
            self.changed = time.time()
        system.write_atomic(self.path, self.text().encode("utf-8"))
        self.exists = True


def own_list(mountpoint, name="this player"):
    return PatternFile(player_file(mountpoint), TEMPLATE.replace("{name}", name))


def all_list():
    return PatternFile(host_all_file(), ALL_TEMPLATE)


def sync_all_players(mountpoint):
    """Bring the all-players list on this computer and on the player into
    line: the newer copy wins. Returns the list."""
    host = all_list()
    dev = PatternFile(player_all_file(mountpoint), ALL_TEMPLATE)
    if dev.exists and (dev.changed > host.changed or not host.exists):
        host.header, host.patterns, host.changed = dev.header, dev.patterns, dev.changed
        host.save(touch=False)
    elif host.exists and (host.changed > dev.changed or not dev.exists or dev.patterns != host.patterns):
        dev.header, dev.patterns, dev.changed = host.header, host.patterns, host.changed
        try:
            dev.save(touch=False)
        except OSError:
            pass   # (a read-only or full player: the sync reports that itself)
    return host


def patterns_for(mountpoint, name="this player", write=True):
    """Everything the player leaves out: its own list plus the all-players
    list. write=False (a preview) changes nothing on the player."""
    own = own_list(mountpoint, name)
    if not write:
        return own.patterns + all_list().patterns
    if not own.exists:
        try:
            own.save(touch=False)   # (with its instructions, for editing by hand)
        except OSError:
            pass
    return own.patterns + sync_all_players(mountpoint).patterns


def parse_patterns(text):
    """The patterns in pasted or imported skip-list text (comments and blank
    lines dropped, so nano-sync's lists can be pasted as they are)."""
    out, seen = [], set()
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.rstrip("\r")
        if line.strip() and not line.startswith("#") and line not in seen:
            seen.add(line)
            out.append(line)
    return out


def import_text(plist, text, replace=False):
    """Add pasted patterns to a list (or replace it with them). Returns how
    many were new."""
    new = parse_patterns(text)
    have = set(plist.patterns)
    fresh = [p for p in new if p not in have]
    if replace:
        plist.patterns = new
    else:
        plist.patterns += fresh
    plist.save()
    return len(fresh)


_matchers = {}


def _never(rel):
    return False


def matcher(patterns):
    """A fast test for "does any of these patterns match this path": all the
    patterns compiled into one regular expression (the same rules as
    fnmatch.fnmatchcase, which matching one pattern at a time would use)."""
    key = tuple(patterns)
    m = _matchers.get(key)
    if m is None:
        if not key:
            m = _never
        else:
            m = re.compile("|".join(f"(?:{fnmatch.translate(p)})" for p in key)).match
        if len(_matchers) > 64:
            _matchers.clear()
        _matchers[key] = m
    return m


def matches(rel, patterns):
    return bool(matcher(patterns)(rel))


# ------------------------------------------------------------------ the skip list screen's model

class SkipModel:
    """The library as artists → albums → tracks, with the player's own skip
    list and the all-players list, and the logic to skip or keep any
    selection by editing the patterns. Paths always use "/"."""

    def __init__(self, lib, mountpoint, name="this player", progress=None):
        self.lib, self.mountpoint, self.name = lib, mountpoint, name
        self.tree = collections.OrderedDict()       # artist -> album -> [rel]
        n = 0

        def stop(err):
            raise err
        for root, dirs, files in lib.walk(onerror=stop):
            dirs[:] = sorted((d for d in dirs if not d.startswith(".")), key=natural_key)
            for fname in sorted(files, key=natural_key):
                if fname.startswith(".") or os.path.splitext(fname)[1].lower() not in media.AUDIO_EXT:
                    continue
                rel = lib.rel(lib.join(root, fname))
                parts = rel.split("/")
                artist = parts[0] if len(parts) > 1 else LOOSE
                album = parts[1] if len(parts) > 2 else NO_ALBUM
                self.tree.setdefault(artist, collections.OrderedDict()).setdefault(album, []).append(rel)
                n += 1
                if progress and n % 50 == 0:
                    progress(n)
        if LOOSE in self.tree:
            self.tree.move_to_end(LOOSE)
        # albums in release order when the folder name has a year, e.g. "Nevermind (1991)"
        for artist, albums in self.tree.items():
            def order(album):
                years = re.findall(r"(?<!\d)(19\d\d|20\d\d)(?!\d)", album)
                return (album != NO_ALBUM, int(years[0]) if years else 9999, natural_key(album))
            self.tree[artist] = collections.OrderedDict(sorted(albums.items(), key=lambda kv: order(kv[0])))
        # Each artist's tracks, worked out once: the list on screen asks for
        # them again every time it's redrawn
        self._artist_tracks = {artist: [r for tracks in albums.values() for r in tracks]
                               for artist, albums in self.tree.items()}
        self.all = [r for tracks in self._artist_tracks.values() for r in tracks]
        self.managed = set()
        for artist, albums in self.tree.items():
            if artist != LOOSE:
                self.managed.add(self.artist_pat(artist))
            for album, tracks in albums.items():
                if album != NO_ALBUM:
                    self.managed.add(self.album_pat(artist, album))
                self.managed.update(glob_escape(r) for r in tracks)
        self.load()

    @staticmethod
    def artist_pat(artist):
        return glob_escape(artist) + "/*"

    @staticmethod
    def album_pat(artist, album):
        return glob_escape(artist) + "/" + glob_escape(album) + "/*"

    def load(self):
        self.own = own_list(self.mountpoint, self.name)
        self.everywhere = sync_all_players(self.mountpoint)
        self.recount()

    def recount(self):
        here, everywhere = matcher(self.own.patterns), matcher(self.everywhere.patterns)
        self.skipped_here = {r for r in self.all if here(r)}
        self.skipped_all = {r for r in self.all if everywhere(r)}
        self.skipped = self.skipped_here | self.skipped_all

    # -- what the list shows

    def tracks_of(self, item):
        """item: (artist,), (artist, album) or (artist, album, track). (The
        list returned is the model's own: it's read, never changed.)"""
        artist = item[0]
        if len(item) >= 3:
            return [item[2]]
        if len(item) == 2:
            return self.tree[artist][item[1]]
        return self._artist_tracks[artist]

    def state(self, tracks):
        """'all', 'some' or 'none' of these tracks are skipped."""
        n = sum(1 for r in tracks if r in self.skipped)
        return "all" if n == len(tracks) else "some" if n else "none"

    def everywhere_state(self, tracks):
        n = sum(1 for r in tracks if r in self.skipped_all)
        return "all" if n == len(tracks) else "some" if n else "none"

    def counts(self):
        """(tracks on the player, tracks skipped)."""
        return len(self.all) - len(self.skipped), len(self.skipped)

    # -- changing it

    def _cover(self, item):
        """The patterns that cover an item exactly."""
        artist = item[0]
        if len(item) >= 3:
            return [glob_escape(item[2])]
        if len(item) == 2:
            album = item[1]
            if album != NO_ALBUM:
                return [self.album_pat(artist, album)]
            return [glob_escape(r) for r in self.tree[artist][album]]
        if artist != LOOSE:
            return [self.artist_pat(artist)]
        return [glob_escape(r) for r in self.tracks_of(item)]

    def _skip(self, plist, item):
        artist = item[0]
        cover = self._cover(item)
        for c in cover:
            if c not in plist.patterns:
                plist.patterns.append(c)
        # tidy away patterns the new one makes redundant
        scope = self.tracks_of((artist,))
        for p in list(plist.patterns):
            if p in cover or p not in self.managed:
                continue
            hit = [r for r in scope if fnmatch.fnmatchcase(r, p)]
            if hit and all(any(fnmatch.fnmatchcase(r, c) for c in cover) for r in hit):
                plist.patterns.remove(p)

    def _keep(self, plist, item, blocked):
        artist = item[0]
        tracks = self.tracks_of(item)
        target = set(tracks)
        scope = self.tracks_of((artist,))
        for p in [p for p in plist.patterns if any(fnmatch.fnmatchcase(r, p) for r in tracks)]:
            if p not in self.managed:
                blocked.append(p)
                continue
            plist.patterns.remove(p)
            # keep skipping whatever else that pattern covered
            others = {r for r in scope if fnmatch.fnmatchcase(r, p) and r not in target}
            for alb, alb_tracks in self.tree[artist].items():
                mine = [r for r in alb_tracks if r in others]
                if not mine:
                    continue
                if alb != NO_ALBUM and len(mine) == len(alb_tracks):
                    plist.patterns.append(self.album_pat(artist, alb))
                else:
                    plist.patterns.extend(glob_escape(r) for r in mine)

    @staticmethod
    def _top_level(items):
        """Drop items inside another selected item (an album whose artist is
        also selected, say), so each is handled once."""
        chosen = set(map(tuple, items))
        out = []
        for it in map(tuple, items):
            if any(it[:n] in chosen for n in range(1, len(it))):
                continue
            if it not in out:
                out.append(it)
        return out

    def skip(self, items, everywhere=False):
        """Skip a selection on this player, or on all players."""
        plist = self.everywhere if everywhere else self.own
        for item in self._top_level(items):
            self._skip(plist, item)
        plist.save()
        if everywhere:
            sync_all_players(self.mountpoint)
        self.recount()

    def needs_everywhere(self, items):
        """Whether keeping this selection would bring tracks back on every
        player (they're skipped on all players): the app asks first."""
        return any(r in self.skipped_all for it in items for r in self.tracks_of(tuple(it)))

    def keep(self, items, everywhere=False):
        """Keep a selection on this player (and, with everywhere, take it off
        the all-players list too). Returns hand-written patterns that still
        skip some of it."""
        blocked = []
        lists = [self.own] + ([self.everywhere] if everywhere else [])
        for plist in lists:
            for item in self._top_level(items):
                self._keep(plist, item, blocked)
            plist.save()
        if everywhere:
            sync_all_players(self.mountpoint)
        self.recount()
        return sorted(set(blocked))

    def paste(self, text, everywhere=False, replace=False):
        """Paste in a skip list (nano-sync's files work as they are)."""
        plist = self.everywhere if everywhere else self.own
        added = import_text(plist, text, replace)
        if everywhere:
            sync_all_players(self.mountpoint)
        self.recount()
        return added

    def edit_text(self, everywhere=False):
        """The file's text, for editing by hand."""
        return (self.everywhere if everywhere else self.own).text(stamp=False)

    def set_text(self, text, everywhere=False):
        plist = self.everywhere if everywhere else self.own
        plist.header, plist.patterns, _ = _parse_lines(text.splitlines())
        plist.save()
        if everywhere:
            sync_all_players(self.mountpoint)
        self.recount()
