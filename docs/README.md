# Music Sync documentation

## Using it
- [**User guide**](user-guide.md): every screen and setting, and how each feature behaves.
- [**Command line**](cli.md): `music-sync` command by command, and the `--events` protocol.
- [**Troubleshooting**](troubleshooting.md): problems seen so far and their fixes.
- [**Files and formats**](files-and-formats.md): everything Music Sync keeps on the computer and on players.

## Working on it
- [**Architecture**](architecture.md): how the code is organised and how a sync runs.
- [**Building**](building.md): the Flatpak, the Arch package, running from source, checks, releases, conventions.
- [**Changelog**](../CHANGELOG.md): what changed in each version.
- [**Design history**](music-sync-app-spec.md): every request and decision since 0.1.0 (8 Nov 2026), in order, with how each was tested. The reference for *why* things are the way they are.
- [**Changes in 0.4.5**](changes-0.4.5.md): the code tidy-up, item by item.

## Plans
- [**Server edition brief**](server-brief.md): the planned rebuild as one server (on TrueNAS SCALE) with a web app and small connectors for Windows 11 and Arch/CachyOS, keeping every current feature. Written to hand to Claude Code.
- [**RockWheel tracking**](rockwheel-tracking.md): what Music Sync does with RockWheel, the release log, and what's still to confirm on the device.

## Notes
- [**Rockbox setup checklist**](notes/ipod-rockbox-setup-checklist.md): recommended Rockbox settings for an iPod synced by Music Sync.
- [**Echo Nano favourites**](notes/echo-nano-favourites-firmware-notes.md): why the Echo Nano's favourites can't be read back (firmware findings).

## History
- [**Sync roadmap**](history/sync-roadmap.md): the nano-sync plan from before Music Sync (1–8 Nov 2026), kept for its per-player details.
- [**../legacy/**](../legacy/README.md): the nano-sync scripts Music Sync replaced.
