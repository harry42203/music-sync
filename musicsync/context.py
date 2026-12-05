# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The sync in progress: which player, its profile, where the music comes
from. Set once by engine.configure() (each sync runs in its own process)."""

import queue
import threading


class _Context:
    prof = None          # the player's profile, as the sync uses it (Profile.effective())
    dest = None          # where the player is mounted
    src = None           # the music library's root (a path, or smb://host/share)
    stage = None         # working folder for conversions
    cover_dir = None     # album covers made for this sync
    jellyfin = None      # Jellyfin connection settings, or None
    harmonie = None      # harmonie connection settings, or None
    jobs = 4             # conversions at once
    lock = None
    rockbox = False      # Rockbox is installed on the player
    rockwheel = ""       # ...and it's RockWheel (its version): see profile.rockwheel_version
    dest_dev = None      # the player's filesystem when the sync started (see engine.player_gone)
    lib = None             # the music library (library.Folder or library.Share)
    seen = None            # every track in the library at this sync (for "new music" checks)
    skip_override = None   # a skip list to try (a preview before a player is set up)

    @property
    def name(self):
        return self.prof.name if self.prof else "player"

    @property
    def ipod(self):
        return bool(self.prof and self.prof.ipod)

    @property
    def ahead(self):
        """Tracks allowed to be converted ahead of the writer."""
        return self.jobs * 3


C = _Context()

# Stop the sync safely (the user pressed Stop): conversions stop, what's
# written is kept, and the databases and playlists are still saved.
STOP = threading.Event()
# Stop at once without finishing (the player was unplugged, or the process
# is being shut down).
HANGUP = threading.Event()
# The app's answers to the sync's questions ("fit" / "stop": see room.py)
ANSWERS = queue.Queue()
