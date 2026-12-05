# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Talking to Jellyfin: finding the server (local address first, then the
remote one), playlists and favourites, and play counts both ways."""

import datetime
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .names import natural_key

CLIENT = "Music Sync"
FAVOURITES_NAME = "Favourites"


class JellyfinError(RuntimeError):
    pass


def _auth(cfg):
    return (f'MediaBrowser Client="{CLIENT}", Device="{CLIENT}", '
            f'DeviceId="music-sync", Version="1", Token="{cfg["api_key"]}"')


def _url(base, path, params=None):
    url = base.rstrip("/") + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return url


def connect(cfg, timeout=4):
    """Pick the address that answers: the local one first (quick when at
    home), then the remote one. Returns the connection with "url" set, or
    raises JellyfinError saying what was tried."""
    tried = []
    for base in cfg.get("urls") or ([cfg["url"]] if cfg.get("url") else []):
        req = urllib.request.Request(_url(base, "/System/Info/Public"),
                                     headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                json.load(r)
            return dict(cfg, url=base)
        except (OSError, ValueError) as e:
            reason = getattr(e, "reason", None) or e
            tried.append(f"{base} ({reason})")
    raise JellyfinError("couldn't reach Jellyfin at " + " or ".join(tried) if tried
                        else "no Jellyfin address is set")


def get(cfg, path, **params):
    req = urllib.request.Request(_url(cfg["url"], path, params),
                                 headers={"Authorization": _auth(cfg), "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def send(cfg, method, path, legacy, **params):
    """POST/DELETE; legacy is an older server's address for the same thing."""
    for p in (path, legacy):
        req = urllib.request.Request(_url(cfg["url"], p, params), data=b"" if method == "POST" else None,
                                     method=method, headers={"Authorization": _auth(cfg)})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                r.read()
            return
        except urllib.error.HTTPError as e:
            if e.code != 404 or p == legacy:
                raise


def user_id(cfg):
    try:
        users = get(cfg, "/Users")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise JellyfinError("Jellyfin rejected the API key") from None
        raise
    user = next((u for u in users if u.get("Name", "").lower() == cfg["user"].lower()), None)
    if not user:
        names = ", ".join(u.get("Name", "?") for u in users)
        raise JellyfinError(f"no Jellyfin user called '{cfg['user']}' (found: {names})")
    return user["Id"]


def items(cfg, uid, **query):
    try:
        return get(cfg, "/Items", userId=uid, **query).get("Items", [])
    except urllib.error.HTTPError:
        return get(cfg, f"/Users/{uid}/Items", **query).get("Items", [])   # older Jellyfin


def count(cfg, uid, **query):
    """How many items match, without fetching them."""
    try:
        return int(get(cfg, "/Items", userId=uid, Limit=0, **query).get("TotalRecordCount", 0))
    except urllib.error.HTTPError:
        return int(get(cfg, f"/Users/{uid}/Items", Limit=0, **query).get("TotalRecordCount", 0))


def _tracks(found):
    """Jellyfin items -> [(server path, title, artist, seconds)]."""
    tracks = []
    for it in found:
        if not it.get("Path"):
            continue
        artist = it.get("AlbumArtist") or next(iter(it.get("Artists") or []), "")
        secs = int(it.get("RunTimeTicks") or 0) // 10_000_000
        tracks.append((it["Path"], it.get("Name", ""), artist, secs))
    return tracks


def playlists(cfg, uid, favourites=True, others=True):
    """[(playlist name, [(server path, title, artist, seconds), ...]), ...]:
    Favourites (favourited tracks, in album order) first if asked for, then
    Jellyfin's own playlists if asked for."""
    out = []
    if favourites:
        fav = _tracks(items(cfg, uid, IncludeItemTypes="Audio", Recursive="true", Filters="IsFavorite",
                            Fields="Path", SortBy="AlbumArtist,Album,ParentIndexNumber,IndexNumber,SortName"))
        if fav:
            out.append((FAVOURITES_NAME, fav))
    if others:
        for pl in sorted(items(cfg, uid, IncludeItemTypes="Playlist", Recursive="true"),
                         key=lambda p: natural_key(p.get("Name", ""))):
            tracks = _tracks(get(cfg, f"/Playlists/{pl['Id']}/Items", userId=uid,
                                 Fields="Path").get("Items", []))
            out.append((pl.get("Name", "Playlist"), tracks))
    return out


def map_path(server_path, lookup):
    """Match a path as Jellyfin sees it (e.g. /media/music/Artist/Album/x.flac)
    to a library path, whatever folder Jellyfin's library is mounted at."""
    parts = server_path.replace("\\", "/").split("/")
    for i in range(len(parts)):
        hit = lookup.get("/".join(parts[i:]))
        if hit:
            return hit
    return None


def playlist_title(name, user):
    """Drop the "<user>'s Mix · " Jellyfin puts at the start of mix playlists,
    and any separator (· • - – — : |) left at the front of a name."""
    prefix = re.compile(rf"^\s*{re.escape(user)}['’]s\s+mix\b", re.IGNORECASE)
    name = prefix.sub("", name)
    name = re.sub(r"^[\s·•∙‧⋅\-–—:|]+", "", name)
    return name.strip() or "Mix"


def _time(text):
    """Jellyfin's "2026-11-06T21:00:00.0000000Z" -> seconds."""
    if not text:
        return 0
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", text)
    if not m:
        return 0
    dt = datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")
    return int(dt.replace(tzinfo=datetime.timezone.utc).timestamp())


def library(cfg, uid, rels):
    """{library path: (Jellyfin id, plays, favourite, last played, loudness
    correction in dB or None)} for the given library paths. The correction
    is from Jellyfin's Audio Normalization task (or the file's ReplayGain
    tag), to a -18 LUFS reference like ReplayGain's."""
    lookup = {rel: rel for rel in rels}
    out = {}
    for it in items(cfg, uid, IncludeItemTypes="Audio", Recursive="true", Fields="Path",
                    EnableUserData="true", EnableImages="false"):
        rel = map_path(it.get("Path") or "", lookup)
        if rel:
            ud = it.get("UserData") or {}
            gain = it.get("NormalizationGain")
            out[rel] = (it["Id"], int(ud.get("PlayCount") or 0), bool(ud.get("IsFavorite")),
                        _time(ud.get("LastPlayedDate")), float(gain) if isinstance(gain, (int, float)) else None)
    return out


def add_play(cfg, uid, item, when):
    date = datetime.datetime.fromtimestamp(when, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    send(cfg, "POST", f"/UserPlayedItems/{item}", f"/Users/{uid}/PlayedItems/{item}",
         userId=uid, datePlayed=date)


def set_favourite(cfg, uid, item, fav):
    send(cfg, "POST" if fav else "DELETE", f"/UserFavoriteItems/{item}",
         f"/Users/{uid}/FavoriteItems/{item}", userId=uid)


def _json(cfg, method, path, body=None, **params):
    """A request with a JSON body, and its JSON answer if it has one"""
    data = json.dumps(body).encode("utf-8") if body is not None else (b"" if method == "POST" else None)
    headers = {"Authorization": _auth(cfg), "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(_url(cfg["url"], path, params), data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else None


def create_playlist(cfg, uid, name, ids):
    """A new playlist of the user's, of audio, holding ids; its id"""
    made = _json(cfg, "POST", "/Playlists", {"Name": name, "Ids": list(ids), "UserId": uid, "MediaType": "Audio"})
    return made["Id"]


def playlist_exists(cfg, uid, pid):
    try:
        get(cfg, f"/Playlists/{pid}/Items", userId=uid, Limit=0)
        return True
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            return False
        raise


def set_playlist_items(cfg, uid, pid, ids):
    """The playlist to hold exactly ids, in their order"""
    entries = [it["PlaylistItemId"] for it in
               get(cfg, f"/Playlists/{pid}/Items", userId=uid).get("Items", []) if it.get("PlaylistItemId")]
    for i in range(0, len(entries), 100):
        _json(cfg, "DELETE", f"/Playlists/{pid}/Items", entryIds=",".join(entries[i:i + 100]))
    for i in range(0, len(ids), 100):
        _json(cfg, "POST", f"/Playlists/{pid}/Items", ids=",".join(ids[i:i + 100]), userId=uid)


def delete_item(cfg, item):
    try:
        _json(cfg, "DELETE", f"/Items/{item}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise


def test(cfg):
    """For the settings page: (ok, message)."""
    try:
        c = connect(cfg)
        uid = user_id(c)
        n = len(items(c, uid, IncludeItemTypes="Playlist", Recursive="true"))
        return True, f"Connected to {c['url']} as {cfg['user']} · {n} playlist(s)"
    except (OSError, ValueError, JellyfinError, KeyError) as e:
        return False, str(e)
