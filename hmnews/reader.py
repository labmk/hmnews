"""Read and qualify one item (docs/architecture.md, steps 3 to 5 and "Qualification rules").

An article qualifies only when the app has read it: the page fetched (200, HTML, within the cap),
`trafilatura` found the article's own text, long enough, not the RSS summary again, not behind a
paywall, and published within `max_age_days`. Every refusal keeps its reason on the item and on
the feed, so a feed is measured by its qualification rate, not its item count.

Dedupe: the same canonical URL (the page's `rel=canonical` wins over the feed's link) or a
near-identical body (SimHash, Hamming distance ≤ 3, among the last 72 h) is one story; every
source stays, each item pointing at the story's first item.
"""
from __future__ import annotations

import calendar
import hashlib
import json
import logging
import re
import time

from . import db, feeds, settings
from .fetch import Fetcher, Refused, Transient

log = logging.getLogger("hmnews.reader")

HTML_TYPES = ("text/html", "application/xhtml+xml")
ACCEPT = "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1"
SUMMARY_OVERLAP = 0.9
PAYWALL_WORDS = 300
SIMHASH_MAX = 3
STORY_WINDOW = 72 * 3600
RETRIES = 3
RETRY_AFTER = 15 * 60
# The last sentence a teaser page ends on before the wall. Lower-case, matched at the end of the text.
PAYWALL_TAILS = (
    "subscribe to continue reading", "to continue reading, subscribe", "this article is for subscribers",
    "subscribe to read", "sign in to continue reading", "already a subscriber",
    "jetzt weiterlesen", "weiterlesen mit", "jetzt abonnieren", "dieser artikel ist nur für abonnenten",
    "mit plus weiterlesen", "exklusiv für abonnenten",
)
FREE_FALSE = re.compile(r'"isAccessibleForFree"\s*:\s*(false|"false"|"False")')
WORD = re.compile(r"\w+", re.U)


def words(text: str) -> list[str]:
    return WORD.findall(text.lower())


def simhash(text: str) -> int:
    """64-bit SimHash over word 3-shingles, as a signed int so SQLite stores it."""
    w = words(text)
    v = [0] * 64
    for i in range(max(1, len(w) - 2)):
        h = int.from_bytes(hashlib.blake2b(" ".join(w[i:i + 3]).encode(), digest_size=8).digest(), "big")
        for b in range(64):
            v[b] += 1 if h >> b & 1 else -1
    out = sum(1 << b for b in range(64) if v[b] > 0)
    return out - (1 << 64) if out >= 1 << 63 else out


def distance(a: int, b: int) -> int:
    return bin((a ^ b) & (1 << 64) - 1).count("1")


def overlap(text: str, summary: str) -> float:
    """The share of the text's word pairs that the RSS summary already holds."""
    t, s = words(text), words(summary)
    tp = {(t[i], t[i + 1]) for i in range(len(t) - 1)}
    if not tp:
        return 1.0
    sp = {(s[i], s[i + 1]) for i in range(len(s) - 1)}
    return len(tp & sp) / len(tp)


def extract(html: str, url: str) -> dict:
    """trafilatura's text and metadata; {} when it found no article."""
    import trafilatura
    out = trafilatura.extract(html, url=url, output_format="json", with_metadata=True,
                              include_comments=False, favor_precision=True)
    return json.loads(out) if out else {}


def _published(meta: dict) -> int | None:
    d = meta.get("date")
    if not d:
        return None
    try:
        return calendar.timegm(time.strptime(d[:10], "%Y-%m-%d"))
    except ValueError:
        return None


def qualify(item, page_html: str, meta: dict, now: int) -> str | None:
    """The refusal code for a read page, or None when it qualifies."""
    text = meta.get("text") or ""
    n = len(words(text))
    if not text:
        return "unreadable"
    if FREE_FALSE.search(page_html):
        return "paywall"
    tail = re.sub(r"\s+", " ", text[-300:].lower())
    if n < PAYWALL_WORDS and any(p in tail for p in PAYWALL_TAILS):
        return "paywall"
    if n < settings.value("min_words"):
        return "too_short"
    if item["summary"] and overlap(text, item["summary"]) >= SUMMARY_OVERLAP:
        return "summary_only"
    published = item["published_at"] or _published(meta)
    if published and now - published > settings.value("max_age_days") * 86400:
        return "too_old"
    return None


def next_waiting(conn, now: int | None = None):
    now = int(time.time()) if now is None else now
    with db.tx(conn):
        row = conn.execute("SELECT * FROM items WHERE state = 'waiting' AND next_try <= ? ORDER BY id LIMIT 1",
                           (now,)).fetchone()
        if row:
            conn.execute("UPDATE items SET state = 'reading' WHERE id = ?", (row["id"],))
    return row


def read(conn, fetcher: Fetcher, item, now: int | None = None) -> str:
    """Read one claimed item to its end state; the state it ended in."""
    now = int(time.time()) if now is None else now
    try:
        r = fetcher.get(item["url"], accept=ACCEPT)
        if r.status != 200:
            raise Refused("http", str(r.status))
        if r.type not in HTML_TYPES:
            raise Refused("not_html", r.type or "no type")
        page = r.text()
        meta = extract(page, r.url)
        reason = qualify(item, page, meta, now)
    except Transient as e:
        return _later(conn, item, e, now)
    except Refused as e:
        return _refuse(conn, item, e.reason, now)
    except Exception as e:   # a page that breaks the extractor is that page's problem, not the worker's
        log.warning("item %s unreadable: %s", item["id"], type(e).__name__)
        return _refuse(conn, item, "unreadable", now)
    if reason:
        return _refuse(conn, item, reason, now)
    return _accept(conn, item, r.url, meta, now)


def _later(conn, item, e: Refused, now: int) -> str:
    with db.tx(conn):
        if item["attempts"] + 1 >= RETRIES:
            conn.execute("UPDATE items SET state = 'refused', reason = ?, read_at = ?, attempts = attempts + 1 "
                         "WHERE id = ?", (e.reason, now, item["id"]))
            conn.execute("UPDATE feeds SET last_reason = ? WHERE id = ?", (e.reason, item["feed_id"]))
            return "refused"
        conn.execute("UPDATE items SET state = 'waiting', attempts = attempts + 1, next_try = ? WHERE id = ?",
                     (now + RETRY_AFTER * (item["attempts"] + 1), item["id"]))
    return "waiting"


def _refuse(conn, item, reason: str, now: int) -> str:
    with db.tx(conn):
        conn.execute("UPDATE items SET state = 'refused', reason = ?, read_at = ? WHERE id = ?",
                     (reason, now, item["id"]))
        conn.execute("UPDATE feeds SET last_reason = ? WHERE id = ?", (reason, item["feed_id"]))
    return "refused"


def _accept(conn, item, final_url: str, meta: dict, now: int) -> str:
    text = meta["text"]
    canon = meta.get("source") or final_url
    k = feeds.key(canon)
    sh = simhash(text)
    with db.tx(conn):
        # the page's canonical URL is the item's key, unless this feed already holds that key
        if k != item["key"] and not conn.execute("SELECT 1 FROM items WHERE feed_id = ? AND key = ?",
                                                 (item["feed_id"], k)).fetchone():
            conn.execute("UPDATE items SET key = ?, url = ? WHERE id = ?", (k, feeds.canonical(canon), item["id"]))
        else:
            k = item["key"]
        story = _story(conn, item["id"], k, sh, now)
        conn.execute("UPDATE items SET state = 'qualified', reason = NULL, text = ?, words = ?, lang = ?, "
                     "simhash = ?, story = ?, read_at = ?, title = CASE WHEN title = '' THEN ? ELSE title END, "
                     "author = COALESCE(author, ?), published_at = COALESCE(published_at, ?) WHERE id = ?",
                     (text, len(words(text)), meta.get("language"), sh, story, now, (meta.get("title") or "")[:500],
                      meta.get("author"), _published(meta), item["id"]))
        conn.execute("UPDATE feeds SET qualified = qualified + 1 WHERE id = ?", (item["feed_id"],))
    return "qualified"


def _story(conn, item_id: int, k: str, sh: int, now: int) -> int:
    row = conn.execute("SELECT story FROM items WHERE key = ? AND state = 'qualified' AND id != ? "
                       "ORDER BY id LIMIT 1", (k, item_id)).fetchone()
    if row:
        return row["story"]
    for r in conn.execute("SELECT story, simhash FROM items WHERE state = 'qualified' AND read_at >= ? "
                          "AND simhash IS NOT NULL AND id != ? ORDER BY id", (now - STORY_WINDOW, item_id)):
        if distance(r["simhash"], sh) <= SIMHASH_MAX:
            return r["story"]
    return item_id


def drop_old_text(conn, now: int | None = None) -> int:
    """Text past `keep_text_days` goes; the row, the link and the hash stay (docs/architecture.md, Data and storage)."""
    now = int(time.time()) if now is None else now
    with db.tx(conn):
        cur = conn.execute("UPDATE items SET text = NULL WHERE text IS NOT NULL AND read_at < ?",
                           (now - settings.value("keep_text_days") * 86400,))
    return cur.rowcount


def release_stale(conn) -> None:
    """An item left `reading` by a restart waits again."""
    with db.tx(conn):
        conn.execute("UPDATE items SET state = 'waiting' WHERE state = 'reading'")
