"""Feeds: add, discover, poll, OPML (docs/architecture.md, Processing pipeline steps 1 and 2).

Polling stores what a feed offered as `waiting` items and nothing more: the worker reads them one
at a time (hmnews/reader.py). An item is new when its key (sha256 of the canonical URL) is new
for that feed, so a feed that re-sends its archive adds nothing twice.

A failing feed waits longer each time, doubling from `poll_minutes` to six hours; one answer
puts it back on its interval.
"""
from __future__ import annotations

import calendar
import hashlib
import html
import re
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import feedparser

from . import db, mount, settings
from .fetch import Fetcher, Refused

FEED_TYPES = ("application/rss+xml", "application/atom+xml", "application/feed+json", "application/xml",
              "text/xml", "application/rdf+xml")
ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.9, */*;q=0.5"
MAX_BACKOFF = 6 * 3600
TRACKING = re.compile(r"^(utm_[a-z]+|fbclid|gclid|mc_cid|mc_eid|ocid|cmpid|ref_src)$", re.I)


class Invalid(Exception):
    """A feed that cannot be added, with the reason in words."""


def canonical(url: str) -> str:
    """Scheme and host lower-cased, fragment and tracking parameters dropped, the default port gone."""
    p = urlsplit(url.strip())
    host = (p.hostname or "").lower()
    port = f":{p.port}" if p.port and (p.scheme, p.port) not in (("http", 80), ("https", 443)) else ""
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)])
    return urlunsplit((p.scheme.lower(), host + port, p.path or "/", query, ""))


def key(url: str) -> str:
    return hashlib.sha256(canonical(url).encode()).hexdigest()


class _Alternates(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and "alternate" in (a.get("rel") or "").lower().split() \
                and (a.get("type") or "").lower() in FEED_TYPES and a.get("href"):
            self.found.append(a["href"])


def _is_feed(parsed) -> bool:
    return bool(parsed.get("version")) or bool(parsed.entries)


def discover(fetcher: Fetcher, url: str) -> tuple[str, str]:
    """The feed URL and its title for `url`: the feed itself, or the first feed a page links to."""
    try:
        r = fetcher.get(url, accept=ACCEPT)
    except Refused as e:
        raise Invalid(f"could not fetch it ({e})")
    if r.status != 200:
        raise Invalid(f"it answered {r.status}")
    parsed = feedparser.parse(r.body)
    if _is_feed(parsed):
        return r.url, parsed.feed.get("title", "")
    finder = _Alternates()
    finder.feed(r.text())
    for href in finder.found:
        feed_url = urljoin(r.url, href)
        try:
            f = fetcher.get(feed_url, accept=ACCEPT)
        except Refused:
            continue
        p = feedparser.parse(f.body)
        if f.status == 200 and _is_feed(p):
            return f.url, p.feed.get("title", "")
    raise Invalid("it is neither a feed nor a page that links to one")


def add(conn, url: str, section: str = "", title: str = "") -> int:
    """A feed row, due at once; the worker fetches it within seconds. Raises Invalid on a duplicate."""
    url = url.strip()
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise Invalid("a feed is an http or https URL")
    with db.tx(conn):
        if conn.execute("SELECT 1 FROM feeds WHERE url = ?", (url,)).fetchone():
            raise Invalid("that feed is already on the list")
        cur = conn.execute("INSERT INTO feeds (url, title, section, created_at) VALUES (?, ?, ?, ?)",
                           (url, title.strip(), section.strip(), int(time.time())))
    return cur.lastrowid


def _when(entry) -> int | None:
    for k in ("published_parsed", "updated_parsed"):
        t = entry.get(k)
        if t:
            return calendar.timegm(t)
    return None


def _plain(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def poll(conn, fetcher: Fetcher, feed_id: int, now: int | None = None) -> int:
    """Fetch one feed and store its new items as `waiting`; the number of new items."""
    now = int(time.time()) if now is None else now
    f = conn.execute("SELECT * FROM feeds WHERE id = ?", (feed_id,)).fetchone()
    if not f:
        return 0
    interval = settings.value("poll_minutes") * 60
    cond = {}
    if f["etag"]:
        cond["If-None-Match"] = f["etag"]
    if f["modified"]:
        cond["If-Modified-Since"] = f["modified"]
    try:
        r = fetcher.get(f["url"], accept=ACCEPT, headers=cond)
        if r.status not in (200, 304):
            raise Refused("http", str(r.status))
    except Refused as e:
        backoff = min(interval * 2 ** (f["failures"] + 1), MAX_BACKOFF)
        with db.tx(conn):
            conn.execute("UPDATE feeds SET fetched_at = ?, next_at = ?, failures = failures + 1, status = ? "
                         "WHERE id = ?", (now, now + backoff, str(e)[:200], feed_id))
        return 0
    new = 0
    with db.tx(conn):
        if r.status == 200:
            parsed = feedparser.parse(r.body)
            if not f["title"] and parsed.feed.get("title"):
                conn.execute("UPDATE feeds SET title = ? WHERE id = ?", (parsed.feed["title"][:200], feed_id))
            if not f["site"] and parsed.feed.get("link"):
                conn.execute("UPDATE feeds SET site = ? WHERE id = ?", (parsed.feed["link"][:500], feed_id))
            for e in parsed.entries:
                link = e.get("link")
                if not link or urlsplit(link).scheme not in ("http", "https"):
                    continue
                link = urljoin(r.url, link)
                cur = conn.execute(
                    "INSERT OR IGNORE INTO items (feed_id, key, url, title, summary, author, published_at, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (feed_id, key(link), canonical(link), _plain(e.get("title", ""))[:500],
                     _plain(e.get("summary", ""))[:5000], (e.get("author") or None), _when(e), now))
                new += cur.rowcount
        conn.execute("UPDATE feeds SET fetched_at = ?, next_at = ?, failures = 0, status = ?, etag = ?, "
                     "modified = ?, offered = offered + ? WHERE id = ?",
                     (now, now + interval, "ok" if r.status == 200 else "not modified",
                      r.headers.get("etag") or f["etag"], r.headers.get("last-modified") or f["modified"],
                      new, feed_id))
    return new


def due(conn, now: int | None = None) -> int | None:
    now = int(time.time()) if now is None else now
    row = conn.execute("SELECT id FROM feeds WHERE next_at <= ? ORDER BY next_at, id LIMIT 1", (now,)).fetchone()
    return row["id"] if row else None


def import_opml(conn, raw: bytes) -> tuple[int, int]:
    """(added, skipped) from an OPML file: every outline with an `xmlUrl`; its section is its own
    `category` or the text of the outline it sits in."""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise Invalid(f"not an OPML file ({e})")
    body = root.find("body")
    if root.tag != "opml" or body is None:
        raise Invalid("not an OPML file (no <opml><body>)")
    added = skipped = 0

    def walk(node, section: str):
        nonlocal added, skipped
        for o in node.findall("outline"):
            url = o.get("xmlUrl")
            if url:
                try:
                    add(conn, url, (o.get("category") or section).strip("/ "), o.get("title") or o.get("text") or "")
                    added += 1
                except Invalid:
                    skipped += 1
            else:
                walk(o, o.get("text") or o.get("title") or section)

    walk(body, "")
    return added, skipped


def export_opml(conn) -> bytes:
    """Every feed, grouped by section, the way import reads it back."""
    root = ET.Element("opml", version="2.0")
    head = ET.SubElement(root, "head")
    ET.SubElement(head, "title").text = f"{mount.DISPLAY} feeds"
    body = ET.SubElement(root, "body")
    groups: dict[str, ET.Element] = {}
    for f in conn.execute("SELECT * FROM feeds ORDER BY section, title, id"):
        parent = body
        if f["section"]:
            parent = groups.get(f["section"])
            if parent is None:
                parent = groups[f["section"]] = ET.SubElement(body, "outline", text=f["section"])
        attrs = {"type": "rss", "text": f["title"] or f["url"], "xmlUrl": f["url"]}
        if f["site"]:
            attrs["htmlUrl"] = f["site"]
        ET.SubElement(parent, "outline", attrs)
    return b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode").encode()
