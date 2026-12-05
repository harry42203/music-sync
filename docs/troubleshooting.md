# Troubleshooting

Problems seen so far, and what fixes them.

## Syncing

**A sync says the NAS password isn't saved, is wrong, or the server can't be reached.** Settings → Music source: enter the password, **Test**, then **Save**. Test uses what's typed; a sync uses what's saved.

**Tracks failed with "Request requires 1 credits but only 0 credits are available".** Fixed in 0.3.3: the NAS is now read one request at a time. Failed tracks are written at the next sync.

**The time left looks wild at the start.** It only appears after 5 files and a minute. "Done around" gives the day when it isn't today. A slow drive or connection shows up as a long time left; that's a measurement, not a fault.

**It says it won't fit.** Answer **Sync What Fits** or **Don't Sync**, and tick **Remember this choice** if you want the same next time. Or add to the skip list, turn on "Only Jellyfin playlists and favourites", or lower the MP3 quality. When it fits easily, the room figure in the log is only a rough guess (see the [user guide](user-guide.md#room-on-the-player)).

**"The player went away before the sync could finish".** Its drive stopped responding or it was unplugged. What was written is kept, and the next sync adds it to Apple's database. If this keeps happening at the end of syncs, suspect the drive (see "Dying hard drives" below).

## Read-only or damaged drives

**"The player's drive is read-only"** (or saving the skip list fails). Linux sets a FAT filesystem read-only when it finds an error on it, usually after the player was unplugged without ejecting. Check the kernel log, then check the filesystem with the player plugged in and **not mounted**, replacing `sdX2` with its partition (`lsblk` shows it):

```fish
journalctl -k --since "10 min ago" | grep -i -E "fat|sd[a-z]"
sudo umount /dev/sdX2
sudo fsck.fat -n /dev/sdX2     # look first: changes nothing
sudo fsck.fat -a /dev/sdX2     # then repair
```

A repair can cut files to 0 bytes. The next iPod sync writes them again ("Cut-short files" in Check iPod).

## iPods

**The iPod classic shows no music after a sync.** Its database must be signed. Check iPod → Signature should say signed. If it asks for the model, enter the **iPod model number** in Player settings (Settings → About on the iPod, e.g. MC297) and sync again. The first sync must be through the iPod's own connection, not a card reader.

**Covers show the wrong album.** Use **Redo Cover Art** on the iPod's page. Check iPod finds tracks whose picture differs from the rest of their album.

**Something looks wrong after a sync.** Check iPod says what's wrong and what fixes it. **Restore a Back-up** puts back the database from before a recent sync.

**The iPod won't charge from a USB charger, but charges from the computer.** iPods need Apple's charging signal on the data lines, which many generic chargers and adapters don't provide. Use a charger made for iPods, or the computer.

**Red X on an iPod classic after a flash mod.** The iPod can't see its storage: usually the adapter or ribbon is in the wrong way, or the ribbon isn't fully seated. Some SanDisk Extreme Pro and Ultra U1 cards are known to cause it on the 6th and 7th gen. Once it sees the card, it shows "use iTunes to restore": restore it in iTunes on Windows, which makes it FAT32.

## Dying hard drives

The original 80 GB drives click, stall, and drop out at the end of syncs ("Medium Error", "Unrecovered read error" in the kernel log). Music Sync now survives that, but the fix is flash storage (an iFlash or an SD adapter). Until then, keep syncs small and frequent, and check the filesystem after a failed sync.

## Rockbox and RockWheel

**New music doesn't show in Rockbox.** Settings → General Settings → Database → **Update Now**, or turn on Auto Update.

**Rockbox's theme or settings reset at every start.** If "Cleared" shows as Rockbox starts, the Hold switch was on as it started; turn off "Clear settings when reset button is held during startup" (Settings → General Settings → System → Startup/Shutdown), or keep Hold off. Otherwise the settings weren't saved: wait a few seconds after changing them, and turn it off with a long press on Play rather than a reset.

**Installing Rockbox's bootloader on an iPod classic from Linux fails with "DFU device not found".** Your user isn't allowed to talk to the iPod in DFU mode. Do it from Windows (Rockbox Utility uses Apple's driver), or allow it with a udev rule, then run the install again:

```fish
echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="05ac", ATTR{idProduct}=="1223", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/70-ipod-dfu.rules
sudo udevadm control --reload
```

### Installing RockWheel

**"The iPod is Mac-formatted".** RockWheel needs a Windows-formatted (FAT32) iPod. Restore it in iTunes on Windows (that also gives it Apple's firmware 1.3), add it as a player again, then install.

**"Apple's firmware older than 1.3".** Restore it in iTunes, which puts 1.3 on it.

**"The system's password wasn't given".** The install needs the iPod's disk, which the system only hands over after your password, in its own dialog. Install again and give it. Updating RockWheel needs no password.

**"Something else has the iPod's disk open".** Close any Dolphin window showing the iPod, and anything playing from it, then try again.

**An install or update was cut off.** Plug the iPod in again: its page shows **Finish Installing RockWheel x** (or `music-sync rockwheel install` finishes it). Until then the iPod may not start RockWheel; hold Menu while it starts to use Apple's firmware.

**"… still differs from the release after being written twice".** The iPod's storage didn't keep what was written. With an old hard drive, it may be failing (see *Dying hard drives*); with a flash card, try another card.

**"The bootloader didn't read back right".** The iPod's firmware area was put back as it was from the copy on the computer, so nothing changed. Try once more; if it happens again, the iPod's storage may be failing. The copies are in `~/.local/share/music-sync/rockwheel/firmware/`.

**"Music Sync's bootloader helper (musicsync-ipodpatcher) is missing".** Running from a source folder: `make -C helper` and set `MUSICSYNC_IPODPATCHER` (see [building.md](building.md)).

## Errors

Unexpected errors are recorded with their tracebacks in `errors.log`: `~/.var/app/com.ballycon.MusicSync/cache/music-sync/errors.log` in the Flatpak. Send that file when reporting a problem.
