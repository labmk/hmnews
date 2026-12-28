"""SQLite store: WAL, numbered migrations, nothing else.

Ids that become `hm://<app>/<kind>/<id>` uris use AUTOINCREMENT: a plain INTEGER PRIMARY KEY
hands a deleted top row's id to the next row, and a uri must never name a second item (hmkit
contract/spec.md §11).

`items.key` is the sha256 of the canonical URL (docs/architecture.md, Processing pipeline), unique per feed: the same
article in two feeds is two rows, one story (`story` = the id of the first qualified copy).
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = [
    # 1: feeds and the items they offered (phase 0.01, Reading)
    """
    CREATE TABLE feeds (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        url           TEXT    NOT NULL UNIQUE,
        site          TEXT,
        title         TEXT    NOT NULL DEFAULT '',
        section       TEXT    NOT NULL DEFAULT '',
        weight        REAL    NOT NULL DEFAULT 1.0,
        etag          TEXT,
        modified      TEXT,
        fetched_at    INTEGER,
        next_at       INTEGER NOT NULL DEFAULT 0,
        failures      INTEGER NOT NULL DEFAULT 0,
        status        TEXT,
        offered       INTEGER NOT NULL DEFAULT 0,
        qualified     INTEGER NOT NULL DEFAULT 0,
        last_reason   TEXT,
        created_at    INTEGER NOT NULL
    );
    CREATE TABLE items (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        feed_id      INTEGER NOT NULL REFERENCES feeds(id) ON DELETE CASCADE,
        key          TEXT    NOT NULL,
        url          TEXT    NOT NULL,
        title        TEXT    NOT NULL DEFAULT '',
        summary      TEXT    NOT NULL DEFAULT '',
        author       TEXT,
        published_at INTEGER,
        state        TEXT    NOT NULL DEFAULT 'waiting'
                     CHECK (state IN ('waiting', 'reading', 'qualified', 'refused')),
        reason       TEXT,
        text         TEXT,
        words        INTEGER,
        lang         TEXT,
        simhash      INTEGER,
        story        INTEGER,
        read_at      INTEGER,
        attempts     INTEGER NOT NULL DEFAULT 0,
        next_try     INTEGER NOT NULL DEFAULT 0,
        created_at   INTEGER NOT NULL,
        UNIQUE (feed_id, key)
    );
    CREATE INDEX items_state ON items(state, id);
    CREATE INDEX items_key ON items(key);
    CREATE INDEX items_story ON items(story);
    CREATE INDEX items_read ON items(read_at);
    """,
    # 2: topics (phase 0.02). A story's vector carries its model id; a topic's centre is the sum of
    # its stories' unit vectors (`vsum`, float64). Reads are per person: the topic's size when it
    # was opened, so a topic that grew comes back as updated. Negatives are "not this topic".
    """
    ALTER TABLE items ADD COLUMN vector BLOB;
    ALTER TABLE items ADD COLUMN model TEXT;
    ALTER TABLE items ADD COLUMN embed_ms INTEGER;
    ALTER TABLE items ADD COLUMN topic INTEGER REFERENCES topics(id) ON DELETE SET NULL;
    ALTER TABLE items ADD COLUMN similarity REAL;
    CREATE TABLE topics (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        model        TEXT    NOT NULL,
        vsum         BLOB    NOT NULL,
        n            INTEGER NOT NULL,
        title        TEXT    NOT NULL DEFAULT '',
        first_at     INTEGER NOT NULL,
        last_join_at INTEGER NOT NULL,
        closed       INTEGER NOT NULL DEFAULT 0,
        continues    INTEGER,
        heat         REAL    NOT NULL DEFAULT 0,
        sources      INTEGER NOT NULL DEFAULT 0,
        heat_at      INTEGER,
        created_at   INTEGER NOT NULL
    );
    CREATE INDEX topics_open ON topics(closed, last_join_at);
    CREATE INDEX items_topic ON items(topic);
    CREATE TABLE topic_reads (
        sub   TEXT    NOT NULL,
        topic INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
        n     INTEGER NOT NULL,
        at    INTEGER NOT NULL,
        PRIMARY KEY (sub, topic)
    );
    CREATE TABLE negatives (
        item       INTEGER NOT NULL,
        topic      INTEGER NOT NULL,
        similarity REAL,
        model      TEXT,
        at         INTEGER NOT NULL
    );
    """,
    # 3: one digest per topic (phase 0.03): the checked JSON, its version (the RSS guid moves with
    # it, so an updated topic reappears once), the article count it was written at, and the last
    # reason a digest could not be written.
    """
    ALTER TABLE topics ADD COLUMN digest TEXT;
    ALTER TABLE topics ADD COLUMN digest_version INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE topics ADD COLUMN digest_articles INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE topics ADD COLUMN digest_at INTEGER;
    ALTER TABLE topics ADD COLUMN digest_model TEXT;
    ALTER TABLE topics ADD COLUMN digest_ms INTEGER;
    ALTER TABLE topics ADD COLUMN digest_error TEXT;
    CREATE INDEX topics_digest ON topics(digest_at);
    """,
    # 4: rules and alerts (phase 0.05, hmnews/rules.py). `owner` is a sub, or '' for the household;
    # `feeds` the feed ids it is limited to, comma separated, empty for every feed. An alert is one
    # raise for a rule and topic (again when the heat doubles); `alert_done` is who dismissed it.
    """
    CREATE TABLE rules (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        owner       TEXT    NOT NULL,
        name        TEXT    NOT NULL,
        words_any   TEXT    NOT NULL DEFAULT '',
        words_all   TEXT    NOT NULL DEFAULT '',
        words_none  TEXT    NOT NULL DEFAULT '',
        feeds       TEXT    NOT NULL DEFAULT '',
        about       TEXT    NOT NULL DEFAULT '',
        about_vec   BLOB,
        about_model TEXT,
        min_heat    REAL    NOT NULL DEFAULT 0,
        do_feed     INTEGER NOT NULL DEFAULT 1,
        do_alert    INTEGER NOT NULL DEFAULT 0,
        do_mute     INTEGER NOT NULL DEFAULT 0,
        created_at  INTEGER NOT NULL
    );
    CREATE INDEX rules_owner ON rules(owner);
    CREATE TABLE alerts (
        id    INTEGER PRIMARY KEY AUTOINCREMENT,
        rule  INTEGER NOT NULL REFERENCES rules(id) ON DELETE CASCADE,
        topic INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
        heat  REAL    NOT NULL,
        at    INTEGER NOT NULL
    );
    CREATE INDEX alerts_pair ON alerts(rule, topic);
    CREATE TABLE alert_done (
        sub   TEXT    NOT NULL,
        alert INTEGER NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
        at    INTEGER NOT NULL,
        PRIMARY KEY (sub, alert)
    );
    """,
    # 5: each heat worked out, for the Dashboard's 48-hour lines (phase 0.06); kept a week.
    """
    CREATE TABLE heat_log (
        topic INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
        at    INTEGER NOT NULL,
        heat  REAL    NOT NULL
    );
    CREATE INDEX heat_log_topic ON heat_log(topic, at);
    """,
    # 6: routing to other apps (phase 0.07, hmnews/carrier.py, hmnews/routing.py). `carried` is one
    # hm-news/1 file per digest version, the bytes kept so the same digest answers the same sha256; the
    # AUTOINCREMENT id is the uri's. `events` is the feed HMC pulls, never pruned. `route` links a kind
    # to one app (set on Rules); `state` is what HMC last reported for the kind rule (contract 2.5).
    """
    CREATE TABLE carried (
        id      INTEGER PRIMARY KEY AUTOINCREMENT,
        topic   INTEGER NOT NULL,
        version INTEGER NOT NULL,
        kind    TEXT    NOT NULL,
        sha256  TEXT    NOT NULL,
        body    BLOB    NOT NULL,
        at      INTEGER NOT NULL
    );
    CREATE INDEX carried_topic ON carried(topic, id);
    CREATE INDEX carried_kind ON carried(kind, id);
    CREATE TABLE events (
        id     INTEGER PRIMARY KEY AUTOINCREMENT,
        at     INTEGER NOT NULL,
        type   TEXT    NOT NULL,
        sha256 TEXT,
        uri    TEXT    NOT NULL,
        label  TEXT    NOT NULL,
        person TEXT    NOT NULL,
        via    TEXT    NOT NULL
    );
    CREATE TABLE route (
        kind  TEXT PRIMARY KEY,
        app   TEXT NOT NULL,
        state TEXT
    );
    """,
    # 7: the carried copy (hmnews/carried.py). `sync_log` is one counter, a row per item and owner ('' for
    # everyone), its triggers made by carried.install. `sync_cursor` holds every `as_of` a walk handed out: one
    # it does not hold is from before a restore. `muted` is what each mute rule matched, up to the revision
    # `rules.mute_rev`. `idempotent_op` keeps the answers of a phone's outbox (hmnews/idempotency.py).
    """
    CREATE TABLE sync_log (
        rev   INTEGER PRIMARY KEY AUTOINCREMENT,
        uri   TEXT    NOT NULL,
        owner TEXT    NOT NULL,
        at    INTEGER NOT NULL,
        UNIQUE (uri, owner)
    );
    CREATE TABLE sync_cursor (
        as_of INTEGER PRIMARY KEY
    );
    CREATE TABLE sync_state (
        burn_heat REAL NOT NULL,
        about_min REAL NOT NULL
    );
    ALTER TABLE rules ADD COLUMN mute_rev INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE muted (
        rule  INTEGER NOT NULL REFERENCES rules(id) ON DELETE CASCADE,
        topic INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
        owner TEXT    NOT NULL,
        PRIMARY KEY (rule, topic)
    );
    CREATE INDEX muted_topic ON muted(topic, owner);
    CREATE INDEX topics_joined ON topics(last_join_at, id);
    CREATE INDEX items_dated ON items(COALESCE(published_at, read_at), id) WHERE state = 'qualified';
    CREATE TABLE idempotent_op (
        sub     TEXT    NOT NULL,
        op      TEXT    NOT NULL,
        asked   TEXT    NOT NULL,
        status  INTEGER NOT NULL,
        headers TEXT    NOT NULL,
        body    BLOB    NOT NULL,
        at      INTEGER NOT NULL,
        PRIMARY KEY (sub, op)
    );
    CREATE INDEX idempotent_op_at ON idempotent_op(at);
    """,
    # 8: news threads (threads.py), and when each person last opened each tab; thread 0 is Now
    """
    CREATE TABLE threads (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        owner      TEXT    NOT NULL DEFAULT '',
        name       TEXT    NOT NULL,
        words_any  TEXT    NOT NULL DEFAULT '',
        words_none TEXT    NOT NULL DEFAULT '',
        feeds      TEXT    NOT NULL DEFAULT '',
        days       INTEGER NOT NULL DEFAULT 7,
        created_at INTEGER NOT NULL
    );
    CREATE TABLE tab_seen (
        sub    TEXT    NOT NULL,
        thread INTEGER NOT NULL,
        at     REAL    NOT NULL,
        PRIMARY KEY (sub, thread)
    );
    """,
    # 9: which topics each thread holds, for the carried copy (threads.settle). `owner` is the thread's when it
    # was looked at, `until` when its newest matching article leaves the thread's window. `thread_state` is
    # what the last look saw: the log's revision, and whether a model grouped stories.
    """
    CREATE TABLE thread_topics (
        thread INTEGER NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
        topic  INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
        owner  TEXT    NOT NULL,
        until  INTEGER NOT NULL,
        PRIMARY KEY (thread, topic)
    );
    CREATE INDEX thread_topics_topic ON thread_topics(topic);
    CREATE TABLE thread_state (
        rev     INTEGER NOT NULL,
        grouped INTEGER NOT NULL
    );
    """,
    # 10: a topic item says whether the person read it. The rows of the read ones go, so carried.install gives
    # each a new revision and a phone that holds the topic already reads it again.
    """
    DELETE FROM sync_log WHERE (uri, owner) IN (SELECT 'topic/' || topic, sub FROM topic_reads);
    """,
]


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    migrate(conn)
    return conn


@contextmanager
def tx(conn: sqlite3.Connection):
    """One write transaction; IMMEDIATE, so the web and the worker never deadlock on an upgrade."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def migrate(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS migrations (n INTEGER PRIMARY KEY)")
    done = {r[0] for r in conn.execute("SELECT n FROM migrations")}
    for n, sql in enumerate(MIGRATIONS, start=1):
        if n in done:
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            if n in {r[0] for r in conn.execute("SELECT n FROM migrations")}:
                conn.execute("ROLLBACK")   # the other process ran it while this one waited
                continue
            for stmt in sql.split(";"):
                if stmt.strip():
                    conn.execute(stmt)
            conn.execute("INSERT INTO migrations (n) VALUES (?)", (n,))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
