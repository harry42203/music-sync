# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""A stand-in harmonie server for the tests: the parts of harmonie's API
Music Sync uses (/health, /api/v1/status, /tracks, /tracks/{id}/similar,
/scan), answered from embeddings held in memory, with the cosine scores
harmonie gives. Tracks can be added and removed between requests, as
harmonie's scans do."""

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

STYLES = ["Rock---Shoegaze", "Rock---Dream Pop", "Rock---Post-Punk", "Rock---Indie Rock",
          "Electronic---Synth-pop", "Electronic---Techno", "Hip Hop---Boom Bap",
          "Folk, World, & Country---Folk", "Jazz---Cool Jazz", "Rock---Metalcore"]


class Library:
    def __init__(self, ids, vectors, paths, key=""):
        v = np.asarray(vectors, dtype=np.float32)
        self.vec = {int(i): v[n] / (np.linalg.norm(v[n]) or 1) for n, i in enumerate(ids)}
        self.path = dict(zip((int(i) for i in ids), paths))
        self.key = key
        self.scans = 0
        self.requests = 0
        rng = np.random.default_rng(7)
        self.axes = rng.standard_normal((len(STYLES), v.shape[1])).astype(np.float32)

    def styles(self, tid):
        """made-up but steady: the styles whose axis the track leans on most"""
        s = self.axes @ self.vec[tid]
        p = np.exp(s * 3) / np.exp(s * 3).sum()
        order = np.argsort(-p)[:3]
        return [{"style": STYLES[i], "probability": float(p[i])} for i in order]

    def item(self, tid):
        rel = self.path[tid]
        artist, album, title = (rel.split("/") + ["", "", ""])[:3]
        return {"id": tid, "path": "/music/" + rel, "relative_path": rel, "artist": artist,
                "album": album, "title": title, "bpm": 100 + tid % 60, "danceability": (tid % 100) / 100,
                "styles": self.styles(tid)}

    def similar(self, tid, limit):
        ids = sorted(self.vec)
        m = np.stack([self.vec[i] for i in ids])
        s = m @ self.vec[tid]
        order = np.argsort(-s, kind="stable")
        out = [(ids[j], float(s[j])) for j in order if ids[j] != tid][:limit]
        return out


def serve(lib):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _auth(self):
            if lib.key and self.headers.get("X-API-Key") != lib.key:
                self._send(401, {"error": "unauthorized"})
                return False
            return True

        def do_GET(self):
            lib.requests += 1
            u = urllib.parse.urlparse(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            parts = u.path.strip("/").split("/")
            if u.path == "/health":
                return self._send(200, {"status": "ok"})
            if not self._auth():
                return
            if u.path == "/api/v1/status":
                return self._send(200, {"tracks": len(lib.vec)})
            if u.path == "/api/v1/scan":
                return self._send(200, {"state": "idle", "last_error": None})
            if u.path == "/api/v1/tracks":
                ids = sorted(lib.vec)
                off, lim = int(q.get("offset", 0)), min(int(q.get("limit", 100)), 1000)
                return self._send(200, {"items": [lib.item(i) for i in ids[off:off + lim]],
                                        "total": len(ids), "limit": lim, "offset": off})
            if len(parts) == 5 and parts[:3] == ["api", "v1", "tracks"] and parts[4] == "similar":
                tid = int(parts[3])
                if tid not in lib.vec:
                    return self._send(404, {"error": "no such track"})
                lim = max(1, min(int(q.get("limit", 10)), 500))
                return self._send(200, {"query_id": tid, "matches": [
                    {"track_id": o, "score": s, "path": "/music/" + lib.path[o]} for o, s in lib.similar(tid, lim)]})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.path.startswith("/api/v1/scan"):
                if not self._auth():
                    return
                lib.scans += 1
                return self._send(200, {"state": "scanning"})
            self._send(404, {"error": "not found"})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"
