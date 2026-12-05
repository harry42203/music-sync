# Building, installing and developing

## The Flatpak (the main install)

**Needs:** `flatpak`, `flatpak-builder`, `git` and `python3`. On Arch / CachyOS:

```fish
sudo pacman -S --needed flatpak flatpak-builder git python
```

**Build and install:**

```fish
cd ~/src/music-sync
packaging/flatpak/build.sh --install
flatpak run com.ballycon.MusicSync
```

What `build.sh` does:
1. Adds Flathub for your user, if it isn't there.
2. **Pins source archives:** `pin-sources.py` fills in each archive's SHA-256 in `com.ballycon.MusicSync.yml` the first time, saving as it goes and retrying.
3. **Works out the Python packages** (`requirements.txt` → `python3-deps.json`) inside the KDE SDK with flatpak-builder-tools, using cryptography's ready-made wheels rather than compiling Rust. This only reruns when `requirements.txt` changes.
4. **Builds with flatpak-builder,** with build files kept in `~/.cache/music-sync-flatpak`. The first build compiles ffmpeg and libgpod, so it takes a while; later ones use ccache.
5. Writes `dist/music-sync.flatpak`, and installs it with `--install`.

**Updating to a new version** from a release archive:

```fish
tar xzf ~/Downloads/music-sync-0.5.9.tar.gz -C ~/src
cd ~/src/music-sync
grep __version__ musicsync/__init__.py
packaging/flatpak/build.sh --install
flatpak kill com.ballycon.MusicSync
flatpak run com.ballycon.MusicSync
```

From this repository: `git pull`, then the same last three lines.

**Installing on another computer:** copy `dist/music-sync.flatpak`, then open it in Discover or run `flatpak install music-sync.flatpak`. Flathub supplies the runtime.

## The Arch / CachyOS package (alternative)

```fish
cd ~/src/music-sync/packaging/arch
makepkg -si
```

It pulls in everything from pacman: python, pyside6, qt6-declarative, kirigami, kirigami-addons, qqc2-desktop-style, knotifications, ffmpeg, libgpod, udisks2, python-jeepney and python-smbprotocol. It installs `music-sync` (the command line) and `music-sync-app` (the app), with the launcher entry and icon. Keep `pkgver` in step with the version.

## Running from the source folder

With the Arch package's dependencies installed:

```fish
cd ~/src/music-sync
python -m musicsync --help        # the command line
python -m musicsync.app           # the app
```

The engine and command line only need Python 3.11+, ffmpeg, libgpod (for iPods), jeepney (for drives) and smbprotocol (for a NAS source). The app also needs PySide6 and KDE's Kirigami and Kirigami Addons.

RockWheel's bootloader needs the helper, built with a C compiler:

```fish
make -C helper
set -x MUSICSYNC_IPODPATCHER (pwd)/helper/musicsync-ipodpatcher
```

(The Flatpak and the Arch package build and install it as `musicsync-ipodpatcher`.)

## Checks

- **Lint:**
  ```fish
  ruff check musicsync
  ```
  The rules are in `pyproject.toml`; it should say "All checks passed!".
- **Tests:** `tests/` covers RockWheel (0.6.0 on). It builds the helper and ipodpatcher's own tool from the same sources and compares them byte for byte on synthetic iPod Video disk images. It also covers a fault at every write of an install, then finishing it. Run it with pytest (and `ruff check musicsync tests`):
  ```fish
  python -m pytest tests -q
  ```
  To include the tests on a real release's files, download one's files into a folder first:
  ```fish
  set -x MUSICSYNC_TEST_RELEASE ~/Downloads/rockwheel-v2.2.1
  python -m pytest tests -q
  ```
  The sync's own test harnesses were kept outside the repository during development; [server-brief.md §14](server-brief.md) lists what they covered:
  - a fake iPod folder with SysInfo, tested with real libgpod;
  - stand-ins for Jellyfin and an SMB server that enforces the credits limit;
  - copies of the real players;
  - suites compared before and after each change.

  Until those are rebuilt here, test sync changes with `preview` and `sync` against a copy of a player, and with `ipod-check`.
- **ipodpatcher's sources** in `helper/ipodpatcher/` are RockWheel's, unchanged. `VENDORED` gives the tag, the commit and each file's SHA-256. To take a newer RockWheel's, copy the same files from its tag, update `VENDORED`, and run the tests.

## Making a release

1. Bump the version in **four places:**
   - `musicsync/__init__.py` (`__version__`),
   - `pyproject.toml`,
   - `packaging/arch/PKGBUILD` (`pkgver`),
   - a new `<release>` at the top of `packaging/flatpak/com.ballycon.MusicSync.metainfo.xml`, in plain words.
2. Add a section to `docs/music-sync-app-spec.md`: what the user asked (in their words), what was built, and how it was tested. Add the same entry to `CHANGELOG.md`.
3. `ruff check musicsync`.
4. Commit and tag:
   ```fish
   git commit -am "Music Sync 0.5.10"
   git tag v0.5.10
   git push
   git push --tags
   ```
5. Build and install the Flatpak (above).

## Conventions

- **The music library is only ever read.**
- **Secrets never go in code or in the repository.** The Jellyfin API key, the NAS password and any tokens live in mode-600 files written by the app.
- **Clean, supported solutions only.** If something can only be done with a hack, it's left out. One example: setting the iPod's clock was declined because it needs root and a host helper.
- **Text the user sees is plain words,** in Irish/British spelling (favourites, colour), saying what happened and what to do.
- **The platform layer** (`system.py`, `paths.py`) holds everything OS-specific.
- **Every source file starts with SPDX lines:** `SPDX-FileCopyrightText: 2026 Ballycon` and `SPDX-License-Identifier: GPL-3.0-or-later`.
