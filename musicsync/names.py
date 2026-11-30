# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Names: sorting them the way people read them, comparing them loosely, and
the file names tracks get on a player. Nothing here knows about a particular
sync, so every other part of Music Sync can use it."""

import re
import unicodedata

BAD_CHARS = re.compile(r'[:?"*<>|\\]')  # not allowed on FAT/exFAT (or Windows)
TRACK_NAME = re.compile(r"^.+? - (\d{1,4}) - (.+)$")
NUMBERED = re.compile(r"^(\d{1,4}) - (.+)$")
_DIGITS = re.compile(r"(\d+)")


def natural_key(s):
    """Sort '2 - x' before '10 - x'."""
    return [int(t) if t.isdigit() else t.lower() for t in _DIGITS.split(s)]


def loose(text):
    """For comparing names that differ only in punctuation, accents, case or a
    leading "The": "AC+DC" ~ "ACDC", "Beyonce" ~ "Beyoncé", "The Beatles" ~ "Beatles"."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if c.isalnum()).casefold()
    return text[3:] if text.startswith("the") and len(text) > 3 else text


def numbered_name(rel):
    """'Artist/Album/Artist - Album - 07 - Title.mp3' -> 'Artist/Album/07 - Title.mp3'.
    Only files that start with their artist's name (allowing for punctuation,
    accents and case) are changed."""
    if "/" not in rel:
        return rel
    folder, name = rel.rsplit("/", 1)
    artist = rel.split("/", 1)[0]
    head, sep, rest = name.partition(" - ")
    if not sep:
        return rel
    head = loose(head)
    if not head or head != loose(artist):
        return rel
    m = TRACK_NAME.match(rest)
    return f"{folder}/{m.group(1)} - {m.group(2)}" if m else rel


def title_name(rel):
    """'Artist/Album/07 - Title.mp3' (or the long form) -> 'Artist/Album/Title.mp3'
    (the track number stays in the tags)."""
    rel = numbered_name(rel)
    folder, name = rel.rsplit("/", 1) if "/" in rel else ("", rel)
    m = NUMBERED.match(name)
    if not m:
        return rel
    return f"{folder}/{m.group(2)}" if folder else m.group(2)


def sanitize(rel):
    """A path with the characters a player's filesystem can't hold replaced."""
    parts = []
    for part in rel.split("/"):
        part = BAD_CHARS.sub("_", part).rstrip(". ")
        parts.append(part or "_")
    return "/".join(parts)
