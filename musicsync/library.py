# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""The music library: a folder on this computer, or a NAS share that Music
Sync reads itself over SMB (no system mount, no admin password, so it works
the same in a Flatpak, on a Steam Deck or anywhere else). It's only ever read.

Everywhere else, a track is named by its path: a normal path for a folder,
or "smb://host/share/Artist/Album/x.flac" for a share. This module turns
those into listings, times and (for ffmpeg) local files."""

import contextlib
import datetime
import os
import posixpath
import shutil
import tempfile
import threading

from . import paths

SMB_PREFIX = "smb://"


class LibraryError(OSError):
    """The library can't be read (not there, wrong password, network down)."""


class Folder:
    """A music folder on this computer (or a share the system has mounted)."""

    remote = False

    def __init__(self, root):
        self.root = root

    def describe(self):
        return self.root

    def available(self):
        return bool(self.root) and os.path.isdir(self.root)

    def check(self):
        if not self.root:
            raise LibraryError("No music folder is chosen yet.")
        if not os.path.isdir(self.root):
            raise LibraryError(f"The music folder {self.root} isn't there.")

    def join(self, root, name):
        return os.path.join(root, name)

    def rel(self, path):
        return os.path.relpath(path, self.root).replace(os.sep, "/")

    def walk(self, onerror=None):
        """(folder, its subfolders, its files) for every folder, like os.walk."""
        return os.walk(self.root, onerror=onerror)

    def mtime(self, path):
        return os.path.getmtime(path)

    def size(self, path):
        return os.path.getsize(path)

    @contextlib.contextmanager
    def local(self, path):
        """The file as a path ffmpeg can read (here, the file itself)."""
        yield path

    def copy_to(self, path, dest):
        shutil.copyfile(path, dest)

    def head(self, path, n):
        """The first n bytes of a file (its header)."""
        with open(path, "rb") as f:
            return f.read(n)

    def close(self):
        pass


def same_time(a, b):
    """Whether two file times are the same. A NAS share's folder listing gives
    times to the microsecond; records made before 0.2.2 asked each file and
    kept a fraction of a microsecond more, so they still count as the same."""
    return a is not None and b is not None and abs(a - b) < 1e-6


def _seconds(value):
    """A time from an SMB folder listing (a datetime, to the microsecond) as
    seconds since 1970."""
    d = value - datetime.datetime(1970, 1, 1, tzinfo=value.tzinfo)
    return ((d.days * 86400 + d.seconds) * 1_000_000 + d.microseconds) / 1_000_000


_IO_LOCKS = {}
_IO_GUARD = threading.Lock()
_open_shares = 0   # Shares connected right now, in this process (under _IO_GUARD)


def _io_lock(host):
    with _IO_GUARD:
        return _IO_LOCKS.setdefault(host.lower(), threading.Lock())


class Share:
    """A NAS share read directly over SMB (SMB2/3, read only)."""

    remote = True

    def __init__(self, host, share, user="", password="", folder=""):
        self.host, self.share = host.strip().strip("/\\"), share.strip().strip("/\\")
        self.user, self.password = user, password
        self.folder = folder.strip("/\\").replace("\\", "/")
        self.root = f"{SMB_PREFIX}{self.host}/{self.share}" + (f"/{self.folder}" if self.folder else "")
        self._stats = {}          # path -> (mtime, size), filled while walking
        self._lock = threading.Lock()
        # One request to the NAS at a time. smbprotocol shares one connection
        # between threads, and that connection only has so many "credits" (the
        # requests the server lets it have in flight); when several conversions
        # fetched their files at once they ran out, and smbprotocol fails rather
        # than waiting. Fetching one file at a time costs little: conversions
        # still run side by side, each from its own copy on this computer.
        # (per server, not per Share: smbprotocol's connections are shared by
        # everything in the process that talks to that server)
        self._io = _io_lock(self.host)
        self._registered = False
        self._cache = None        # folder for files fetched for ffmpeg

    # -- connecting

    def _client(self):
        global _open_shares
        try:
            import smbclient
        except ImportError:
            raise LibraryError("Reading a NAS share needs the smbprotocol Python package, which isn't "
                               "installed.") from None
        with self._lock:
            if not self._registered:
                try:
                    smbclient.register_session(self.host, username=self.user or None,
                                               password=self.password or None, connection_timeout=15)
                except Exception as e:  # noqa: BLE001 — explained in plain words
                    raise LibraryError(_explain(e, self.host)) from None
                self._registered = True
                with _IO_GUARD:
                    _open_shares += 1
        return smbclient

    def _unc(self, path):
        """smb://host/share/a/b -> \\\\host\\share\\a\\b"""
        if not path.startswith(SMB_PREFIX):
            raise ValueError(path)
        return "\\\\" + path[len(SMB_PREFIX):].replace("/", "\\")

    def describe(self):
        user = f"{self.user}@" if self.user else ""
        return f"smb://{user}{self.host}/{self.share}" + (f"/{self.folder}" if self.folder else "")

    def available(self):
        try:
            self.check()
            return True
        except LibraryError:
            return False

    def check(self):
        if not self.host or not self.share:
            raise LibraryError("The NAS share isn't set up yet.")
        client = self._client()
        try:
            with self._io:
                found = client.path.isdir(self._unc(self.root))
            if not found:
                raise LibraryError(f"There's no folder {self.root} on the NAS.")
        except LibraryError:
            raise
        except Exception as e:  # noqa: BLE001
            raise LibraryError(_explain(e, self.host)) from None

    # -- paths

    def join(self, root, name):
        return f"{root}/{name}"

    def rel(self, path):
        return path[len(self.root) + 1:] if path.startswith(self.root + "/") else posixpath.basename(path)

    # -- reading

    def walk(self, onerror=None):
        """Like os.walk (top-down, so the caller can prune and sort the
        subfolders it's given), noting each file's time and size from the
        folder listing itself, so no file has to be asked about on its own
        (asking each one made a big library take minutes instead of seconds)."""
        client = self._client()
        pending = [self.root]
        while pending:
            folder = pending.pop()
            dirs, files = [], []
            try:
                with self._io:
                    entries = list(client.scandir(self._unc(folder)))
                for entry in entries:
                    if entry.is_dir():
                        dirs.append(entry.name)
                    else:
                        info = entry.smb_info
                        files.append(entry.name)
                        self._stats[f"{folder}/{entry.name}"] = (_seconds(info.last_write_time),
                                                                 info.end_of_file)
            except Exception as e:  # noqa: BLE001
                err = LibraryError(_explain(e, self.host))
                if onerror:
                    onerror(err)
                    continue
                raise err from None
            yield folder, dirs, files
            pending.extend(f"{folder}/{d}" for d in reversed(dirs))

    def _stat(self, path):
        hit = self._stats.get(path)
        if hit is None:
            client = self._client()
            try:
                with self._io:
                    st = client.stat(self._unc(path))
            except Exception as e:  # noqa: BLE001
                raise LibraryError(_explain(e, self.host)) from None
            # (to the microsecond, the same as the folder listing gives)
            hit = self._stats[path] = (st.st_mtime_ns // 1000 / 1_000_000, st.st_size)
        return hit

    def mtime(self, path):
        return self._stat(path)[0]

    def size(self, path):
        return self._stat(path)[1]

    def copy_to(self, path, dest):
        client = self._client()
        try:
            with self._io, client.open_file(self._unc(path), mode="rb") as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
        except Exception as e:  # noqa: BLE001
            raise LibraryError(_explain(e, self.host)) from None

    def head(self, path, n):
        """The first n bytes of a file (its header), without fetching the rest."""
        client = self._client()
        try:
            with self._io, client.open_file(self._unc(path), mode="rb") as f:
                return f.read(n)
        except Exception as e:  # noqa: BLE001
            raise LibraryError(_explain(e, self.host)) from None

    @contextlib.contextmanager
    def local(self, path):
        """The file copied from the NAS to a working folder (ffmpeg reads
        local files), deleted again afterwards."""
        with self._lock:
            if self._cache is None:
                self._cache = os.path.join(paths.cache_dir(), "from-nas", f"{os.getpid()}")
            os.makedirs(self._cache, exist_ok=True)
        # (a file of its own each time: two conversions may need the same file
        # at once, an album's cover image for its tracks and for cover.jpg say)
        fd, dest = tempfile.mkstemp(suffix=os.path.splitext(path)[1], dir=self._cache)
        os.close(fd)
        try:
            self.copy_to(path, dest)
            yield dest
        finally:
            with contextlib.suppress(OSError):
                os.remove(dest)

    def close(self):
        """Done with the share. The connection to the NAS is shared by
        everything in this process that reads it (in the app: the overview,
        the skip list, Test), so it's only closed once nothing else has the
        share open; closing it under another reader would cut that one off."""
        global _open_shares
        if self._cache:
            shutil.rmtree(self._cache, ignore_errors=True)
        with self._lock:
            was_open, self._registered = self._registered, False
        if not was_open:
            return
        with _IO_GUARD:
            _open_shares -= 1
            last = _open_shares <= 0
            _open_shares = max(_open_shares, 0)
        if last:
            try:
                import smbclient
                smbclient.reset_connection_cache()
            except Exception:  # noqa: BLE001 — (closing: nothing more to do about it)
                pass


def _explain(e, host):
    """An SMB error in plain words."""
    text = str(e)
    low = text.lower()
    if "no username or password" in low:
        return (f"The NAS ({host}) needs a user name and password: enter them in "
                "Settings → Music source and Save Music Source.")
    if "logon_failure" in low or "access_denied" in low or "access denied" in low:
        return f"The NAS ({host}) didn't accept the user name or password."
    if "bad_network_name" in low:
        return f"The NAS ({host}) has no share with that name."
    if "object_name_not_found" in low or "object_path_not_found" in low:
        return "That folder isn't on the NAS share."
    if "timed out" in low or "timeout" in low or "no route" in low or "refused" in low \
            or "name or service not known" in low or "unreachable" in low:
        return f"Couldn't reach the NAS ({host}): {text}"
    return f"Couldn't read the NAS share ({text})"


def open_library(settings, secrets=None):
    """The library the settings point at."""
    if settings.source == "nas":
        from . import settings as settings_mod
        password = (secrets or settings_mod.nas_password()) or ""
        return Share(settings.nas_host, settings.nas_share, settings.nas_user, password,
                     settings.nas_folder)
    return Folder(settings.local_path)
