# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""RockWheel's versions: what rockbox-info.txt says, and what a release tag says."""

import re

_RELEASE = re.compile(r"(\d{1,6})\.(\d{1,6})(?:\.(\d{1,6}))?")


def parse(text):
    """A release version, N.N or N.N.N (N.N is N.N.0), as a tuple; None for
    anything else: a build's git hash, a test build's -test3, a leading v."""
    m = _RELEASE.fullmatch(text or "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else None


def parse_tag(tag):
    """A release tag (v2.2.1 or 2.2.1) as a version tuple, or None."""
    return parse((tag or "").removeprefix("v"))


def is_newer(latest, installed):
    """Whether release version latest is newer than installed. False when
    either isn't a release version (a build of one's own isn't compared)."""
    a, b = parse(latest), parse(installed)
    return bool(a and b and a > b)


def read_info(text):
    """rockbox-info.txt's target, version and features."""
    fields = {}
    for line in (text or "").splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip().lower()] = value.strip()
    return {"target": fields.get("target", ""), "version": fields.get("version", ""),
            "features": [f for f in fields.get("features", "").split(":") if f]}
