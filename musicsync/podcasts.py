# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Podcasts: shows subscribed to in each player's profile, brought up to date
at every sync.

- Just in time: nothing is downloaded in the background or kept on the
  computer. When a sync starts the feeds are checked; the episodes the player
  needs are downloaded after the music is written, put on the player, and
  deleted from the computer straight away.
- A show gets its newest N episodes when it's added, then every new one.
  Each leaves at the sync after it's been played, or once it's been on the
  player 30 days without being started; one that's been started stays until
  it's finished. One that left this way isn't put back. (On a player that
  can't say what was played, like the Echo Nano, that's after 30 days, or
  sooner if it's marked played in the app.)
- "Only keep the latest" (per show): just its newest N unplayed episodes;
  older ones drop off as new ones arrive, and played ones leave.
- Played: an episode played on any player, or marked played in the app,
  counts as played everywhere and is never downloaded again. The list of
  played episodes is kept on the computer and copied onto each player.
- Apple's firmware: episodes go in the iPod's own Podcasts menu. Played state
  comes from Apple's play count and unplayed dot, and from Rockbox's log;
  started, from where Apple's firmware remembers it was left.
- Other players: Podcasts/<show>/<date> - <episode>.<ext>; played and started
  from Rockbox's play log where there is one."""

import collections
import concurrent.futures
import dataclasses
import email.utils
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import types
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import __version__, media, paths, system
from .context import C, HANGUP, STOP
from .names import sanitize
from .plays import norm_path

FOLDER = "Podcasts"                 # on plain-folder players
STATE_FILE = "podcasts.json"        # on the player: its episodes and the played list
PLAYED_FILE = "podcasts-played.json"   # on the computer: the played list shared by all players
DEFAULT_KEEP = 3                    # a show's newest episodes put on when it's added (and the latest-only number)
EXPIRE_DAYS = 30                    # an episode that's never been started leaves after this long on the player
PLAYED_SHARE = 0.9                  # Rockbox's log: an episode counts as played at 90% (or the last minute)
PLAYED_LEFT_MS = 60_000
USER_AGENT = f"MusicSync/{__version__} (+https://musicsync.ballycon.com)"
SEARCH_URL = "https://itunes.apple.com/search"
ITUNES_NS = "http://www.itunes.com/dtds/podcast-1.0.dtd"
FEED_LIMIT = 30 * 1024 * 1024       # bytes: a feed bigger than this isn't read
AUDIO_TYPES = {"audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/x-mp3": ".mp3", "audio/mp4": ".m4a",
               "audio/x-m4a": ".m4a", "audio/m4a": ".m4a", "audio/aac": ".aac", "audio/ogg": ".ogg",
               "audio/opus": ".opus", "audio/x-wav": ".wav", "audio/wav": ".wav", "audio/flac": ".flac"}
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wav", ".flac"}
FEEDS_AT_ONCE = 4                   # feeds checked side by side when a sync starts
# Every way the network can let a download down (a refused or dropped
# connection, a timeout, a reply cut short)
WEB_ERRORS = (OSError, http.client.HTTPException)


class PodcastError(Exception):
    """A feed or the directory couldn't be read; the message says why."""


# ------------------------------------------------------------------ the web

def _web_address(url):
    """Only web addresses are fetched: a feed (or an address typed in by
    mistake) can't point Music Sync at anything else."""
    try:
        scheme = urllib.parse.urlsplit(url).scheme.lower()
    except ValueError:
        scheme = ""
    if scheme not in ("http", "https"):
        raise PodcastError("that isn't a web address (it should start with http:// or https://)")
    return url


def _get(url, limit=None, timeout=30):
    req = urllib.request.Request(_web_address(url), headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(limit + 1 if limit else -1)
    except urllib.error.HTTPError as e:
        raise PodcastError(f"{e.code} {e.reason}") from None
    except (*WEB_ERRORS, ValueError) as e:
        raise PodcastError(str(getattr(e, "reason", e))) from None
    if limit and len(data) > limit:
        raise PodcastError("the feed is too big to read")
    return data


def search(term, limit=25):
    """Shows matching a search, from Apple's podcast directory:
    [{"title", "author", "feed", "image", "episodes", "genre"}]."""
    q = urllib.parse.urlencode({"media": "podcast", "entity": "podcast", "term": term, "limit": limit})
    try:
        data = json.loads(_get(f"{SEARCH_URL}?{q}", limit=5 * 1024 * 1024))
    except ValueError:
        raise PodcastError("the podcast directory sent something unexpected") from None
    if not isinstance(data, dict):
        raise PodcastError("the podcast directory sent something unexpected")
    return [{"title": r.get("collectionName") or r.get("trackName") or "",
             "author": r.get("artistName") or "", "feed": r["feedUrl"],
             "image": r.get("artworkUrl600") or r.get("artworkUrl100") or "",
             "episodes": r.get("trackCount") or 0, "genre": r.get("primaryGenreName") or ""}
            for r in data.get("results") or [] if r.get("feedUrl")]


@dataclasses.dataclass
class Episode:
    key: str
    feed: str
    show: str
    title: str
    date: int          # seconds since 1970 (0 if the feed doesn't say)
    url: str           # the audio file
    ext: str
    size: int = 0      # as the feed gives it (may be 0)
    seconds: int = 0
    description: str = ""
    author: str = ""


@dataclasses.dataclass
class Show:
    feed: str
    title: str
    author: str = ""
    image: str = ""
    description: str = ""
    episodes: list = dataclasses.field(default_factory=list)   # newest first


def episode_key(feed, ident):
    return hashlib.sha1(f"{feed}\n{ident}".encode()).hexdigest()[:20]


def _text(el, path, ns=None):
    found = el.find(path, ns or {})
    return (found.text or "").strip() if found is not None and found.text else ""


def _duration(text):
    """itunes:duration: "3600", "59:30" or "1:02:03" -> seconds."""
    try:
        parts = [int(float(p)) for p in text.strip().split(":")]
    except ValueError:
        return 0
    total = 0
    for p in parts:
        total = total * 60 + p
    return total


def _ext(url, mime):
    ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    if ext in AUDIO_EXTS:
        return ".ogg" if ext == ".oga" else ext
    return AUDIO_TYPES.get((mime or "").split(";")[0].strip().lower(), "")


def _plain(html):
    """Show notes as plain text (feeds often put HTML in them)."""
    text = re.sub(r"<br\s*/?>|</p>", "\n", html or "", flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<")
            .replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def parse_feed(feed, data):
    """A podcast's RSS feed -> Show (audio episodes only, newest first)."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise PodcastError(f"the feed isn't valid ({e})") from None
    channel = root.find("channel")
    if channel is None:
        raise PodcastError("that address isn't a podcast feed")
    ns = {"itunes": ITUNES_NS}
    image = ""
    img = channel.find("itunes:image", ns)
    if img is not None:
        image = img.get("href") or ""
    if not image:
        image = _text(channel, "image/url")
    show = Show(feed=feed, title=_text(channel, "title") or feed,
                author=_text(channel, "itunes:author", ns),
                image=image, description=_plain(_text(channel, "description")))
    seen = set()
    for item in channel.findall("item"):
        enc = item.find("enclosure")
        if enc is None or not enc.get("url"):
            continue
        url = enc.get("url").strip()
        ext = _ext(url, enc.get("type"))
        if not ext:
            continue   # video, or not audio at all
        ident = _text(item, "guid") or url
        key = episode_key(feed, ident)
        if key in seen:
            continue
        seen.add(key)
        when = 0
        stamp = _text(item, "pubDate")
        if stamp:
            try:
                when = int(email.utils.parsedate_to_datetime(stamp).timestamp())
            except (TypeError, ValueError, OverflowError):
                when = 0
        try:
            size = int(enc.get("length") or 0)
        except ValueError:
            size = 0
        show.episodes.append(Episode(
            key=key, feed=feed, show=show.title, title=_text(item, "title") or "Untitled episode",
            date=when, url=url, ext=ext, size=max(size, 0),
            seconds=_duration(_text(item, "itunes:duration", ns)),
            description=_plain(_text(item, "itunes:summary", ns) or _text(item, "description"))[:4000],
            author=_text(item, "itunes:author", ns) or show.author))
    show.episodes.sort(key=lambda e: e.date, reverse=True)
    return show


def fetch_feed(feed):
    return parse_feed(feed, _get(feed, limit=FEED_LIMIT))


def fetch_feeds(feeds):
    """Several feeds read side by side (a sync with a few shows starts sooner
    than reading them one after another). Returns, in the order given, each
    feed's Show, or the PodcastError that says why it couldn't be read."""
    def one(feed):
        try:
            return fetch_feed(feed)
        except PodcastError as e:
            return e
    if len(feeds) < 2:
        return [one(feed) for feed in feeds]
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(feeds), FEEDS_AT_ONCE)) as pool:
        return list(pool.map(one, feeds))


# ------------------------------------------------------------------ played episodes

def played_path():
    return os.path.join(paths.config_dir(), PLAYED_FILE)


def load_played():
    """{episode key: when it was marked played} (the computer's shared list)."""
    try:
        d = system.read_json(played_path())
        return {k: int(v) for k, v in (d.get("played") or {}).items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def save_played(played):
    os.makedirs(paths.config_dir(), exist_ok=True)
    system.write_atomic(played_path(), json.dumps({"played": played}, indent=1).encode("utf-8"))


def mark_played(keys, played=True):
    """Mark episodes played (or not) in the app; players catch up at their next sync."""
    have = load_played()
    for k in keys:
        if played:
            have.setdefault(k, int(time.time()))
        else:
            have.pop(k, None)
    save_played(have)


# ------------------------------------------------------------------ what's on the player

def state_path(mountpoint=None):
    return os.path.join(paths.device_dir(mountpoint or C.dest), STATE_FILE)


def load_state(mountpoint=None):
    try:
        d = system.read_json(state_path(mountpoint))
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    d.setdefault("episodes", {})
    d.setdefault("played", {})
    return d


def save_state(state):
    folder = paths.device_dir(C.dest)
    os.makedirs(folder, exist_ok=True)
    system.hide(folder)
    system.write_atomic(state_path(), json.dumps(state, indent=1, ensure_ascii=False).encode("utf-8"))


def _rockbox_heard(paths_on_player):
    """(episodes Rockbox's play log shows were listened to (nearly) to the
    end, episodes it shows were started). The whole log is read: a play
    counts however often it's seen."""
    played, started = set(), set()
    if not paths_on_player:
        return played, started
    try:
        with open(os.path.join(C.dest, ".rockbox", "playback.log"), "rb") as f:
            data = f.read()
    except OSError:
        return played, started
    for line in data.decode("utf-8", "replace").splitlines():
        parts = line.split(":", 3)
        if len(parts) != 4 or not all(x.isdigit() for x in parts[:3]):
            continue
        key = paths_on_player.get(norm_path(parts[3]).lower())
        elapsed, length = int(parts[1]), int(parts[2])
        if not key or length <= 0:
            continue
        if elapsed >= length * PLAYED_SHARE or length - elapsed <= PLAYED_LEFT_MS:
            played.add(key)
        elif elapsed > 0:
            started.add(key)
    return played, started


def is_episode(tr):
    """An iPod track that's a podcast episode (in the iPod's Podcasts menu)."""
    return tr.is_podcast


# ------------------------------------------------------------------ planning

def plan(p, mode):
    """Check the feeds and work out which episodes to add and remove. Sets
    p.pod (None if the player has no podcasts at all).

    A show gets every new episode, and each leaves the player once it's been
    played, or after EXPIRE_DAYS on the player if it was never started (one
    that's been started stays until it's finished). A show set to "only keep
    the latest" instead has its newest N unplayed episodes, the older ones
    leaving as new ones come out."""
    subs = [s for s in (C.prof.podcasts or []) if s.get("feed")]
    state = load_state()
    p.pod = None
    if not subs and not state["episodes"]:
        return
    pod = types.SimpleNamespace(state=state, add=[], remove=[], why={}, strays=[], in_library=[], shows={},
                                errors={}, played_now=set(), written=0, bytes=0, failed=[], removed=0)
    p.pod = pod
    episodes = state["episodes"]
    by_feed = {s["feed"]: s for s in subs}
    now = int(time.time())

    # Played (to the end) and started: the computer's list, the player's
    # copy, and what the player says
    played = dict(state["played"])
    for k, v in load_played().items():
        played.setdefault(k, v)
    by_path = {e["path"].lower(): k for k, e in episodes.items() if e.get("path")}
    heard, begun = _rockbox_heard(by_path)
    if C.ipod and getattr(p, "ipod", None) is not None:
        for k, e in episodes.items():
            tr = p.ipod.get(e.get("path", ""))
            if tr is None:
                continue
            if tr.plays > 0 or tr.marked_played:
                heard.add(k)
            elif tr.bookmark > 0:   # (Apple's firmware remembers where an episode was left)
                begun.add(k)
    for k in heard:
        if k not in played:
            played[k] = now
            pod.played_now.add(k)
    pod.played = played
    for k, e in episodes.items():
        e.setdefault("added", now)   # (the clock starts now for one recorded without it)
        if k in begun:
            e.setdefault("started", now)

    # Never started in EXPIRE_DAYS on the player: it goes, and isn't put back
    dropped = state.setdefault("dropped", {})
    expired = {k for k, e in episodes.items()
               if k not in played and not e.get("started") and now - e["added"] >= EXPIRE_DAYS * 86400
               and not (by_feed.get(e.get("feed")) or {}).get("latest_only")}
    for k in expired:
        dropped[k] = {"feed": episodes[k].get("feed"), "at": now}

    # The feeds
    wanted = {}
    shows = state.setdefault("shows", {})   # {feed: {"since": first episode date this player takes}}
    for sub, show in zip(subs, fetch_feeds([s["feed"] for s in subs]), strict=True):
        feed = sub["feed"]
        if isinstance(show, PodcastError):
            pod.errors[feed] = str(show)
            title = sub.get("title") or feed
            p.notes.append(("warn", f"couldn't check the podcast {title} ({show}); its episodes are "
                                    "left as they are"))
            continue
        pod.shows[feed] = show
        for ep in _wanted(sub, show, shows.setdefault(feed, {}), played, dropped, now):
            wanted[ep.key] = ep
        listed = {ep.key for ep in show.episodes}
        for k in [k for k, d in dropped.items() if d.get("feed") == feed and k not in listed]:
            del dropped[k]   # (gone from the feed: it can't come back anyway)
    # A show taken off is forgotten: added again later, it starts afresh
    for feed in [feed for feed in shows if feed not in by_feed]:
        del shows[feed]
    for k in [k for k, d in dropped.items() if d.get("feed") not in by_feed]:
        del dropped[k]

    # Leaving the player: played, its show taken off, never started in
    # EXPIRE_DAYS, or (latest only) older than the newest N. A show whose feed
    # couldn't be read is otherwise left alone.
    for k, e in episodes.items():
        sub = by_feed.get(e.get("feed"))
        if k in played:
            pod.why[k] = "played"
        elif sub is None:
            pod.why[k] = "show removed"
        elif k in expired:
            pod.why[k] = f"not started in {EXPIRE_DAYS} days"
        elif sub.get("latest_only") and sub["feed"] in pod.shows and k not in wanted:
            pod.why[k] = "replaced by a newer one"
    pod.remove = list(pod.why)
    pod.add = [ep for k, ep in wanted.items() if k not in episodes or not _on_player(p, episodes[k])]
    if C.ipod and getattr(p, "ipod", None) is not None:
        # Episodes in the iPod's database that the record doesn't list (a sync
        # cut off between the two saves): taken off, and fetched again if wanted
        known = {e["path"].lower() for e in episodes.values() if e.get("path")}
        ours = set(by_feed) | {e.get("feed") for e in episodes.values()}
        pod.strays = [tr for tr in p.ipod.tracks()
                      if is_episode(tr) and tr.path.lower() not in known and tr.podcast_feed in ours]
        # Episodes belong only in the Podcasts menu: ones that were also put in
        # the music library (before 0.3.1) are taken out of it
        pod.in_library = [tr.path for tr in p.ipod.tracks()
                          if is_episode(tr) and tr.podcast_feed in ours and p.ipod.in_library(tr)]
    pod.add.sort(key=lambda ep: (ep.show.lower(), -ep.date))
    if pod.in_library:
        p.notes.append(("info", f"Podcasts: {len(pod.in_library)} episode(s) to take out of Songs, Artists "
                                "and Albums (they belong only under Podcasts)"))
    if pod.add or pod.remove or pod.strays:
        bits = []
        if pod.add:
            bits.append(f"{len(pod.add)} new episode(s) to download")
        if pod.remove or pod.strays:
            reasons = collections.Counter(pod.why.values())
            if pod.strays:
                reasons["left over from a sync that was cut off"] += len(pod.strays)
            bits.append(f"{len(pod.remove) + len(pod.strays)} to remove ("
                        + ", ".join(f"{n} {why}" for why, n in reasons.most_common()) + ")")
        p.notes.append(("info", "Podcasts: " + ", ".join(bits)))


def _wanted(sub, show, mine, played, dropped, now):
    """The show's episodes that belong on the player (those not there yet
    are downloaded). mine: what this player keeps about the show."""
    keep = max(int(sub.get("keep") or DEFAULT_KEEP), 1)
    if sub.get("latest_only"):
        mine.pop("since", None)   # (switched back, it starts afresh)
        return [ep for ep in show.episodes if ep.key not in played][:keep]
    fresh = [ep for ep in show.episodes if ep.key not in played and ep.key not in dropped]
    first = []
    if "since" not in mine:
        # New to this player: its newest few now, then every episode after them
        first = fresh[:keep]
        dates = [ep.date for ep in first if ep.date]
        mine["since"] = min(dates) if dates else now
    return first + [ep for ep in fresh if ep.date and ep.date >= mine["since"] and ep not in first]


def _on_player(p, e):
    path = e.get("path") or ""
    if C.ipod and getattr(p, "ipod", None) is not None:
        return p.ipod.get(path) is not None
    return bool(path) and os.path.exists(os.path.join(C.dest, *path.split("/")))


def preview(p):
    """What the preview screen shows about podcasts."""
    pod = getattr(p, "pod", None)
    if pod is None:
        return None
    eps = pod.state["episodes"]
    return {"add": [{"show": e.show, "title": e.title, "date": e.date, "size": e.size} for e in pod.add],
            "remove": [{"show": eps[k].get("show", ""), "title": eps[k].get("title", ""),
                        "played": k in pod.played, "why": pod.why.get(k, "")} for k in pod.remove],
            "errors": [{"feed": f, "error": m} for f, m in pod.errors.items()]}


# ------------------------------------------------------------------ changing the player

def apply(p):
    """Take off the episodes no longer wanted (on an iPod, from its database:
    the files go once it's saved) and record the played list everywhere."""
    pod = getattr(p, "pod", None)
    if pod is None:
        return
    state = pod.state
    state["played"] = pod.played
    try:
        save_played({**load_played(), **pod.played})
    except OSError as e:
        p.notes.append(("warn", f"couldn't save the played podcast list on this computer: {e}"))
    removed_paths = []
    for k in pod.remove:
        e = state["episodes"].get(k) or {}
        path = e.get("path")
        if path:
            if C.ipod and getattr(p, "ipod", None) is not None:
                tr = p.ipod.get(path)
                if tr is not None:
                    p.ipod.remove(tr)
                p.remove_files.append(path)
            else:
                try:
                    os.remove(os.path.join(C.dest, *path.split("/")))
                except FileNotFoundError:
                    pass
                except OSError as err:
                    p.notes.append(("warn", f"couldn't remove the episode {path}: {err}"))
                    continue
                removed_paths.append(path)
        state["episodes"].pop(k, None)
        pod.removed += 1
    for tr in pod.strays:
        p.remove_files.append(tr.path)
        p.ipod.remove(tr)
        pod.removed += 1
    for path in pod.in_library:   # (looked up again: some may have just been removed)
        tr = p.ipod.get(path)
        if tr is not None:
            p.ipod.take_out_of_library(tr)
    if removed_paths:
        from .engine import remove_empty_dirs
        remove_empty_dirs(removed_paths)
    if not C.ipod:
        save_state(state)


def _name(ep, ext, used):
    """Podcasts/<show>/<2026-11-08> - <episode>.mp3, safe for any player."""
    show = sanitize(ep.show.replace("/", "_"))[:60].rstrip(". ") or "Podcast"
    day = time.strftime("%Y-%m-%d", time.gmtime(ep.date)) if ep.date else "undated"
    title = sanitize(ep.title.replace("/", "_"))[:80].rstrip(". ") or "Episode"
    base, n = f"{FOLDER}/{show}/{day} - {title}", 2
    path = base + ext
    while path.lower() in used or os.path.exists(os.path.join(C.dest, *path.split("/"))):
        path, n = f"{base} ({n}){ext}", n + 1
    used.add(path.lower())
    return path


def _action(ext):
    """(ffmpeg action, or None to copy it as it is; the extension on the player)."""
    if ext == ".mp3":
        return None, ".mp3"
    if ext == ".m4a" and (C.ipod or C.prof.keep_lossy):
        return None, ".m4a"
    if ext == ".aac" and C.ipod:
        return "m4a-copy", ".m4a"   # (the same audio, in the container Apple's firmware plays)
    if ext == ".aac" and C.prof.keep_lossy:
        return None, ".aac"
    if ext in (".ogg", ".opus") and not C.ipod and C.prof.keep_lossy:
        return None, ext
    return "mp3-enc", ".mp3"


def _download(ep, dest, progress):
    req = urllib.request.Request(_web_address(ep.url), headers={"User-Agent": USER_AGENT})
    got = 0
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as out:
        total = int(r.headers.get("Content-Length") or 0) or ep.size
        while True:
            if STOP.is_set() or HANGUP.is_set():
                raise InterruptedError
            block = r.read(1 << 18)
            if not block:
                break
            out.write(block)
            got += len(block)
            progress(got, total)
    return got


def write(p, emit):
    """Download, convert if needed and put each new episode on the player,
    after the music. Each download is deleted from the computer as soon as
    the episode is on the player."""
    pod = getattr(p, "pod", None)
    if pod is None:
        return
    if pod.add:
        _write(p, pod, emit)
    if pod.written or pod.removed or pod.failed:
        bits = [f"{pod.written} new episode(s) on the player"] if pod.written else []
        if pod.removed:
            reasons = collections.Counter(pod.why.values())
            bits.append(f"{pod.removed} removed"
                        + (" (" + ", ".join(f"{n} {why}" for why, n in reasons.most_common()) + ")"
                           if reasons and sum(reasons.values()) == pod.removed else ""))
        if bits:
            p.notes.append(("done", "Podcasts: " + ", ".join(bits)))
    for shown, why in pod.failed:
        p.notes.append(("warn", f"podcast {shown}: {why}"))


def _write(p, pod, emit):
    work = os.path.join(paths.cache_dir(), "podcasts", str(os.getpid()))
    os.makedirs(work, exist_ok=True)
    state = pod.state
    used = {e["path"].lower() for e in state["episodes"].values() if e.get("path")}
    total = len(pod.add)
    reserve = C.prof.reserve_mb * 1024 * 1024
    emit({"event": "phase", "phase": "podcasts"})
    try:
        for n, ep in enumerate(pod.add, 1):
            if STOP.is_set() or HANGUP.is_set():
                break
            shown = f"{ep.show}: {ep.title}"

            def progress(got, size, n=n, shown=shown):
                emit({"event": "podcast", "n": n, "of": total, "episode": shown, "got": got, "size": size,
                      "written": pod.written})

            progress(0, ep.size)
            fd, raw = tempfile.mkstemp(suffix=ep.ext, dir=work)
            os.close(fd)
            out = None
            try:
                try:
                    _download(ep, raw, progress)
                except InterruptedError:
                    break
                except (PodcastError, *WEB_ERRORS) as e:
                    pod.failed.append((shown, f"couldn't download it ({getattr(e, 'reason', e)})"))
                    continue
                action, ext = _action(ep.ext)
                if action:
                    fd, out = tempfile.mkstemp(suffix=ext, dir=work)
                    os.close(fd)
                    args = media.audio_args(action, raw, out, quality=C.prof.quality)
                    # (-nostdin: ffmpeg must not read the app's "stop" meant for this sync)
                    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args], capture_output=True,
                                       text=True, stdin=subprocess.DEVNULL, check=False)
                    if r.returncode:
                        pod.failed.append((shown, "couldn't convert it: "
                                           + ((r.stderr or "").strip().splitlines() or ["ffmpeg failed"])[-1]))
                        continue
                    ready = out
                else:
                    ready = raw
                size = os.path.getsize(ready)
                if system.free_space(C.dest) - size < reserve:
                    pod.failed.append((shown, "not enough space left on the player"))
                    p.notes.append(("warn", "Podcasts stopped: the player is full (the space kept free is "
                                            "reached). Use the skip list or keep fewer episodes."))
                    break
                if C.ipod:
                    _to_ipod(p, ep, ready, ext, used)
                else:
                    path = _name(ep, ext, used)
                    final = os.path.join(C.dest, *path.split("/"))
                    os.makedirs(os.path.dirname(final), exist_ok=True)
                    part = os.path.join(os.path.dirname(final), ".part-" + os.path.basename(final))
                    shutil.copyfile(ready, part)
                    os.replace(part, final)
                    state["episodes"][ep.key] = _record(ep, path, size)
                    save_state(state)   # (each one, so a sync that's cut off still knows it)
                pod.written += 1
                pod.bytes += size
            except OSError as e:
                pod.failed.append((shown, f"couldn't write it to the player ({e.strerror or e})"))
            finally:
                for f in (raw, out):
                    if f:
                        try:
                            os.remove(f)
                        except OSError:
                            pass
    finally:
        shutil.rmtree(work, ignore_errors=True)
        try:
            os.rmdir(os.path.dirname(work))   # (only if no other sync is using it)
        except OSError:
            pass


def _record(ep, path, size):
    return {"feed": ep.feed, "show": ep.show, "title": ep.title, "date": ep.date, "path": path,
            "size": size, "added": int(time.time())}


def _to_ipod(p, ep, local, ext, used):
    """Copy an episode into iPod_Control/Music and add it to the iPod's
    database as a podcast (in memory; saved with the rest of the sync)."""
    from .ipodsync import new_path
    db = p.ipod
    path = new_path(used, db.musicdirs, ext)
    final = os.path.join(C.dest, *path.split("/"))
    os.makedirs(os.path.dirname(final), exist_ok=True)
    shutil.copyfile(local, final)
    meta = media.probe_meta(final)
    meta.update(title=ep.title, album=ep.show, albumartist=ep.author or ep.show,
                artist=ep.author or ep.show, genre="Podcast", track=0, tracks=0, disc=0, discs=0,
                compilation=False, gain=None)
    tr = db.add_podcast(path, meta, ep)
    p.pod.state["episodes"][ep.key] = _record(ep, tr.path, os.path.getsize(final))


def save_with_ipod_db(p):
    """An iPod: the record of its episodes is saved just before its database.
    If the sync is cut off between the two, the next sync sees which episodes
    the database is missing (fetched again) or has that the record doesn't
    (taken off), so the two always come back into line."""
    pod = getattr(p, "pod", None)
    if pod is None:
        return
    try:
        save_state(pod.state)
    except OSError as e:
        p.notes.append(("warn", f"couldn't save the podcast list on the iPod: {e}"))


# ------------------------------------------------------------------ subscriptions (in the profile)

def subscribe(prof, feed, title="", keep=None, image="", latest_only=None):
    """Add a show to a player's profile, or change it. keep: how many of its
    newest episodes (None: as it is, DEFAULT_KEEP for a new show);
    latest_only: only ever its newest `keep` (None: as it is, off for a new show)."""
    changes = {"title": title, "image": image}
    if keep is not None:
        changes["keep"] = max(int(keep), 1)
    if latest_only is not None:
        changes["latest_only"] = bool(latest_only)
    changes = {k: v for k, v in changes.items() if v not in ("", None)}
    for sub in prof.podcasts:
        if sub.get("feed") == feed:
            sub.update(changes)
            return prof
    prof.podcasts.append({"feed": feed, "title": feed, "keep": DEFAULT_KEEP, "image": "",
                          "latest_only": False, **changes})
    return prof


def describe(sub):
    """How a show is kept, in a few words (the podcasts list)."""
    keep = int(sub.get("keep") or DEFAULT_KEEP)
    if sub.get("latest_only"):
        return f"Only the latest {keep} unplayed"
    return f"New episodes until played (or {EXPIRE_DAYS} days if not started)"


def unsubscribe(prof, feed):
    """Take a show off a player: its episodes leave at the next sync."""
    prof.podcasts = [sub for sub in prof.podcasts if sub.get("feed") != feed]
    return prof
