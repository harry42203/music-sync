# Echo Nano: how favourites are stored (firmware V2.0.0)

Findings from disassembling `NANOV200.IMG` (1 Nov 2026). Addresses are V2.0.0 runtime addresses. This is why Music Sync only *writes* a Favourites playlist to the Echo Nano and can't read its favourites back.

## Summary
- Favourites are **not a file**. The firmware has no file name for them, and the only FAT paths it uses are `U:\RECORD` plus the M3U and LRC reading code.
- They live in the player's **media-library database**, a raw-sector area in a **hidden section of the internal flash**. The computer never sees it over USB; only the 250 MB "ECHO NANO" drive and the card are visible.
- A favourite is stored as the song's **library record number** (u16), which changes whenever the library is refreshed.

## Storage devices
- The device table at `0x03074c34` (mod00) has 2 entries of 0x28 bytes, with class (u16) at +0x24.
  - **Class 3 = internal flash**, split into LUNs 0–3. The driver read at `0x0306120c` adds the preceding LUN sizes plus a 0x2000-sector offset.
  - **Class 4 = microSD**. The read at `0x030616ea` has SDSC/SDHC byte-vs-block addressing (`lba << 9` unless high-capacity).
- Device IDs are `class << 16 | lun`. The DB is **`0x30001` = internal flash LUN 1**.
- Storage calls (mod00): device lookup `0x0306b794`, sector read `0x0306b7ae (dev, lba, nsec, buf)`, sector write `0x0306b7f6`, byte read `0x0306b404`.

## Favourites layout (sectors relative to DB_BASE)
- `DB_BASE + 0x54000`, 4 sectors: **favourites list**, u16 record numbers in order, room for 1024 entries. The count is kept in a library header field (+0x3a of the library state struct).
- `DB_BASE + 0x44000 + recno/32`: **per-song 16-byte entries** (32 per sector). +0xC is set to 3 when a favourite is removed, apparently a per-song favourite state.
- Remove: mod23 (library browser) `0x0307a70e` updates the per-song entry, deletes from the list and decrements the count.
- Insert: mod63 around `0x0307f4bc` shifts the list up and inserts the recno.
- mod40 (library sort and refresh) also touches `0x54000` (`0x0307b4ea`), likely remapping or keeping favourites across a refresh.

## Consequences
- The PC sync can't write favourites: the storage isn't reachable over USB, and record numbers are internal to the player's last library build.
- The clean alternative is to sync Jellyfin favourites as an M3U playlist in `!Playlists` (firmware 2.0.0 supports M3U).
- Changing the stock favourites themselves would need custom firmware (NaniteCFW-style patches, for example reading a favourites M3U at library refresh).

## References
- NaniteCFW (V1.7.0 map: DB_BASE, `DEV_DB 0x30001`, DB layout): https://github.com/maaraneasi/nanitecfw (fork: https://github.com/Heribio/nanitecfw)
- Image format: header at 0x200 module table, Rockchip CRC32 in the last 4 bytes (see NaniteCFW `tools/rknano_fw.py`).
