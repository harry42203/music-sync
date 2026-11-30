# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading and touching up MP3 files for the iPod:

- the gapless details in the LAME/Xing header, which Apple's firmware needs
  to play albums without a gap between tracks (it reads them from its
  database, so the sync copies them there);
- lyrics in the ID3 tag (USLT), which Apple's firmware shows on the Now
  Playing screen.

The gapless figures follow gtkpod (the reference for writing them with
libgpod): pregap and postgap are the encoder delay and padding from the LAME
tag; samplecount is the music frames' samples less those; gapless_data is
the bytes from the first frame to the start of the last eight. Only the
start and end of a file are read, so this is quick even on the iPod's disk."""

import os
import re
import struct

_KBPS = {1: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],    # MPEG-1 layer III
         2: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]}       # MPEG-2 and 2.5
_RATES = {1: (44100, 48000, 32000), 2: (22050, 24000, 16000), 25: (11025, 12000, 8000)}
TAIL = 24 * 1024   # bytes read from the end: eight frames are at most about 11.5 KB


def frame_header(b, i):
    """(frame length, samples per frame, MPEG version (1, 2 or 25), mono,
    sample rate) of the MPEG layer III frame header at b[i], or None."""
    if i < 0 or i + 4 > len(b):
        return None
    h = struct.unpack_from(">I", b, i)[0]
    if h & 0xFFE00000 != 0xFFE00000:
        return None
    ver_bits, layer_bits = (h >> 19) & 3, (h >> 17) & 3
    kbps_i, rate_i = (h >> 12) & 0xF, (h >> 10) & 3
    if ver_bits == 1 or layer_bits != 1 or kbps_i in (0, 15) or rate_i == 3:
        return None
    version = {3: 1, 2: 2, 0: 25}[ver_bits]
    kbps = _KBPS[1 if version == 1 else 2][kbps_i]
    rate = _RATES[version][rate_i]
    pad = (h >> 9) & 1
    mono = (h >> 6) & 3 == 3
    if version == 1:
        return 144000 * kbps // rate + pad, 1152, version, mono, rate
    return 72000 * kbps // rate + pad, 576, version, mono, rate


def id3_size(head):
    """Bytes taken by an ID3v2 tag at the start of a file (0 if none)."""
    if len(head) >= 10 and head[:3] == b"ID3":
        size = (head[6] & 0x7F) << 21 | (head[7] & 0x7F) << 14 | (head[8] & 0x7F) << 7 | (head[9] & 0x7F)
        return 10 + size + (10 if head[5] & 0x10 else 0)
    return 0


def _trailing_tags(f, size):
    """Bytes at the end of a file taken by ID3v1 and APEv2 tags."""
    cut = 0
    if size >= 128:
        f.seek(size - 128)
        if f.read(3) == b"TAG":
            cut = 128
    if size - cut >= 32:
        f.seek(size - cut - 32)
        footer = f.read(32)
        if footer[:8] == b"APETAGEX":
            ape = struct.unpack_from("<I", footer, 12)[0]
            flags = struct.unpack_from("<I", footer, 20)[0]
            cut += ape + (32 if flags & 0x80000000 else 0)
    return cut


def _first_frame(buf):
    """The first frame header in buf that the next frame confirms."""
    for i in range(len(buf) - 4):
        h = frame_header(buf, i)
        if h and (i + h[0] >= len(buf) or frame_header(buf, i + h[0])):
            return i, h
    return None, None


def gapless(path):
    """{"pregap", "postgap", "samplecount", "gapless_data"} for an MP3 with a
    LAME/Xing header that records the encoder delay and padding, else None."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            start = id3_size(f.read(10))
            f.seek(start)
            buf = f.read(8192)
            i, h = _first_frame(buf)
            if i is None:
                return None
            frame0 = start + i
            _length, spf, version, mono, rate = h
            side = (17 if mono else 32) if version == 1 else (9 if mono else 17)
            x = i + 4 + side
            kind = buf[x:x + 4]
            if kind not in (b"Xing", b"Info") or x + 8 > len(buf):
                return None
            flags = struct.unpack_from(">I", buf, x + 4)[0]
            p = x + 8
            if not flags & 1:
                return None   # (no frame count)
            frames = struct.unpack_from(">I", buf, p)[0]
            p += 4
            p += (4 if flags & 2 else 0) + (100 if flags & 4 else 0) + (4 if flags & 8 else 0)
            lame = buf[p:p + 0x18]
            if len(lame) < 0x18:
                return None
            delay = (lame[0x15] << 4) | (lame[0x16] >> 4)
            padding = ((lame[0x16] & 0xF) << 8) | lame[0x17]
            if not delay or not padding:
                return None   # (an encoder that doesn't record them)
            end = size - _trailing_tags(f, size)
            tail_at = max(frame0, end - TAIL)
            f.seek(tail_at)
            tail = f.read(end - tail_at)
    except OSError:
        return None
    last = _last_frames(tail, version, rate)
    if last is None:
        return None
    if kind == b"Info":
        frames += 1   # (constant bit rate: iTunes counts one more frame, and gtkpod copies it)
    count = frames * spf - delay - padding
    if count <= 0:
        return None
    return {"pregap": delay, "postgap": padding, "samplecount": count,
            "gapless_data": tail_at + last - frame0}


def _last_frames(tail, version, rate):
    """Where the eighth-from-last frame starts in tail (which ends where the
    audio does), found as the run of frames that ends exactly there."""
    for j in range(len(tail) - 4):
        h = frame_header(tail, j)
        if not h or h[2] != version or h[4] != rate:
            continue
        starts, k = [], j
        while k < len(tail):
            h = frame_header(tail, k)
            if not h or h[2] != version or h[4] != rate:
                break
            starts.append(k)
            k += h[0]
        if k == len(tail) and len(starts) >= 9:
            return starts[-8]
    return None


# ------------------------------------------------------------------ lyrics

_TIME = re.compile(r"\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\]")          # [01:23.45]
_WORD_TIME = re.compile(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>")       # <01:23.45> (word by word)
_INFO = re.compile(r"^\s*\[(?:ar|ti|al|au|by|re|ve|length|offset|#)\s*:[^\]]*\]\s*$", re.I)


def lrc_text(data):
    """A .lrc file's words as plain lines, without the timings and the
    [ar:…] style details (the iPod shows lyrics as text, not in time)."""
    text = data.decode("utf-8-sig", "replace") if isinstance(data, bytes) else data
    lines = []
    for line in text.splitlines():
        if _INFO.match(line):
            continue
        lines.append(_WORD_TIME.sub("", _TIME.sub("", line)).strip())
    out = "\n".join(lines).strip("\n")
    return re.sub(r"\n{3,}", "\n\n", out)


def _syncsafe(n):
    return bytes(((n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F))


def _uslt(text, version):
    """A USLT (lyrics) frame for ID3v2.3 or 2.4. Lines end with a carriage
    return, as iTunes writes them."""
    text = text.replace("\r\n", "\n").replace("\n", "\r")
    if version == 4:
        body = b"\x03eng\x00" + text.encode("utf-8")
        return b"USLT" + _syncsafe(len(body)) + b"\x00\x00" + body
    try:
        body = b"\x00eng\x00" + text.encode("latin-1")
    except UnicodeEncodeError:
        body = b"\x01eng\xff\xfe\x00\x00\xff\xfe" + text.encode("utf-16-le")
    return b"USLT" + struct.pack(">I", len(body)) + b"\x00\x00" + body


def set_lyrics(path, text):
    """Put the lyrics in an MP3's ID3v2 tag (replacing any it has; a v2.3 tag
    is added if it has none). Returns False, leaving the file as it was, if
    its tag is a kind this doesn't change (unsynchronised, or older than 2.3)."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:3] == b"ID3":
        version, flags = data[3], data[5]
        if version not in (3, 4) or flags & 0x80:
            return False
        end = id3_size(data)
        pos = 10
        if flags & 0x40:   # an extended header: kept as it is
            ext = struct.unpack_from(">I", data, 10)[0]
            pos += (((ext >> 24) & 0x7F) << 21 | ((ext >> 16) & 0x7F) << 14 | ((ext >> 8) & 0x7F) << 7
                    | (ext & 0x7F)) if version == 4 else 4 + ext
        keep = [data[10:pos]]
        while pos + 10 <= end - (10 if flags & 0x10 else 0):
            fid = data[pos:pos + 4]
            if not fid.strip(b"\x00"):
                break   # padding
            raw = data[pos + 4:pos + 8]
            size = (raw[0] << 21 | raw[1] << 14 | raw[2] << 7 | raw[3]) if version == 4 else \
                struct.unpack(">I", raw)[0]
            if fid != b"USLT":
                keep.append(data[pos:pos + 10 + size])
            pos += 10 + size
        rest = data[end:]
    else:
        version, keep, rest = 3, [], data
    frames = b"".join(keep) + _uslt(text, version)
    head = b"ID3" + bytes((version, 0, 0)) + _syncsafe(len(frames))
    tmp = path + ".lyrics"
    with open(tmp, "wb") as f:
        f.write(head + frames + rest)
    os.replace(tmp, path)
    return True


def read_lyrics(path):
    """The lyrics in an MP3's USLT frame (for checks and tests), or None."""
    with open(path, "rb") as f:
        size = id3_size(f.read(10))
        f.seek(0)
        data = f.read(size)
    if data[:3] != b"ID3":
        return None
    version, pos, end = data[3], 10, len(data)
    while pos + 10 <= end:
        fid, raw = data[pos:pos + 4], data[pos + 4:pos + 8]
        if not fid.strip(b"\x00"):
            break
        size = (raw[0] << 21 | raw[1] << 14 | raw[2] << 7 | raw[3]) if version == 4 else struct.unpack(">I", raw)[0]
        if fid == b"USLT":
            body = data[pos + 10:pos + 10 + size]
            enc, rest = body[0], body[4:]
            if enc in (1, 2):
                desc_end = next(i for i in range(0, len(rest) - 1, 2) if rest[i:i + 2] == b"\x00\x00")
                return rest[desc_end + 2:].decode("utf-16", "replace").replace("\r", "\n")
            desc_end = rest.index(b"\x00")
            return rest[desc_end + 1:].decode("utf-8" if enc == 3 else "latin-1", "replace").replace("\r", "\n")
        pos += 10 + size
    return None
