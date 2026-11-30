# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""A player's profile: how music is put on it. Stored on the player itself
(.musicsync/profile.json), so every computer that syncs it does the same.
Nothing in here is about a particular model of player: presets only fill in
the form."""

import dataclasses
import json
import os
import uuid

from . import paths, system

# MP3 quality when converting: LAME VBR presets or constant bit rates (kbps)
QUALITIES = ("V0", "V2", "V4", "320", "256", "192")
ART_MODES = ("none", "embedded", "cover", "both")
NAME_STYLES = ("numbered", "title")
PLAYLIST_EXTS = (".m3u8", ".m3u")


@dataclasses.dataclass
class Profile:
    id: str = ""
    name: str = "Music player"
    # An iPod running Apple's firmware: Apple's layout and database (libgpod)
    # with its artwork and playlists. The plain-folder options below that
    # don't apply to it are fixed (see effective()).
    ipod: bool = False
    # Plain folders
    names: str = "numbered"        # "numbered" ("07 - Title.mp3") or "title" ("Title.mp3")
    in_order: bool = False         # write albums whole, in track order (players listing by copy time)
    music_dir: str = ""            # folder on the player for the music ("" = the top)
    # Format
    allow_lossless: bool = False   # keep lossless: FLAC as is (others to FLAC), or ALAC on an iPod
    quality: str = "V0"            # MP3 quality when converting
    keep_lossy: bool = True        # AAC/Ogg/Opus as they are (else converted to MP3)
    # Extras
    art: str = "none"              # none / embedded / cover (cover.jpg) / both
    art_size: int = 240            # pixels, longest side (never enlarged)
    lyrics: bool = False           # copy .lrc files next to the tracks
    # Playlists
    playlists: bool = True         # copy Jellyfin's playlists
    favourites: bool = True        # a Favourites playlist
    playlist_dir: str = "Playlists"
    playlist_ext: str = ".m3u8"
    # Plays and favourites, where the player records them (Apple's firmware,
    # Rockbox): synced with Jellyfin if it's set up, otherwise kept on the player
    plays: bool = True
    ipod_model: str = ""           # e.g. MC297: when the iPod doesn't record its model itself (see gpod.identify)
    sound_check: bool = True       # iPods: even out loudness (Sound Check), from ReplayGain tags or Jellyfin
    ipod_lyrics: bool = True       # iPods: lyrics inside the MP3s, from the .lrc files in the library
    smart_playlists: bool = True   # iPods: smart playlists the iPod keeps up to date itself
    # What goes on it: "all" (the library minus the skip list) or "playlists"
    # (only tracks in Jellyfin's playlists and favourites, for small players)
    scope: str = "all"
    whole_albums: bool = False     # "playlists": every album with a track in one goes on whole
    keep_listed: bool = False      # "playlists": tracks stay after they leave them (until skipped)
    # When the music won't all fit: "ask", "fit" (sync what fits) or "stop" (see room.py)
    when_full: str = "ask"
    # Limits
    track_limit: int = 0           # 0 = none
    reserve_mb: int = 0            # space always left free
    # When it's plugged in: "sync", "ask" (a notification with a Sync button) or "nothing"
    on_plug: str = "sync"
    eject_after: bool = True       # eject it when a plug-in sync finishes cleanly
    # Podcasts: [{"feed": url, "title": name, "keep": newest episodes to start with (or to keep),
    #             "latest_only": only ever its newest `keep` unplayed, "image": url}]
    podcasts: list = dataclasses.field(default_factory=list)
    version: int = 1

    def effective(self):
        """The settings as the sync uses them (an iPod fixes a few)."""
        p = dataclasses.replace(self)
        if p.ipod:
            p.names, p.in_order, p.music_dir = "numbered", False, ""
            p.playlist_dir, p.playlist_ext = "Playlists", ".m3u8"
            if p.art in ("none", "cover"):
                p.art = "embedded"   # Apple's firmware and Rockbox both read it from the file
            elif p.art == "both":
                p.art = "embedded"
        p.music_dir = p.music_dir.strip().strip("/\\").replace("\\", "/")
        p.playlist_dir = p.playlist_dir.strip().strip("/\\").replace("\\", "/") or "Playlists"
        return p


# Starting points in the "add a player" form. Nothing here is assumed about a
# device: they just fill in the form.
PRESETS = {
    # Starts from the plain defaults with nothing chosen for you; the form
    # opens with every setting shown, to build the profile by hand.
    "custom": ("Custom (start blank and set everything yourself)", dict()),
    "plain": ("Music player (plain folders)",
              dict(names="numbered", art="embedded", playlist_dir="Playlists", playlist_ext=".m3u8")),
    "copy-order": ("Player that lists files in copy order",
                   dict(names="title", in_order=True, art="none", playlist_dir="!Playlists",
                        playlist_ext=".m3u")),
    "rockbox": ("Rockbox player (plain folders)",
                dict(names="numbered", art="cover", playlist_dir="Playlists", playlist_ext=".m3u8")),
    "ipod": ("iPod with Apple's firmware",
             dict(ipod=True, art="embedded", reserve_mb=1024)),
    # Based on the user's own players (8 Nov 2026)
    "echo-nano": ("Snowsky Echo Nano",
                  dict(names="title", in_order=True, art="none", playlist_dir="!Playlists",
                       playlist_ext=".m3u", allow_lossless=False, quality="V0", keep_lossy=True,
                       track_limit=8192)),
    "ipod-video": ("iPod Video (Apple's firmware + Rockbox), MP3 only",
                   dict(ipod=True, art="embedded", art_size=240, allow_lossless=False, quality="V0",
                        keep_lossy=False, reserve_mb=1024)),
    # (pictures at 320 px: the size of the iPod classic's Now Playing picture)
    "ipod-classic": ("iPod classic (Apple's firmware)",
                     dict(ipod=True, art="embedded", art_size=320, reserve_mb=1024)),
}


def new_profile(name, preset="plain"):
    p = Profile(id=uuid.uuid4().hex, name=name)
    return dataclasses.replace(p, **PRESETS.get(preset, PRESETS["plain"])[1])


def from_dict(d):
    fields = {f.name for f in dataclasses.fields(Profile)}
    p = Profile(**{k: v for k, v in d.items() if k in fields})
    if p.quality not in QUALITIES:
        p.quality = "V0"
    if p.art not in ART_MODES:
        p.art = "none"
    if p.names not in NAME_STYLES:
        p.names = "numbered"
    if p.playlist_ext not in PLAYLIST_EXTS:
        p.playlist_ext = ".m3u8"
    if p.scope not in ("all", "playlists"):
        p.scope = "all"
    if p.when_full not in ("ask", "fit", "stop"):
        p.when_full = "ask"
    if p.on_plug not in ("sync", "ask", "nothing"):
        p.on_plug = "sync"
    if not isinstance(p.podcasts, list):
        p.podcasts = []
    p.track_limit = max(int(p.track_limit or 0), 0)
    p.reserve_mb = max(int(p.reserve_mb or 0), 0)
    p.art_size = min(max(int(p.art_size or 240), 32), 2000)
    if not p.id:
        p.id = uuid.uuid4().hex
    return p


def to_dict(p):
    return dataclasses.asdict(p)


def profile_path(mountpoint):
    return os.path.join(paths.device_dir(mountpoint), paths.PROFILE_FILE)


def load(mountpoint):
    """The player's profile, or None if it hasn't been set up."""
    try:
        return from_dict(system.read_json(profile_path(mountpoint)))
    except (OSError, ValueError, TypeError, AttributeError):   # (missing, or not a profile)
        return None


def save(mountpoint, p):
    folder = paths.device_dir(mountpoint)
    os.makedirs(folder, exist_ok=True)
    system.hide(folder)
    system.write_atomic(profile_path(mountpoint),
                        json.dumps(to_dict(p), indent=2, ensure_ascii=False).encode("utf-8"))


def looks_like_ipod(mountpoint):
    """A hint for the form: iPods keep their music under iPod_Control."""
    try:
        return any(n.lower() == "ipod_control" for n in os.listdir(mountpoint))
    except OSError:
        return False


def has_rockbox(mountpoint):
    return os.path.isdir(os.path.join(mountpoint, ".rockbox"))


def rockwheel_version(mountpoint):
    """RockWheel's version if the .rockbox folder is RockWheel's ("" if it's
    Rockbox itself, or there's none). RockWheel is a Rockbox for the iPod
    video that plays from Apple's database: it lists the feature
    "covers_inbox" in rockbox-info.txt and keeps its copy of Apple's
    database in .rockbox/itunesdb.dat."""
    folder = os.path.join(mountpoint, ".rockbox")
    try:
        with open(os.path.join(folder, "rockbox-info.txt"), encoding="utf-8", errors="replace") as f:
            info = dict(line.split(":", 1) for line in f if ":" in line)
    except OSError:
        info = {}
    features = info.get("Features", "").strip().split(":")
    if "covers_inbox" in features or os.path.exists(os.path.join(folder, "itunesdb.dat")):
        return info.get("Version", "").strip() or "?"
    return ""
