# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The helper against ipodpatcher's own tool: both built from the same
sources, run on copies of the same image, must leave the same bytes."""

import json
import os
import shutil
import subprocess

import ipodimage


def run_helper(helper, image, *args):
    fd = os.open(image, os.O_RDWR)
    try:
        return subprocess.run([helper, "--fd", str(fd), *args], pass_fds=(fd,), capture_output=True, text=True)
    finally:
        os.close(fd)


def info(helper, image):
    r = run_helper(helper, image, "info")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def read(path):
    with open(path, "rb") as f:
        return f.read()


def test_info_matches_list(helper_bins, tmp_path):
    helper, ref = helper_bins
    img = ipodimage.make(tmp_path / "a.img")
    got = info(helper, img)
    listed = subprocess.run([ref, str(img), "--list"], capture_output=True, text=True)
    assert "Video (aka 5th Generation)" in listed.stdout + listed.stderr
    assert got["target"] == "ipodvideo" and got["macpod"] is False
    assert got["has_bootloader"] is False
    assert got["osos_version"] == ipodimage.VIDEO << 8 | 0x12
    assert got["sector_size"] == 512 and got["fw_start"] == ipodimage.FW_START * 512


def test_add_same_as_ipodpatcher(helper_bins, tmp_path):
    helper, ref = helper_bins
    boot = ipodimage.bootloader(tmp_path / "bootloader-ipodvideo.ipod")
    a, b = ipodimage.make(tmp_path / "a.img"), tmp_path / "b.img"
    shutil.copyfile(a, b)
    subprocess.run([ref, str(a), "--add-bootloader", str(boot)], capture_output=True, check=True)
    r = run_helper(helper, b, "add-bootloader", str(boot))
    assert r.returncode == 0, r.stderr
    assert read(a) == read(b)
    after = info(helper, b)
    assert after["has_bootloader"] is True
    assert after["boot_len"] == os.path.getsize(boot) - 8


def test_delete_same_as_ipodpatcher(helper_bins, tmp_path):
    helper, ref = helper_bins
    boot = ipodimage.bootloader(tmp_path / "boot.ipod")
    a, b = ipodimage.make(tmp_path / "a.img"), tmp_path / "b.img"
    subprocess.run([ref, str(a), "--add-bootloader", str(boot)], capture_output=True, check=True)
    shutil.copyfile(a, b)
    subprocess.run([ref, str(a), "--delete-bootloader"], capture_output=True, check=True)
    r = run_helper(helper, b, "delete-bootloader")
    assert r.returncode == 0, r.stderr
    assert read(a) == read(b)
    assert info(helper, b)["has_bootloader"] is False


def test_macpod_refused_unchanged(helper_bins, tmp_path):
    helper, _ = helper_bins
    boot = ipodimage.bootloader(tmp_path / "boot.ipod")
    img = ipodimage.make(tmp_path / "m.img", macpod=True)
    before = read(img)
    assert info(helper, img)["macpod"] is True
    r = run_helper(helper, img, "add-bootloader", str(boot))
    assert r.returncode == 2
    assert read(img) == before


def test_wrong_model_file_refused_unchanged(helper_bins, tmp_path):
    helper, _ = helper_bins
    boot = ipodimage.bootloader(tmp_path / "boot.ipod", model=b"ipco", modelnum=3)
    img = ipodimage.make(tmp_path / "a.img")
    before = read(img)
    r = run_helper(helper, img, "add-bootloader", str(boot))
    assert r.returncode == 3
    assert read(img) == before


def test_read_only_fd_refused(helper_bins, tmp_path):
    helper, _ = helper_bins
    boot = ipodimage.bootloader(tmp_path / "boot.ipod")
    img = ipodimage.make(tmp_path / "a.img")
    fd = os.open(img, os.O_RDONLY)
    try:
        r = subprocess.run([helper, "--fd", str(fd), "add-bootloader", str(boot)], pass_fds=(fd,),
                           capture_output=True, text=True)
    finally:
        os.close(fd)
    assert r.returncode == 3


def test_info_with_descriptor_moved(helper_bins, tmp_path):
    """The descriptor is shared with the app: wherever its offset was left,
    the helper reads the disk from the start, as a fresh open would."""
    helper, _ = helper_bins
    img = ipodimage.make(tmp_path / "a.img")
    fd = os.open(img, os.O_RDWR)
    try:
        os.lseek(fd, 12345, os.SEEK_SET)
        r = subprocess.run([helper, "--fd", str(fd), "info"], pass_fds=(fd,), capture_output=True, text=True)
    finally:
        os.close(fd)
    assert r.returncode == 0, r.stderr
