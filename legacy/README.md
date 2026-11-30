# Legacy scripts

The tools Music Sync replaced on 8 Nov 2026, kept for reference. They aren't installed or used by Music Sync.

| File | What it was |
|---|---|
| `nano-sync` | The last nano-sync: a Python terminal app (curses dashboard and menu) syncing the NAS library to the Echo Nano and the iPod Video. It had per-player profiles, skip lists, Jellyfin playlists, and plays and favourites for the iPod through libgpod. Music Sync's engine was split out of it, and the Echo Nano came out file-for-file the same |
| `nano-sync-watch` | A systemd user service that opened nano-sync in Konsole when the player was plugged in. Replaced by the app's tray and plug-in detection |
| `nano-sync.sh` | The first, Bash version of nano-sync, for the Echo Nano only |
| `ipod-art-check.py` | A read-only check of an iPod's cover art (ArtworkDB and `.ithmb` files), written for the wrong-cover problem of 13 Nov 2026. Replaced by Check iPod in 0.5.1 |

Their settings, skip lists and records were moved into Music Sync by its old `import-nano-sync` command; see [docs/history/sync-roadmap.md](../docs/history/sync-roadmap.md) and [docs/music-sync-app-spec.md](../docs/music-sync-app-spec.md).
