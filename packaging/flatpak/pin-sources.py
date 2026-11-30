#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fills in each 'sha256: PIN' in the manifest with the hash of the archive
on the line above it (downloaded once). Run by build.sh; safe to run again:
each hash is saved as soon as it's known, so after a failed download running
it again picks up where it stopped."""

import hashlib
import re
import sys
import time
import urllib.error
import urllib.request

path = sys.argv[1]
pattern = re.compile(r"(url:\s*(\S+)[^\n]*\n\s*sha256:\s*)PIN\b")
TRIES = 3


def digest(url):
    req = urllib.request.Request(url, headers={"User-Agent": "music-sync-flatpak-build"})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=60) as r:
        for block in iter(lambda: r.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


while True:
    text = open(path, encoding="utf-8").read()
    m = pattern.search(text)
    if not m:
        break
    url = m.group(2)
    print(f"  pinning {url.rsplit('/', 1)[-1]}", flush=True)
    for attempt in range(1, TRIES + 1):
        try:
            value = digest(url)
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            reason = getattr(e, "reason", e)
            if attempt == TRIES:
                sys.exit(f"Couldn't download {url} ({reason}).\n"
                         "The site may be down for a while: run build.sh again later "
                         "(the archives already pinned are kept).")
            print(f"    {reason}: trying again", flush=True)
            time.sleep(5 * attempt)
    text = text[:m.start()] + m.group(1) + value + text[m.end():]
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
