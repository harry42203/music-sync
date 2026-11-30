# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Skip-list suggestions: tracks someone may well want left off a player,
found from the library's names (and Jellyfin's details when it's set up).
They're only suggestions: nothing is skipped until it's chosen.

- Duplicates: the same song by the same artist on more than one album. The
  copy on the original album is kept (the earliest; a studio album over a
  compilation, best-of, or deluxe or anniversary edition) and the rest are
  suggested.
- Live versions; demos and alternate takes; remixes and edits;
  instrumentals and karaoke; interviews and commentary.
- Acoustic and unplugged versions are shown too, but not ticked: they're
  usually wanted.
- On an iPod (Apple's firmware counts skips): tracks often skipped, not
  ticked either. Their skip counts are recorded on this computer at each
  sync (save_skips), so they show when the iPod isn't plugged in.

A whole album of one kind ("Live at Leeds", "Demos") is suggested as the
album; otherwise single tracks. Suggestions turned down ("not a problem") are
remembered on this computer and not shown again."""

import collections
import json
import os
import re
import time
import unicodedata

from . import paths, system

DISMISSED_FILE = "skip-suggestions-dismissed.txt"
SKIPS_DIR = "skips"   # in the cache folder: {player id}.json, the iPod's skip counts
UNKNOWN_YEAR = 9999
# Often skipped: at least this many skips, and more skips than plays
MIN_SKIPS = 3

# (kind, heading, what it is, ticked to start with)
KINDS = [
    ("duplicate", "Duplicates", "The same song on more than one album. The copy on the original album is "
                                "kept; the copies on compilations, best-ofs and later editions are suggested.", True),
    ("live", "Live versions", "Recorded live, in a track's or an album's title.", True),
    ("demo", "Demos and alternate takes", "Demos, alternate takes, outtakes and rehearsals.", True),
    ("remix", "Remixes and edits", "Remixes, radio and single edits, extended mixes.", True),
    ("instrumental", "Instrumentals and karaoke", "Instrumental, karaoke and backing-track versions.", True),
    ("interview", "Interviews and commentary", "Interviews, commentary and other spoken bonus tracks.", True),
    ("acoustic", "Acoustic and unplugged", "Shown so you can decide; not ticked, as they're usually worth "
                                           "keeping.", False),
    ("skipped", "Often skipped", f"Skipped on the iPod at least {MIN_SKIPS} times, and more often than "
                                 "played. Not ticked: you decide.", False),
]

_W = r"(?<![a-z0-9])"   # word edges that work with accents and punctuation
_E = r"(?![a-z0-9])"
PATTERNS = {
    "acoustic": [rf"{_W}acoustic{_E}", rf"{_W}unplugged{_E}", rf"{_W}stripped{_E}"],
    "live": [rf"[\(\[]\s*live{_E}", rf"{_W}live\s*[\)\]]", rf"\s[-–]\s*live{_E}", rf"{_W}live (at|from|in|on|of){_E}",
             rf"{_W}in concert{_E}", rf"{_W}live (album|recordings?|sessions?|versions?|takes?){_E}",
             r"^live$", rf"{_W}bbc sessions?{_E}", rf"{_W}peel sessions?{_E}"],
    "demo": [rf"{_W}demos?{_E}", rf"{_W}alternate (takes?|versions?|mix(es)?){_E}", rf"{_W}alt\.? takes?{_E}",
             rf"{_W}outtakes?{_E}", rf"{_W}rehearsals?{_E}", rf"{_W}(early|rough|first) (versions?|mix|takes?){_E}",
             rf"{_W}take \d+{_E}", rf"{_W}work(ing)? (tape|version|in progress){_E}", rf"{_W}sessions? takes?{_E}"],
    "remix": [rf"{_W}remix(es|ed)?{_E}", rf"{_W}(radio|single|album|7\"?|12\"?) (edit|version|mix){_E}",
              rf"{_W}extended (mix|version|edit){_E}", rf"{_W}(club|dub|dance) (mix|version){_E}",
              rf"[\(\[][^\)\]]*{_W}mix{_E}[^\)\]]*[\)\]]", rf"{_W}edit\s*[\)\]]"],
    "instrumental": [rf"{_W}instrumentals?{_E}", rf"{_W}karaoke{_E}", rf"{_W}backing tracks?{_E}",
                     rf"{_W}minus one{_E}", rf"{_W}a cappella{_E}"],
    "interview": [rf"{_W}interviews?{_E}", rf"{_W}commentary{_E}", rf"{_W}track[- ]by[- ]track{_E}",
                  rf"{_W}spoken word{_E}", rf"{_W}in (his|her|their) own words{_E}"],
}
# (each kind's shapes as one expression: one search per kind, not one per shape)
_COMPILED = {k: re.compile("|".join(f"(?:{p})" for p in v)) for k, v in PATTERNS.items()}
# "Mix" in a remastered tag isn't a remix ("(2011 Remastered Mix)"); "Live" in
# a studio title isn't live ("Live and Let Die", "Live Forever"): only the
# shapes above count.
_NOT_REMIX = re.compile(rf"{_W}(remaster(ed)?|mono|stereo) (mix|version){_E}")

# A copy on one of these is less "original" than one on a studio album
_LATER_EDITION = re.compile(
    rf"{_W}(greatest hits|best of|the very best|hits|collection|anthology|essential|essentials|gold|platinum|"
    rf"singles|retrospective|definitive|ultimate|deluxe|anniversary|expanded|remaster(ed)?|edition|"
    rf"box set|complete|compilation|soundtrack|ost|b-sides|rarities|bonus){_E}")
# Tags that don't make a different recording ("(Remastered 2011)", "- 2009 Remaster")
_SAME_SONG_TAGS = re.compile(
    r"\s*[\(\[][^\)\]]*(remaster|mono|stereo|bonus|single|album version|explicit|clean|feat\.?|ft\.?|with )"
    r"[^\)\]]*[\)\]]"
    r"|\s+[-–]\s+((\d{4} )?(digital )?remaster(ed)?( \d{4})?( version)?|mono|stereo|single version|album version)\b.*$")
_TRACK_NO = re.compile(r"^\s*(\d{1,2}[-.])?\d{1,3}\s*([-–.]\s*|\s+)")
_YEAR = re.compile(r"(?<!\d)(19\d\d|20\d\d)(?!\d)")
_NUMBER_ONLY = re.compile(r"(track )?\d+")   # a "title" that's only a track number
VARIOUS = {"various artists", "various", "va", "compilations", "soundtracks"}
# Titles many albums share without being the same song
GENERIC = {"intro", "outro", "interlude", "prelude", "untitled", "hidden track", "bonus track", "skit",
           "reprise", "introduction", "overture", "silence"}


def _fold(text):
    """Lowercase without accents, for matching."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def song_key(title):
    """A title with the tags that don't change the recording taken off, for
    spotting the same song ("Layla (2011 Remaster)" == "Layla")."""
    t = _fold(title)
    for _ in range(3):
        t = _SAME_SONG_TAGS.sub("", t)
    t = t.replace("&", " and ")
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def kinds_of(text):
    """Which kinds a title is ("Hey Joe (Live at Monterey)" -> {"live"})."""
    t = _fold(text)
    found = set()
    for kind, pat in _COMPILED.items():
        if not pat.search(t):
            continue
        if kind == "remix" and _NOT_REMIX.search(t) and not pat.search(_NOT_REMIX.sub("", t)):
            continue
        found.add(kind)
    if "acoustic" in found:
        found.discard("live")   # ("MTV Unplugged" is acoustic, which they asked to keep)
    return found


def _track_title(fname):
    stem = os.path.splitext(fname)[0]
    return _TRACK_NO.sub("", stem, count=1) or stem


def _album_year(album):
    years = _YEAR.findall(album or "")
    return int(years[0]) if years else UNKNOWN_YEAR


def describe(rel, meta=None):
    """(artist, album, title, year, seconds) for a library track, from
    Jellyfin's details if there are any, otherwise from its folders and name
    ("Artist/Album (1991)/03 - Title.flac")."""
    parts = rel.split("/")
    artist = parts[0] if len(parts) > 1 else ""
    album = parts[1] if len(parts) > 2 else ""
    title = _track_title(parts[-1])
    if _fold(artist) in VARIOUS and " - " in title:   # ("Various Artists/…/03 - Artist - Title")
        artist, title = title.split(" - ", 1)
    year, secs = _album_year(album), 0
    m = (meta or {}).get(rel)
    if m:
        artist = m.get("artist") or artist
        title = m.get("title") or title
        year = m.get("year") or year
        secs = m.get("seconds") or 0
    return artist, album, title, year, secs


# One copy of a song, for telling duplicates apart
Copy = collections.namedtuple("Copy", "rel artist album title year secs")

_SINGLE = re.compile(rf"{_W}(single|ep|maxi[- ]single|cd single|7\"? single){_E}")


def is_single(album, tracks):
    """A single or EP rather than an album: named so ("Failure - Single",
    "Ghosts EP"), or a short release named after one of its songs, or one or
    two tracks."""
    name = _YEAR.sub("", album or "")
    if not album:
        return False
    if _SINGLE.search(_fold(name)):
        return True
    if len(tracks) <= 2:
        return True
    if len(tracks) <= 5:
        own = song_key(re.sub(r"[\(\[]\s*[\)\]]", "", name))
        return any(song_key(_track_title(r.rsplit("/", 1)[-1])) == own for r in tracks)
    return False


def load_dismissed():
    try:
        with open(os.path.join(paths.config_dir(), DISMISSED_FILE), encoding="utf-8") as f:
            return {tuple(line.rstrip("\n").split("\t", 1)) for line in f if "\t" in line}
    except (OSError, ValueError):
        return set()


def dismiss(pairs):
    """Turn suggestions down: [(kind, track or album path)]."""
    have = load_dismissed() | {tuple(p) for p in pairs}
    os.makedirs(paths.config_dir(), exist_ok=True)
    text = "".join(f"{k}\t{r}\n" for k, r in sorted(have))
    system.write_atomic(os.path.join(paths.config_dir(), DISMISSED_FILE), text.encode("utf-8"))


def save_skips(pid, counts):
    """Record an iPod's skip counts after a sync: {library path: (skips, plays)}."""
    data = {"time": time.time(), "tracks": {rel: list(v) for rel, v in counts.items()}}
    system.write_atomic(os.path.join(paths.cache_dir(), SKIPS_DIR, f"{pid}.json"),
                        json.dumps(data, ensure_ascii=False).encode("utf-8"))


def load_skips(pid):
    """{library path: (skips, plays)} as recorded at the player's last sync ({} if none)."""
    try:
        with open(os.path.join(paths.cache_dir(), SKIPS_DIR, f"{pid}.json"), encoding="utf-8") as f:
            tracks = json.load(f).get("tracks", {})
        return {rel: (int(v[0]), int(v[1])) for rel, v in tracks.items()}
    except (OSError, ValueError, TypeError, AttributeError, IndexError):
        return {}


def often_skipped(tree, skips, skipped, dismissed, taken, meta=None):
    """The "Often skipped" items, most skipped first. taken: tracks
    already suggested as another kind."""
    where = {rel: (artist, album) for artist, albums in tree.items() for album, tracks in albums.items()
             for rel in tracks}
    out = []
    for rel, (n, plays) in sorted(skips.items(), key=lambda kv: (-kv[1][0], kv[0])):
        if (n < MIN_SKIPS or n <= plays or rel not in where or rel in skipped or rel in taken
                or ("skipped", rel) in dismissed):
            continue
        artist, album = where[rel]
        a, _album, title, _year, _secs = describe(rel, meta)
        out.append({"keys": [[artist, album, rel]], "id": rel, "tracks": [rel], "label": title,
                    "sub": f"{a} · {album} · skipped {n:,} times, played {plays:,}"})
    return out


def find(tree, meta=None, skipped=frozenset(), dismissed=None, skips=None):
    """tree: artist -> album -> [library paths] (the skip list's). skips:
    an iPod's {library path: (skips, plays)}, for "Often skipped". Returns
    [{"kind", "title", "about", "ticked", "items": [item]}] in KINDS order,
    leaving out empty kinds. An item is {"keys": the skip list items it
    covers ([artist, album] or [artist, album, path] each), "id": path or
    album path, "tracks": [paths], "label", "sub", "ticked"}. Duplicates come
    first as whole albums (a re-release or best-of that's mostly repeats:
    only its repeated songs are skipped), then per song in groups, the kept
    copy first ({"group": n})."""
    dismissed = load_dismissed() if dismissed is None else dismissed
    out = collections.OrderedDict((k, []) for k, *_ in KINDS)
    flagged = set()

    # Whole albums of one kind, then single tracks
    for artist, albums in tree.items():
        for album, tracks in albums.items():
            live = [r for r in tracks if r not in skipped]
            if not live:
                continue
            album_kinds = kinds_of(album) if album else set()
            album_id = f"{artist}/{album}"
            for kind in album_kinds:
                if (kind, album_id) not in dismissed:
                    out[kind].append({"keys": [[artist, album]], "id": album_id, "tracks": live,
                                      "label": album, "sub": f"{artist} · {len(live)} track(s)"})
                flagged.update(live)
            if album_kinds:
                continue
            for rel in live:
                a, _album, title, _year, _secs = describe(rel, meta)
                for kind in kinds_of(title):
                    if (kind, rel) not in dismissed:
                        out[kind].append({"keys": [[artist, album, rel]], "id": rel, "tracks": [rel],
                                          "label": title, "sub": f"{a} · {album}"})
                    flagged.add(rel)

    # Duplicates: same artist and song, not already one of the kinds above
    songs = collections.defaultdict(list)
    for artist, albums in tree.items():
        for album, tracks in albums.items():
            for rel in tracks:
                if rel in flagged:
                    continue
                a, _album, title, year, secs = describe(rel, meta)
                key = song_key(title)
                if key and key not in GENERIC and not _NUMBER_ONLY.fullmatch(key):
                    songs[(_fold(a).strip(), key)].append(Copy(rel, artist, album, title, year, secs))
    album_size = {(artist, album): sum(1 for r in tracks if r not in skipped)
                  for artist, albums in tree.items() for album, tracks in albums.items()}
    singles = {(artist, album) for artist, albums in tree.items() for album, tracks in albums.items()
               if is_single(album, tracks)}
    groups = []

    def originality(c):
        # never a single or EP when an album has the song (even when the
        # single came out first); then the earliest; then a studio album
        # over a compilation or later edition; then the fuller album
        later = bool(_LATER_EDITION.search(_fold(c.album))) or _fold(c.artist) in VARIOUS
        return ((c.artist, c.album) in singles, c.year, later, -album_size.get((c.artist, c.album), 0),
                len(c.album), c.album)

    for _song, copies in sorted(songs.items()):
        if len({c.album for c in copies}) < 2:
            continue   # (one album: two tracks with the same name aren't copies)
        # Same recording? With lengths from Jellyfin, ones over 10 s apart aren't
        lengths = [c.secs for c in copies if c.secs]
        if len(lengths) == len(copies) and max(lengths) - min(lengths) > 10:
            continue
        copies.sort(key=originality)
        keep, others = copies[0], [c for c in copies[1:] if c.rel not in skipped]
        if others:
            groups.append((keep, others))

    # An album that's mostly songs already on the artist's other albums (a
    # re-release, a best-of) is one suggestion, not a row per song
    repeats = collections.defaultdict(list)
    for _keep, others in groups:
        for c in others:
            repeats[(c.artist, c.album)].append(c)
    whole = {}
    for (artist, album), cs in repeats.items():
        total = album_size.get((artist, album), 0)
        if (len(cs) >= 3 and len(cs) * 2 >= total) or ((artist, album) in singles and len(cs) == total):
            whole[(artist, album)] = cs
    for (artist, album), cs in sorted(whole.items(), key=lambda kv: (_fold(kv[0][0]), _fold(kv[0][1]))):
        album_id = f"{artist}/{album}"
        if ("duplicate", album_id) in dismissed:
            continue
        total = album_size[(artist, album)]
        keys = ([[artist, album]] if len(cs) == total else [[artist, album, c.rel] for c in cs])
        what = "single or EP · " if (artist, album) in singles else ""
        out["duplicate"].append({
            "keys": keys, "id": album_id, "tracks": [c.rel for c in cs], "label": album,
            "sub": f"{artist} · {what}" + (
                ("its song is on an album" if total == 1 else f"all {total} songs are on albums")
                if (artist, album) in singles and len(cs) == total else
                f"all {total} songs are on other albums" if len(cs) == total else
                f"{len(cs)} of {total} songs are on other albums (the rest stay)")})
    group = 0
    for keep, others in groups:
        shown = [c for c in others
                 if (c.artist, c.album) not in whole and ("duplicate", c.rel) not in dismissed]
        if not shown:
            continue
        group += 1
        for c, kept in [(keep, True)] + [(c, False) for c in shown]:
            out["duplicate"].append({"keys": [[c.artist, c.album, c.rel]], "id": c.rel, "tracks": [c.rel],
                                     "group": group, "label": c.title,
                                     "sub": f"{c.artist} · {c.album}" + (" · kept" if kept else ""),
                                     "keep": kept})
    if skips:
        taken = flagged | {c.rel for _keep, others in groups for c in others}
        out["skipped"] = often_skipped(tree, skips, skipped, dismissed, taken, meta)
    sections = []
    for kind, title, about, ticked in KINDS:
        items = out[kind]
        if not items:
            continue
        for it in items:
            it["ticked"] = ticked and not it.get("keep", False)
            it["kind"] = kind
        sections.append({"kind": kind, "title": title, "about": about, "ticked": ticked, "items": items})
    return sections


def jellyfin_details(cfg, rels):
    """{library path: {"title", "artist", "year", "seconds"}} from Jellyfin,
    for better matching (proper titles and lengths)."""
    from . import jellyfin as jf
    c = jf.connect(cfg)
    uid = jf.user_id(c)
    lookup = {rel: rel for rel in rels}
    out = {}
    for it in jf.items(c, uid, IncludeItemTypes="Audio", Recursive="true", Fields="Path,ProductionYear",
                       EnableUserData="false", EnableImages="false"):
        rel = jf.map_path(it.get("Path") or "", lookup)
        if rel:
            out[rel] = {"title": it.get("Name") or "",
                        "artist": next(iter(it.get("Artists") or []), "") or it.get("AlbumArtist") or "",
                        "year": it.get("ProductionYear") or 0,
                        "seconds": int(it.get("RunTimeTicks") or 0) // 10_000_000}
    return out
