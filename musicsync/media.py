# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading music files (ffprobe), finding album art, and the ffmpeg command
lines for each kind of output."""

import json
import os
import re
import subprocess
import threading

from . import paths, system
from .library import same_time

LOSSLESS = {".flac", ".wav", ".aif", ".aiff", ".ape", ".wv"}
AUDIO_EXT = LOSSLESS | {".mp3", ".m4a", ".aac", ".ogg", ".opus"}
STREAM_TAGS = {".ogg", ".opus"}   # their tags are on the audio stream, not the file
IMAGE_EXT = {".jpg", ".jpeg", ".png"}
IMAGE_NAMES = ("cover", "folder", "front")   # album art in the library, best first
ART_NAME = "cover.jpg"

# MP3 quality: LAME VBR presets (-q:a) or constant bit rates
LAME = {"V0": ["-q:a", "0"], "V2": ["-q:a", "2"], "V4": ["-q:a", "4"],
        "320": ["-b:a", "320k"], "256": ["-b:a", "256k"], "192": ["-b:a", "192k"]}

# What each kind of job makes, for the sync screen
ACTION_TEXT = {"mp3-enc": "→ MP3", "mp3-copy": "copy", "flac-copy": "copy", "flac-enc": "→ FLAC",
               "alac": "→ ALAC", "m4a-copy": "copy", "copy": "copy", "art": "cover", "lyrics": "lyrics"}
# The file extension each kind of job writes ("copy" keeps the original's)
ACTION_EXT = {"mp3-enc": ".mp3", "mp3-copy": ".mp3", "flac-copy": ".flac", "flac-enc": ".flac",
              "alac": ".m4a", "m4a-copy": ".m4a"}


PROBE_TIMEOUT = 120   # seconds: ffprobe answers in a moment, so this only ends one that's stuck


def _ffprobe(path, *args):
    """What ffprobe says about a file, as a dict ({} if it can't read it)."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", *args, "-of", "json", path], capture_output=True,
                           text=True, stdin=subprocess.DEVNULL, timeout=PROBE_TIMEOUT, check=False)
        info = json.loads(r.stdout or "{}")
    except (subprocess.TimeoutExpired, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def audio_info(path):
    """(codec, sample rate) of a file's first audio stream."""
    s = (_ffprobe(path, "-select_streams", "a:0", "-show_entries",
                  "stream=codec_name,sample_rate").get("streams") or [{}])[0]
    try:
        rate = int(s.get("sample_rate") or 0)
    except ValueError:
        rate = 0
    return s.get("codec_name") or "", rate


# .m4a files can be AAC or Apple Lossless; which one is remembered (by file
# time), so a sync doesn't ask ffprobe about every .m4a in the library again.
_codec_lock = threading.Lock()
_codecs = None


def _codec_file():
    return os.path.join(paths.cache_dir(), "m4a-codecs.json")


def _load_cache(path):
    """One of the small JSON records kept between syncs ({} if it's missing or damaged)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def m4a_codec(path, lib):
    """"aac" or "alac" for an .m4a in the library."""
    global _codecs
    try:
        mtime = lib.mtime(path)
    except OSError:
        mtime = None
    if mtime is None:
        with lib.local(path) as p:
            return audio_info(p)[0]
    with _codec_lock:
        if _codecs is None:
            _codecs = _load_cache(_codec_file())
        hit = _codecs.get(path)
    if hit and same_time(hit[0], mtime):
        return hit[1]
    with lib.local(path) as p:
        codec = audio_info(p)[0]
    with _codec_lock:
        _codecs[path] = [mtime, codec]
    return codec


def save_codecs():
    """Write the remembered .m4a codecs (once, after a scan)."""
    with _codec_lock:
        if not _codecs:
            return
        try:
            system.write_atomic(_codec_file(), json.dumps(_codecs).encode("utf-8"))
        except OSError:
            pass


def picture_stream(path):
    """Index of the cover picture inside a music file (the front cover if it's
    marked), or None if it has none."""
    streams = _ffprobe(path, "-select_streams", "v", "-show_entries",
                       "stream=index:stream_tags=comment").get("streams") or []
    for s in streams:
        if "front" in str((s.get("tags") or {}).get("comment", "")).lower():
            return s["index"]
    return streams[0]["index"] if streams else None


def art_source(root, files, join=os.path.join):
    """The album's cover image in a library folder (cover.jpg, folder.jpg or
    front.jpg/.png, in that order), or None."""
    best = None
    for name in files:
        stem, ext = os.path.splitext(name)
        if ext.lower() in IMAGE_EXT and stem.lower() in IMAGE_NAMES:
            rank = IMAGE_NAMES.index(stem.lower())
            if best is None or rank < best[0]:
                best = (rank, name)
    return join(root, best[1]) if best else None


def probe_meta(path):
    """A file's details for the iPod's database, from its tags."""
    info = _ffprobe(path, "-show_entries",
                    "format=duration,bit_rate,size:format_tags:stream=codec_type,codec_name,sample_rate")
    fmt = info.get("format") or {}
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    audio = next((s for s in info.get("streams") or [] if s.get("codec_type") == "audio"), {})

    def num(text, default=0):
        m = re.match(r"\s*(\d+)", str(text or ""))
        return int(m.group(1)) if m else default

    def pair(text):
        a, _, b = str(text or "").partition("/")
        return num(a), num(b)

    track, tracks = pair(tags.get("track"))
    disc, discs = pair(tags.get("disc"))
    codec = audio.get("codec_name", "")
    return {
        "title": tags.get("title") or os.path.splitext(os.path.basename(path))[0],
        "artist": tags.get("artist", ""), "album": tags.get("album", ""),
        "albumartist": tags.get("album_artist") or tags.get("albumartist", ""),
        "genre": tags.get("genre", ""), "composer": tags.get("composer", ""),
        "year": num(tags.get("date") or tags.get("year")),
        "track": track, "tracks": tracks, "disc": disc, "discs": discs,
        "compilation": tags.get("compilation", "0") not in ("", "0"),
        "ms": int(float(fmt.get("duration") or 0) * 1000),
        "kbps": num(fmt.get("bit_rate")) // 1000,
        "hz": num(audio.get("sample_rate"), 44100),
        "size": num(fmt.get("size")) or os.path.getsize(path),
        "kind": "alac" if codec == "alac" else "aac" if codec == "aac" else "mp3",
        "gain": replay_gain(tags.get("replaygain_track_gain")),
    }


def track_gain(path):
    """The ReplayGain track gain in a library file's tags (format or stream
    tags), or None."""
    info = _ffprobe(path, "-show_entries", "format_tags:stream_tags")
    for tags in [(info.get("format") or {}).get("tags") or {}] + \
            [s.get("tags") or {} for s in info.get("streams") or []]:
        for k, v in tags.items():
            if k.lower() == "replaygain_track_gain":
                return replay_gain(v)
    return None


def replay_gain(text):
    """"-6.52 dB" -> -6.52 (None if there's no ReplayGain tag)."""
    m = re.match(r"\s*([-+]?\d+(?:\.\d+)?)", str(text or ""))
    return float(m.group(1)) if m else None


def art_filter(size):
    """Shrink (never enlarge) to fit size × size, keeping the shape."""
    return (f"scale=w='min({size},iw)':h='min({size},ih)':"
            "force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos")


def cover_args(src, stream, size, out):
    """ffmpeg arguments for a small plain (baseline) JPEG: Rockbox can't show
    progressive ones, and every player reads these."""
    return ["-i", src, "-map", f"0:{stream}", "-an", "-frames:v", "1", "-vf", art_filter(size),
            "-pix_fmt", "yuvj420p", "-q:v", "2", "-f", "mjpeg", out]


def audio_args(action, src, out, cover=None, quality="V0", rate=0):
    """ffmpeg arguments for one track. cover: a prepared JPEG to put inside
    the file, or None to leave pictures out."""
    ext = os.path.splitext(src)[1].lower()
    tags = "0:s:a:0" if ext in STREAM_TAGS else "0"
    args = ["-i", src] + (["-i", cover] if cover else []) + ["-map", "0:a:0"]
    if cover:
        args += ["-map", "1:0", "-c:v", "copy", "-disposition:v:0", "attached_pic",
                 "-metadata:s:v:0", "comment=Cover (front)"]
    else:
        args += ["-vn"]
    if action == "mp3-enc":
        args += ["-c:a", "libmp3lame", *LAME.get(quality, LAME["V0"])]
    elif action == "flac-enc":
        args += ["-c:a", "flac"]
    elif action == "alac":
        # 16-bit, at most 48 kHz: what Apple's iPod firmware plays
        args += ["-c:a", "alac", "-sample_fmt", "s16p"]
        resample = "aresample=dither_method=triangular"
        if rate > 48000:
            resample = f"aresample=osr={44100 if rate % 44100 == 0 else 48000}:dither_method=triangular"
        args += ["-af", resample]
    else:
        args += ["-c:a", "copy"]
    args += ["-map_metadata", tags]
    if action in ("mp3-enc", "mp3-copy"):
        args += ["-id3v2_version", "3", "-f", "mp3"]
    elif action in ("flac-enc", "flac-copy"):
        args += ["-f", "flac"]
    elif action in ("alac", "m4a-copy"):
        args += ["-movflags", "+faststart", "-f", "ipod"]
    return args + [out]


# Music files found to have no cover art inside, so they aren't checked on
# every sync: {path: modified time}. What a sync finds out is kept in memory
# and written once when it ends (save_no_art), not after every file.
_no_art_lock = threading.Lock()
_no_art_found = {}


def _no_art_file():
    return os.path.join(paths.cache_dir(), "no-art.json")


def load_no_art():
    return _load_cache(_no_art_file())


def remember_no_art(path, lib):
    try:
        mtime = lib.mtime(path)
    except OSError:
        return
    with _no_art_lock:
        _no_art_found[path] = mtime


def save_no_art():
    """Add what this sync found to the record (which another player's sync,
    running at the same time, may have added to as well)."""
    with _no_art_lock:
        if not _no_art_found:
            return
        known = load_no_art()
        known.update(_no_art_found)
        try:
            system.write_atomic(_no_art_file(), json.dumps(known).encode("utf-8"))
        except OSError:
            return
        _no_art_found.clear()
