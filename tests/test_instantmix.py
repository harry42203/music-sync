# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""instantmix.py: the file for an iPod, read back section by section."""

import struct
import types
import zlib

import pytest

from musicsync import harmonie, instantmix, sounds
from tests.harmonie_mock import Library, serve
from tests.test_sounds import vectors


def read(data):
    """An independent reading of the layout in instantmix.py's comment"""
    h = struct.unpack_from("<16I", data)
    magic, version, hsize, n, k, t_off, i_off, r_off, p_off, p_size, made, crc, s_off, st_off, st_size, st_n = h
    assert (magic, version, hsize) == (0x4D495752, 2, 64)
    assert zlib.crc32(data[hsize:]) == crc
    assert st_off + st_size == len(data)
    styles = data[st_off:st_off + st_size].split(b"\0")[:-1]
    assert len(styles) == st_n
    songs = []
    for t in range(n):
        path_off, title, artist, zero = struct.unpack_from("<IIHH", data, t_off + 12 * t)
        end = data.index(b"\0", p_off + path_off)
        path = data[p_off + path_off:end].decode()
        rows = []
        for j in range(k):
            o, score = struct.unpack_from("<HH", data, r_off + 4 * (t * k + j))
            if o == 0xFFFF:
                break
            rows.append((o, score))
        s = struct.unpack_from("<HHHBBBBH", data, s_off + 12 * t)
        songs.append({"path": path, "artist": artist, "title": title, "alike": rows,
                      "styles": [styles[x].decode() for x in s[:3] if x != 0xFFFF],
                      "p": s[3:6], "dance": s[6], "bpm": s[7] / 10})
    index = [struct.unpack_from("<II", data, i_off + 8 * t) for t in range(n)]
    assert index == sorted(index)
    for hsh, t in index:
        assert instantmix.path_hash(songs[t]["path"]) == hsh
    return songs, k


@pytest.fixture()
def built(tmp_path):
    vec, paths = vectors(800)
    lib = Library(range(1, 801), vec, paths)
    srv, url = serve(lib)
    cfg = harmonie.connect({"urls": [url], "api_key": ""})
    snd = sounds.open_sounds(str(tmp_path / "s.sqlite"))
    snd.refresh(cfg)
    # on the iPod: every other track, as MP3s under iPod_Control
    on_ipod = {}
    for i in range(1, 801, 2):
        rel = lib.path[i]
        on_ipod[rel] = types.SimpleNamespace(path=f"iPod_Control/Music/F{i % 50:02d}/T{i:05d}.mp3",
                                             artist=rel.split("/")[0], title=rel.rsplit("/", 1)[-1])
    songs, alike = instantmix.songs_for(on_ipod, snd)
    data = instantmix.build(songs, alike, made=1000)
    yield lib, snd, on_ipod, songs, data
    snd.close()
    srv.shutdown()


def test_every_song_on_the_ipod_is_in_it(built):
    lib, snd, on_ipod, songs, data = built
    got, k = read(data)
    assert k == instantmix.ALIKE_PER_SONG
    assert {s["path"] for s in got} == {"/" + t.path for t in on_ipod.values()}


def test_lists_hold_only_its_songs_most_alike_first(built):
    lib, snd, on_ipod, songs, data = built
    got, k = read(data)
    by_path = {s["path"]: n for n, s in enumerate(got)}
    rel_of = {"/" + t.path: rel for rel, t in on_ipod.items()}
    tid_of = {p: i for i, p in lib.path.items()}
    for n, s in enumerate(got[:100]):
        scores = [sc for _, sc in s["alike"]]
        assert scores == sorted(scores, reverse=True)
        assert n not in [o for o, _ in s["alike"]]
        want = [o for o, _ in lib.similar(tid_of[rel_of[s["path"]]], 800)
                if lib.path[o] in on_ipod][:k]
        assert [rel_of[got[o]["path"]] for o, _ in s["alike"]][:10] == [lib.path[o] for o in want][:10]


def test_styles_tempo_and_danceability_come_through(built):
    lib, snd, on_ipod, songs, data = built
    got, _ = read(data)
    tid_of = {p: i for i, p in lib.path.items()}
    rel_of = {"/" + t.path: rel for rel, t in on_ipod.items()}
    for s in got[:50]:
        item = lib.item(tid_of[rel_of[s["path"]]])
        assert s["styles"] == [x["style"] for x in item["styles"]]
        assert abs(s["dance"] / 255 - item["danceability"]) < 0.01
        assert s["bpm"] == item["bpm"]


def test_made_again_unchanged_is_known(built):
    lib, snd, on_ipod, songs, data = built
    again = instantmix.build(*instantmix.songs_for(on_ipod, snd), made=2000)
    assert again != data and instantmix.same_but_time(again, data)
    assert not instantmix.same_but_time(again[:-1] + b"x", data)


def test_a_song_harmonie_hasnt_got_is_left_out(built):
    lib, snd, on_ipod, songs, data = built
    extra = dict(on_ipod)
    extra["Somebody/Else/new.flac"] = types.SimpleNamespace(path="iPod_Control/Music/F01/NEW.mp3",
                                                           artist="Somebody", title="new")
    s2, _ = instantmix.songs_for(extra, snd)
    assert len(s2) == len(songs)


def test_a_sync_writes_it_and_survives_no_harmonie(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    vec, paths = vectors(300)
    lib = Library(range(1, 301), vec, paths)
    srv, url = serve(lib)
    from musicsync.context import C
    ipod = tmp_path / "ipod"
    (ipod / ".rockbox").mkdir(parents=True)
    monkeypatch.setattr(C, "rockwheel", "2.2.1", raising=False)
    monkeypatch.setattr(C, "dest", str(ipod), raising=False)
    on_ipod = {lib.path[i]: types.SimpleNamespace(path=f"iPod_Control/Music/F00/T{i}.mp3", artist="a", title=f"t{i}")
               for i in range(1, 301)}
    p = types.SimpleNamespace(notes=[], stage="")
    p.harmonie = instantmix.start({"urls": [url], "api_key": ""})
    instantmix.write(p, on_ipod)
    got, _ = read((ipod / ".rockbox" / "instant_mix.dat").read_bytes())
    assert len(got) == 300 and p.mix_songs == 300 and not p.notes
    assert lib.scans == 1
    before = (ipod / ".rockbox" / "instant_mix.dat").stat().st_mtime_ns
    # harmonie gone: the note says so, and the file from what's known stays
    srv.shutdown()
    srv.server_close()
    p2 = types.SimpleNamespace(notes=[], stage="")
    p2.harmonie = instantmix.start({"urls": [url], "api_key": ""})
    instantmix.write(p2, on_ipod)
    assert p2.notes and "couldn't reach harmonie" in p2.notes[0][1]
    assert (ipod / ".rockbox" / "instant_mix.dat").stat().st_mtime_ns == before   # unchanged: not rewritten
