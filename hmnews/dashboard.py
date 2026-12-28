"""The Dashboard (docs/architecture.md, Outputs): what the page draws and what
Prometheus scrapes, worked out once here so the two never disagree.

- **Burning**: the topics of the last 48 hours that burn, each with its heat line over those 48
  hours from `heat_log` (one point per refresh, about hourly).
- **Feeds**: per feed, the items offered and read in full in the last 48 hours, and the rate.
- **Queue**: items waiting to be read, stories waiting for their vector, topics waiting for a digest.
- **Model time**: the mean embed time per article and digest time per topic over 48 hours.

`metrics` is the same numbers as a Prometheus exposition (contract §12): gauges only, every one a
current value, so a restart loses nothing.
"""
from __future__ import annotations

import time

from . import digest, news, topics

WINDOW = 48 * 3600

# name -> help: the series HMC's monitoring charts (contract §12 `series`), in the order declared.
SERIES = {
    "hmnews_feeds": "feeds on the list",
    "hmnews_queue_reading": "items waiting to be read",
    "hmnews_queue_grouping": "stories waiting to be grouped into topics",
    "hmnews_queue_digest": "topics waiting for a digest",
    "hmnews_topics_open": "open topics",
    "hmnews_topics_burning": "topics burning now",
    "hmnews_qualified_48h": "articles read in full in the last 48 hours",
    "hmnews_refused_48h": "items refused in the last 48 hours",
    "hmnews_embed_ms": "mean grouping model time per article, last 48 hours, ms",
    "hmnews_digest_ms": "mean digest model time per topic, last 48 hours, ms",
}


def queue(conn) -> dict:
    one = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
    waiting_digest = sum(1 for t in conn.execute(
        "SELECT id, digest_version, digest_articles FROM topics WHERE closed = 0 AND sources >= ?",
        (digest.MIN_SOURCES,))
        if (t["digest_version"] == 0 and t["digest_articles"] == 0)
        or digest.articles_count(conn, t["id"]) - t["digest_articles"] >= digest.GROWTH)
    return {"reading": one("SELECT count(*) FROM items WHERE state IN ('waiting', 'reading')"),
            "grouping": one("SELECT count(*) FROM items WHERE state = 'qualified' AND story = id AND topic IS NULL")
            if news.grouped() else 0,
            "digest": waiting_digest}


def feeds(conn, now: int) -> list[dict]:
    """Per feed over 48 hours: offered, read in full, the rate in percent (None with nothing offered)."""
    out = []
    for r in conn.execute(
            "SELECT f.id, COALESCE(NULLIF(f.title, ''), f.url) AS name, f.last_reason, "
            "count(i.id) AS offered, sum(i.state = 'qualified') AS qualified FROM feeds f "
            "LEFT JOIN items i ON i.feed_id = f.id AND i.created_at >= ? GROUP BY f.id ORDER BY name",
            (now - WINDOW,)):
        offered, ok = r["offered"], r["qualified"] or 0
        out.append({"id": r["id"], "name": r["name"], "offered": offered, "qualified": ok,
                    "rate": round(100 * ok / offered) if offered else None, "last_reason": r["last_reason"]})
    return out


def burning(conn, now: int) -> list[dict]:
    """The burning topics of the window, hottest first, each with its heat points [(at, heat)]."""
    out = []
    for t in news.topics(conn, now - WINDOW):
        if not t["burns"]:
            continue
        t["points"] = [(r[0], r[1]) for r in conn.execute(
            "SELECT at, heat FROM heat_log WHERE topic = ? AND at >= ? ORDER BY at", (t["id"], now - WINDOW))]
        out.append(t)
    return out


def model_ms(conn, now: int) -> tuple[int | None, int | None]:
    e = conn.execute("SELECT avg(embed_ms) FROM items WHERE read_at >= ?", (now - WINDOW,)).fetchone()[0]
    d = conn.execute("SELECT avg(digest_ms) FROM topics WHERE digest_at >= ?", (now - WINDOW,)).fetchone()[0]
    return (None if e is None else round(e)), (None if d is None else round(d))


def numbers(conn, now: int | None = None) -> dict:
    """Every series' current value."""
    now = int(time.time()) if now is None else now
    q = queue(conn)
    one = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
    embed_ms, digest_ms = model_ms(conn, now)
    return {
        "hmnews_feeds": one("SELECT count(*) FROM feeds"),
        "hmnews_queue_reading": q["reading"],
        "hmnews_queue_grouping": q["grouping"],
        "hmnews_queue_digest": q["digest"],
        "hmnews_topics_open": one("SELECT count(*) FROM topics WHERE closed = 0"),
        "hmnews_topics_burning": sum(1 for t in conn.execute("SELECT heat, sources FROM topics WHERE closed = 0")
                                     if topics.burns(t)),
        "hmnews_qualified_48h": one("SELECT count(*) FROM items WHERE state = 'qualified' AND read_at >= ?",
                                    now - WINDOW),
        "hmnews_refused_48h": one("SELECT count(*) FROM items WHERE state = 'refused' AND created_at >= ?",
                                  now - WINDOW),
        "hmnews_embed_ms": embed_ms or 0,
        "hmnews_digest_ms": digest_ms or 0,
    }


def exposition(conn, version: str) -> str:
    """Prometheus text format 0.0.4: the declared gauges and the build's version as a label."""
    lines = []
    for name, value in numbers(conn).items():
        lines += [f"# HELP {name} {SERIES[name]}", f"# TYPE {name} gauge", f"{name} {value}"]
    lines += ["# HELP hmnews_build_info the running version", "# TYPE hmnews_build_info gauge",
              f'hmnews_build_info{{version="{version}"}} 1']
    return "\n".join(lines) + "\n"


def sparkline(points: list[tuple[int, float]], now: int, w: int = 160, h: int = 32) -> str:
    """An inline SVG of heat over the 48-hour window: drawn on the server, no script. Empty with
    fewer than two points."""
    if len(points) < 2:
        return ""
    top = max(p[1] for p in points) or 1
    xy = " ".join(f"{(at - (now - WINDOW)) / WINDOW * w:.1f},{h - 2 - heat / top * (h - 4):.1f}" for at, heat in points)
    return (f'<svg class="spark" viewBox="0 0 {w} {h}" width="{w}" height="{h}" aria-hidden="true" focusable="false">'
            f'<polyline points="{xy}" fill="none" stroke="currentColor" stroke-width="2" '
            f'stroke-linejoin="round" stroke-linecap="round"/></svg>')
