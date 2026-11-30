# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Checking an iPod with Apple's firmware (read only: nothing is changed).

- Which iPod it is: the kind (from its USB connection), its model and
  FireWire ID, and whether its database is signed (the iPod classic's
  firmware shows no music otherwise).
- The database: tracks, plays, skips, and Music Sync's extras (lyrics,
  gapless playback, smart playlists).
- The files: tracks whose file isn't on the iPod, and music files nothing
  refers to.
- The cover art. Apple's firmware keeps the pictures in iPod_Control/Artwork:
  ArtworkDB says where each track's picture is (a file and a place in it),
  and the .ithmb files hold them. If the two get out of step, tracks show
  garbage or another album's picture. This finds pictures pointing past the
  end of their file, two pictures in one place, tracks linked to a picture
  that isn't there, and (reading every picture) tracks whose picture differs
  from the rest of their album: every track of an album is given the same
  cover, so their pictures should match byte for byte.

Each finding is a row (label, what was found, whether it's a problem), and
problems come with what fixes them."""

import collections
import hashlib
import os
import struct

from .runner import human

ART_DIR = "iPod_Control/Artwork"


def parse_artworkdb(path):
    """[(image id, track dbid, [(.ithmb file, offset, size, format)])]"""
    with open(path, "rb") as f:
        data = f.read()

    def u32(o):
        return struct.unpack_from("<I", data, o)[0]

    def i16(o):
        return struct.unpack_from("<h", data, o)[0]

    def tag(o):
        return data[o:o + 4]

    if tag(0) != b"mhfd":
        raise ValueError("not an ArtworkDB")
    images = []
    pos = u32(4)
    for _ in range(u32(20)):
        if tag(pos) != b"mhsd":
            raise ValueError(f"unexpected record at {pos}")
        if i16(pos + 12) == 1:   # the image list
            li = pos + u32(pos + 4)
            if tag(li) != b"mhli":
                raise ValueError(f"unexpected record at {li}")
            c = li + u32(li + 4)
            for _ in range(u32(li + 8)):
                if tag(c) != b"mhii":
                    raise ValueError(f"unexpected record at {c}")
                image_id, dbid = u32(c + 16), struct.unpack_from("<Q", data, c + 20)[0]
                thumbs, m = [], c + u32(c + 4)
                for _ in range(u32(c + 12)):
                    if tag(m) != b"mhod":
                        break
                    if i16(m + 12) == 2 and tag(m + u32(m + 4)) == b"mhni":
                        ni = m + u32(m + 4)
                        fmt, off, size = u32(ni + 16), u32(ni + 20), u32(ni + 24)
                        name, s = None, ni + u32(ni + 4)
                        if s < ni + u32(ni + 8) and tag(s) == b"mhod" and i16(s + 12) == 3:
                            raw = data[s + 36:s + 36 + u32(s + 24)]
                            name = raw.decode("utf-16-le" if data[s + 28] == 2 else "utf-8", "replace")
                        thumbs.append((name or f":F{fmt}_1.ithmb", off, size, fmt))
                    m += u32(m + 8)
                images.append((image_id, dbid, thumbs))
                c += u32(c + 8)
        pos += u32(pos + 8)
    return images


def _ithmb(art_dir, name):
    return os.path.join(art_dir, *name.lstrip(":").split(":"))


def picture_files(art_dir, images):
    """(pictures past the end of their file, [sets of pictures sharing a
    place], {picture file: size, or -1 if it's missing})"""
    sizes, past_end, at = {}, set(), collections.defaultdict(set)
    for image_id, _dbid, thumbs in images:
        for name, off, size, fmt in thumbs:
            path = _ithmb(art_dir, name)
            if path not in sizes:
                sizes[path] = os.path.getsize(path) if os.path.exists(path) else -1
            if sizes[path] < 0 or off + size > sizes[path]:
                past_end.add(image_id)
            at[(path, off, fmt)].add(image_id)
    return past_end, [ids for ids in at.values() if len(ids) > 1], sizes


def _name(tr):
    return f"{tr.artist} – {tr.title}"


def check_art(mount, tracks, folder_of, progress=None):
    """The cover-art rows. tracks: the iPod's music tracks (gpod.IpodTrack);
    folder_of: {path on the iPod (lowercase): its album's folder in the
    library}, from Music Sync's record. progress(n, total) while reading."""
    rows = []
    art_dir = os.path.join(mount, *ART_DIR.split("/"))
    db_path = os.path.join(art_dir, "ArtworkDB")
    if not os.path.exists(db_path):
        return [("Pictures", "none on the iPod yet", False)]
    try:
        images = parse_artworkdb(db_path)
    except (OSError, ValueError, struct.error) as e:
        return [("Picture list", f"Apple's picture list (ArtworkDB) can't be read: {e}", True)]
    past_end, shared, sizes = picture_files(art_dir, images)
    missing_files = [os.path.basename(p) for p, s in sizes.items() if s < 0]
    total = sum(s for s in sizes.values() if s > 0)
    rows.append(("Pictures", f"{len(images):,} in Apple's picture list, {len(sizes):,} picture file(s) "
                             f"({human(total)})", False))
    if missing_files:
        rows.append(("Picture files missing", ", ".join(sorted(missing_files)), True))
    bad = past_end | {i for ids in shared for i in ids}
    by_id = {image_id: thumbs for image_id, _dbid, thumbs in images}
    owner = {image_id: dbid for image_id, dbid, _ in images}
    image_of = {dbid: image_id for image_id, dbid, _ in images}
    by_dbid = {tr.t.dbid: tr for tr in tracks}
    without = missing = damaged = other_album = 0
    examples = []
    for tr in tracks:
        link = tr.t.mhii_link or image_of.get(tr.t.dbid, 0)
        if not link:
            without += 1
            continue
        if link not in by_id:
            missing += 1
            continue
        if link in bad:
            damaged += 1
        first = by_dbid.get(owner[link])
        if first is not None and first is not tr and (first.album, first.artist) != (tr.album, tr.artist):
            other_album += 1
            if len(examples) < 5:
                examples.append(f"{_name(tr)} (has the picture of {first.artist} – {first.album})")
    rows.append(("Tracks without a picture", f"{without:,}", False))
    if missing:
        rows.append(("Linked to a picture that isn't there", f"{missing:,} track(s)", True))
    if damaged:
        rows.append(("Damaged pictures", f"{damaged:,} track(s)", True))
    if other_album:
        rows.append(("Another album's picture", f"{other_album:,} track(s): " + "; ".join(examples), True))
    rows += _compare_albums(art_dir, by_id, tracks, folder_of, progress)
    return rows


def _compare_albums(art_dir, by_id, tracks, folder_of, progress):
    """Reads every picture: tracks whose picture differs from the rest of
    their album's."""
    files, digest = {}, []
    try:
        for n, tr in enumerate(tracks, 1):
            parts = []
            for name, off, size, fmt in sorted(by_id.get(tr.t.mhii_link) or [], key=lambda x: x[3]):
                path = _ithmb(art_dir, name)
                if path not in files:
                    files[path] = open(path, "rb")
                files[path].seek(off)
                parts.append(f"{fmt}:" + hashlib.sha1(files[path].read(size)).hexdigest())
            if parts:
                digest.append((tr, tuple(parts)))
            if progress and n % 250 == 0:
                progress(n, len(tracks))
    except OSError as e:
        return [("Reading the pictures", f"stopped: {e}", True)]
    finally:
        for f in files.values():
            f.close()
    albums = collections.defaultdict(list)
    for tr, d in digest:
        folder = folder_of.get(tr.path.lower())
        if folder is not None:
            albums[folder].append((tr, d))
    odd = []
    for items in albums.values():
        usual = collections.Counter(d for _tr, d in items).most_common(1)[0][0]
        odd += [tr for tr, d in items if d != usual]
    if not odd:
        return [("Pictures within each album", f"all match ({len(albums):,} albums)", False)]
    names = "; ".join(_name(tr) for tr in odd[:5]) + (f"; and {len(odd) - 5:,} more" if len(odd) > 5 else "")
    return [("Pictures that differ from the rest of their album", f"{len(odd):,} track(s): {names}", True)]


def check_files(mount, db, state, owned):
    """Rows for the music files: tracks in the database whose file isn't on
    the iPod; files in iPod_Control/Music nothing refers to; tracks in Music
    Sync's record that aren't in the database."""
    rows = []
    tracks = db.tracks()
    gone, short = [], []
    for tr in tracks:
        full = os.path.join(mount, *tr.path.split("/"))
        try:
            if tr.size and os.path.getsize(full) < tr.size:
                short.append(tr)
        except OSError:
            gone.append(tr)
    known = {tr.path.lower() for tr in tracks} | {e["path"].lower() for e in state["tracks"].values()
                                                  if e.get("path")}
    known |= {k.lower() for k in owned}
    stray = 0
    music = os.path.join(mount, "iPod_Control", "Music")
    for folder in (os.listdir(music) if os.path.isdir(music) else []):
        full = os.path.join(music, folder)
        if os.path.isdir(full):
            stray += sum(1 for name in os.listdir(full)
                         if f"iPod_Control/Music/{folder}/{name}".lower() not in known
                         and os.path.isfile(os.path.join(full, name)))
    unlisted = sum(1 for e in state["tracks"].values() if e.get("path") and db.get(e["path"]) is None)
    rows.append(("Missing files", f"{len(gone):,} track(s) in the database whose file isn't on the iPod"
                 + (": " + "; ".join(_name(tr) for tr in gone[:5]) if gone else ""), bool(gone)))
    if short:
        rows.append(("Cut-short files", f"{len(short):,} track(s) whose file is shorter than the database "
                     "says (cut off mid-write, or emptied by a filesystem check): "
                     + "; ".join(_name(tr) for tr in short[:5]), True))
    rows.append(("Stray files", f"{stray:,} music file(s) nothing refers to", bool(stray)))
    if unlisted:
        rows.append(("Not in the database", f"{unlisted:,} track(s) Music Sync put on the iPod", True))
    return rows


def check_identity(ident, signature):
    """Rows for which iPod it is (a gpod.Identity) and how its database is
    signed (gpod.database_signature; None if there's no database yet)."""
    from .gpod import shown_model
    if ident.kind:
        connected = f"{ident.kind} (USB {ident.usb})"
    elif ident.usb:
        connected = f"USB {ident.usb}: not an iPod's own connection (a card reader?)"
    else:
        connected = "not known"
    if ident.usb_id:
        connected += f", FireWire ID {ident.usb_id}"
    rows = [("Connected as", connected, False)]
    if ident.problem:
        rows.append(("Model", ident.problem, True))
    else:
        model = ident.description or "not one libgpod knows"
        rows.append(("Model", model + (f" (model {shown_model(ident.model)})" if ident.model else ""), False))
        if ident.changes:
            rows.append(("SysInfo", f"the next sync records {ident.changes_text()} in it", False))
    if ident.signed and signature is not None:
        if signature != "hash58":
            rows.append(("Signature", "the database isn't signed, so Apple's firmware shows no music", True))
        elif ident.recorded_id and ident.usb_id and ident.recorded_id != ident.usb_id:
            rows.append(("Signature", f"signed for another iPod (FireWire ID {ident.recorded_id}), so Apple's "
                                      "firmware shows no music", True))
        else:
            rows.append(("Signature", "signed (hash58)"
                         + (f" with FireWire ID {ident.recorded_id}" if ident.recorded_id else ""), False))
    return rows


# What fixes each kind of problem (by its row's label)
FIXES = {
    "Missing files": "The next sync writes them again.",
    "Cut-short files": "The next sync writes them again.",
    "Stray files": "The next sync removes them.",
    "Not in the database": "The next sync puts them back.",
    "Picture files missing": "Redo Cover Art makes every picture again.",
    "Linked to a picture that isn't there": "Redo Cover Art makes every picture again.",
    "Damaged pictures": "Redo Cover Art makes every picture again.",
    "Another album's picture": "Redo Cover Art makes every picture again.",
    "Pictures that differ from the rest of their album": "Redo Cover Art makes every picture again.",
    "Picture list": "Redo Cover Art makes every picture again.",
    "Cover art": "Set the iPod's model number in its player settings (libgpod needs it for the pictures).",
    "Database": "Restore a back-up of the database (on this page), then sync.",
    "Signature": "Sync the iPod: the sync signs its database for this iPod.",
}


def advice(rows):
    """What to do about the problems found, each once."""
    out = []
    for label, _value, problem in rows:
        fix = FIXES.get(label)
        if problem and fix and fix not in out:
            out.append(fix)
    return out
