# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""mixes.py: the Personal Mixes, made and kept in a stand-in Jellyfin."""

import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from musicsync import harmonie, mixes, sounds
from tests.harmonie_mock import Library, serve
from tests.test_sounds import vectors

NOW = 1796500000          # a Saturday, early December 2026
WEEK = 7 * 86400


@pytest.fixture(scope="module")
def snd(tmp_path_factory):
    vec, paths = vectors(1500)
    lib = Library(range(1, 1501), vec, paths)
    srv, url = serve(lib)
    s = sounds.open_sounds(str(tmp_path_factory.mktemp("s") / "s.sqlite"))
    s.refresh(harmonie.connect({"urls": [url], "api_key": ""}))
    yield s
    s.close()
    srv.shutdown()


def listening_for(tracks, heavy, light, rng_seed=3):
    """plays: lots in the heavy styles, a few in the light ones"""
    import random
    r = random.Random(rng_seed)
    out = {}
    for tid, t in tracks.items():
        st = mixes.top_style(t)
        if st in heavy and r.random() < 0.15:
            out[tid] = (r.randint(3, 30), r.random() < 0.1, NOW - r.randint(1, 200) * 86400)
        elif st in light and r.random() < 0.01:
            out[tid] = (1, False, NOW - 300 * 86400)
    return out


def test_one_mix_per_style_played_enough(snd):
    tracks, alike = snd.tracks(), snd.all_alike()
    styles = {}
    for t in tracks.values():
        styles[mixes.top_style(t)] = styles.get(mixes.top_style(t), 0) + 1
    common = [s for s, n in sorted(styles.items(), key=lambda kv: -kv[1]) if s][:4]
    heavy, light = common[:2], common[2:]
    lst = listening_for(tracks, heavy, light)
    made = mixes.make(tracks, alike, lst, NOW, seed="me")
    names = [n for n, _ in made]
    assert len(made) == 2, names
    for (name, ids), st in zip(made, heavy):
        assert name == f"Personal Mix: {mixes.style_name(st)}"
        assert 10 <= len(ids) <= mixes.SONGS and len(set(ids)) == len(ids)
        assert all(mixes.is_of(tracks[t], st) for t in ids)
        played = [t for t in ids if t in lst]
        assert 0.25 * len(ids) <= len(played) <= 0.6 * len(ids)   # familiar and new, both
        per_artist = {}
        for t in ids:
            per_artist[tracks[t]["artist"]] = per_artist.get(tracks[t]["artist"], 0) + 1
        assert max(per_artist.values()) <= mixes.MAX_PER_ARTIST


def test_same_all_week_new_next_week(snd):
    tracks, alike = snd.tracks(), snd.all_alike()
    heavy = [mixes.top_style(t) for t in tracks.values()][:1]
    lst = listening_for(tracks, heavy, [])
    a = mixes.make(tracks, alike, lst, NOW, seed="me")
    b = mixes.make(tracks, alike, lst, NOW + 3600, seed="me")
    c = mixes.make(tracks, alike, lst, NOW + WEEK, seed="me")
    assert a == b and a and a[0][1] != c[0][1]


def test_no_listening_no_mixes(snd):
    assert mixes.make(snd.tracks(), snd.all_alike(), {}, NOW) == []


# -- a stand-in Jellyfin --------------------------------------------------------

class Jelly:
    def __init__(self, tracks):
        self.audio = {f"j{tid}": {"Id": f"j{tid}", "Path": "/data/music/" + t["rel"], "UserData": {}}
                      for tid, t in tracks.items()}
        self.playlists = {}    # id -> {"Name", "items": [(entry, item)]}
        self.n = 0

    def serve(self):
        jelly = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj=None):
                body = json.dumps(obj).encode() if obj is not None else b""
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _q(self):
                u = urllib.parse.urlparse(self.path)
                return u.path, {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}

            def do_GET(self):
                path, q = self._q()
                if path == "/System/Info/Public":
                    return self._send(200, {"Version": "10.10"})
                if path == "/Users":
                    return self._send(200, [{"Name": "harry", "Id": "u1"}])
                if path == "/Items":
                    return self._send(200, {"Items": list(jelly.audio.values())})
                if path.startswith("/Playlists/") and path.endswith("/Items"):
                    pid = path.split("/")[2]
                    if pid not in jelly.playlists:
                        return self._send(404)
                    return self._send(200, {"Items": [{"Id": i, "PlaylistItemId": e}
                                                      for e, i in jelly.playlists[pid]["items"]]})
                self._send(404)

            def do_POST(self):
                path, q = self._q()
                if path == "/Playlists":
                    body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    jelly.n += 1
                    pid = f"p{jelly.n}"
                    jelly.playlists[pid] = {"Name": body["Name"], "items": []}
                    jelly._add(pid, body["Ids"])
                    return self._send(200, {"Id": pid})
                if path.startswith("/Playlists/") and path.endswith("/Items"):
                    jelly._add(path.split("/")[2], q["ids"].split(","))
                    return self._send(204)
                self._send(404)

            def do_DELETE(self):
                path, q = self._q()
                if path.startswith("/Playlists/") and path.endswith("/Items"):
                    gone = set(q["entryIds"].split(","))
                    pl = jelly.playlists[path.split("/")[2]]
                    pl["items"] = [(e, i) for e, i in pl["items"] if e not in gone]
                    return self._send(204)
                if path.startswith("/Items/"):
                    jelly.playlists.pop(path.split("/")[2], None)
                    return self._send(204)
                self._send(404)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv, f"http://127.0.0.1:{srv.server_address[1]}"

    def _add(self, pid, ids):
        for i in ids:
            self.n += 1
            self.playlists[pid]["items"].append((f"e{self.n}", i))


def test_kept_in_jellyfin_week_by_week(snd, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    tracks = snd.tracks()
    jelly = Jelly(tracks)
    styles = {}
    for t in tracks.values():
        styles[mixes.top_style(t)] = styles.get(mixes.top_style(t), 0) + 1
    common = [s for s, n in sorted(styles.items(), key=lambda kv: -kv[1]) if s][:3]
    for tid, (plays, fav, last) in listening_for(tracks, common, []).items():
        jelly.audio[f"j{tid}"]["UserData"] = {"PlayCount": plays, "IsFavorite": fav,
                                              "LastPlayedDate": time.strftime("%Y-%m-%dT%H:%M:%S.0000000Z",
                                                                              time.gmtime(last))}
    srv, url = jelly.serve()
    cfg = {"urls": [url], "user": "harry", "api_key": "k"}
    names = mixes.update(cfg, snd, NOW)
    assert len(names) == 3 and len(jelly.playlists) == 3
    first = {pl["Name"]: pid for pid, pl in jelly.playlists.items()}
    assert set(first) == set(names)
    assert all(len(pl["items"]) >= 10 for pl in jelly.playlists.values())
    assert mixes.update(cfg, snd, NOW + 3600) is None              # made this week already
    names2 = mixes.update(cfg, snd, NOW + WEEK)                     # next week: the same playlists, new songs
    assert {pl["Name"]: pid for pid, pl in jelly.playlists.items()} == first
    # a style no longer played: its mix goes
    for tid, t in tracks.items():
        if mixes.top_style(t) == common[2]:
            jelly.audio[f"j{tid}"]["UserData"] = {}
    names3 = mixes.update(cfg, snd, NOW + 2 * WEEK)
    assert len(names3) == 2 and len(jelly.playlists) == 2
    srv.shutdown()
