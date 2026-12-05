# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared fixtures: the ipodpatcher helper built once per run, and RockWheel's
release files when a folder of them is given (MUSICSYNC_TEST_RELEASE)."""

import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
HELPER_DIR = os.path.join(ROOT, "helper")


@pytest.fixture(scope="session")
def helper_bins():
    """(the helper, ipodpatcher's own command-line tool built from the same sources)"""
    subprocess.run(["make", "-s", "-C", HELPER_DIR, "musicsync-ipodpatcher", "ipodpatcher-ref"], check=True)
    return os.path.join(HELPER_DIR, "musicsync-ipodpatcher"), os.path.join(HELPER_DIR, "ipodpatcher-ref")


@pytest.fixture
def helper(helper_bins, monkeypatch):
    monkeypatch.setenv("MUSICSYNC_IPODPATCHER", helper_bins[0])
    return helper_bins[0]


@pytest.fixture(scope="session")
def release_dir():
    """A folder with a real RockWheel release's files (rockbox.zip, the
    bootloader, SHA256SUMS…), or the test is skipped."""
    d = os.environ.get("MUSICSYNC_TEST_RELEASE")
    if not d or not os.path.isfile(os.path.join(d, "rockbox.zip")):
        pytest.skip("MUSICSYNC_TEST_RELEASE isn't set to a RockWheel release folder")
    return d
