# SPDX-FileCopyrightText: 2026 Ballycon
# SPDX-License-Identifier: GPL-3.0-or-later
"""Personal Mixes, as Spotify's Daily Mixes: one for each style of music you
play most, made from harmonie's analysis (sounds.py) and your listening in
Jellyfin (where your iPods' plays go too), and kept in Jellyfin as playlists,
so Finamp and every player synced with Jellyfin's playlists get them.

A style's mix is music you play in it, and more like it you play less or
haven't played: songs that sound like the ones you play and are in the same
style. They're made again once a week (a new set each Monday), at the first
sync of the week; between, they stay as they are.

How many: one per style that's at least SHARE of your listening, up to
MAX_MIXES. Your listening: each play counts less the longer ago it was (half
after HALF_LIFE days), and a favourite counts as FAVOURITE plays."""

import datetime
import json
import math
import os
import random

from . import jellyfin as jf, paths, system

NAME = "Personal Mix"         # each named "Personal Mix: Shoegaze"
MAX_MIXES = 6
SHARE = 0.06                  # of your listening, for a style to have a mix
SONGS = 50
FAMILIAR = 0.4                # of a mix, music you play in its style
MAX_PER_ARTIST = 3
HALF_LIFE = 120               # days
FAVOURITE = 4                 # plays
STYLE_MIN = 0.15              # a track is of a style at this likelihood or more
STATE = "personal-mixes.json"


def style_name(style):
    """Discogs' "Rock---Shoegaze" -> "Shoegaze" """
    return style.split("---")[-1].strip()


def week_of(when):
    y, w, _ = datetime.date.fromtimestamp(when).isocalendar()
    return f"{y}-W{w:02d}"


def weights(listening, now):
    """{id: how much it's listened to}: listening is {id: (plays, favourite,
    last played)}"""
    out = {}
    for tid, (plays, fav, last) in listening.items():
        if not plays and not fav:
            continue
        age = max(0.0, (now - last) / 86400) if last else HALF_LIFE * 2
        w = plays * 0.5 ** (age / HALF_LIFE) + (FAVOURITE if fav else 0)
        if w > 0:
            out[tid] = w
    return out


def top_style(t):
    s = t["styles"]
    return s[0][0] if s and s[0][1] >= STYLE_MIN else None


def is_of(t, style):
    return any(name == style and p >= STYLE_MIN for name, p in t["styles"][:3])


def make(tracks, alike, listening, now, seed=""):
    """[(name, [ids])]: tracks and alike as sounds.Sounds gives them,
    listening as weights() takes it. The same week and listening give the
    same mixes."""
    w = weights({t: v for t, v in listening.items() if t in tracks}, now)
    total = sum(w.values())
    if not total:
        return []
    by_style = {}
    for tid, x in w.items():
        st = top_style(tracks[tid])
        if st:
            by_style[st] = by_style.get(st, 0) + x
    chosen = [st for st, x in sorted(by_style.items(), key=lambda kv: -kv[1])
              if x / total >= SHARE][:MAX_MIXES]
    rng = random.Random(f"{week_of(now)}/{seed}")
    out, names = [], set()
    for st in chosen:
        ids = _one(st, tracks, alike, w, rng)
        if len(ids) < 10:
            continue
        name = _name(st, ids, tracks, names)
        names.add(name)
        out.append((name, ids))
    return out


def _one(style, tracks, alike, w, rng):
    played = sorted((t for t in w if is_of(tracks[t], style)), key=lambda t: -w[t])
    seeds = played[:20]
    # what sounds like the seeds, in the style, scored by how alike and how
    # much the seed is played
    score = {}
    for s in seeds:
        for o, sim in alike.get(s, [])[:60]:
            if o in tracks and is_of(tracks[o], style) and o not in w:
                score[o] = score.get(o, 0) + sim * math.sqrt(w[s])
    fresh = sorted(score, key=lambda o: -score[o])
    n_familiar = round(SONGS * FAMILIAR)
    # a weighted draw, so the most played come often but not always
    familiar = _draw(played, [w[t] for t in played], n_familiar, rng)
    new = _draw(fresh[:SONGS * 3], [score[o] for o in fresh[:SONGS * 3]], SONGS - len(familiar), rng)
    picked, per_artist, titles = [], {}, set()
    for t in _interleave(familiar, new, rng):
        tr = tracks[t]
        a = (tr["artist"] or "").casefold()
        key = (a, (tr["title"] or "").casefold())
        if per_artist.get(a, 0) >= MAX_PER_ARTIST or key in titles:
            continue
        per_artist[a] = per_artist.get(a, 0) + 1
        titles.add(key)
        picked.append(t)
    return picked[:SONGS]


def _draw(items, ws, n, rng):
    """n of items, without repeats, the heavier likelier first (a weighted
    draw: each gets a key random ** (1 / weight), the largest kept)"""
    keyed = sorted(zip(items, ws), key=lambda iw: -(rng.random() ** (1 / max(iw[1], 1e-9))))
    return [i for i, _ in keyed[:n]]


def _interleave(a, b, rng):
    """the two mixed through each other, so the familiar is spread out"""
    out, a, b = [], list(a), list(b)
    while a or b:
        take_a = a and (not b or rng.random() < len(a) / (len(a) + len(b)))
        out.append(a.pop(0) if take_a else b.pop(0))
    return out


def _name(style, ids, tracks, taken):
    """"Personal Mix: Shoegaze": by its style alone, so the same mix keeps
    its name, and stays the same playlist in Jellyfin, week after week"""
    base = name = f"{NAME}: {style_name(style)}"
    k = 2
    while name in taken:   # (two Discogs genres with a style of one name)
        name, k = f"{base} {k}", k + 1
    return name


# -- in Jellyfin --------------------------------------------------------------

def _state_path():
    return os.path.join(paths.cache_dir(), STATE)


def load_state():
    try:
        with open(_state_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def due(state, now):
    """Made already this week?"""
    return state.get("week") != week_of(now)


def listening_from(cfg, uid, tracks):
    """{harmonie id: (plays, favourite, last played)} and {harmonie id:
    Jellyfin id}, by Jellyfin's paths matched to harmonie's"""
    lookup = {t["rel"]: tid for tid, t in tracks.items()}
    by_path = {rel: rel for rel in lookup}
    listening, jf_id = {}, {}
    for it in jf.items(cfg, uid, IncludeItemTypes="Audio", Recursive="true", Fields="Path",
                       EnableUserData="true", EnableImages="false"):
        rel = jf.map_path(it.get("Path") or "", by_path)
        if not rel:
            continue
        tid = lookup[rel]
        jf_id[tid] = it["Id"]
        ud = it.get("UserData") or {}
        listening[tid] = (int(ud.get("PlayCount") or 0), bool(ud.get("IsFavorite")),
                          jf._time(ud.get("LastPlayedDate")))
    return listening, jf_id


def update(jf_cfg, snd, now, force=False):
    """Made again and put in Jellyfin, if due (or forced). Returns the mixes'
    names, or None if they weren't due."""
    state = load_state()
    if not force and not due(state, now):
        return None
    c = jf.connect(jf_cfg)
    uid = jf.user_id(c)
    tracks = snd.tracks()
    listening, jf_id = listening_from(c, uid, tracks)
    made = make(tracks, snd.all_alike(), listening, now, seed=c["user"])
    old = dict(state.get("playlists", {}))   # name -> Jellyfin playlist id
    kept = {}
    for name, ids in made:
        items = [jf_id[t] for t in ids if t in jf_id]
        pid = old.pop(name, None)
        if pid and jf.playlist_exists(c, uid, pid):
            jf.set_playlist_items(c, uid, pid, items)
        else:
            pid = jf.create_playlist(c, uid, name, items)
        kept[name] = pid
    for name, pid in old.items():   # styles no longer among yours
        jf.delete_item(c, pid)
    system.write_atomic(_state_path(), json.dumps(
        {"week": week_of(now), "playlists": kept}, indent=1).encode("utf-8"))
    return [name for name, _ in made]
