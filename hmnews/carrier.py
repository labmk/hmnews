"""The `hm-news/1` file a digest makes (docs/architecture.md, "Routing"; hmkit contract/spec.md §11
"The news carrier").

Every digest version a topic gets is stored once, in the transaction that stores the digest: the
bytes (`carried`) and the `added` event HMC pulls (`events`). Storing the bytes, not rebuilding them
on request, is what makes `file` answer the sha256 its event named, and what makes the same digest
the same file (HMC's duplicate check) however often it is asked.

A file holds the digest and links, never an article's text: the articles belong to their publishers
and a receiver needs the event, not the story. The topic's qualified articles are its sources, as
`{title, url, feed}`; a fact is its text only (the article ids it cites mean nothing outside this app).
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3

from . import mount, news, settings

MEDIA_TYPE = "application/vnd.hm.news+json"
MAX_BYTES = 64 * 1024   # spec.md §11: a file over it is no hm-news/1
SOURCES = 20
_URL = re.compile(r"https?://\S{1,2000}")
_LANG = re.compile(r"[a-z]{2}")


def uri(carried_id: int) -> str:
    return f"hm://{mount.NAME}/digest/{carried_id}"


def topic_uri(tid: int) -> str:
    return f"hm://{mount.NAME}/topic/{tid}"


def encode(doc: dict) -> bytes:
    """The one serialisation: the same digest is the same bytes, so the same sha256."""
    return json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sources(conn: sqlite3.Connection, tid: int) -> list[dict]:
    """The topic's qualified articles as links, most central first, one per address, at most SOURCES."""
    out, seen = [], set()
    for a in news.articles(conn, tid):
        if a["url"] in seen or not _URL.fullmatch(a["url"]):
            continue
        seen.add(a["url"])
        out.append({"title": (a["title"] or "")[:200], "url": a["url"], "feed": (a["feed"] or "")[:200]})
        if len(out) == SOURCES:
            break
    return out


def build(conn: sqlite3.Connection, tid: int, d: dict, now: int) -> tuple[dict, bytes] | None:
    """The document and its bytes for topic `tid` at digest `d`, or None when no article of it has an
    address to link (a file without a source is no hm-news/1)."""
    srcs = sources(conn, tid)
    lang = (settings.value("digest_language") or "en").strip().lower()
    doc = {"schema": "hm-news/1", "topic": topic_uri(tid),
           "kind": d.get("kind") if d.get("kind") in settings.KINDS else "other",
           "headline": d["headline"], "summary": d["summary"], "facts": [f["text"] for f in d.get("facts", [])],
           "where": d.get("where"), "who": d.get("who", []), "published": now,
           "language": lang if _LANG.fullmatch(lang) else "en", "machine_written": True, "sources": srcs}
    while srcs:
        body = encode(doc)
        if len(body) <= MAX_BYTES:
            return doc, body
        srcs.pop()   # long titles in a long script: fewer links rather than no file
    return None


def add(conn: sqlite3.Connection, tid: int, d: dict, version: int, now: int) -> int | None:
    """Store the file of a digest just written and its `added` event; the carried id, None when there
    is nothing to carry. In the caller's transaction, so a digest and its file appear together."""
    built = build(conn, tid, d, now)
    if built is None:
        return None
    doc, body = built
    sha = hashlib.sha256(body).hexdigest()
    cur = conn.execute("INSERT INTO carried (topic, version, kind, sha256, body, at) VALUES (?, ?, ?, ?, ?, ?)",
                       (tid, version, doc["kind"], sha, body, now))
    conn.execute("INSERT INTO events (at, type, sha256, uri, label, person, via) VALUES (?, 'added', ?, ?, ?, ?, 'bot')",
                 (now, sha, uri(cur.lastrowid), doc["headline"], mount.NAME))
    return cur.lastrowid


def latest(conn: sqlite3.Connection, tid: int):
    """The topic's newest carried row, or None."""
    return conn.execute("SELECT * FROM carried WHERE topic = ? ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
