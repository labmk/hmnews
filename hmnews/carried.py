"""The carried copy (contract spec.md §16, 2.25): a phone keeps the last 30 days of topics and articles
and the person's rules and threads, and works without a connection (docs/architecture.md, "The carried copy").

**One revision log** (`sync_log`), a row per item and owner: `uri` is `<kind>/<id>` (the app's name is the
install's, so the hm:// uri is drawn when it is answered) and `owner` whom the change concerns, '' for
everyone. A person reads the rows of '' and their own, the newest per item.

- **A row says that an item moved, never how.** The walk reads the item as it is then (views.some): one
  that is gone, or that a rule of the person mutes, is answered as a tombstone.
- **Triggers** (`TRIGGERS`) write the rows, because the worker is another process and writes the same
  tables. Each fires only when a value the item shows really changed: heat falls all the time, and the
  item shows one decimal of it, so a cold topic stops moving.
- **Three things no trigger sees** are settled on a walk's or a list's first page (`settle`): HMC's settings
  (the burning heat, how near `about` must be), what each mute rule matches (rules.settle_mutes), and
  which topics each thread holds (threads.settle).
- **The window**: an item dated before it is left out, and the client drops its own (§16 Windows).
- **A restore** puts the file back with the app stopped, so nothing here is told of it. Two facts stand
  in: a cursor this database never handed out (`sync_cursor`) is 410, and every start moves the counter
  to the clock (`install`), so a revision number is never used again for something else.
"""
from __future__ import annotations

import hashlib
import sqlite3
import time

from fastapi.responses import JSONResponse

from . import mount, rules, settings, threads, views
from .db import tx

KINDS = ["topic", "article", "rule", "thread"]
SYNC_MAX = 500


class NotFound(LookupError):
    """An item that never was, or that the person may not see."""


def declaration() -> dict:
    """hm-app.json `sync`."""
    return {"url": "api/hm/sync", "kinds": KINDS, "window": {"topic": views.WINDOW, "article": views.WINDOW}}


# --- the triggers ---------------------------------------------------------------------------------

def _bump(kind: str, rows: str, owner: str = "''") -> str:
    """The next revision for the items `rows` selects (an `id` column). Delete and insert, never INSERT
    OR REPLACE: inside a trigger the conflict clause of the statement that fired it wins."""
    return (f"DELETE FROM sync_log WHERE owner = {owner} AND uri IN (SELECT '{kind}/' || id FROM ({rows})); "
            f"INSERT INTO sync_log (uri, owner, at) SELECT DISTINCT '{kind}/' || id, {owner}, "
            f"CAST(strftime('%s', 'now') AS INTEGER) FROM ({rows}) ORDER BY id;")


def _changed(*cols: str) -> str:
    return " OR ".join(f"OLD.{c} IS NOT NEW.{c}" for c in cols)


def _triggers() -> dict[str, str]:
    in_topic = "SELECT c.id FROM items s JOIN items c ON c.story = s.id AND +c.state = 'qualified' WHERE s.topic = "
    rule = ("owner", "name", "words_any", "words_all", "words_none", "feeds", "about", "min_heat", "do_feed",
            "do_alert", "do_mute")
    thread = ("owner", "name", "words_any", "words_none", "feeds", "days")
    read = ("state", "story", "title", "url", "published_at")
    return {
        "sync_topics_ai": f"AFTER INSERT ON topics BEGIN {_bump('topic', 'SELECT NEW.id AS id')} END",
        "sync_topics_au": "AFTER UPDATE OF title, digest, sources, last_join_at, n, heat ON topics WHEN "
                          f"{_changed('title', 'digest', 'sources', 'last_join_at', 'n')} "
                          "OR ROUND(OLD.heat, 1) IS NOT ROUND(NEW.heat, 1) "
                          f"BEGIN {_bump('topic', 'SELECT NEW.id AS id')} END",
        "sync_topics_ad": f"AFTER DELETE ON topics BEGIN {_bump('topic', 'SELECT OLD.id AS id')} END",
        # An article is an item once it is read and its story has a topic. A copy may change its topic's first source.
        "sync_items_au": f"AFTER UPDATE OF {', '.join(read)} ON items WHEN 'qualified' IN (OLD.state, NEW.state) "
                         f"AND ({_changed(*read)}) BEGIN "
                         + _bump("article", "SELECT NEW.id AS id FROM items s WHERE s.id = NEW.story AND s.topic IS NOT NULL")
                         + _bump("topic", "SELECT s.topic AS id FROM items s WHERE s.id IN (OLD.story, NEW.story) "
                                          "AND s.topic IS NOT NULL") + " END",
        "sync_items_topic": "AFTER UPDATE OF topic ON items WHEN OLD.topic IS NOT NEW.topic BEGIN "
                            + _bump("article", "SELECT id FROM items WHERE story = NEW.id AND state = 'qualified'")
                            + _bump("topic", "SELECT id FROM topics WHERE id IN (OLD.topic, NEW.topic)") + " END",
        # A removed feed takes its items; the copies of a story it carried first have no story left.
        "sync_items_ad": "AFTER DELETE ON items WHEN OLD.state = 'qualified' BEGIN "
                         + _bump("article", "SELECT OLD.id AS id UNION SELECT id FROM items WHERE story = OLD.id")
                         + _bump("topic", "SELECT OLD.topic AS id WHERE OLD.topic IS NOT NULL UNION "
                                          "SELECT topic FROM items WHERE id = OLD.story AND topic IS NOT NULL") + " END",
        "sync_feeds_au": f"AFTER UPDATE OF title, url ON feeds WHEN {_changed('title', 'url')} BEGIN "
                         + _bump("article", "SELECT c.id FROM items c JOIN items s ON s.id = c.story AND s.topic IS NOT "
                                            "NULL WHERE c.feed_id = NEW.id AND c.state = 'qualified'")
                         + _named("rule", "NEW") + _named("thread", "NEW") + " END",
        "sync_feeds_ad": f"AFTER DELETE ON feeds BEGIN {_named('rule', 'OLD')}{_named('thread', 'OLD')} END",
        # Whether a person read a topic is that person's alone.
        "sync_reads_ai": f"AFTER INSERT ON topic_reads BEGIN {_bump('topic', 'SELECT NEW.topic AS id', 'NEW.sub')} END",
        "sync_reads_au": "AFTER UPDATE OF n ON topic_reads WHEN OLD.n IS NOT NEW.n BEGIN "
                         + _bump("topic", "SELECT NEW.topic AS id", "NEW.sub") + " END",
        **_owned("rule", rule), **_owned("thread", thread),
        **{f"sync_muted_{when}": f"AFTER {what} ON muted BEGIN "
                                 + _bump("topic", f"SELECT {row}.topic AS id", f"{row}.owner")
                                 + _bump("article", f"{in_topic}{row}.topic", f"{row}.owner") + " END"
           for when, what, row in (("ai", "INSERT", "NEW"), ("ad", "DELETE", "OLD"))},
        **{f"sync_thread_topics_{when}": f"AFTER {what} ON thread_topics BEGIN "
                                         + _bump("topic", f"SELECT {row}.topic AS id", f"{row}.owner") + " END"
           for when, what, row in (("ai", "INSERT", "NEW"), ("ad", "DELETE", "OLD"))},
    }


def _owned(kind: str, cols: tuple[str, ...]) -> dict[str, str]:
    """A rule's or a thread's triggers, in its owner's rows. One that passes between a person and the
    household leaves the old readers and reaches the new."""
    return {f"sync_{kind}s_ai": f"AFTER INSERT ON {kind}s BEGIN {_bump(kind, 'SELECT NEW.id AS id', 'NEW.owner')} END",
            f"sync_{kind}s_au": f"AFTER UPDATE OF {', '.join(cols)} ON {kind}s WHEN {_changed(*cols)} BEGIN "
                                + _bump(kind, "SELECT NEW.id AS id WHERE OLD.owner != NEW.owner", "OLD.owner")
                                + _bump(kind, "SELECT NEW.id AS id", "NEW.owner") + " END",
            f"sync_{kind}s_ad": f"AFTER DELETE ON {kind}s BEGIN {_bump(kind, 'SELECT OLD.id AS id', 'OLD.owner')} END"}


def _named(kind: str, row: str) -> str:
    """The rules or threads limited to a feed name it, each in its own owner's rows."""
    named = f"FROM {kind}s WHERE ',' || feeds || ',' LIKE '%,' || {row}.id || ',%'"
    return (f"DELETE FROM sync_log WHERE (uri, owner) IN (SELECT '{kind}/' || id, owner {named}); "
            f"INSERT INTO sync_log (uri, owner, at) SELECT '{kind}/' || id, owner, "
            f"CAST(strftime('%s', 'now') AS INTEGER) {named} ORDER BY id;")


TRIGGERS = _triggers()


def install(conn: sqlite3.Connection) -> int:
    """(Re)create the triggers, then give every item made before them its first row. At every start
    (main.create_app), outside db.MIGRATIONS, which splits a script on its semicolons. Answers the rows added."""
    added = 0
    with tx(conn):
        # Milliseconds: the counter falls behind the clock again long before the next start.
        now = int(time.time() * 1000)
        if not conn.execute("UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = 'sync_log'", (now,)).rowcount:
            conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('sync_log', ?)", (now,))
        for name, body in TRIGGERS.items():
            conn.execute(f"DROP TRIGGER IF EXISTS {name}")
            conn.execute(f"CREATE TRIGGER {name} {body}")
        for kind, rows in (
                ("topic", "SELECT id, '' AS owner FROM topics"), ("topic", "SELECT topic AS id, sub AS owner FROM topic_reads"),
                ("article", "SELECT c.id, '' AS owner FROM items c JOIN items s ON s.id = c.story AND s.topic IS NOT "
                            "NULL WHERE c.state = 'qualified'"),
                ("rule", "SELECT id, owner FROM rules"), ("thread", "SELECT id, owner FROM threads")):
            added += conn.execute(
                f"INSERT INTO sync_log (uri, owner, at) SELECT '{kind}/' || r.id, r.owner, ? FROM ({rows}) r WHERE NOT "
                f"EXISTS (SELECT 1 FROM sync_log l WHERE l.uri = '{kind}/' || r.id AND l.owner = r.owner) ORDER BY r.id",
                (now // 1000,)).rowcount
    return added


def settle(conn: sqlite3.Connection) -> None:
    """Bring the log up to what no trigger sees: HMC's settings, what the mute rules match, and
    what the threads hold."""
    want = (float(settings.value("burn_heat")), float(settings.value("about_min")))
    held = conn.execute("SELECT burn_heat, about_min FROM sync_state").fetchone()
    if held is None or tuple(held) != want:
        with tx(conn):
            if held is not None and held["burn_heat"] != want[0]:   # an item's heat is shown to one decimal
                for stmt in _bump("topic", f"SELECT id FROM topics WHERE heat >= {min(want[0], held['burn_heat']) - 0.05}").split(";"):
                    if stmt.strip():
                        conn.execute(stmt)
            if held is not None and held["about_min"] != want[1]:
                conn.execute("UPDATE rules SET mute_rev = 0 WHERE about != ''")
            conn.execute("DELETE FROM sync_state")
            conn.execute("INSERT INTO sync_state (burn_heat, about_min) VALUES (?, ?)", want)
    rules.settle_mutes(conn)
    threads.settle(conn)


# --- the walk -------------------------------------------------------------------------------------

def scope(sub: str) -> str:
    return hashlib.sha256(f"person:{sub}".encode()).hexdigest()[:32]


def _num(v: str | None, name: str) -> int | None:
    if v is None:
        return None
    if not (v.isascii() and v.isdigit() and len(v) < 19):
        raise ValueError(f"malformed {name}")
    return int(v)


def _cursor(v: str) -> tuple[int, int, int | None]:
    parts = v.split(".")
    if len(parts) != 3 or not parts[0] or not parts[1]:
        raise ValueError("malformed after")
    return _num(parts[0], "after"), _num(parts[1], "after"), _num(parts[2] or None, "after")


def walk(conn: sqlite3.Connection, sub: str, since: str | None, after: str | None, limit: str) -> tuple[int, dict]:
    """(status, body) of `GET <sync>` (§16), on a connection of the caller's own. The cursor carries the
    walk's `as_of`, the last revision read and `since`. The log keeps its rows for good, so only a cursor
    from before a restore is 410. A page may answer fewer changes than `limit`: an item outside the
    window, or gone in a snapshot, is left out of it."""
    try:
        n = _num(limit, "limit")
        if not 1 <= n <= SYNC_MAX:
            raise ValueError(f"limit: 1 to {SYNC_MAX}")
        as_of, last, since_n = _cursor(after) if after is not None else (None, 0, _num(since, "since"))
    except ValueError as e:
        return 400, {"error": str(e)}
    if after is None:
        settle(conn)
        conn.execute("INSERT OR IGNORE INTO sync_cursor SELECT COALESCE(MAX(rev), 0) FROM sync_log")
    oldest = views.iso(int(time.time()) - views.WINDOW * 86400)
    conn.execute("BEGIN")   # the log and the items it names are read from one moment
    try:
        if as_of is None:
            as_of = conn.execute("SELECT MAX(as_of) FROM sync_cursor").fetchone()[0]
        for c in (as_of, since_n):
            if c and not conn.execute("SELECT 1 FROM sync_cursor WHERE as_of = ?", (c,)).fetchone():
                return 410, {"error": "a cursor this log never handed out: walk a snapshot"}
        rows = conn.execute(
            "SELECT rev, uri FROM sync_log l WHERE rev <= ? AND rev > ? AND owner IN ('', ?) AND NOT EXISTS ("
            "SELECT 1 FROM sync_log b WHERE b.uri = l.uri AND b.owner IN ('', ?) AND b.rev > l.rev) ORDER BY rev LIMIT ?",
            (as_of, max(last, since_n or 0), sub, sub, n + 1)).fetchall()
        more, rows = len(rows) > n, rows[:n]
        ids: dict[str, list[int]] = {}
        for r in rows:
            kind, id_ = r["uri"].split("/")
            ids.setdefault(kind, []).append(int(id_))
        items = {f"{kind}/{i['id']}": i for kind, want in ids.items() for i in views.some(conn, sub, kind, want)}
        hidden = views.hidden(conn, sub, ids)
        changes = []
        for r in rows:
            u, item = uri(r["uri"]), items.get(r["uri"])
            date = item.get(views.DATED.get(r["uri"].split("/")[0])) if item is not None else None
            if date is not None and date < oldest:
                continue
            if item is not None and r["uri"] not in hidden:
                changes.append({"uri": u, "rev": r["rev"], "item": item, "resources": []})
            elif since_n is not None:
                changes.append({"uri": u, "rev": r["rev"], "deleted": True,
                                **({"reason": "revoked"} if item is not None else {})})
    finally:
        conn.execute("COMMIT")
    return 200, {"as_of": as_of, "scope": scope(sub), "changes": changes,
                 "next": f"{as_of}.{rows[-1]['rev']}.{'' if since_n is None else since_n}" if more else None}


def uri(held: str) -> str:
    return f"hm://{mount.NAME}/{held}"


# --- the write headers ----------------------------------------------------------------------------

def rev(conn: sqlite3.Connection, sub: str, kind: str, id_) -> int | None:
    return conn.execute("SELECT MAX(rev) FROM sync_log WHERE uri = ? AND owner IN ('', ?)", (f"{kind}/{id_}", sub)).fetchone()[0]


def etag(conn: sqlite3.Connection, sub: str, kind: str, id_) -> dict:
    return {"ETag": f'"{rev(conn, sub, kind, id_)}"'}


def guard(conn: sqlite3.Connection, sub: str, header: str | None, kind: str, id_: str) -> JSONResponse | None:
    """`If-Match` of an edit or a delete (§16 Writes): None to go on, else the refusal, nothing written.
    An item that never was is NotFound, with or without the header."""
    if not (id_.isascii() and id_.isdigit() and len(id_) < 19):
        raise NotFound(id_)
    want = None
    if header is not None:
        v = header.strip()
        if not (len(v) > 2 and v[0] == v[-1] == '"' and v[1:-1].isascii() and v[1:-1].isdigit()):
            return JSONResponse({"error": 'If-Match: a quoted revision, "<rev>"'}, status_code=400)
        want = int(v[1:-1])
    at, now = rev(conn, sub, kind, id_), views.some(conn, sub, kind, [int(id_)])
    if not now:
        if want is None or at is None:
            raise NotFound(id_)
        stone = {"uri": uri(f"{kind}/{id_}"), "rev": at, "deleted": True}
        return JSONResponse({"error": "deleted since it was read", "tombstone": stone}, status_code=410)
    if want is None or want == at:
        return None
    return JSONResponse({"error": "changed since it was read", "rev": at, "current": now[0]}, status_code=412,
                        headers={"ETag": f'"{at}"'})
