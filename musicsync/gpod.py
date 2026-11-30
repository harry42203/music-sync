# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The iPod's music database, through libgpod.

On an iPod with Apple's firmware, music is laid out the way the firmware
expects: files in iPod_Control/Music/F00…F49, listed in its database
(iTunesDB), written with libgpod, the iPod library Linux music players use.
Rockbox plays the same files through its own database. Arch's libgpod package
has no Python bindings, so it's used directly through ctypes. The structures
below follow libgpod 0.8's itdb.h field for field (unchanged since 2011)."""

import ctypes
import ctypes.util
import dataclasses
import os
import re
import time
import types

from . import system

ITUNESDB = "iPod_Control/iTunes/iTunesDB"
FIVE_STARS = 100   # iTunesDB ratings go 0-100 in steps of 20

# What Apple's firmware shows as each file's kind
FILETYPES = {"mp3": "MPEG audio file", "aac": "AAC audio file", "alac": "Apple Lossless audio file"}


class GpodError(RuntimeError):
    """libgpod couldn't do something; the message says what."""


ITDB_TRACK_FIELDS = """
itdb:P title:P ipod_path:P album:P artist:P genre:P filetype:P comment:P category:P
composer:P grouping:P description:P podcasturl:P podcastrss:P chapterdata:P subtitle:P
tvshow:P tvepisode:P tvnetwork:P albumartist:P keywords:P sort_artist:P sort_title:P
sort_album:P sort_albumartist:P sort_composer:P sort_tvshow:P id:u32 size:u32
tracklen:i32 cd_nr:i32 cds:i32 track_nr:i32 tracks:i32 bitrate:i32 samplerate:u16
samplerate_low:u16 year:i32 volume:i32 soundcheck:u32 time_added:tm time_modified:tm
time_played:tm bookmark_time:u32 rating:u32 playcount:u32 playcount2:u32
recent_playcount:u32 transferred:i32 BPM:i16 app_rating:u8 type1:u8 type2:u8
compilation:u8 starttime:u32 stoptime:u32 checked:u8 dbid:u64 drm_userid:u32 visible:u32
filetype_marker:u32 artwork_count:u16 artwork_size:u32 samplerate2:f32 unk126:u16
unk132:u32 time_released:tm unk144:u16 explicit_flag:u16 unk148:u32 unk152:u32
skipcount:u32 recent_skipcount:u32 last_skipped:u32 has_artwork:u8
skip_when_shuffling:u8 remember_playback_position:u8 flag4:u8 dbid2:u64 lyrics_flag:u8
movie_flag:u8 mark_unplayed:u8 unk179:u8 unk180:u32 pregap:u32 samplecount:u64
unk196:u32 postgap:u32 unk204:u32 mediatype:u32 season_nr:u32 episode_nr:u32 unk220:u32
unk224:u32 unk228:u32 unk232:u32 unk236:u32 unk240:u32 unk244:u32 gapless_data:u32
unk252:u32 gapless_track_flag:u16 gapless_album_flag:u16 obsolete:u16 artwork:P
mhii_link:u32 reserved_int1:i32 reserved_int2:i32 reserved_int3:i32 reserved_int4:i32
reserved_int5:i32 reserved_int6:i32 priv:P reserved2:P reserved3:P reserved4:P
reserved5:P reserved6:P usertype:u64 userdata:P userdata_duplicate:P userdata_destroy:P
"""
_CT = {"P": ctypes.c_void_p, "u64": ctypes.c_uint64, "u32": ctypes.c_uint32,
       "i32": ctypes.c_int32, "u16": ctypes.c_uint16, "i16": ctypes.c_int16,
       "u8": ctypes.c_uint8, "tm": ctypes.c_long, "f32": ctypes.c_float}


class _GList(ctypes.Structure):
    pass


_GList._fields_ = [("data", ctypes.c_void_p), ("next", ctypes.POINTER(_GList)),
                   ("prev", ctypes.POINTER(_GList))]


class _ItdbTrack(ctypes.Structure):
    _fields_ = [(n, _CT[t]) for n, t in (f.split(":") for f in ITDB_TRACK_FIELDS.split())]


class _ItdbDB(ctypes.Structure):   # the start of Itdb_iTunesDB (only these fields are used)
    _fields_ = [("tracks", ctypes.POINTER(_GList)), ("playlists", ctypes.POINTER(_GList)),
                ("filename", ctypes.c_void_p), ("device", ctypes.c_void_p)]


class _SPLPref(ctypes.Structure):   # Itdb_SPLPref: a smart playlist's settings
    _fields_ = [("liveupdate", ctypes.c_uint8), ("checkrules", ctypes.c_uint8), ("checklimits", ctypes.c_uint8),
                ("limittype", ctypes.c_uint32), ("limitsort", ctypes.c_uint32), ("limitvalue", ctypes.c_uint32),
                ("matchcheckedonly", ctypes.c_uint8), ("reserved_int1", ctypes.c_int32),
                ("reserved_int2", ctypes.c_int32), ("reserved1", ctypes.c_void_p), ("reserved2", ctypes.c_void_p)]


class _SPLRules(ctypes.Structure):   # Itdb_SPLRules
    _fields_ = [("unk004", ctypes.c_uint32), ("match_operator", ctypes.c_uint32),
                ("rules", ctypes.POINTER(_GList)), ("reserved_int1", ctypes.c_int32),
                ("reserved_int2", ctypes.c_int32), ("reserved1", ctypes.c_void_p), ("reserved2", ctypes.c_void_p)]


class _SPLRule(ctypes.Structure):   # Itdb_SPLRule: one rule of a smart playlist
    _fields_ = [("field", ctypes.c_uint32), ("action", ctypes.c_uint32), ("string", ctypes.c_void_p),
                ("fromvalue", ctypes.c_uint64), ("fromdate", ctypes.c_int64), ("fromunits", ctypes.c_uint64),
                ("tovalue", ctypes.c_uint64), ("todate", ctypes.c_int64), ("tounits", ctypes.c_uint64),
                ("unk052", ctypes.c_uint32), ("unk056", ctypes.c_uint32), ("unk060", ctypes.c_uint32),
                ("unk064", ctypes.c_uint32), ("unk068", ctypes.c_uint32), ("reserved_int1", ctypes.c_int32),
                ("reserved_int2", ctypes.c_int32), ("reserved1", ctypes.c_void_p), ("reserved2", ctypes.c_void_p)]


class _ItdbPlaylist(ctypes.Structure):   # the start of Itdb_Playlist (up to the smart playlist parts)
    _fields_ = [("itdb", ctypes.c_void_p), ("name", ctypes.c_void_p),
                ("type", ctypes.c_uint8), ("flag1", ctypes.c_uint8), ("flag2", ctypes.c_uint8),
                ("flag3", ctypes.c_uint8), ("num", ctypes.c_int),
                ("members", ctypes.POINTER(_GList)), ("is_spl", ctypes.c_int), ("timestamp", ctypes.c_long),
                ("id", ctypes.c_uint64), ("sortorder", ctypes.c_uint32), ("podcastflag", ctypes.c_uint32),
                ("splpref", _SPLPref), ("splrules", _SPLRules)]


# Smart playlists (itdb.h): fields, actions, limits
SPL = types.SimpleNamespace(
    DATE_ADDED=0x10, PLAYCOUNT=0x16, LAST_PLAYED=0x17, MEDIA_KIND=0x3C,   # (MEDIA_KIND: itdb's VIDEO_KIND)
    IS=0x01, MORE_THAN=0x10, IN_THE_LAST=0x200, NOT_IN_THE_LAST=0x02000200, HAS=0x400,   # (HAS: binary AND)
    SONGS=0x03, RANDOM=0x02, RECENTLY_ADDED=0x10, MOST_PLAYED=0x14, RECENTLY_PLAYED=0x15,
    LEAST_RECENTLY_PLAYED=0x80000015, AND=0, DATE=0x2DAE2DAE2DAE2DAE, MUSIC=0x01,
    DAY=86400, WEEK=604800, MONTH=2628000)


class _ItdbIpodInfo(ctypes.Structure):   # the start of Itdb_IpodInfo
    _fields_ = [("model_number", ctypes.c_char_p), ("capacity", ctypes.c_double),
                ("ipod_model", ctypes.c_int), ("ipod_generation", ctypes.c_int),
                ("musicdirs", ctypes.c_uint)]


class _GError(ctypes.Structure):
    _fields_ = [("domain", ctypes.c_uint32), ("code", ctypes.c_int), ("message", ctypes.c_char_p)]


_gpod = None


def gpod():
    """libgpod, and GLib (which libgpod allocates and frees its strings with)."""
    global _gpod
    if _gpod:
        return _gpod
    try:
        lib = ctypes.CDLL(ctypes.util.find_library("gpod") or "libgpod.so.4")   # (in the Flatpak: /app/lib)
        glib = ctypes.CDLL(ctypes.util.find_library("glib-2.0") or "libglib-2.0.so.0")
    except OSError:
        raise GpodError("The iPod sync needs libgpod (the iPod library Linux music players use), "
                        "which isn't installed.") from None
    P = ctypes.POINTER
    DB, TR, PL, ERR = P(_ItdbDB), P(_ItdbTrack), P(_ItdbPlaylist), P(P(_GError))
    c_int, c_char_p, c_void_p = ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p
    for name, res, args in [
            ("itdb_parse", DB, [c_char_p, ERR]),
            ("itdb_new", DB, []),
            ("itdb_set_mountpoint", None, [DB, c_char_p]),
            ("itdb_write", c_int, [DB, ERR]),
            ("itdb_free", None, [DB]),
            ("itdb_init_ipod", c_int, [c_char_p, c_char_p, c_char_p, ERR]),
            ("itdb_track_new", TR, []),
            ("itdb_cp_finalize", TR, [TR, c_char_p, c_char_p, ERR]),
            ("itdb_playlist_tracks_number", ctypes.c_uint32, [PL]),
            ("itdb_track_add", None, [DB, TR, ctypes.c_int32]),
            ("itdb_track_remove", None, [TR]),
            ("itdb_track_free", None, [TR]),
            ("itdb_track_set_thumbnails", c_int, [TR, c_char_p]),
            ("itdb_track_remove_thumbnails", None, [TR]),
            ("itdb_playlist_new", PL, [c_char_p, c_int]),
            ("itdb_splr_add_new", P(_SPLRule), [PL, c_int]),
            ("itdb_splr_validate", None, [P(_SPLRule)]),
            ("itdb_spl_update", None, [PL]),
            ("itdb_playlist_add", None, [DB, PL, ctypes.c_int32]),
            ("itdb_playlist_remove", None, [PL]),
            ("itdb_playlist_mpl", PL, [DB]),
            ("itdb_playlist_podcasts", PL, [DB]),
            ("itdb_playlist_set_podcasts", None, [PL]),
            ("itdb_playlist_is_podcasts", c_int, [PL]),
            ("itdb_playlist_is_mpl", c_int, [PL]),
            ("itdb_playlist_add_track", None, [PL, TR, ctypes.c_int32]),
            ("itdb_playlist_remove_track", None, [PL, TR]),
            ("itdb_playlist_contains_track", c_int, [PL, TR]),
            ("itdb_musicdirs_number", c_int, [DB]),
            ("itdb_device_new", c_void_p, []),
            ("itdb_device_free", None, [c_void_p]),
            ("itdb_device_set_mountpoint", None, [c_void_p, c_char_p]),
            ("itdb_device_get_ipod_info", P(_ItdbIpodInfo), [c_void_p]),
            ("itdb_device_get_sysinfo", c_void_p, [c_void_p, c_char_p]),
            ("itdb_device_set_sysinfo", None, [c_void_p, c_char_p, c_char_p]),
            ("itdb_device_write_sysinfo", c_int, [c_void_p, ERR]),
            ("itdb_device_supports_artwork", c_int, [c_void_p]),
            ("itdb_info_get_ipod_model_name_string", c_char_p, [c_int]),
            ("itdb_info_get_ipod_generation_string", c_char_p, [c_int])]:
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = res, args
    glib.g_strdup.restype, glib.g_strdup.argtypes = c_void_p, [c_char_p]
    glib.g_free.restype, glib.g_free.argtypes = None, [c_void_p]
    glib.g_error_free.restype, glib.g_error_free.argtypes = None, [P(_GError)]
    _gpod = types.SimpleNamespace(lib=lib, glib=glib)
    return _gpod


def _glist(head):
    while head:
        yield head.contents.data
        head = head.contents.next


def _gerror(err):
    """The message in a GError (and free it)."""
    if not err:
        return "unknown error"
    msg = (err.contents.message or b"").decode("utf-8", "replace") or "unknown error"
    gpod().glib.g_error_free(err)
    return msg


class IpodTrack:
    """One track in the iPod's database."""

    def __init__(self, ptr):
        self.ptr = ptr

    @property
    def t(self):
        return self.ptr.contents

    def _get(self, name):
        addr = getattr(self.t, name)
        return ctypes.string_at(addr).decode("utf-8", "replace") if addr else ""

    def _set(self, name, value):
        glib = gpod().glib
        old = getattr(self.t, name)
        setattr(self.t, name, glib.g_strdup(str(value).encode("utf-8")) if value else None)
        if old:
            glib.g_free(old)

    @property
    def path(self):
        """e.g. "iPod_Control/Music/F12/ABCD.mp3" (stored as ":iPod_Control:Music:…")."""
        return self._get("ipod_path").lstrip(":").replace(":", "/")

    title = property(lambda self: self._get("title"))

    @property
    def genre(self):
        return self._get("genre")

    @genre.setter
    def genre(self, value):
        self._set("genre", value)

    @property
    def soundcheck(self):
        return self.t.soundcheck

    @soundcheck.setter
    def soundcheck(self, value):
        self.t.soundcheck = value

    @property
    def lyrics(self):
        """Whether the file has lyrics in it, for Apple's Now Playing screen."""
        return bool(self.t.lyrics_flag)

    @lyrics.setter
    def lyrics(self, on):
        self.t.lyrics_flag = 1 if on else 0

    @property
    def size(self):
        return self.t.size

    @size.setter
    def size(self, n):
        self.t.size = n

    @property
    def gapless(self):
        return bool(self.t.gapless_track_flag)

    def set_gapless(self, g):
        """The gapless details (see mp3info.gapless), or None to clear them."""
        t = self.t
        g = g or {}
        t.pregap, t.postgap = g.get("pregap", 0), g.get("postgap", 0)
        t.samplecount, t.gapless_data = g.get("samplecount", 0), g.get("gapless_data", 0)
        t.gapless_track_flag = 1 if g else 0

    podcast_feed = property(lambda self: self._get("podcastrss"))
    is_podcast = property(lambda self: bool(self.t.mediatype & 0x04))
    marked_played = property(lambda self: self.t.mark_unplayed == 1)   # (the unplayed dot is gone)
    artist = property(lambda self: self._get("artist"))
    album = property(lambda self: self._get("album"))
    skips = property(lambda self: self.t.skipcount)   # (counted by Apple's firmware, where it does)
    filetype_marker = property(lambda self: self.t.filetype_marker)
    seconds = property(lambda self: max(self.t.tracklen, 0) // 1000)
    recent_plays = property(lambda self: self.t.recent_playcount)
    bookmark = property(lambda self: self.t.bookmark_time)   # ms: where Apple's firmware left off (0: not started)

    @property
    def plays(self):
        return self.t.playcount

    @plays.setter
    def plays(self, n):
        self.t.playcount = self.t.playcount2 = max(int(n), 0)

    @property
    def rating(self):
        return self.t.rating

    @rating.setter
    def rating(self, value):
        self.t.rating = value

    @property
    def last_played(self):
        return self.t.time_played

    @last_played.setter
    def last_played(self, when):
        self.t.time_played = int(when)

    def set_meta(self, m):
        """Fill in the details from the file's tags (see probe_meta)."""
        for field in ("title", "artist", "album", "albumartist", "genre", "composer"):
            self._set(field, m.get(field))
        self._set("filetype", FILETYPES.get(m.get("kind"), FILETYPES["mp3"]))
        t = self.t
        t.size = m.get("size", 0)
        t.tracklen = m.get("ms", 0)
        t.bitrate = m.get("kbps", 0)
        t.samplerate = min(m.get("hz", 44100), 65535)
        t.year = m.get("year", 0)
        t.track_nr, t.tracks = m.get("track", 0), m.get("tracks", 0)
        t.cd_nr, t.cds = m.get("disc", 0), m.get("discs", 0)
        t.compilation = 1 if m.get("compilation") else 0
        t.mediatype = 1   # audio
        if m.get("gain") is not None:
            # Sound Check (Apple's loudness levelling), from the ReplayGain tag
            t.soundcheck = sound_check(m["gain"])
        self.set_gapless(m.get("gapless"))
        self.lyrics = m.get("lyrics", False)
        t.time_modified = int(time.time())


def sound_check(gain):
    """Apple's Sound Check value for a loudness correction in dB (as in a
    ReplayGain tag, or Jellyfin's normalisation gain)."""
    return min(max(round(1000 * 10 ** (-gain / 10)), 0), 0xFFFFFFFF)


# ------------------------------------------------------------------ which iPod it is
#
# libgpod works out from the iPod's model how to write its database: whether
# it has to be signed, and which sizes of cover art to make. It takes the
# model from what the iPod recorded in iPod_Control/Device (SysInfo, or
# SysInfoExtended), or failing that from the model number in the player's
# settings.
#
# From the iPod classic and the 3rd generation nano on, Apple's firmware only
# shows a database signed (hash58) with the iPod's FireWire ID, and it records
# neither that nor its model there (it leaves SysInfo empty). The USB
# connection tells both: Apple's product id says what kind of iPod it is, and
# the serial number it gives is the FireWire ID. So Music Sync records the
# FireWire ID in SysInfo for libgpod, checks the model against the kind of
# iPod, and, as storage gets moved from one iPod to another, puts right what
# SysInfo has from the iPod it was in before.

APPLE = 0x05AC
# libgpod's generations (Itdb_IpodGeneration in itdb.h) that come up here
GEN = types.SimpleNamespace(NANO_3=14, NANO_4=15, VIDEO_1=16, VIDEO_2=17, CLASSIC_1=18, CLASSIC_2=19,
                            CLASSIC_3=26, NANO_5=27, NANO_6=32)
GEN_NAMES = {GEN.NANO_3: "iPod nano (3rd generation)", GEN.NANO_4: "iPod nano (4th generation)",
             GEN.VIDEO_1: "iPod video (5th generation)", GEN.VIDEO_2: "iPod video (5.5th generation)",
             GEN.CLASSIC_1: "iPod classic (6th generation)", GEN.CLASSIC_2: "iPod classic (6.5th generation)",
             GEN.CLASSIC_3: "iPod classic (7th generation)", GEN.NANO_5: "iPod nano (5th generation)",
             GEN.NANO_6: "iPod nano (6th generation)"}
# Apple's USB product ids: the kind of iPod, and the generations it can be
USB_KINDS = {0x1209: ("iPod video", {GEN.VIDEO_1, GEN.VIDEO_2}),
             0x1261: ("iPod classic", {GEN.CLASSIC_1, GEN.CLASSIC_2, GEN.CLASSIC_3}),
             0x1262: ("iPod nano (3rd generation)", {GEN.NANO_3}),
             0x1263: ("iPod nano (4th generation)", {GEN.NANO_4}),
             0x1265: ("iPod nano (5th generation)", {GEN.NANO_5}),
             0x1266: ("iPod nano (6th generation)", {GEN.NANO_6})}
# Databases signed with the FireWire ID (hash58), which libgpod does itself
SIGNED = {GEN.NANO_3, GEN.NANO_4, GEN.CLASSIC_1, GEN.CLASSIC_2, GEN.CLASSIC_3}
# Bytes of cover art libgpod keeps per track (its picture sizes × 2 bytes a pixel)
ART_BYTES = {GEN.VIDEO_1: 100_000, GEN.VIDEO_2: 100_000, GEN.CLASSIC_1: 276_608, GEN.CLASSIC_2: 276_608,
             GEN.CLASSIC_3: 276_608, GEN.NANO_3: 276_608, GEN.NANO_4: 313_736}
# The biggest picture libgpod makes for Apple's menus (Now Playing), in pixels
COVER_SIZE = {GEN.VIDEO_1: 200, GEN.VIDEO_2: 200, GEN.CLASSIC_1: 320, GEN.CLASSIC_2: 320, GEN.CLASSIC_3: 320,
              GEN.NANO_3: 320, GEN.NANO_4: 240}
DEVICE_DIR = "iPod_Control/Device"
FIND_MODEL = "On the iPod, Settings → About shows it (e.g. MC297)."


def model_number(text):
    """A model number as it's written (MC297, MC297B/A, C297 or xC297), in
    the form SysInfo keeps it (xC297); "" if it isn't one."""
    t = re.sub(r"\s+", "", text or "").upper().split("/")[0]
    m = re.fullmatch(r"[A-Z]?([A-Z]\d{3}|\d{4})[A-Z]{0,2}", t)
    return f"x{m.group(1)}" if m else ""


def shown_model(number):
    """xC297 -> C297"""
    m = re.fullmatch(r"[A-Za-z]?([A-Z]\d{3}|\d{4})", number or "")
    return m.group(1) if m else number or ""


def _describe(info):
    """(generation, description) of a libgpod Itdb_IpodInfo, or (0, "") if
    it isn't a model libgpod knows."""
    if not info or not info.contents.ipod_generation:
        return 0, ""
    g, i = gpod(), info.contents
    name = GEN_NAMES.get(i.ipod_generation) or \
        "iPod " + (g.lib.itdb_info_get_ipod_generation_string(i.ipod_generation) or b"").decode()
    colour = re.search(r"\(([^)]+)\)$", (g.lib.itdb_info_get_ipod_model_name_string(i.ipod_model) or b"").decode())
    return i.ipod_generation, name + (f", {colour.group(1).lower()}" if colour else "")


def _sysinfo(device, field):
    """A field from libgpod's copy of SysInfo ("" if it isn't there)."""
    g = gpod()
    raw = g.lib.itdb_device_get_sysinfo(device, field.encode())
    if not raw:
        return ""
    try:
        return ctypes.string_at(raw).decode("utf-8", "replace").strip()
    finally:
        g.glib.g_free(raw)


def _firewire_id(text):
    """A FireWire ID as 16 hex digits (0x000a27… -> 000A27…), or ""."""
    t = (text or "").strip().upper().removeprefix("0X")
    return t if re.fullmatch(r"[0-9A-F]{16}", t) else ""


def model_info(number):
    """(generation, description) of a model number, or (0, "") if libgpod
    doesn't know it."""
    g = gpod()
    device = g.lib.itdb_device_new()
    try:
        g.lib.itdb_device_set_sysinfo(device, b"ModelNumStr", number.encode())
        return _describe(g.lib.itdb_device_get_ipod_info(device))
    finally:
        g.lib.itdb_device_free(device)


@dataclasses.dataclass
class Identity:
    """Which iPod it is (see above)."""
    usb: str = ""           # the USB connection's vendor and product ids ("05ac:1261"), or ""
    kind: str = ""          # from those, e.g. "iPod classic" ("" if they don't tell)
    usb_id: str = ""        # the FireWire ID from the USB connection
    recorded_id: str = ""   # the FireWire ID the iPod had recorded
    generation: int = 0     # libgpod's (0: a model it doesn't know)
    description: str = ""
    model: str = ""         # the model number libgpod goes by (xC297), or ""
    firewire: str = ""      # the FireWire ID libgpod signs the database with
    signed: bool = False    # Apple's firmware wants the database signed
    changes: dict = dataclasses.field(default_factory=dict)   # for SysInfo: {field: value}
    problem: str = ""       # why its database can't be written as Apple's firmware wants, or ""

    def changes_text(self):
        """What a sync records in SysInfo, in words."""
        bits = []
        if "ModelNumStr" in self.changes:
            bits.append(f"the iPod's model ({shown_model(self.changes['ModelNumStr'])})")
        if "FirewireGuid" in self.changes:
            bits.append(f"its FireWire ID ({self.firewire})")
        return " and ".join(bits)


def identify(mountpoint, setting=""):
    """Which iPod is at mountpoint, and what libgpod has to be told (see
    above). setting: the model number in the player's settings. Reads only."""
    g = gpod()
    ident = Identity()
    fits = None   # the generations this kind of iPod can be (None: any)
    usb = system.usb_device(mountpoint)
    if usb:
        ident.usb = f"{usb['vendor']:04x}:{usb['product']:04x}"
    if usb and usb["vendor"] == APPLE:
        ident.kind, fits = USB_KINDS.get(usb["product"], ("", None))
        ident.usb_id = _firewire_id(usb["serial"])

    def ok(gen):
        return bool(gen) and (fits is None or gen in fits)

    wanted = model_number(setting)
    extended = os.path.exists(os.path.join(mountpoint, *DEVICE_DIR.split("/"), "SysInfoExtended"))
    device = g.lib.itdb_device_new()
    try:
        g.lib.itdb_device_set_mountpoint(device, mountpoint.encode())   # (reads SysInfo and SysInfoExtended)
        recorded, recorded_text = _describe(g.lib.itdb_device_get_ipod_info(device))
        ident.recorded_id = _firewire_id(_sysinfo(device, "FirewireGuid"))
        if not ok(recorded) and wanted and wanted != _sysinfo(device, "ModelNumStr"):
            if ok(model_info(wanted)[0]):
                ident.changes["ModelNumStr"] = wanted
                g.lib.itdb_device_set_sysinfo(device, b"ModelNumStr", wanted.encode())
        ident.generation, ident.description = _describe(g.lib.itdb_device_get_ipod_info(device))
        ident.model = _sysinfo(device, "ModelNumStr")
    finally:
        g.lib.itdb_device_free(device)
    ident.signed = ident.generation in SIGNED
    ident.firewire = ident.recorded_id
    # (libgpod goes by SysInfoExtended's FireWire ID over SysInfo's)
    if ident.signed and ident.usb_id and ident.usb_id != ident.recorded_id and not extended:
        ident.changes["FirewireGuid"] = "0x" + ident.usb_id
        ident.firewire = ident.usb_id
    where = f"{DEVICE_DIR}/SysInfoExtended"
    if fits is not None and not ok(ident.generation):
        if not ident.generation and not fits <= SIGNED:
            pass   # (synced as before, without cover art in Apple's menus)
        elif extended and recorded:
            ident.problem = (f"This is an {ident.kind}, but {where} on it is from an {recorded_text}. "
                             "Delete that file, then try again.")
        elif setting.strip() and not wanted:
            ident.problem = f"“{setting.strip()}” in its player settings isn't a model number. {FIND_MODEL}"
        elif wanted:
            gen, text = model_info(wanted)
            ident.problem = (f"The model number in its player settings ({shown_model(wanted)}) "
                             + (f"is for an {text}" if gen else "isn't one libgpod knows")
                             + f", but this is an {ident.kind}. {FIND_MODEL}")
        elif recorded:
            ident.problem = (f"This is an {ident.kind}, but it has another iPod's model recorded (an "
                             f"{recorded_text}). Enter its own model number in its player settings. {FIND_MODEL}")
        else:
            ident.problem = (f"This {ident.kind} doesn't record which model it is, and libgpod needs that to "
                             f"write its database. Enter its model number in its player settings. {FIND_MODEL}")
    elif ident.signed and not ident.firewire:
        ident.problem = ("Apple's firmware on this iPod only shows a database signed with the iPod's FireWire "
                         "ID. Music Sync reads that from the iPod's own USB connection, so sync it plugged in "
                         "itself (not its card in a card reader) the first time: after that it's recorded on it.")
    elif ident.signed and extended and ident.usb_id and ident.firewire != ident.usb_id:
        ident.problem = (f"{where} on it is from another iPod (FireWire ID {ident.firewire}; this iPod's is "
                         f"{ident.usb_id}). Delete that file, then try again.")
    return ident


def write_sysinfo(mountpoint, changes):
    """Record fields in the iPod's iPod_Control/Device/SysInfo (through
    libgpod, which keeps the rest of it as it was)."""
    g = gpod()
    os.makedirs(os.path.join(mountpoint, *DEVICE_DIR.split("/")), exist_ok=True)
    device = g.lib.itdb_device_new()
    try:
        g.lib.itdb_device_set_mountpoint(device, mountpoint.encode())
        for field, value in changes.items():
            g.lib.itdb_device_set_sysinfo(device, field.encode(), value.encode())
        err = ctypes.POINTER(_GError)()
        if not g.lib.itdb_device_write_sysinfo(device, ctypes.byref(err)):
            raise GpodError(f"Couldn't record the iPod's details in {DEVICE_DIR}/SysInfo ({_gerror(err)}). "
                            "Nothing else on the iPod was changed.")
    finally:
        g.lib.itdb_device_free(device)


def database_signature(mountpoint):
    """How the iPod's database is signed: "hash58" (with a FireWire ID),
    "unsigned", or "scheme N" for another; None if it can't be read."""
    try:
        with open(os.path.join(mountpoint, ITUNESDB), "rb") as f:
            head = f.read(0x6C)
    except OSError:
        return None
    if len(head) < 0x6C or head[:4] != b"mhbd":
        return None
    scheme = int.from_bytes(head[0x30:0x32], "little")   # (MhbdHeader: hashing_scheme, then hash58 at 0x58)
    if scheme == 1:
        return "hash58" if any(head[0x58:0x6C]) else "unsigned"
    return "unsigned" if scheme == 0 else f"scheme {scheme}"


class IpodDB:
    """The iPod's music database, opened with libgpod.

    create: True to write it (a sync), "memory" for a preview (an empty one
    in memory if there's none yet), False to only read it (Check iPod)."""

    def __init__(self, mountpoint, model=None, create=True):
        g = gpod()
        self.mountpoint = mountpoint
        self.db = None
        self.created = False
        mp = mountpoint.encode()
        self.identity = ident = identify(mountpoint, model or "")
        if ident.problem and create:
            raise GpodError(ident.problem + " Nothing on the iPod was changed.")
        db = None   # (opened from the iPod below, unless it's a preview's empty one)
        has_db = os.path.exists(os.path.join(mountpoint, ITUNESDB))
        # What SysInfo needs. The model is recorded first, so libgpod reads the
        # database (and its pictures) as this model's. The FireWire ID is given
        # to libgpod, which saves it straight after the database it signs with
        # it; but a new database is made and saved at once (itdb_init_ipod), so
        # for that it's recorded first too.
        first = {k: v for k, v in ident.changes.items() if k == "ModelNumStr" or not has_db} \
            if create is True else {}
        if first:
            write_sysinfo(mountpoint, first)
        if not has_db and create == "memory":
            # (a preview of the first sync: an empty database, never saved)
            db = g.lib.itdb_new()
            g.lib.itdb_set_mountpoint(db, mp)
        elif not has_db:
            if not create:
                raise GpodError("The iPod has no music database yet; the first sync creates one.")
            # A fresh database (and the folders Apple's firmware expects)
            err = ctypes.POINTER(_GError)()
            if not g.lib.itdb_init_ipod(mp, ident.model.encode() or None, b"iPod", ctypes.byref(err)):
                raise GpodError(f"Couldn't set up the iPod's music database: {_gerror(err)}")
            self.created = True
        if db is None:
            err = ctypes.POINTER(_GError)()
            db = g.lib.itdb_parse(mp, ctypes.byref(err))
            if not db:
                raise GpodError(f"Couldn't read the iPod's music database ({_gerror(err)}). "
                                "Nothing on the iPod was changed.")
        self.db = db
        device = db.contents.device
        for field, value in ident.changes.items():
            if field not in first:
                # (saved with the database: by a sync, never by a preview or a check)
                g.lib.itdb_device_set_sysinfo(device, field.encode(), value.encode())
        self.model = _describe(g.lib.itdb_device_get_ipod_info(device))[1] or "unknown iPod"
        self.artwork = bool(g.lib.itdb_device_supports_artwork(device))
        self.musicdirs = g.lib.itdb_musicdirs_number(db) or 50
        self.by_path = {}
        self.repaired = 0
        for data in _glist(db.contents.tracks):
            tr = IpodTrack(ctypes.cast(data, ctypes.POINTER(_ItdbTrack)))
            self.by_path[tr.path.lower()] = tr
            if not tr.t.filetype_marker:
                # (an early version left this out; Apple's firmware wants it:
                # "MP3 " / "M4A " from the file's extension, as libgpod sets it)
                ext = os.path.splitext(tr.path)[1][1:5].upper().ljust(4)
                tr.t.filetype_marker = int.from_bytes(ext.encode("ascii", "replace"), "big")
                self.repaired += 1
        mpl = g.lib.itdb_playlist_mpl(db)
        self.in_master = g.lib.itdb_playlist_tracks_number(mpl) if mpl else 0

    def __del__(self):
        self.close()

    def close(self):
        db, self.db = self.db, None
        if db:
            try:
                gpod().lib.itdb_free(db)
            except Exception:  # noqa: BLE001 — (only at exit)
                pass

    def get(self, path):
        return self.by_path.get(path.lower())

    def tracks(self):
        return list(self.by_path.values())

    def _finalize(self, tr, path):
        """libgpod's own step for a file now on the iPod: sets its path, size,
        "transferred" and file type ("MP3 "), as every libgpod program does."""
        err = ctypes.POINTER(_GError)()
        if not gpod().lib.itdb_cp_finalize(tr.ptr, self.mountpoint.encode(),
                                           os.path.join(self.mountpoint, path).encode(),
                                           ctypes.byref(err)):
            raise GpodError(f"libgpod couldn't add {path}: {_gerror(err)}")

    def add(self, path, meta, library=True):
        """A new track. library=False keeps it out of the main library
        playlist, which the firmware's Songs, Artists and Albums come from
        (podcast episodes: iTunes keeps them only in the Podcasts playlist)."""
        g = gpod().lib
        tr = IpodTrack(g.itdb_track_new())
        tr.set_meta(meta)
        tr.t.time_added = int(time.time())
        try:
            self._finalize(tr, path)
        except GpodError:
            g.itdb_track_free(tr.ptr)
            raise
        g.itdb_track_add(self.db, tr.ptr, -1)
        if library:
            g.itdb_playlist_add_track(g.itdb_playlist_mpl(self.db), tr.ptr, -1)
        self.by_path[path.lower()] = tr
        return tr

    def add_podcast(self, path, meta, ep):
        """A podcast episode, in the iPod's Podcasts menu (grouped by show,
        with the unplayed dot, resuming where it was left, and left out when
        shuffling)."""
        g = gpod().lib
        tr = self.add(path, meta, library=False)
        t = tr.t
        t.mediatype = 0x04   # podcast
        t.skip_when_shuffling = 1
        t.remember_playback_position = 1
        t.flag4 = 1          # (show the episode's description)
        t.mark_unplayed = 2  # the unplayed dot
        t.time_released = int(ep.date or time.time())
        tr._set("podcasturl", ep.url)
        tr._set("podcastrss", ep.feed)
        tr._set("description", ep.description)
        tr._set("category", "Podcast")
        pl = g.itdb_playlist_podcasts(self.db)
        if not pl:
            pl = g.itdb_playlist_new(b"Podcasts", 0)
            g.itdb_playlist_set_podcasts(pl)
            g.itdb_playlist_add(self.db, pl, -1)
        g.itdb_playlist_add_track(pl, tr.ptr, -1)
        return tr

    def in_library(self, tr):
        """Whether a track is in the main library playlist (Songs, Artists, Albums)."""
        g = gpod().lib
        return bool(g.itdb_playlist_contains_track(g.itdb_playlist_mpl(self.db), tr.ptr))

    def take_out_of_library(self, tr):
        g = gpod().lib
        g.itdb_playlist_remove_track(g.itdb_playlist_mpl(self.db), tr.ptr)

    def update(self, tr, meta):
        tr.set_meta(meta)
        self._finalize(tr, tr.path)

    def _playlists(self):
        for data in _glist(self.db.contents.playlists):
            yield ctypes.cast(data, ctypes.POINTER(_ItdbPlaylist))

    def remove(self, tr):
        g = gpod().lib
        for pl in list(self._playlists()):
            if g.itdb_playlist_contains_track(pl, tr.ptr):
                g.itdb_playlist_remove_track(pl, tr.ptr)
        self.by_path.pop(tr.path.lower(), None)
        g.itdb_track_remove(tr.ptr)

    def set_cover(self, tr, image):
        """Cover art for Apple's firmware (libgpod makes the thumbnails as it writes)."""
        if self.artwork:
            g = gpod().lib
            if image:
                g.itdb_track_set_thumbnails(tr.ptr, image.encode())
            else:
                g.itdb_track_remove_thumbnails(tr.ptr)

    def set_playlists(self, wanted, managed):
        """wanted: {name: [IpodTrack]}. Replaces the playlists Music Sync made
        (named in managed) and leaves any others alone. Returns the names now
        managed."""
        g = gpod().lib
        mine = {}
        for pl in self._playlists():
            if g.itdb_playlist_is_mpl(pl) or g.itdb_playlist_is_podcasts(pl) or pl.contents.is_spl:
                continue
            name = self._name(pl)
            if name in managed and name not in mine:
                mine[name] = pl
        for name, pl in mine.items():
            if name not in wanted:
                g.itdb_playlist_remove(pl)
        for name, tracks in wanted.items():
            pl = mine.get(name)
            if pl:
                for data in list(_glist(pl.contents.members)):
                    g.itdb_playlist_remove_track(pl, ctypes.cast(data, ctypes.POINTER(_ItdbTrack)))
            else:
                pl = g.itdb_playlist_new(name.encode("utf-8"), 0)
                g.itdb_playlist_add(self.db, pl, -1)
            for tr in tracks:
                g.itdb_playlist_add_track(pl, tr.ptr, -1)
        return sorted(wanted)

    def set_smart_playlists(self, wanted, managed):
        """wanted: [(name, rules, (limit, order))], rules [(field, action,
        value, units)] (all must match; units for "in the last" rules: the
        value is how many). Replaces the smart playlists Music Sync made (named
        in managed, or with these names) with these, filled now and kept up
        to date by Apple's firmware as you listen. Returns their names."""
        g = gpod().lib
        names = {name for name, _r, _l in wanted} | set(managed)
        for pl in list(self._playlists()):
            if pl.contents.is_spl and self._name(pl) in names:
                g.itdb_playlist_remove(pl)
        for name, rules, (limit, order) in wanted:
            pl = g.itdb_playlist_new(name.encode("utf-8"), 1)
            c = pl.contents
            c.splpref.liveupdate, c.splpref.checkrules, c.splpref.matchcheckedonly = 1, 1, 0
            c.splpref.checklimits = 1 if limit else 0
            c.splpref.limittype, c.splpref.limitsort, c.splpref.limitvalue = SPL.SONGS, order, limit or 0
            c.splrules.match_operator = SPL.AND
            for n, (field, action, value, units) in enumerate(rules):
                # (a new smart playlist comes with one rule: the first one is that)
                rule = ctypes.cast(c.splrules.rules.contents.data, ctypes.POINTER(_SPLRule)) if n == 0 \
                    else g.itdb_splr_add_new(pl, -1)
                r = rule.contents
                r.field, r.action = field, action
                if units:
                    r.fromvalue, r.fromdate, r.fromunits = SPL.DATE, -abs(value), units
                else:
                    r.fromvalue, r.fromdate, r.fromunits = value, 0, 1
                g.itdb_splr_validate(rule)
            g.itdb_playlist_add(self.db, pl, -1)
            g.itdb_spl_update(pl)
        return sorted(name for name, _r, _l in wanted)

    @staticmethod
    def _name(pl):
        return ctypes.string_at(pl.contents.name).decode("utf-8", "replace") if pl.contents.name else ""

    def write(self):
        err = ctypes.POINTER(_GError)()
        if not gpod().lib.itdb_write(self.db, ctypes.byref(err)):
            raise GpodError(f"Couldn't save the iPod's music database ({_gerror(err)})")
