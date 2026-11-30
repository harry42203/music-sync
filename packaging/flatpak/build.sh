#!/bin/bash
# Builds the Music Sync Flatpak and writes dist/music-sync.flatpak, a single
# file anyone can install (double-click it, or: flatpak install music-sync.flatpak).
#   ./build.sh            build the bundle
#   ./build.sh --install  …and install it for you on this computer
set -euo pipefail
cd "$(dirname "$0")"
APP=com.ballycon.MusicSync
KDE=6.11
WORK="${XDG_CACHE_HOME:-$HOME/.cache}/music-sync-flatpak"   # build files stay out of the source folder
DIST="$(cd ../.. && pwd)/dist"
FLATHUB=https://dl.flathub.org/repo/flathub.flatpakrepo
mkdir -p "$WORK" "$DIST"

for tool in flatpak flatpak-builder git python3; do
    command -v "$tool" >/dev/null || { echo "Needs $tool (on Arch: sudo pacman -S --needed flatpak flatpak-builder git python)"; exit 1; }
done
flatpak remote-add --user --if-not-exists flathub "$FLATHUB"

echo "== Pinning source archives"
python3 pin-sources.py "$APP.yml"

if [ ! -f python3-deps.json ] || [ requirements.txt -nt python3-deps.json ]; then
    echo "== Working out the Python packages (inside the KDE SDK, so versions match)"
    flatpak install --user -y --noninteractive flathub "org.kde.Sdk//$KDE"
    if [ -d "$WORK/tools/.git" ]; then git -C "$WORK/tools" pull -q --ff-only
    else git clone -q --depth 1 https://github.com/flatpak/flatpak-builder-tools "$WORK/tools"; fi
    [ -x "$WORK/venv/bin/python" ] || python3 -m venv "$WORK/venv"
    "$WORK/venv/bin/pip" install -q requirements-parser packaging pyyaml
    gen=$(ls "$WORK"/tools/pip/flatpak-pip-generator* | head -n1)
    # cryptography is Rust: use its ready-made wheels rather than compiling Rust
    "$WORK/venv/bin/python" "$gen" --runtime="org.kde.Sdk//$KDE" \
        --requirements-file=requirements.txt --prefer-wheels=cryptography,cffi \
        --output python3-deps
fi

echo "== Building (the first build takes a while: ffmpeg and libgpod compile from source)"
flatpak-builder --user --install-deps-from=flathub --force-clean --ccache \
    --state-dir="$WORK/state" --repo="$WORK/repo" "$WORK/build" "$APP.yml"

echo "== Bundling"
flatpak build-bundle --runtime-repo="$FLATHUB" "$WORK/repo" "$DIST/music-sync.flatpak" "$APP"
echo "Wrote $DIST/music-sync.flatpak ($(du -h "$DIST/music-sync.flatpak" | cut -f1))"

if [ "${1:-}" = "--install" ]; then
    flatpak install --user -y --noninteractive --reinstall "$DIST/music-sync.flatpak"
    echo "Installed. Start it from the app menu, or: flatpak run $APP"
fi
