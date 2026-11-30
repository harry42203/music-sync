# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Genres. A track's tags can list several ("Alternative Metal;Alternative
Rock;Post-Grunge"), but the iPod's own firmware keeps one genre per track and
shows a list like that as one long genre of its own. So on the iPod each track
gets one of its genres: the one most of the music on the player shares, which
keeps the Genres menu short and puts each album where most of its kind is."""

import collections

# Old ID3v1 genre names (some taggers still write them) that are short for
# the name everything else uses
ID3V1_NAMES = {"alternrock": "Alternative Rock"}


def split(text):
    """A genre tag -> its genres, in the order listed, without blanks or
    repeats. ffprobe joins a tag's several genres with ";"."""
    out, seen = [], set()
    for part in (text or "").replace("\0", ";").split(";"):
        genre = " ".join(part.split())
        genre = ID3V1_NAMES.get(genre.casefold(), genre)
        key = genre.casefold()
        if genre and key not in seen:
            seen.add(key)
            out.append(genre)
    return out


def choose(tags):
    """{track: its genre tag} -> {track: the one genre it gets}. Each track
    gets the one of its genres that the most tracks have (on a tie, the one
    listed first), spelt the way most tracks spell it ("Hip Hop" and "hip hop"
    are one genre; on a tie, the capitalised spelling). Tracks without a genre
    are left out."""
    lists = {track: split(text) for track, text in tags.items()}
    counts = collections.Counter()
    spellings = collections.defaultdict(collections.Counter)
    for genres in lists.values():
        for genre in genres:
            counts[genre.casefold()] += 1
            spellings[genre.casefold()][genre] += 1
    out = {}
    for track, genres in lists.items():
        if genres:
            best = max(genres, key=lambda genre: counts[genre.casefold()])   # (max keeps the first of equals)
            names = spellings[best.casefold()]
            out[track] = max(names, key=lambda name: (names[name], name != name.lower()))
    return out
