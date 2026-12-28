"""News threads (docs/architecture.md, Threads): a named view of the news, switched as a tab beside Now.

A thread belongs to a person, or to the household (owner '', written by an admin). It names its sources
(none: every feed), words to include (any of them, none: every article), words to exclude, and how many
days it looks back.

**An article matches, not a topic**: the words are looked for in its title, its feed's summary and the
words of its link's path, folded and whole as a rule's are. An excluded word always wins. The article's
text is not searched. For: a text mentions a subject once in passing, a headline does not. A thread lists
a topic once, at its newest matching article and under that article's title.

**A thread hides nothing elsewhere**: Now, rules and alerts do not read this module. A topic a rule of the
person mutes is in none of their threads.
"""
from __future__ import annotations

import re
import time
from functools import lru_cache
from urllib.parse import unquote, urlsplit

from . import db, feeds, news, rules

DAYS = (1, 3, 7, 30)   # what the form offers; the longest is the lists' own window
NAME, WORDS = 40, 1500   # a widget card's title is 40 characters at most (contract §11)
MAX = 20   # threads of one owner
NOW = 0    # the tab beside the threads, in `tab_seen`

AI = ("ai, artificial intelligence, llm, llms, gpt, chatgpt, openai, anthropic, claude, opus, sonnet, haiku, gemini, gemma, llama, mistral, "
      "deepseek, qwen, kimi, grok, copilot, codex, hugging face, ollama, machine learning, deep learning, "
      "neural, neural network, tokenizer, tokenizers, embedding, embeddings, inference, "
      "fine-tuning, rag, mcp, agentic, coding agent, coding agents, ai agent, ai agents, language model, "
      "language models, diffusion model, diffusion models, prompt injection, vibe coding, agi, "
      "generative, chatbot, chatbots, sam altman")
GERMANY = ("inland, germany, german, germans, deutschland, deutsche, deutscher, deutschen, deutsches, bundestag, "
           "bundesrat, bundesregierung, bundeskanzler, bundeskanzlerin, kanzler, bundespräsident, bundeswehr, "
           "bundesgerichtshof, bundesverfassungsgericht, bundespolizei, merz, steinmeier, cdu, csu, spd, afd, fdp, "
           "berlin, berliner, hamburg, munich, münchen, cologne, köln, frankfurt, stuttgart, düsseldorf, leipzig, "
           "dresden, bavaria, bayern, sachsen, nordrhein-westfalen, niedersachsen, hessen, brandenburg, thüringen, "
           "baden-württemberg, deutsche bahn, volkswagen, bundesbank")
MARKETS = ("stock, stocks, stock market, stock markets, shares, wall street, nasdaq, s&p 500, dow jones, dow, ftse, dax, "
           "nikkei, bond, bonds, yields, treasury, treasuries, inflation, interest rate, interest rates, rate cut, "
           "rate cuts, federal reserve, the fed, ecb, ezb, bank of england, central bank, earnings, investors, ipo, "
           "commodities, oil price, oil prices, gold, bitcoin, aktien, börse, anleger, zinsen, leitzins, konjunktur")
HACKER_NEWS = "https://news.ycombinator.com/rss"


class Invalid(ValueError):
    """A thread the form cannot save; the text says why."""


# --- keeping them ---------------------------------------------------------------------------------

def of(conn, sub: str) -> list:
    """The person's threads and the household's, household first: the order of the tabs."""
    return conn.execute("SELECT * FROM threads WHERE owner IN ('', ?) ORDER BY owner != '', id", (sub,)).fetchall()


def one(conn, tid: int):
    return conn.execute("SELECT * FROM threads WHERE id = ?", (tid,)).fetchone()


def fields(f: dict, feeds_: list[str]) -> dict:
    """A thread's own columns from the form's fields; Invalid when it cannot be one."""
    name = " ".join((f.get("name") or "").split())[:NAME]
    if not name:
        raise Invalid("a thread needs a name")
    return {"name": name, **looks(f, feeds_)}


def looks(f: dict, feeds_: list[str]) -> dict:
    """What a thread matches, from the form's fields: all a preview needs."""
    try:
        days = int(f.get("days") or 7)
    except ValueError:
        days = 0
    if days not in DAYS:
        raise Invalid("the time window is one the form offers")
    if any(len(f.get(k) or "") > WORDS for k in ("words_any", "words_none")):
        raise Invalid(f"a word list has at most {WORDS} characters")
    return {"words_any": (f.get("words_any") or "").strip(), "words_none": (f.get("words_none") or "").strip(),
            "feeds": ",".join(sorted({x for x in feeds_ if x.isascii() and x.isdigit()}, key=int)), "days": days}


def save(conn, owner: str, f: dict, feeds_: list[str], tid: int | None = None, now: float | None = None) -> int:
    row = {**fields(f, feeds_), "owner": owner}
    with db.tx(conn):
        if conn.execute("SELECT count(*) FROM threads WHERE owner = ? AND id IS NOT ?", (owner, tid)).fetchone()[0] >= MAX:
            raise Invalid(f"at most {MAX} threads")
        if tid is None:
            return conn.execute("INSERT INTO threads (owner, name, words_any, words_none, feeds, days, created_at) VALUES "
                                "(:owner, :name, :words_any, :words_none, :feeds, :days, :now)",
                                {**row, "now": int(time.time() if now is None else now)}).lastrowid
        conn.execute("UPDATE threads SET owner = :owner, name = :name, words_any = :words_any, words_none = :words_none, "
                     "feeds = :feeds, days = :days WHERE id = :id", {**row, "id": tid})
    return tid


def remove(conn, tid: int) -> None:
    with db.tx(conn):
        conn.execute("DELETE FROM tab_seen WHERE thread = ?", (tid,))
        conn.execute("DELETE FROM threads WHERE id = ?", (tid,))


def starters(conn) -> int:
    """The household's first three threads, and the Hacker News feed the first one reads. Asked for by an
    admin on an install that has no household thread; the number added."""
    if conn.execute("SELECT 1 FROM threads WHERE owner = ''").fetchone():
        return 0
    try:
        hn = feeds.add(conn, HACKER_NEWS, "Tech", "Hacker News")
    except feeds.Invalid:   # it is read already
        hn = conn.execute("SELECT id FROM feeds WHERE url = ?", (HACKER_NEWS,)).fetchone()[0]
    for f, only in (({"name": "HN without AI", "words_none": AI, "days": "3"}, [str(hn)]),
                    ({"name": "Today in Germany", "words_any": GERMANY, "days": "1"}, []),
                    ({"name": "Markets", "words_any": MARKETS, "days": "1"}, [])):
        save(conn, "", f, only)
    return 3


# --- what matches ---------------------------------------------------------------------------------

@lru_cache(maxsize=16384)
def text(title: str, summary: str, url: str) -> str:
    """Where a thread's words are looked for, folded. A path's words are what its separators leave, so
    `/inland/bundestag-debatte-100.html` holds `inland`, `bundestag` and `debatte`."""
    path = re.sub(r"[\W_]+", " ", unquote(urlsplit(url).path))
    return rules.fold(f"{title}\n{summary}\n{path}")


@lru_cache(maxsize=256)
def finder(field: str) -> re.Pattern | None:
    """One pattern for a word list: whole words, as rules._has. None for an empty list."""
    ws = sorted(rules.words(field), key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, ws)) + r")(?!\w)") if ws else None


def articles(conn, sub: str, days: int, now: float | None = None) -> list[dict]:
    """The readable articles of the last `days`, newest first, without those of a topic a rule of the
    person mutes. One read serves every thread of a page (`pick`)."""
    now = time.time() if now is None else now
    return [dict(r) for r in conn.execute(
        "SELECT c.id, c.title, c.summary, c.url, c.feed_id, c.story, c.read_at, s.topic, "
        "COALESCE(c.published_at, c.read_at) AS at FROM items c JOIN items s ON s.id = c.story "
        "WHERE c.state = 'qualified' AND COALESCE(c.published_at, c.read_at) >= ? "
        f"AND {news.NOT_MUTED.format('s.topic')} "
        "ORDER BY COALESCE(c.published_at, c.read_at) DESC, c.id DESC", (int(now - days * news.DAY), sub))]


def pick(th, arts: list[dict], now: float | None = None) -> tuple[list[dict], list[dict]]:
    """(entries, left out) of one thread. An entry is a topic's newest matching article; a story's while
    nothing groups them. Left out are the articles an excluded word took, each with that word (`word`)."""
    now = time.time() if now is None else now
    since, only = int(now - th["days"] * news.DAY), rules.feed_ids(th)
    want, bar = finder(th["words_any"]), finder(th["words_none"])
    grouped = news.grouped()
    got, out, seen = [], [], set()
    for a in arts:
        if a["at"] < since:
            break
        if (only and a["feed_id"] not in only) or (grouped and a["topic"] is None):
            continue
        t = text(a["title"], a["summary"], a["url"])
        if want is not None and not want.search(t):
            continue
        hit = bar.search(t) if bar is not None else None
        if hit:
            out.append({**a, "word": hit[0]})
            continue
        key = a["topic"] if grouped else a["story"]
        if key not in seen:
            seen.add(key)
            got.append(a)
    return got, out


def settle(conn, now: float | None = None) -> None:
    """Bring `thread_topics` up to date: every thread against its window, when the carried copy's log moved, an
    article aged out or grouping was switched since the last look; else two short queries. Its triggers
    (hmnews/carried.py) move the topics that joined or left a thread. What a person's rules mute is left to
    the reader (views.py), since a household thread is one row for everyone."""
    now = int(time.time() if now is None else now)
    look = (conn.execute("SELECT COALESCE(MAX(rev), 0) FROM sync_log").fetchone()[0], int(news.grouped()))
    state = "SELECT rev, grouped FROM thread_state"
    held_state = conn.execute(state).fetchone()
    if (held_state is not None and tuple(held_state) == look
            and not conn.execute("SELECT 1 FROM thread_topics WHERE until < ?", (now,)).fetchone()):
        return
    ths = conn.execute("SELECT * FROM threads").fetchall()
    arts = articles(conn, "", max((th["days"] for th in ths), default=0), now) if ths else []
    want = {(th["id"], e["topic"]): (th["owner"], e["at"] + th["days"] * news.DAY)
            for th in ths for e in reversed(pick(th, arts, now)[0]) if e["topic"] is not None}
    with db.tx(conn):
        if conn.execute(state).fetchone() != held_state:   # another request looked meanwhile
            return
        held = {(r["thread"], r["topic"]): (r["owner"], r["until"]) for r in conn.execute("SELECT * FROM thread_topics")}
        gone = [k for k, v in held.items() if k not in want or want[k][0] != v[0]]
        conn.executemany("DELETE FROM thread_topics WHERE thread = ? AND topic = ?", gone)
        # the thread or the topic may be gone since it was read
        conn.executemany("INSERT INTO thread_topics (thread, topic, owner, until) SELECT h.id, t.id, ?, ? FROM threads h, topics t "
                         "WHERE h.id = ? AND t.id = ?",
                         [(*want[k], *k) for k in sorted(want) if k not in held or want[k][0] != held[k][0]])
        conn.executemany("UPDATE thread_topics SET until = ? WHERE thread = ? AND topic = ?",
                         [(want[k][1], *k) for k in want if k in held and want[k] != held[k]])
        conn.execute("DELETE FROM thread_state")
        conn.execute("INSERT INTO thread_state (rev, grouped) VALUES (?, ?)", look)


def paged(entries: list[dict], after: str | None, limit: int = news.PAGE) -> tuple[list[dict], str | None]:
    """One page of what `pick` answered, on the lists' own cursor."""
    at = news.cursor(after)
    rest = [e for e in entries if at is None or (e["at"], e["id"]) < at]
    return news.paged(rest[:limit + 1], limit, "at")


def topics(conn, entries: list[dict]) -> list[dict]:
    """The entries' topics as Now draws them, in the entries' order, each under its matching article's title."""
    held = {t["id"]: t for t in news.drawn(conn, conn.execute(
        f"SELECT * FROM topics WHERE id IN ({','.join(str(e['topic']) for e in entries)})"))} if entries else {}
    return [{**held[e["topic"]], "headline": e["title"] or held[e["topic"]]["headline"], "at": e["at"], "url": e["url"], "article": e["id"]}
            for e in entries if e["topic"] in held]


def stories(conn, entries: list[dict]) -> list[dict]:
    """The entries as Now lists stories while nothing groups them."""
    return news.with_sources(conn, [{**e, "id": e["story"]} for e in entries])


# --- the tabs -------------------------------------------------------------------------------------

def last(conn, sub: str) -> int:
    """The tab the person used last; `NOW` when that was Now, or when the thread is gone."""
    r = conn.execute("SELECT s.thread FROM tab_seen s LEFT JOIN threads t ON t.id = s.thread WHERE s.sub = ? "
                     "AND (s.thread = 0 OR t.owner IN ('', ?)) ORDER BY s.at DESC LIMIT 1", (sub, sub)).fetchone()
    return r[0] if r else NOW


def seen(conn, sub: str, thread: int, now: float | None = None) -> None:
    conn.execute("INSERT INTO tab_seen (sub, thread, at) VALUES (?, ?, ?) ON CONFLICT (sub, thread) DO UPDATE SET at = excluded.at",
                 (sub, thread, time.time() if now is None else now))


def unread(conn, sub: str, ths: list, arts: list[dict], now: float | None = None) -> dict[int, int]:
    """Per tab, the topics that got an article since the person last opened that tab and that they have not
    opened since; for a tab never opened, since yesterday. For: *never opened* alone is nearly every topic,
    and a number that never falls says nothing."""
    now = time.time() if now is None else now
    at = dict(conn.execute("SELECT thread, at FROM tab_seen WHERE sub = ?", (sub,)).fetchall())
    read = {r[0] for r in conn.execute("SELECT r.topic FROM topic_reads r JOIN topics t ON t.id = r.topic "
                                       "WHERE r.sub = ? AND r.n >= t.n", (sub,))}
    out = {NOW: conn.execute(
        f"SELECT count(*) FROM topics t WHERE t.last_join_at > ? AND {news.NOT_MUTED.format('t.id')} AND NOT EXISTS "
        "(SELECT 1 FROM topic_reads r WHERE r.sub = ? AND r.topic = t.id AND r.n >= t.n)",
        (at.get(NOW, now - news.DAY), sub, sub)).fetchone()[0]}
    for th in ths:
        since = at.get(th["id"], now - news.DAY)
        out[th["id"]] = sum((e["read_at"] or 0) > since and e["topic"] not in read for e in pick(th, arts, now)[0])
    return out
