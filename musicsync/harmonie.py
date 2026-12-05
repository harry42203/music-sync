# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Talking to a harmonie server (https://github.com/mxschll/harmonie), which
analyses the music library's sound: for each track, its Discogs styles,
tempo and danceability, and which tracks sound alike. Like Jellyfin, the
local address is tried first, then the remote one.

harmonie's API (its API.md):
  GET  /health                      public, {"status": "ok"}
  GET  /api/v1/tracks               paginated (limit up to 1000, offset)
  GET  /api/v1/tracks/{id}/similar  up to 500 matches, cosine scores
  POST /api/v1/scan                 starts a scan of new music, if idle
An API key, if harmonie has one, goes in the X-API-Key header."""

import json
import urllib.error
import urllib.parse
import urllib.request

PAGE = 1000          # the most /tracks gives at once
MAX_SIMILAR = 500    # the most /similar gives


class HarmonieError(RuntimeError):
    pass


def _url(base, path, params=None):
    url = base.rstrip("/") + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return url


def _request(cfg, method, path, params=None, timeout=30):
    headers = {"Accept": "application/json"}
    if cfg.get("api_key"):
        headers["X-API-Key"] = cfg["api_key"]
    req = urllib.request.Request(_url(cfg["url"], path, params), method=method, headers=headers,
                                 data=b"" if method == "POST" else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise HarmonieError("harmonie rejected the API key") from None
        raise


def connect(cfg, timeout=4):
    """Pick the address that answers: the local one first, then the remote
    one. Returns the connection with "url" set, or raises HarmonieError
    saying what was tried. The key is checked too, so a wrong one is found
    here and not halfway through."""
    tried = []
    for base in cfg.get("urls") or []:
        try:
            with urllib.request.urlopen(_url(base, "/health"), timeout=timeout) as r:
                ok = json.load(r).get("status") == "ok"
        except (OSError, ValueError) as e:
            tried.append(f"{base} ({getattr(e, 'reason', None) or e})")
            continue
        if not ok:
            tried.append(f"{base} (not harmonie)")
            continue
        c = dict(cfg, url=base)
        _request(c, "GET", "/api/v1/status", timeout=timeout)
        return c
    raise HarmonieError("couldn't reach harmonie at " + " or ".join(tried) if tried
                        else "no harmonie address is set")


def tracks(cfg):
    """Every track harmonie has analysed: [{"id", "relative_path", "artist",
    "album", "title", "bpm", "danceability", "styles": [(style, p)]}], the
    styles most likely first."""
    out, offset = [], 0
    while True:
        page = _request(cfg, "GET", "/api/v1/tracks", {"limit": PAGE, "offset": offset, "order_by": "id"})
        items = page.get("items") or []
        for it in items:
            styles = sorted(((s.get("style") or "", float(s.get("probability") or 0))
                             for s in it.get("styles") or [] if s.get("style")),
                            key=lambda s: -s[1])
            out.append({"id": int(it["id"]),
                        "relative_path": it.get("relative_path") or it.get("path") or "",
                        "artist": it.get("artist") or "", "album": it.get("album") or "",
                        "title": it.get("title") or "",
                        "bpm": float(it.get("bpm") or 0),
                        "danceability": float(it.get("danceability") or 0),
                        "styles": styles})
        offset += len(items)
        if not items or offset >= int(page.get("total") or 0):
            return out


def similar(cfg, track_id, limit):
    """[(track id, cosine score)] for the tracks sounding most like this one,
    the most alike first, itself left out."""
    found = _request(cfg, "GET", f"/api/v1/tracks/{int(track_id)}/similar",
                     {"limit": max(1, min(int(limit), MAX_SIMILAR))})
    return [(int(m["track_id"]), float(m["score"])) for m in found.get("matches") or []
            if int(m["track_id"]) != int(track_id)]


def start_scan(cfg):
    """Ask harmonie to analyse music added since its last scan. It returns at
    once (harmonie scans in the background, and does nothing if a scan is
    running). Returns the scan's state, e.g. "scanning"."""
    return (_request(cfg, "POST", "/api/v1/scan", timeout=10) or {}).get("state", "")


def scan_state(cfg):
    """("idle" | "scanning" | "error", the last error or "")"""
    s = _request(cfg, "GET", "/api/v1/scan", timeout=10) or {}
    return s.get("state", ""), s.get("last_error") or ""


def test(cfg):
    """For the settings page: (ok, message)."""
    try:
        c = connect(cfg)
        status = _request(c, "GET", "/api/v1/status")
        n = int(status.get("tracks") or 0)
        return True, f"Connected to harmonie at {c['url']}: {n:,} tracks analysed."
    except (HarmonieError, OSError, ValueError) as e:
        return False, str(getattr(e, "reason", None) or e)
