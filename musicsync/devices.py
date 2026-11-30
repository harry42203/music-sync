# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Players: which of the connected drives have been set up as players (they
carry a profile), and finding a player's drive again by the profile's id."""

import dataclasses

from . import profile as profiles, system
from .system import Volume   # noqa: F401 — (re-exported for the app)


@dataclasses.dataclass
class Player:
    profile: profiles.Profile
    volume: system.Volume = None     # None while it isn't plugged in

    @property
    def connected(self):
        return self.volume is not None


def find_players(known=None, volumes=None):
    """Players plugged in right now: mounted drives with a profile, plus
    unmounted drives this computer has synced before (matched by filesystem
    UUID; mount one to read its profile). known: settings.players; volumes:
    the drives, if they've just been listed."""
    found = []
    by_uuid = {kp.uuid: kp for kp in (known or {}).values() if kp.uuid}
    for vol in (system.list_volumes() if volumes is None else volumes):
        prof = profiles.load(vol.mountpoint) if vol.mountpoint else None
        if prof is None and not vol.mountpoint and vol.uuid in by_uuid:
            kp = by_uuid[vol.uuid]
            prof = profiles.Profile(id=kp.id, name=kp.name, ipod=kp.ipod)
        if prof is not None:
            found.append(Player(prof, vol))
    return found


def unconfigured_volumes():
    """Connected drives that aren't players yet (for "Add a player")."""
    players = {p.volume.device for p in find_players()}
    return [v for v in system.list_volumes() if v.device not in players]


def find(player, known=None):
    """The connected player with this id or name (case ignored), or None."""
    want = (player or "").casefold()
    for p in find_players(known):
        if p.profile.id == player or p.profile.name.casefold() == want:
            return p
    return None


def ready(p):
    """Mount the player if needed and read its profile from the drive.
    Returns the profile (raises OSError if it can't be mounted, or ValueError
    if the drive has no profile after all)."""
    if not p.volume.mountpoint:
        system.mount(p.volume)
    prof = profiles.load(p.volume.mountpoint)
    if prof is None:
        raise ValueError(f"{p.volume.title()} isn't set up as a player")
    p.profile = prof
    return prof
