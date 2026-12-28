"""Search over what the lists show: a topic by its headline, its digest, the titles of its articles and the
names of their feeds; a story by its title and feeds while nothing groups them.

Every word asked for must be found, folded as a rule's (rules.fold), anywhere in those texts together. A word
of three letters or more is found inside a longer one, so *wahl* finds *Bundestagswahl* and *выбор* finds
*выборы*; a shorter one only whole, or *ai* would find *said*. It is a match, never a likeness (spec.md §11
`search`). Order, muting and paging are the lists' own: they read `hits` as the entries they may show.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from . import mount, news, rules

LONGEST = 200   # characters of a question
WHOLE = 2       # a word this short is matched whole
ROWS, MOST = 20, 50   # rows HMC's search gets, and the most it may ask for

_fold = lru_cache(maxsize=32768)(rules.fold)


def asked(q: str | None) -> str:
    """The question as it is searched and shown: one line, bounded; '' is no question."""
    return " ".join((q or "")[:LONGEST].split())


def hits(conn, q: str, grouped: bool | None = None) -> set[int]:
    """The ids of the topics that hold every word of `q`, or of the stories while nothing groups them."""
    grouped = news.grouped() if grouped is None else grouped
    words = [re.compile(rf"(?<!\w){re.escape(w)}(?!\w)" if len(w) <= WHOLE else re.escape(w)) for w in rules.fold(q).split()]
    texts: dict[int, set[str]] = {}
    if not words:
        return set()
    if grouped:
        for t in conn.execute("SELECT id, title, digest FROM topics"):
            texts[t["id"]] = {t["title"] or "", _digest(t["digest"])}
    for a in conn.execute(f"SELECT {'s.topic' if grouped else 's.id'} AS id, c.title, COALESCE(NULLIF(f.title, ''), f.url) AS feed "
                          "FROM items c JOIN items s ON s.id = c.story JOIN feeds f ON f.id = c.feed_id WHERE c.state = 'qualified'"
                          + (" AND s.topic IS NOT NULL" if grouped else "")):
        texts.setdefault(a["id"], set()).update((a["title"] or "", a["feed"]))
    return {i for i, held in texts.items() if _holds("\n".join(map(_fold, held)), words)}


def _holds(text: str, words: list[re.Pattern]) -> bool:
    return all(w.search(text) for w in words)


@lru_cache(maxsize=8192)
def _digest(raw: str | None) -> str:
    """A digest's words as the pages show them."""
    d = json.loads(raw) if raw else {}
    return "\n".join([d.get("headline") or "", d.get("summary") or "", d.get("where") or "", *(d.get("who") or []),
                      *(f["text"] for f in d.get("facts") or [])])


def rows(conn, sub: str, q: str, limit: int) -> dict:
    """HMC's search (spec.md §11 `search`): the topics as Now orders them, whether or not a model groups new ones."""
    got, _ = news.topic_page(conn, sub, None, max(1, min(limit, MOST)), only=hits(conn, q, True))
    return {"partial": False, "rows": [
        {"from": {"app": mount.NAME, "uri": f"hm://{mount.NAME}/topic/{t['id']}", "label": t["headline"] or t["title"] or "HMNews"},
         "snippet": (t["d"]["summary"] if t["d"] else ", ".join(s["feed"] for s in t["sources_list"]))[:300]} for t in got]}
