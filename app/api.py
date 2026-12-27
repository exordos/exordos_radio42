"""Radio42 JSON API. Call while holding the player's lock."""

import re
import urllib.parse

from app import studio


class NotFound(Exception):
    pass


def track_info(track, metadata, detail=False):
    key = track["id"]
    votes, orders = metadata
    song = studio.SONGS[track["song"]]
    info = dict(
        id=key,
        station="rock",
        title=song["title"],
        production="Радио 42",
        music_and_vocals="ACE Music",
        original=True,
        seconds=track["seconds"],
        style=track.get("style", "alt"),
        audio=f"/audio/{key}.mp3",
        lyrics={
            k: song.get(k)
            for k in (
                "id",
                "title",
                "author",
                "artist",
                "album",
                "year",
                "url",
                "source",
                "rights",
                "license",
            )
        },
        ordered=key in orders,
        **votes.get(key, dict(vote="none", likes=0, dislikes=0)),
    )
    if detail:
        info["lyrics"]["text"] = song["text"]
    return info


def page(query):
    if set(query) - {"limit", "before"}:
        raise ValueError()
    before = int(query.get("before", 2**63 - 1))
    limit = int(query.get("limit", 30))
    if not 0 < before < 2**63 or not 1 <= limit <= 100:
        raise ValueError()
    return before, limit


def handle(player, user, method, path, query, body):
    uid, name = user
    db = player.library
    args = urllib.parse.parse_qsl(
        query, keep_blank_values=True, strict_parsing=True, max_num_fields=4
    )
    params = dict(args)
    if len(args) != len(params) or (
        params and (method != "GET" or not path.endswith("/comments"))
    ):
        raise ValueError()
    if method == "GET":
        if path == "/me":
            return 200, dict(id=uid, name=name)
        if path == "/me/comments":
            return 200, db.comments(uid, None, *page(params))
        if path in ("/tracks", "/me/tracks"):
            meta = db.metadata(uid)
            items = []
            for track in sorted(
                player.tracks.values(), key=lambda t: t["created"], reverse=True
            ):
                item = track_info(track, meta)
                if path == "/tracks" or item["ordered"] or item["vote"] == "like":
                    items.append(item)
            return 200, dict(items=items)

    match = re.fullmatch(r"/tracks/([0-9a-f]{32})(/comments|/vote)?", path)
    if not match:
        raise NotFound
    key, action = match.groups()
    if key not in player.tracks:
        raise NotFound
    if not action and method == "GET":
        return 200, track_info(player.tracks[key], db.metadata(uid), True)
    if action == "/vote" and method == "PUT":
        if set(body) != {"vote"}:
            raise ValueError()
        db.vote(uid, key, body["vote"])
        return 200, track_info(player.tracks[key], db.metadata(uid))
    if action == "/comments":
        if method == "GET":
            return 200, db.comments(uid, key, *page(params))
        if method == "POST":
            if set(body) != {"text"}:
                raise ValueError()
            return 201, db.comment(user, key, body["text"])
    raise NotFound
