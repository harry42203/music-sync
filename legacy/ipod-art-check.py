# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Checks the iPod's cover art for Apple's firmware. Read only: nothing on
the iPod is changed.

Apple's firmware keeps the pictures in iPod_Control/Artwork: ArtworkDB says
where each track's picture is (a file and a place in it), and the .ithmb
files hold the pictures. If the two get out of step, tracks show garbage or
another album's picture. This looks for:
  - pictures ArtworkDB points to that aren't in the .ithmb file
  - two different pictures pointing to the same place
  - tracks whose picture belongs to a track on another album

Run (Flatpak):  flatpak run --command=python3 com.ballycon.MusicSync - < ipod-art-check.py
"""

import collections
import glob
import os
import struct
import sys


def parse_artworkdb(path):
    """[(image id, track dbid, [(ithmb file, offset, size, format)])]"""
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


def check_files(art_dir, images):
    """(pictures past the end of their file, places shared by different pictures)"""
    sizes, past_end, at = {}, [], collections.defaultdict(set)
    for image_id, _dbid, thumbs in images:
        for name, off, size, fmt in thumbs:
            path = os.path.join(art_dir, *name.lstrip(":").split(":"))
            if path not in sizes:
                sizes[path] = os.path.getsize(path) if os.path.exists(path) else -1
            if sizes[path] < 0 or off + size > sizes[path]:
                past_end.append(image_id)
            at[(path, off, fmt)].add(image_id)
    shared = [ids for ids in at.values() if len(ids) > 1]
    return sorted(set(past_end)), shared, sizes


def main():
    mounts = sys.argv[1:] or [m for m in glob.glob("/run/media/*/*")
                              if os.path.isdir(os.path.join(m, "iPod_Control"))]
    if not mounts:
        sys.exit("No iPod found: plug it in (and let it mount), then run this again.")
    mount = mounts[0]
    art_dir = os.path.join(mount, "iPod_Control", "Artwork")
    images = parse_artworkdb(os.path.join(art_dir, "ArtworkDB"))
    past_end, shared, sizes = check_files(art_dir, images)
    print(f"iPod: {mount}")
    print(f"Pictures in ArtworkDB: {len(images):,}")
    for path, size in sorted(sizes.items()):
        print(f"  {os.path.basename(path)}: {size / 1e6:.1f} MB" if size >= 0 else
              f"  {os.path.basename(path)}: MISSING")
    print(f"Pictures pointing past the end of their file: {len(past_end):,}")
    print(f"Places used by more than one picture: {len(shared):,}")

    from musicsync import gpod
    db = gpod.IpodDB(mount, create=False)
    try:
        tracks = [tr for tr in db.tracks() if not tr.is_podcast]
        by_dbid = {tr.t.dbid: tr for tr in tracks}
        image_of = {dbid: image_id for image_id, dbid, _ in images}
        ids = {image_id for image_id, _, _ in images}
        owner = {image_id: dbid for image_id, dbid, _ in images}
        bad_ids = set(past_end) | {i for ids_ in shared for i in ids_}

        def name(tr):
            return f"{tr.artist} – {tr._get('album')} – {tr.title}"

        no_art = other_album = missing = damaged = 0
        examples = []
        for tr in tracks:
            link = tr.t.mhii_link or image_of.get(tr.t.dbid, 0)
            if not link:
                no_art += 1
                continue
            if link not in ids:
                missing += 1
                continue
            if link in bad_ids:
                damaged += 1
                if len(examples) < 15:
                    examples.append(f"  damaged picture: {name(tr)}")
            first = by_dbid.get(owner[link])
            if first is not None and first is not tr and (first._get("album"), first.artist) != \
                    (tr._get("album"), tr.artist):
                other_album += 1
                if len(examples) < 15:
                    examples.append(f"  {name(tr)}\n      has the picture of {first.artist} – {first._get('album')}")
        print(f"Tracks (music): {len(tracks):,}; without a picture: {no_art:,}")
        print(f"Tracks pointing to a picture that isn't there: {missing:,}")
        print(f"Tracks whose picture is damaged (see above): {damaged:,}")
        print(f"Tracks with another album's picture: {other_album:,}")
        if examples:
            print("Examples:")
            print("\n".join(examples))
        compare_pictures(mount, art_dir, images, tracks, name)
    finally:
        db.close()


def compare_pictures(mount, art_dir, images, tracks, name):
    """Every track from one album folder was given the same cover, so their
    pictures should be byte for byte the same. Reads each picture and finds
    the tracks whose picture differs from the rest of their album (and whose
    album's picture it is)."""
    import hashlib
    import json
    import time
    try:
        with open(os.path.join(mount, ".musicsync", "ipod-state.json"), encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        print("(No Music Sync record on the iPod: can't tell which tracks share an album.)")
        return
    folder_of = {e["path"].lower(): os.path.dirname(rel) for rel, e in state.get("tracks", {}).items()
                 if e.get("path")}
    by_id = {image_id: thumbs for image_id, _dbid, thumbs in images}
    files, digest = {}, {}
    start = time.monotonic()
    print("\nReading every picture (about a minute)…", flush=True)
    for n, tr in enumerate(tracks, 1):
        thumbs = by_id.get(tr.t.mhii_link) or []
        parts = []
        for fname, off, size, fmt in sorted(thumbs, key=lambda x: x[3]):
            path = os.path.join(art_dir, *fname.lstrip(":").split(":"))
            if path not in files:
                files[path] = open(path, "rb")
            files[path].seek(off)
            parts.append(f"{fmt}:" + hashlib.sha1(files[path].read(size)).hexdigest())
        if parts:
            digest[tr] = tuple(parts)
        if n % 1000 == 0:
            print(f"  {n:,} of {len(tracks):,}", flush=True)
    for f in files.values():
        f.close()
    albums = collections.defaultdict(list)
    for tr, d in digest.items():
        albums[folder_of.get(tr.path.lower(), "?")].append((tr, d))
    usual = {}   # album folder -> the picture most of its tracks have
    for folder, items in albums.items():
        usual[folder] = collections.Counter(d for _tr, d in items).most_common(1)[0][0]
    whose = collections.defaultdict(list)
    for folder, d in usual.items():
        whose[d].append(folder)
    odd = []
    for folder, items in albums.items():
        for tr, d in items:
            if d != usual[folder]:
                odd.append((tr, folder, [f for f in whose.get(d, []) if f != folder]))
    mixed = sum(1 for items in albums.values() if len({d for _tr, d in items}) > 1)
    print(f"Read {len(digest):,} pictures in {time.monotonic() - start:.0f}s")
    print(f"Albums: {len(albums):,}; albums whose tracks don't all have the same picture: {mixed:,}")
    print(f"Tracks whose picture differs from the rest of their album: {len(odd):,}")
    for tr, _folder, other in odd[:15]:
        print(f"  {name(tr)}" + (f"\n      has the picture of {other[0]}" if other else ""))
    if odd:
        days = collections.Counter(time.strftime("%d %b %Y", time.localtime(tr.t.time_added))
                                   for tr, _f, _o in odd)
        print("When those tracks were put on the iPod:", ", ".join(f"{d} ({n})" for d, n in days.most_common(8)))
        where = collections.Counter(os.path.basename(f[0].lstrip(":")) for tr, _f, _o in odd
                                    for f in by_id.get(tr.t.mhii_link, [])[:1])
        print("Which picture file they're in:", ", ".join(f"{w} ({n})" for w, n in where.most_common()))


if __name__ == "__main__":
    main()
