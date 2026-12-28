"""What the pages and the feeds read: topics, and stories while no model groups them.

A story is the first qualified item and every later item that deduped into it (`items.story`);
its sources are the feeds those items came from. A topic is a set of stories (hmnews/topics.py).
With `embed.text` off there are no topics, and Now and the dashboard feed list stories by time.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from . import settings, topics as topic_engine

DAY = 86400
WINDOW = 30   # days a list shows before More, and a phone carries (views.py, carried.py)
PAGE = 50     # entries of a page of Now
NOT_MUTED = "NOT EXISTS (SELECT 1 FROM muted m WHERE m.topic = {} AND m.owner IN ('', ?))"


class BadCursor(ValueError):
    """An `after` this list never answered."""


def cursor(after: str | None) -> tuple[int, int] | None:
    """`<time>.<id>` of the last entry read: a list goes on from there, whatever joined meanwhile."""
    if after is None:
        return None
    m = re.fullmatch(r"(\d{1,18})\.(\d{1,18})", after, re.ASCII)
    if m is None:
        raise BadCursor(after)
    return int(m[1]), int(m[2])


def paged(rows: list, limit: int, at: str) -> tuple[list[dict], str | None]:
    """(one page, the next page's `after`) of `limit + 1` rows read."""
    got = [dict(r) for r in rows[:limit]]
    return got, f"{got[-1][at]}.{got[-1]['id']}" if len(rows) > limit else None


def _only(ids: set[int] | None) -> tuple[str, ...]:
    return () if ids is None else (json.dumps(sorted(ids)),)


def stories(conn, since: int, section: str | None = None, limit: int = 200) -> list[dict]:
    """Stories first read since `since`, newest first; each with every source that carried it."""
    sql = ("SELECT i.id, i.title, i.url, i.published_at, i.read_at, f.section FROM items i "
           "JOIN feeds f ON f.id = i.feed_id WHERE i.state = 'qualified' AND i.story = i.id AND i.read_at >= ?")
    args: list = [since]
    if section is not None:
        sql += " AND f.section = ?"
        args.append(section)
    sql += " ORDER BY COALESCE(i.published_at, i.read_at) DESC, i.id DESC LIMIT ?"
    args.append(limit)
    return with_sources(conn, [dict(r) for r in conn.execute(sql, args)])


def story_page(conn, after: str | None = None, limit: int = PAGE, only: set[int] | None = None) -> tuple[list[dict], str | None]:
    """Every story, or those in `only`, newest first, a page at a time: Now while no model groups them."""
    at = cursor(after)
    rows = conn.execute(
        "SELECT i.id, i.title, i.url, i.published_at, i.read_at, COALESCE(i.published_at, i.read_at) AS at FROM items i "
        "WHERE i.state = 'qualified' AND i.story = i.id"
        + (" AND (COALESCE(i.published_at, i.read_at), i.id) < (?, ?)" if at else "")
        + (" AND i.id IN (SELECT value FROM json_each(?))" if only is not None else "")
        + " ORDER BY COALESCE(i.published_at, i.read_at) DESC, i.id DESC LIMIT ?",
        (*(at or ()), *_only(only), limit + 1)).fetchall()
    got, more = paged(rows, limit, "at")
    return with_sources(conn, got), more


def with_sources(conn, out: list[dict]) -> list[dict]:
    for s in out:
        s["sources"] = [dict(r) for r in conn.execute(
            "SELECT i.url, COALESCE(NULLIF(f.title, ''), f.url) AS feed FROM items i JOIN feeds f ON f.id = i.feed_id "
            "WHERE i.story = ? AND i.state = 'qualified' ORDER BY i.id", (s["id"],))]
    return out


def grouped() -> bool:
    """True when a model groups stories into topics."""
    return settings.purpose("embed.text").get("backend", "none") != "none"


def topics(conn, since: int, section: str | None = None, limit: int = 100) -> list[dict]:
    """Topics joined since `since`, hottest first; each with its sources (one link per feed, the
    feed's first article) and, with `section`, only topics a feed of that section carried."""
    sql = "SELECT * FROM topics t WHERE t.last_join_at >= ?"
    args: list = [since]
    if section is not None:
        sql += (" AND EXISTS (SELECT 1 FROM items s JOIN items c ON c.story = s.id JOIN feeds f ON f.id = c.feed_id "
                "WHERE s.topic = t.id AND c.state = 'qualified' AND f.section = ?)")
        args.append(section)
    sql += " ORDER BY t.heat DESC, t.last_join_at DESC LIMIT ?"
    args.append(limit)
    return drawn(conn, conn.execute(sql, args), section)


def topic_page(conn, sub: str, after: str | None = None, limit: int = PAGE, less: set[int] = frozenset(),
               only: set[int] | None = None, muted: bool = False) -> tuple[list[dict], str | None]:
    """Every topic the person has not muted (`muted`: those they have), last joined first, a page at a time, without those in `less`;
    with `only`, no others than those (hmnews/search.py)."""
    at = cursor(after)
    rows = conn.execute(
        f"SELECT * FROM topics t WHERE {'NOT ' if muted else ''}({NOT_MUTED.format('t.id')})"
        + (" AND (t.last_join_at, t.id) < (?, ?)" if at else "")
        + (f" AND t.id NOT IN ({','.join(str(int(i)) for i in less)})" if less else "")
        + (" AND t.id IN (SELECT value FROM json_each(?))" if only is not None else "")
        + " ORDER BY t.last_join_at DESC, t.id DESC LIMIT ?", (sub, *(at or ()), *_only(only), limit + 1)).fetchall()
    got, more = paged(rows, limit, "last_join_at")
    return drawn(conn, got), more


def burning(conn, sub: str, limit: int = PAGE) -> list[dict]:
    """The open topics that burn and the person has not muted, hottest first."""
    rows = conn.execute(f"SELECT * FROM topics t WHERE t.closed = 0 AND t.heat >= ? AND {NOT_MUTED.format('t.id')} "
                        "ORDER BY t.heat DESC, t.id DESC", (settings.value("burn_heat") - 0.05, sub))
    return drawn(conn, [t for t in rows if topic_engine.burns(t)][:limit])


def unread(conn, sub: str) -> set[int]:
    """The topics of the carried window the person has not opened since their last article."""
    return {r[0] for r in conn.execute(
        "SELECT t.id FROM topics t WHERE t.last_join_at >= ? AND NOT EXISTS "
        "(SELECT 1 FROM topic_reads r WHERE r.sub = ? AND r.topic = t.id AND r.n >= t.n)", (int(time.time()) - WINDOW * DAY, sub))}


def muted_count(conn, sub: str, since: int) -> int:
    return conn.execute("SELECT count(DISTINCT m.topic) FROM muted m JOIN topics t ON t.id = m.topic "
                        "WHERE m.owner IN ('', ?) AND t.last_join_at >= ?", (sub, since)).fetchone()[0]


def drawn(conn, rows, section: str | None = None) -> list[dict]:
    """Topic rows with what a page shows of them: whether they burn, the headline, the sources."""
    out = [dict(r) for r in rows]
    for t in out:
        t["burns"] = topic_engine.burns(t)
        t["d"] = json.loads(t["digest"]) if t.get("digest") else None
        t["headline"] = t["d"]["headline"] if t["d"] else t["title"]
        t["sources_list"] = sources(conn, t["id"], section)
    return out


def sources(conn, tid: int, section: str | None = None) -> list[dict]:
    """One entry per feed: its first qualified article in the topic, with the feed's name."""
    sql = ("SELECT c.url, c.title, COALESCE(NULLIF(f.title, ''), f.url) AS feed, f.section, "
           "MIN(COALESCE(c.published_at, c.read_at)) AS at FROM items s JOIN items c ON c.story = s.id "
           "AND +c.state = 'qualified' JOIN feeds f ON f.id = c.feed_id WHERE s.topic = ?")
    args: list = [tid]
    if section is not None:
        sql += " AND f.section = ?"
        args.append(section)
    return [dict(r) for r in conn.execute(sql + " GROUP BY c.feed_id ORDER BY at, c.id", args)]


def articles(conn, tid: int) -> list[dict]:
    """Every qualified article of a topic: its stories, each with similarity to the centre, and copies."""
    return [dict(r) for r in conn.execute(
        "SELECT c.id, c.url, c.title, c.story, s.similarity, COALESCE(c.published_at, c.read_at) AS at, "
        "COALESCE(NULLIF(f.title, ''), f.url) AS feed FROM items s JOIN items c ON c.story = s.id "
        "AND +c.state = 'qualified' JOIN feeds f ON f.id = c.feed_id WHERE s.topic = ? "
        "ORDER BY s.similarity DESC, s.id, c.id", (tid,))]


def ungrouped(conn, since: int) -> int:
    """Stories of the window still waiting for their vector."""
    return conn.execute("SELECT count(*) FROM items WHERE state = 'qualified' AND story = id AND topic IS NULL "
                        "AND read_at >= ?", (since,)).fetchone()[0]


def dash(conn, now: int | None = None) -> dict:
    """The LAN dashboard feed, in the shape hmaut's `sensor.common_rss_output` carries
    (docs/architecture.md, Outputs): `items` [{section, headline, url}], `text` the markdown the HA automation
    built (`### Section`, then `- [headline](url)`), `updated` ISO time. Sections in the order of
    `dash_sections`, or every section by name when it is empty. Grouped, a section's entries are
    its hottest topics, under the digest's headline once there is one; otherwise its newest stories."""
    now = int(time.time()) if now is None else now
    per = settings.value("dash_per_section")
    names = settings.sections() or [r[0] for r in conn.execute(
        "SELECT DISTINCT section FROM feeds WHERE section != '' ORDER BY section")]
    items, lines = [], []
    for sec in names:
        if grouped():   # the hottest topics a feed of this section carried, linked to that feed's article
            got = [{"title": t["headline"], "url": t["sources_list"][0]["url"]}
                   for t in topics(conn, now - DAY, sec, per) if t["sources_list"]]
        else:
            got = stories(conn, now - DAY, sec, per)
        if not got:
            continue
        lines.append(f"### {sec}")
        for s in got:
            items.append({"section": sec, "headline": s["title"], "url": s["url"]})
            lines.append(f"- [{_md(s['title'])}]({s['url']})")
        lines.append("")
    return {"items": items, "text": "\n".join(lines).strip(),
            "updated": datetime.fromtimestamp(now, timezone.utc).isoformat().replace("+00:00", "Z")}


def _md(s: str) -> str:
    """A headline inside markdown link text: brackets would end the link."""
    return s.replace("[", "(").replace("]", ")")


def opened(conn, tid: int, article: int | None = None) -> str | None:
    """Where the headline of a topic leads: the article it names, when that is one of the topic's, else the topic's
    first source. Only an address stored for this topic, and only a web one; None when it has none."""
    urls = [r[0] for r in conn.execute("SELECT c.url FROM items c JOIN items s ON s.id = c.story WHERE c.id = ? "
                                       "AND s.topic = ? AND c.state = 'qualified'", (article, tid))] if article else []
    urls += [s["url"] for s in sources(conn, tid)]
    return next((u for u in urls if web_address(u)), None)


def web_address(u: str) -> bool:
    try:
        p = urlsplit(u)
        return p.scheme in ("http", "https") and bool(p.hostname)
    except ValueError:
        return False
