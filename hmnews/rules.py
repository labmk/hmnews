"""Rules and alerts (docs/architecture.md, Rules).

A rule belongs to a person, or to the household (owner '', written by an admin). It matches a
topic by words in the topic's titles, digest and article text (case- and diacritic-folded), by
feeds, and optionally by `about`: a sentence whose `embed.text` vector must reach `about_min`
cosine to the topic's centre. `min_heat` gates every action. The actions:

- `feed`: the rule's own RSS, `feeds/rule/<id>.xml`, LAN only like the digest feed.
- `alert`: HMC's badge and nothing else (operator, hmnews#4). Raised once per rule and topic, and
  again only when the topic's heat has doubled; only a burning topic raises one, so a single
  outlet never does. It waits until the person dismisses it: contract §11 `badge` counts what a
  person acts on, never an unread that reading would change. A household rule's alert is
  dismissed by each person for themselves.
- `mute`: matching topics leave Now for the owner (for everyone, on a household rule).

No quiet hours: a badge makes no sound, so there is nothing for them to hold back.
"""
from __future__ import annotations

import re
import time
import unicodedata

from . import db, digest, models, news, settings, topics

ALERT_EVERY = 60   # s between the worker's alert scans
_alerts_after = 0.0


class Invalid(ValueError):
    """A rule the form cannot save; the text says why."""


def fold(s: str) -> str:
    """Case- and diacritic-folded: `Zürich` and `zurich` are one word."""
    return "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).casefold()


def words(field: str) -> list[str]:
    """A rule's word list as typed: comma separated, a phrase allowed, folded."""
    return [w for w in (fold(x).strip() for x in (field or "").split(",")) if w]


def _has(text: str, w: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", text) is not None


def feed_ids(rule) -> set[int]:
    return {int(x) for x in (rule["feeds"] or "").split(",") if x.strip().isdigit()}


def topic_text(conn, t: dict) -> str:
    """What the words are looked for in, folded: the topic's title, its digest and every
    qualified article's title and text (the text while it is kept, `keep_text_days`).

    `+c.state` here and in every query of one topic's articles keeps SQLite off the index on `state`,
    which it otherwise prefers and which reads the whole archive."""
    parts = [t.get("title") or ""]
    d = digest.of(t)
    if d:
        parts += [d["headline"], d["summary"], *(f["text"] for f in d["facts"])]
    parts += [f"{r[0]} {r[1] or ''}" for r in conn.execute(
        "SELECT c.title, c.text FROM items s JOIN items c ON c.story = s.id AND +c.state = 'qualified' "
        "WHERE s.topic = ?", (t["id"],))]
    return fold("\n".join(parts))


def topic_feeds(conn, tid: int) -> set[int]:
    return {r[0] for r in conn.execute(
        "SELECT DISTINCT c.feed_id FROM items s JOIN items c ON c.story = s.id AND +c.state = 'qualified' "
        "WHERE s.topic = ?", (tid,))}


def matches(conn, rule, t: dict, text: str | None = None) -> bool:
    """The rule's match and gate for one topic. An `about` without a vector of the topic's model
    yet matches nothing: it cannot be judged."""
    if t["heat"] < rule["min_heat"]:
        return False
    fs = feed_ids(rule)
    if fs and not fs & topic_feeds(conn, t["id"]):
        return False
    w_any, w_all, w_none = words(rule["words_any"]), words(rule["words_all"]), words(rule["words_none"])
    if w_any or w_all or w_none:
        text = topic_text(conn, t) if text is None else text
        if w_any and not any(_has(text, w) for w in w_any):
            return False
        if not all(_has(text, w) for w in w_all):
            return False
        if any(_has(text, w) for w in w_none):
            return False
    if (rule["about"] or "").strip():
        if rule["about_vec"] is None or rule["about_model"] != t["model"]:
            return False
        cos = topics.cos_to_sum(topics.unpack(rule["about_vec"]), topics.unpack(t["vsum"]))
        if cos < settings.value("about_min") / 100:
            return False
    return True


def of(conn, sub: str) -> list:
    """The rules that apply to a person: their own and the household's, household first."""
    return conn.execute("SELECT * FROM rules WHERE owner IN ('', ?) ORDER BY owner != '', name, id",
                        (sub,)).fetchall()


def one(conn, rid: int):
    return conn.execute("SELECT * FROM rules WHERE id = ?", (rid,)).fetchone()


def save(conn, owner: str, f: dict, feeds_: list[str], rid: int | None = None, now: int | None = None) -> int:
    """Create (rid None) or replace a rule from the form's fields. A changed `about` drops its
    vector, so the worker embeds the new sentence."""
    now = int(time.time()) if now is None else now
    name = (f.get("name") or "").strip()[:80]
    if not name:
        raise Invalid("a rule needs a name")
    try:
        min_heat = min(100.0, max(0.0, float(f.get("min_heat") or 0)))
    except ValueError:
        raise Invalid("the minimum heat is a number") from None
    about = (f.get("about") or "").strip()[:300]
    row = {"owner": owner, "name": name, "min_heat": min_heat, "about": about,
           "words_any": (f.get("words_any") or "").strip()[:500],
           "words_all": (f.get("words_all") or "").strip()[:500],
           "words_none": (f.get("words_none") or "").strip()[:500],
           "feeds": ",".join(sorted({x for x in feeds_ if x.isdigit()}, key=int)),
           "do_feed": int(bool(f.get("do_feed"))), "do_alert": int(bool(f.get("do_alert"))),
           "do_mute": int(bool(f.get("do_mute")))}
    if not (row["do_feed"] or row["do_alert"] or row["do_mute"]):
        raise Invalid("choose what the rule does: a feed, an alert or mute")
    with db.tx(conn):
        if rid is None:
            cur = conn.execute(
                "INSERT INTO rules (owner, name, words_any, words_all, words_none, feeds, about, min_heat, "
                "do_feed, do_alert, do_mute, created_at) VALUES (:owner, :name, :words_any, :words_all, "
                ":words_none, :feeds, :about, :min_heat, :do_feed, :do_alert, :do_mute, :now)", {**row, "now": now})
            return cur.lastrowid
        old = one(conn, rid)
        conn.execute(
            "UPDATE rules SET owner = :owner, name = :name, words_any = :words_any, words_all = :words_all, "
            "words_none = :words_none, feeds = :feeds, about = :about, min_heat = :min_heat, "
            "do_feed = :do_feed, do_alert = :do_alert, do_mute = :do_mute WHERE id = :id", {**row, "id": rid})
        # its mutes are looked for again; those of a rule that mutes no more, or for others, go at once
        conn.execute("UPDATE rules SET mute_rev = 0 WHERE id = ?", (rid,))
        conn.execute("DELETE FROM muted WHERE rule = ? AND (owner != ? OR NOT ?)", (rid, owner, row["do_mute"]))
        if old["about"] != about:
            conn.execute("UPDATE rules SET about_vec = NULL, about_model = NULL WHERE id = ?", (rid,))
    return rid


def embed_one(conn, embed=models.embed) -> bool:
    """Embed one rule's `about` with the current model; False when none waits."""
    value = settings.purpose("embed.text")
    model = models.label(value)
    if model is None:
        return False
    r = conn.execute("SELECT id, about FROM rules WHERE about != '' AND (about_vec IS NULL OR about_model != ?) "
                     "LIMIT 1", (model,)).fetchone()
    if r is None:
        return False
    v = embed(value, r["about"])
    conn.execute("UPDATE rules SET about_vec = ?, about_model = ?, mute_rev = 0 WHERE id = ?",
                 (topics.pack(v), model, r["id"]))
    return True


def raise_alerts(conn, now: int | None = None) -> int:
    """Every alert rule against every open burning topic; a new alert where none was raised for
    the pair, or where the heat has doubled since the last one. The number raised."""
    now = int(time.time()) if now is None else now
    rules_ = conn.execute("SELECT * FROM rules WHERE do_alert = 1").fetchall()
    if not rules_:
        return 0
    hot = [dict(t) for t in conn.execute("SELECT * FROM topics WHERE closed = 0 ORDER BY heat DESC")
           if topics.burns(t)]
    raised = 0
    for t in hot:
        text = None
        for r in rules_:
            last = conn.execute("SELECT heat FROM alerts WHERE rule = ? AND topic = ? ORDER BY id DESC LIMIT 1",
                                (r["id"], t["id"])).fetchone()
            if last is not None and t["heat"] < 2 * last[0]:
                continue
            if text is None:
                text = topic_text(conn, t)
            if matches(conn, r, t, text):
                conn.execute("INSERT INTO alerts (rule, topic, heat, at) VALUES (?, ?, ?, ?)",
                             (r["id"], t["id"], t["heat"], now))
                raised += 1
    return raised


def alerts_step(conn, now: int | None = None) -> int:
    """The worker's call: a scan at most once a minute."""
    global _alerts_after
    if time.monotonic() < _alerts_after:
        return 0
    _alerts_after = time.monotonic() + ALERT_EVERY
    return raise_alerts(conn, now)


def open_alerts(conn, sub: str) -> list[dict]:
    """The person's waiting alerts, newest first: their own rules' and the household's, less the
    ones they dismissed. A topic alerted again (its heat doubled) shows once, at the latest."""
    rows = conn.execute(
        "SELECT a.id, a.topic, a.heat, a.at, r.name AS rule, t.title, t.digest, t.sources FROM alerts a "
        "JOIN rules r ON r.id = a.rule JOIN topics t ON t.id = a.topic "
        "WHERE r.owner IN ('', ?) AND r.do_alert = 1 "
        "AND NOT EXISTS (SELECT 1 FROM alert_done d WHERE d.alert = a.id AND d.sub = ?) "
        "ORDER BY a.id DESC", (sub, sub)).fetchall()
    out, seen = [], set()
    for r in rows:
        key = (r["rule"], r["topic"])
        if key in seen:
            continue
        seen.add(key)
        d = digest.of(r)
        out.append({**dict(r), "headline": d["headline"] if d else r["title"]})
    return out


def dismiss(conn, sub: str, alert_ids: list[int], now: int | None = None) -> None:
    """Dismissing an alert dismisses the earlier ones of the same rule and topic with it."""
    now = int(time.time()) if now is None else now
    with db.tx(conn):
        for aid in alert_ids:
            a = conn.execute("SELECT rule, topic FROM alerts WHERE id = ?", (aid,)).fetchone()
            if a is None:
                continue
            conn.execute("INSERT OR IGNORE INTO alert_done (sub, alert, at) SELECT ?, id, ? FROM alerts "
                         "WHERE rule = ? AND topic = ? AND id <= ?", (sub, now, a["rule"], a["topic"], aid))


def settle_mutes(conn, now: int | None = None) -> None:
    """Bring `muted` up to date: every mute rule against the topics of the lists' window that moved
    since it last looked (`mute_rev`, a revision of hmnews/carried.py), or against all of them when the
    rule changed. Called before a list or a walk is read; with nothing moved it is one query."""
    now = int(time.time()) if now is None else now
    top = conn.execute("SELECT COALESCE(MAX(rev), 0) FROM sync_log").fetchone()[0]
    for r in conn.execute("SELECT * FROM rules WHERE do_mute = 1 AND mute_rev < ?", (top,)).fetchall():
        looked = [dict(t) for t in conn.execute(
            "SELECT * FROM topics WHERE last_join_at >= ? AND id IN (SELECT CAST(substr(uri, 7) AS INTEGER) "
            "FROM sync_log WHERE owner = '' AND uri LIKE 'topic/%' AND rev > ?)",
            (now - news.WINDOW * news.DAY, r["mute_rev"]))]
        hits = {t["id"] for t in looked if matches(conn, r, t)}
        held = {x[0] for x in conn.execute("SELECT topic FROM muted WHERE rule = ?", (r["id"],))}
        with db.tx(conn):
            # the rule may be gone or changed since it was read: then the next look decides
            if not conn.execute("UPDATE rules SET mute_rev = ? WHERE id = ? AND do_mute = 1 AND owner = ? "
                                "AND mute_rev = ?", (top, r["id"], r["owner"], r["mute_rev"])).rowcount:
                continue
            conn.executemany("INSERT INTO muted (rule, topic, owner) SELECT ?, id, ? FROM topics WHERE id = ?",
                             [(r["id"], r["owner"], t) for t in sorted(hits - held)])
            conn.executemany("DELETE FROM muted WHERE rule = ? AND topic = ?",
                             [(r["id"], t["id"]) for t in looked if t["id"] in held - hits])
