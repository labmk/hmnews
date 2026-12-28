"""One digest per topic (docs/architecture.md, step 9, Model fit).

Per topic, never per article: five article heads of 500 characters are about 700 tokens, a few
seconds on a hosted model and about a minute on the house's CPU; a summary per article would cost
many times that.

- When: a topic with at least 2 sources and no digest, or one that gained 2 articles since its
  last digest. A failed digest waits for the same growth before it is tried again, so a model
  that cannot answer one topic does not spend the day on it.
- What the model writes: `{headline, summary, kind, facts[], where, who[]}`; every fact names the
  article ids it came from, and a fact citing nothing it was given is dropped. The sources are
  the app's own list, never the model's.
- An invalid answer is retried once; then the topic shows its headlines without a digest and
  says why (`digest_error`).
- The digest's language is `digest_language`; sources in any language feed it.
- Every digest is marked machine-written wherever it is shown.
- Each digest is also stored as one `hm-news/1` file with an `added` event (hmnews/carrier.py), which
  is how HMC learns of it.
"""
from __future__ import annotations

import json
import time

from . import carrier, db, models, news, settings

HEADS = 5
HEAD_CHARS = 500
MIN_SOURCES = 2
GROWTH = 2

PROMPT = """You write the digest of one news topic from the article excerpts below and answer one
JSON object, nothing else. Write in the language with the code "{lang}". Use only what the
excerpts say; never add a fact from elsewhere. Every fact names the ids of the excerpts it comes
from.

{{
  "headline": one line of at most 12 words naming what happened,
  "summary": two or three sentences, what happened and why it matters,
  "kind": one word, the one that fits best:
    release (an AI model or software is released),
    event (a fair, concert, exhibition or other event on a date),
    regulation (a law, tax or rule changes),
    deal (a travel or shopping sale),
    other (anything else),
  "facts": [{{"text": one checkable fact, "from": [excerpt ids]}}], at most 6,
  "where": the place it happened, or null,
  "who": [the people or organisations it is about], at most 5
}}

Excerpts:
{heads}"""


def articles_count(conn, tid: int) -> int:
    return conn.execute("SELECT count(*) FROM items s JOIN items c ON c.story = s.id AND +c.state = 'qualified' "
                        "WHERE s.topic = ?", (tid,)).fetchone()[0]


def due(conn):
    """The hottest open topic that needs a digest, or None."""
    for t in conn.execute("SELECT * FROM topics WHERE closed = 0 AND sources >= ? ORDER BY heat DESC, id",
                          (MIN_SOURCES,)):
        n = articles_count(conn, t["id"])
        if t["digest_version"] == 0 and t["digest_articles"] == 0 or n - t["digest_articles"] >= GROWTH:
            return t
    return None


def heads(conn, tid: int) -> list[dict]:
    """Up to HEADS articles, one per feed, closest to the topic's centre first, with their text's head."""
    out, feeds_seen = [], set()
    for a in conn.execute(
            "SELECT c.id, c.title, c.text, c.feed_id FROM items s JOIN items c ON c.story = s.id "
            "AND +c.state = 'qualified' WHERE s.topic = ? AND c.text IS NOT NULL ORDER BY s.similarity DESC, c.id",
            (tid,)):
        if a["feed_id"] in feeds_seen:
            continue
        feeds_seen.add(a["feed_id"])
        out.append({"id": a["id"], "title": a["title"], "head": a["text"][:HEAD_CHARS]})
        if len(out) == HEADS:
            break
    return out


def prompt(hs: list[dict], lang: str) -> str:
    body = "\n\n".join(f"[{h['id']}] {h['title']}\n{h['head']}" for h in hs)
    return PROMPT.format(lang=lang, heads=body)


def check(got: dict, ids: set[int]) -> dict:
    """The answer in the schema, facts citing nothing they were given dropped, a kind outside the list
    `other`; Invalid otherwise."""
    headline, summary = got.get("headline"), got.get("summary")
    if not isinstance(headline, str) or not headline.strip() or not isinstance(summary, str) or not summary.strip():
        raise models.Invalid("the answer has no headline or no summary")
    facts = []
    for f in got.get("facts") or []:
        if not isinstance(f, dict) or not isinstance(f.get("text"), str) or not f["text"].strip():
            continue
        cited = [i for i in (f.get("from") or []) if type(i) is int and i in ids]
        if cited:
            facts.append({"text": f["text"].strip()[:400], "from": cited})
    kind = got.get("kind")
    kind = kind.strip().lower() if isinstance(kind, str) else None
    where = got.get("where")
    who = [w.strip()[:100] for w in (got.get("who") or []) if isinstance(w, str) and w.strip()]
    return {"headline": headline.strip()[:200], "summary": summary.strip()[:1200],
            "kind": kind if kind in settings.KINDS else "other", "facts": facts[:6],
            "where": where.strip()[:100] if isinstance(where, str) and where.strip() else None, "who": who[:5]}


def write_one(conn, now: int | None = None, generate=models.generate_json) -> bool:
    """Digest one due topic; False when none is due or the purpose is off. Raises Unavailable."""
    now = int(time.time()) if now is None else now
    if models.label(settings.purpose("text.extract")) is None:
        return False
    t = due(conn)
    if t is None:
        return False
    n = articles_count(conn, t["id"])
    hs = heads(conn, t["id"])
    if len(hs) < MIN_SOURCES:   # the texts were dropped: nothing to read
        _fail(conn, t["id"], n, "the articles' text is no longer kept", now)
        return True
    ask, ids = prompt(hs, settings.value("digest_language") or "en"), {h["id"] for h in hs}

    def usable(got: dict) -> str:   # an answer outside the schema: HMC tries the next rung with this job
        try:
            check(got, ids)
        except models.Invalid as e:
            return str(e)
        return ""

    try:
        # One job per digest: a topic's next digest is new work, a person's retry of this one is not.
        got, ms, model = generate(ask, f"topic:{t['id']}:{t['digest_version'] + 1}", usable)
        d = check(got, ids)
    except models.Off:
        return False
    except models.Invalid as e:
        _fail(conn, t["id"], n, str(e), now)
        return True
    with db.tx(conn):
        conn.execute("UPDATE topics SET digest = ?, digest_version = digest_version + 1, digest_articles = ?, "
                     "digest_at = ?, digest_model = ?, digest_ms = ?, digest_error = NULL WHERE id = ?",
                     (json.dumps(d, ensure_ascii=False), n, now, model, ms, t["id"]))
        carrier.add(conn, t["id"], d, t["digest_version"] + 1, now)   # the file and its event, with the digest
    return True


def _fail(conn, tid: int, n: int, why: str, now: int) -> None:
    """No digest this time; tried again after GROWTH more articles. An earlier digest stays."""
    with db.tx(conn):
        conn.execute("UPDATE topics SET digest_articles = ?, digest_error = ? WHERE id = ?", (n, why[:300], tid))


def of(topic) -> dict | None:
    """The topic's digest as a dict, or None."""
    return json.loads(topic["digest"]) if topic["digest"] else None


def digested(conn, limit: int = 50) -> list[dict]:
    """Digested topics, newest digest first, with their sources: what `feeds/digest.xml` carries."""
    out = []
    for t in conn.execute("SELECT * FROM topics WHERE digest IS NOT NULL ORDER BY digest_at DESC, id DESC LIMIT ?",
                          (limit,)):
        t = dict(t)
        t["d"] = of(t)
        t["sources_list"] = news.sources(conn, t["id"])
        out.append(t)
    return out
