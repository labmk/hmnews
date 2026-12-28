"""Topics: embed, cluster, heat (docs/architecture.md, Processing pipeline steps 6 to 8, "Topics", "Heat").

A story (the first qualified copy of an article, hmnews/reader.py) is embedded once: title and the
first 1,500 characters of its text, `embed.text`, a unit vector that carries its model id. It
joins the open topic whose centre is nearest, when the cosine reaches `join_threshold`, or starts
a new one. A topic's centre is the normalised sum of its vectors, so a join is one addition.

- Open topics are those joined within 72 h; older ones close and never take an article again. A
  new topic close to a closed one links back to it (`continues`).
- Vectors of two models are never compared: when the purpose's model changes, the open topics are
  dissolved and their stories embedded again; closed topics keep their model.
- *Not this topic* moves a story into a topic of its own and keeps the pair as a negative example
  for tuning the threshold (no review queue).

Heat is deterministic, so an alert can be explained in one line:

    heat = Σ over distinct sources s:  weight(s) × 0.5 ^ (hours since s's first article / 6)

A topic burns at `heat >= burn_heat` with at least 3 distinct sources: one outlet alone never does.
"""
from __future__ import annotations

import time
from array import array

from . import db, models, settings

OPEN = 72 * 3600
HALF_LIFE_H = 6.0
EMBED_CHARS = 1500
MIN_SOURCES_TO_BURN = 3
HEAT_EVERY = 3600


def pack(v: list[float]) -> bytes:
    return array("d", v).tobytes()


def unpack(b: bytes) -> list[float]:
    a = array("d")
    a.frombytes(b)
    return a.tolist()


def cos_to_sum(v: list[float], vsum: list[float]) -> float:
    """Cosine of unit vector `v` to the centre whose unnormalised sum is `vsum`."""
    dot = sum(a * b for a, b in zip(v, vsum))
    norm = sum(b * b for b in vsum) ** 0.5
    return dot / norm if norm else 0.0


def embed_text(item) -> str:
    return f"{item['title']}\n\n{(item['text'] or '')[:EMBED_CHARS]}"


def close_stale(conn, now: int) -> None:
    conn.execute("UPDATE topics SET closed = 1 WHERE closed = 0 AND last_join_at < ?", (now - OPEN,))


def reset_other_models(conn, model: str) -> int:
    """Open topics of another model are dissolved; their stories wait to be embedded again."""
    with db.tx(conn):
        ids = [r[0] for r in conn.execute("SELECT id FROM topics WHERE closed = 0 AND model != ?", (model,))]
        for t in ids:
            conn.execute("UPDATE items SET vector = NULL, model = NULL, topic = NULL, similarity = NULL "
                         "WHERE topic = ?", (t,))
            conn.execute("DELETE FROM topics WHERE id = ?", (t,))
    return len(ids)


def next_story(conn, now: int):
    """The oldest qualified story of the open window that has no vector yet and still has its text."""
    return conn.execute("SELECT * FROM items WHERE state = 'qualified' AND story = id AND vector IS NULL "
                        "AND text IS NOT NULL AND read_at >= ? ORDER BY id LIMIT 1", (now - OPEN,)).fetchone()


def embed_one(conn, now: int | None = None, embed=models.embed) -> bool:
    """Embed and place one story; False when none waits or the purpose is off. Raises Unavailable."""
    now = int(time.time()) if now is None else now
    value = settings.purpose("embed.text")
    model = models.label(value)
    if model is None:
        return False
    reset_other_models(conn, model)
    item = next_story(conn, now)
    if item is None:
        return False
    t0 = time.monotonic()
    v = embed(value, embed_text(item))
    ms = int((time.monotonic() - t0) * 1000)
    with db.tx(conn):
        conn.execute("UPDATE items SET vector = ?, model = ?, embed_ms = ? WHERE id = ?",
                     (pack(v), model, ms, item["id"]))
        tid = place(conn, item, v, model, now)
    refresh(conn, tid, now)
    return True


def place(conn, item, v: list[float], model: str, now: int) -> int:
    """Join the nearest open topic or start one; the topic id. Inside the caller's transaction."""
    close_stale(conn, now)
    threshold = settings.value("join_threshold") / 100
    best, best_cos = None, -1.0
    for t in conn.execute("SELECT id, vsum FROM topics WHERE closed = 0 AND model = ?", (model,)):
        c = cos_to_sum(v, unpack(t["vsum"]))
        if c > best_cos:
            best, best_cos = t["id"], c
    if best is not None and best_cos >= threshold:
        vsum = [a + b for a, b in zip(unpack(conn.execute("SELECT vsum FROM topics WHERE id = ?",
                                                           (best,)).fetchone()[0]), v)]
        conn.execute("UPDATE topics SET vsum = ?, n = n + 1, last_join_at = ? WHERE id = ?", (pack(vsum), now, best))
        conn.execute("UPDATE items SET topic = ?, similarity = ? WHERE id = ?", (best, best_cos, item["id"]))
        return best
    return _new(conn, item, v, model, now)


def _new(conn, item, v: list[float], model: str, now: int) -> int:
    threshold = settings.value("join_threshold") / 100
    cont, cont_cos = None, threshold
    for t in conn.execute("SELECT id, vsum FROM topics WHERE closed = 1 AND model = ? AND last_join_at >= ?",
                          (model, now - 7 * 86400)):
        c = cos_to_sum(v, unpack(t["vsum"]))
        if c >= cont_cos:
            cont, cont_cos = t["id"], c
    cur = conn.execute("INSERT INTO topics (model, vsum, n, title, first_at, last_join_at, continues, created_at) "
                       "VALUES (?, ?, 1, ?, ?, ?, ?, ?)", (model, pack(v), item["title"], now, now, cont, now))
    conn.execute("UPDATE items SET topic = ?, similarity = 1.0 WHERE id = ?", (cur.lastrowid, item["id"]))
    return cur.lastrowid


def heat_of(conn, tid: int, now: int) -> tuple[float, int]:
    """(heat, distinct sources) by the formula; every qualified copy of every story counts."""
    rows = conn.execute(
        "SELECT c.feed_id, f.weight, MIN(COALESCE(c.published_at, c.read_at)) AS first FROM items s "
        "JOIN items c ON c.story = s.id AND +c.state = 'qualified' JOIN feeds f ON f.id = c.feed_id "
        "WHERE s.topic = ? GROUP BY c.feed_id", (tid,)).fetchall()
    heat = sum(r["weight"] * 0.5 ** (max(0, now - r["first"]) / 3600 / HALF_LIFE_H) for r in rows)
    return heat, len(rows)


def refresh(conn, tid: int, now: int | None = None) -> None:
    now = int(time.time()) if now is None else now
    heat, n = heat_of(conn, tid, now)
    with db.tx(conn):
        conn.execute("UPDATE topics SET heat = ?, sources = ?, heat_at = ? WHERE id = ?", (heat, n, now, tid))
        conn.execute("INSERT INTO heat_log (topic, at, heat) VALUES (?, ?, ?)", (tid, now, heat))


def prune_heat(conn, now: int | None = None) -> int:
    """The heat log keeps a week: the Dashboard draws 48 hours."""
    now = int(time.time()) if now is None else now
    return conn.execute("DELETE FROM heat_log WHERE at < ?", (now - 7 * 86400,)).rowcount


def refresh_due(conn, now: int | None = None) -> int:
    """Open topics whose heat is an hour old, or that gained a copy since it was worked out."""
    now = int(time.time()) if now is None else now
    ids = [r[0] for r in conn.execute(
        "SELECT t.id FROM topics t WHERE t.closed = 0 AND (t.heat_at IS NULL OR t.heat_at < ? OR EXISTS ("
        "SELECT 1 FROM items s JOIN items c ON c.story = s.id WHERE s.topic = t.id AND c.read_at > t.heat_at))",
        (now - HEAT_EVERY,))]
    for t in ids:
        refresh(conn, t, now)
    return len(ids)


def burns(t) -> bool:
    """By the heat as it is shown, to one decimal: a phone's copy follows no finer change (carried.py)."""
    return round(t["heat"], 1) >= settings.value("burn_heat") and t["sources"] >= MIN_SOURCES_TO_BURN


def not_this(conn, item_id: int, now: int | None = None) -> int | None:
    """Move a story out of its topic into one of its own; the new topic id, None when it was alone."""
    now = int(time.time()) if now is None else now
    with db.tx(conn):
        item = conn.execute("SELECT * FROM items WHERE id = ? AND story = id AND topic IS NOT NULL",
                            (item_id,)).fetchone()
        if item is None:
            return None
        old = conn.execute("SELECT * FROM topics WHERE id = ?", (item["topic"],)).fetchone()
        if old["n"] <= 1:
            return None
        v = unpack(item["vector"])
        vsum = [a - b for a, b in zip(unpack(old["vsum"]), v)]
        conn.execute("UPDATE topics SET vsum = ?, n = n - 1 WHERE id = ?", (pack(vsum), old["id"]))
        conn.execute("INSERT INTO negatives (item, topic, similarity, model, at) VALUES (?, ?, ?, ?, ?)",
                     (item_id, old["id"], item["similarity"], item["model"], now))
        tid = _new(conn, item, v, item["model"], now)
    refresh(conn, old["id"], now)
    refresh(conn, tid, now)
    return tid


def reads(conn, sub: str) -> dict[int, int]:
    """Per topic the person opened, its articles then; it is read while that is all it has."""
    return dict(conn.execute("SELECT topic, n FROM topic_reads WHERE sub = ?", (sub,)).fetchall())


def mark_read(conn, sub: str, tid: int, n: int, now: int | None = None) -> None:
    now = int(time.time()) if now is None else now
    conn.execute("INSERT INTO topic_reads (sub, topic, n, at) VALUES (?, ?, ?, ?) "
                 "ON CONFLICT (sub, topic) DO UPDATE SET n = excluded.n, at = excluded.at", (sub, tid, n, now))
