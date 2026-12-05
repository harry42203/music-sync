# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic iPod disk images for the tests: the layout ipodpatcher reads
(read_partinfo, read_directory), small enough to make in a moment.

A Windows-formatted ("winpod") image has an MBR with the firmware partition
first (type 0) and a FAT32 partition second (type 0x0b). A Mac-formatted
("macpod") one has an Apple partition map with Apple_MDFW and Apple_HFS.
The firmware partition starts with Apple's stop sign, then the directory
of images (osos, rsrc, aupd), each image's bytes one sector past the
partition's start plus its devOffset."""

import os
import random
import re
import struct

SECTOR = 512
FW_START = 63                     # the firmware partition's first sector, as on a real iPod
FW_SECTORS = 16384                # 8 MiB
DATA_SECTORS = 2048
DIR_FIELD = 0x4000                # read_directory: the directory is at this + 0x200
OSOS_LEN, RSRC_LEN, AUPD_LEN = 0x200000, 0x100000, 0x80000
VIDEO = 0xB0                      # getmodel(): the Video, from the osos image's vers >> 8
HERE = os.path.dirname(os.path.abspath(__file__))
PATCHER_C = os.path.join(HERE, "..", "helper", "ipodpatcher", "ipodpatcher.c")


def stop_sign():
    """apple_stop_sign[] from ipodpatcher.c: the bytes read_directory checks."""
    with open(PATCHER_C, encoding="ascii") as f:
        src = f.read()
    body = src.split("apple_stop_sign[] =", 1)[1].split(";", 1)[0]
    text = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', body))
    return bytes(text, "ascii").decode("unicode_escape").encode("latin-1") + b"\0"


def _entry(kind, devoffset, length, vers=0, entry_offset=0):
    return (b"!ATA" + kind + struct.pack("<9I", 0, devoffset, length, 0x10000000, entry_offset, 0, vers,
                                         0x10000000, 0)[:4 * 8])


def make(path, *, macpod=False, vers=VIDEO << 8 | 0x12, seed=1, osos_first=True):
    """Write an image to path. vers is the osos image's version: VIDEO << 8
    with Apple's 1.3 in the low byte (0x12) by default."""
    rnd = random.Random(seed)
    total = FW_START + FW_SECTORS + DATA_SECTORS
    img = bytearray(total * SECTOR)
    if macpod:
        img[0:4] = b"ER" + struct.pack(">H", SECTOR)
        parts = [(b"Apple_partition_map", 1, 3), (b"Apple_MDFW", FW_START, FW_SECTORS),
                 (b"Apple_HFS", FW_START + FW_SECTORS, DATA_SECTORS)]
        for i, (name, start, count) in enumerate(parts, 1):
            e = bytearray(SECTOR)
            e[0:2] = b"PM"
            e[4:16] = struct.pack(">III", len(parts), start, count)
            e[48:48 + len(name)] = name
            img[i * SECTOR:(i + 1) * SECTOR] = e
    else:
        img[510:512] = b"\x55\xaa"
        img[0x1BE:0x1BE + 16] = struct.pack("<4xB3xII", 0, FW_START, FW_SECTORS)
        img[0x1CE:0x1CE + 16] = struct.pack("<4xB3xII", 0x0B, FW_START + FW_SECTORS, DATA_SECTORS)
    fw = FW_START * SECTOR
    sign = stop_sign()
    img[fw:fw + len(sign)] = sign
    img[fw + 0x100:fw + 0x104] = b"]ih["
    img[fw + 0x104:fw + 0x108] = struct.pack("<I", DIR_FIELD)
    img[fw + 0x10A:fw + 0x10C] = struct.pack("<H", 3)
    osos_at = 0x8000
    rsrc_at = osos_at + OSOS_LEN            # packed tight, as Apple writes them: adding a
    aupd_at = rsrc_at + RSRC_LEN            # bootloader has to move the images after osos
    osos, rsrc = _entry(b"soso", osos_at, OSOS_LEN, vers), _entry(b"crsr", rsrc_at, RSRC_LEN)
    directory = (osos + rsrc if osos_first else rsrc + osos) + _entry(b"dpua", aupd_at, AUPD_LEN)
    d = fw + DIR_FIELD + 0x200
    img[d:d + len(directory)] = directory
    for at, length in ((osos_at, OSOS_LEN), (rsrc_at, RSRC_LEN), (aupd_at, AUPD_LEN)):
        start = fw + SECTOR + at
        img[start:start + length] = rnd.randbytes(length)
    with open(path, "wb") as f:
        f.write(img)
    return path


def bootloader(path, *, payload_len=51988, model=b"ipvd", modelnum=5, seed=7):
    """A .ipod bootloader file as ipodpatcher checks one: a big-endian sum
    (the model number plus every payload byte), the model's four letters,
    then the payload."""
    payload = random.Random(seed).randbytes(payload_len)
    head = struct.pack(">I", (modelnum + sum(payload)) & 0xFFFFFFFF) + model
    with open(path, "wb") as f:
        f.write(head + payload)
    return path


def osos_bytes(path):
    """Apple's firmware image (the directory's osos entry) as the image holds it now."""
    with open(path, "rb") as f:
        img = f.read()
    fw = FW_START * SECTOR
    d = fw + struct.unpack_from("<I", img, fw + 0x104)[0] + 0x200
    for i in range(8):
        e = d + 40 * i
        if img[e:e + 4] == b"!ATA" and img[e + 4:e + 8] == b"soso":
            dev, length = struct.unpack_from("<II", img, e + 12)
            return img[fw + SECTOR + dev:fw + SECTOR + dev + length]
    raise ValueError("no osos image")
