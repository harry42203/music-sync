# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""harmonie.py and sounds.py against the stand-in server: the copy's alike
lists must be exactly what the embeddings give, after a first refresh,
after tracks are added, and after tracks are removed."""

import os
import sqlite3
import threading

import numpy as np
import pytest

from musicsync import harmonie, sounds
from tests.harmonie_mock import Library, serve

REAL_DB = os.environ.get("HARMONIE_DB", "/mnt/user-data/uploads/Downloads/harmonie.db")


def vectors(n, seed=1):
    """Real embeddings (the user's harmonie.db) if there, else made up: a
    few clusters, as music's are"""
    if os.path.exists(REAL_DB):
        db = sqlite3.connect(f"file:{REAL_DB}?mode=ro", uri=True)
        rows = db.execute("SELECT embedding, relative_path FROM tracks ORDER BY id LIMIT ?", (n,)).fetchall()
        return [np.frombuffer(e, dtype=np.float32) for e, _ in rows], [p for _, p in rows]
    rng = np.random.default_rng(seed)
    centres = rng.standard_normal((12, 64))
    v = [centres[i % 12] + rng.standard_normal(64) * 0.6 for i in range(n)]
    return v, [f"Artist {i % 40}/Album {i % 90}/{i:05d} Song.flac" for i in range(n)]


def truth(lib, tid, k):
    return [o for o, _ in lib.similar(tid, k)]


@pytest.fixture()
def setup(tmp_path):
    vec, paths = vectors(1500)
    lib = Library(range(1, 1201), vec[:1200], paths[:1200], key="secret")
    srv, url = serve(lib)
    cfg = harmonie.connect({"urls": ["http://127.0.0.1:1", url], "api_key": "secret"})
    s = sounds.open_sounds(str(tmp_path / "s.sqlite"))
    yield lib, cfg, s, vec, paths
    s.close()
    srv.shutdown()


def check_all(lib, s, k=sounds.KEEP):
    bad = 0
    for tid in sorted(lib.vec):
        got = [o for o, _ in s.alike(tid)][:k]
        want = truth(lib, tid, k)
        # equal scores can come in either order: compare as sets, but the
        # first few in order
        if set(got) != set(want) or got[:5] != want[:5]:
            bad += 1
    return bad


def test_connect_tries_local_then_remote(setup):
    lib, cfg, *_ = setup
    assert cfg["url"].startswith("http://127.0.0.1:") and not cfg["url"].endswith(":1")


def test_wrong_key_is_said_plainly(setup):
    lib, cfg, *_ = setup
    with pytest.raises(harmonie.HarmonieError, match="API key"):
        harmonie.connect(dict(cfg, api_key="wrong"))


def test_first_refresh_is_exact(setup):
    lib, cfg, s, *_ = setup
    n, waiting = s.refresh(cfg)
    assert (n, waiting) == (1200, 0)
    assert check_all(lib, s) == 0
    t = s.tracks()[5]
    assert t["styles"] and t["styles"][0][1] >= t["styles"][-1][1]


def test_added_tracks_join_older_lists(setup):
    lib, cfg, s, vec, paths = setup
    s.refresh(cfg)
    for i in range(1201, 1501):   # harmonie analysed 300 more
        lib.vec[i] = np.asarray(vec[i - 1], np.float32) / np.linalg.norm(vec[i - 1])
        lib.path[i] = paths[i - 1]
    # given a little time, the new tracks' own lists come first
    s.refresh(cfg, seconds=0)
    assert s.missing() == 1500
    n, waiting = s.refresh(cfg)
    assert (n, waiting) == (1500, 0)
    assert check_all(lib, s) == 0


def test_removed_tracks_leave_every_list(setup):
    lib, cfg, s, *_ = setup
    s.refresh(cfg)
    for i in range(1, 400):
        del lib.vec[i], lib.path[i]
    s.refresh(cfg)
    gone = set(range(1, 400))
    assert not gone & set(s.tracks())
    assert all(not gone & {o for o, _ in s.alike(t)} for t in lib.vec)
    assert check_all(lib, s) == 0


def test_time_limit_leaves_the_rest_for_next_time(setup):
    lib, cfg, s, *_ = setup
    n, waiting = s.refresh(cfg, seconds=0)
    assert n == 1200 and waiting == 1200
    s.refresh(cfg)
    assert s.missing() == 0 and check_all(lib, s) == 0


def test_scan_is_asked_for(setup):
    lib, cfg, *_ = setup
    assert harmonie.start_scan(cfg) == "scanning" and lib.scans == 1
    assert harmonie.test(cfg)[0]


def test_new_tracks_lists_come_before_older_ones(setup):
    lib, cfg, s, vec, paths = setup
    s.refresh(cfg)
    for i in range(1201, 1211):
        lib.vec[i] = np.asarray(vec[i - 1], np.float32) / np.linalg.norm(vec[i - 1])
        lib.path[i] = paths[i - 1]
    done = []
    s.refresh(cfg, progress=lambda n, total: done.append(n))
    order = [tid for (tid,) in s.db.execute("SELECT id FROM tracks ORDER BY fetched")]
    assert set(order[-10:]) != set(range(1201, 1211))   # (not last)
    first = [tid for (tid,) in s.db.execute("SELECT id FROM tracks WHERE id>1200")]
    assert len(first) == 10 and all(s.alike(t) for t in first)
