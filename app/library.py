"""Persistent listener data for one installation of Radio42."""

import contextlib
import sqlite3


class Library:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS votes (
                    listener TEXT NOT NULL, track TEXT NOT NULL,
                    vote TEXT NOT NULL CHECK(vote IN ('like', 'dislike')),
                    PRIMARY KEY(listener, track)
                );
                CREATE INDEX IF NOT EXISTS by_track ON votes(track);
                CREATE TABLE IF NOT EXISTS orders (
                    track TEXT PRIMARY KEY, listener TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS by_listener ON orders(listener);
                CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track TEXT NOT NULL,
                    listener TEXT NOT NULL, author TEXT NOT NULL,
                    text TEXT NOT NULL, created TEXT NOT NULL
                        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                );
                CREATE INDEX IF NOT EXISTS by_recording ON comments(track,id);
                CREATE INDEX IF NOT EXISTS my_comments ON comments(listener,id);
            """)

    @contextlib.contextmanager
    def connect(self):
        with contextlib.closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def protected(self):
        with self.connect() as db:
            return {
                r[0]
                for r in db.execute("""
                SELECT track FROM votes WHERE vote = 'like'
                UNION SELECT track FROM orders
                UNION SELECT track FROM comments
            """)
            }

    def liked(self, uid):
        with self.connect() as db:
            return [
                r[0]
                for r in db.execute(
                    "SELECT track FROM votes WHERE listener=? AND vote='like' ORDER BY rowid DESC",
                    (uid,),
                )
            ]

    def ordered(self, uid, track):
        with self.connect() as db:
            db.execute("INSERT INTO orders(listener,track) VALUES (?,?)", (uid, track))

    def vote(self, uid, track, value):
        if value not in ("like", "dislike", "none"):
            raise ValueError()
        with self.connect() as db:
            if value == "none":
                db.execute(
                    "DELETE FROM votes WHERE listener=? AND track=?", (uid, track)
                )
            else:
                db.execute(
                    """INSERT INTO votes(listener,track,vote) VALUES (?,?,?)
                    ON CONFLICT(listener,track) DO UPDATE SET vote=excluded.vote""",
                    (uid, track, value),
                )

    def metadata(self, uid):
        with self.connect() as db:
            orders = {
                r[0]
                for r in db.execute("SELECT track FROM orders WHERE listener=?", (uid,))
            }
            votes = {
                row["track"]: dict(
                    vote=row["mine"] or "none", likes=row["up"], dislikes=row["down"]
                )
                for row in db.execute(
                    """
                    SELECT track, MAX(CASE WHEN listener=? THEN vote END) AS mine,
                        SUM(vote='like') AS up, SUM(vote='dislike') AS down
                    FROM votes GROUP BY track""",
                    (uid,),
                )
            }
            return votes, orders

    def comment(self, user, track, text):
        uid, author = user
        if (
            not isinstance(text, str)
            or not 1 <= len(text.strip()) <= 1000
            or "\x00" in text
        ):
            raise ValueError()
        text.encode("utf-8")
        with self.connect() as db:
            cursor = db.execute(
                "INSERT INTO comments(track,listener,author,text) VALUES (?,?,?,?)",
                (track, uid, author, text.strip()),
            )
            row = db.execute(
                "SELECT id,track,author,text,created FROM comments WHERE id=?",
                (cursor.lastrowid,),
            ).fetchone()
            return dict(row, mine=True)

    def comments(self, uid, track, before, limit):
        where, value = ("listener", uid) if track is None else ("track", track)
        with self.connect() as db:
            rows = db.execute(
                f"""SELECT id,track,author,text,created,listener
                FROM comments WHERE {where}=? AND id<? ORDER BY id DESC LIMIT ?""",
                (value, before, limit + 1),
            ).fetchall()
        items = []
        for row in rows[:limit]:
            item = dict(row)
            item["mine"] = item.pop("listener") == uid
            items.append(item)
        return dict(
            items=items, next_before=items[-1]["id"] if len(rows) > limit else None
        )
