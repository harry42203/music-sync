# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""RockWheel on an iPod Video: installing, updating, finishing and removing it.

RockWheel (https://github.com/ssarkisy/RockWheel) is a Rockbox for the iPod
Video that plays from Apple's database. This package does what RockWheel's
own app does, with the same names on the iPod, so either can finish what
the other started:

- version.py, archive.py: versions, and what may be written from a zip
- release.py, source.py: the files, from a release or from the person's own build
- install.py: the copy onto the iPod and the check of it
- disk.py: the bootloader, through ipodpatcher's code in a helper
- jobs.py: the steps of an install, an update and an uninstall
"""

REPO = "ssarkisy/RockWheel"
TARGET = "ipodvideo"                         # the one model Music Sync installs it on
USB_PRODUCT = 0x1209                         # the iPod Video, in Apple's firmware and in Rockbox

# On the iPod (the same names as RockWheel's app and scripts)
ROOT = ".rockbox"
INFO_FILE = ".rockbox/rockbox-info.txt"
FIRMWARE_FILE = ".rockbox/rockbox.ipod"
MARK = ".rockbox/.install-incomplete"        # an install or update that hasn't finished
GAMES_DECLINED = ".rockbox/no-extra-games"   # "leave the extra games off"
TEMP_SUFFIX = ".rw-new"                      # a file being written
MARKER = ".rockbox/wps/iClassic-Square/About Backdrop.bmp"   # in RockWheel's .rockbox, not in Rockbox's
SPARE = 40 * 1024 * 1024                     # kept free beyond what the files need


class RockWheelError(Exception):
    """Something that stops a RockWheel job, in plain words. code is short
    and stable (for the tests and the app); changed says whether anything
    on the iPod was changed before it stopped."""

    def __init__(self, code, message, changed=False):
        super().__init__(message)
        self.code = code
        self.changed = changed
