"""The `topic`, `article`, `rule` and `thread` entities (contract §13 views; docs/architecture.md, Outputs): Now,
Topic and Rules for a generic client, so the phone draws them without code of its own.

**Lists are newest first and bounded** (`list.window`): the client shows `WINDOW` days and reads on by
**More**, a page at a time. Topics go by their last article, articles by when they were published; both
leave out what a rule of the person mutes. A list's cursor is the last entry's time and id, so an
article read meanwhile neither repeats nor hides one.

**An item is the same everywhere** (`some`): in its list, on its detail path and in the walk of
hmnews/carried.py. Metadata only, never an article's text: a reader that wants it opens the source. The
detail paths answer a muted topic too, as the Topic page does.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from . import i18n, mount, news, rules, search, settings, threads, topics

PATH, PAGE = "api/hm/topics", 25
ARTICLES = "api/hm/articles"
RULES = "api/hm/rules"
THREADS = "api/hm/threads"   # the choices of the topic list's filter
THREAD_ITEMS = "api/hm/items/thread"
OWN = 1_000_000   # above every household thread's place
WINDOW = news.WINDOW
DATED = {"topic": "updated", "article": "published"}   # each kind's `date` role, as the window reads it
RULE_FORM = {"name": "string", "words_any": "string", "words_all": "string", "words_none": "string", "about": "string",
             "min_heat": "string", "do_feed": "bool", "do_alert": "bool", "do_mute": "bool", "household": "bool"}
THREAD_FORM = {"name": "string", "words_any": "string", "words_none": "string", "days": "enum", "household": "bool"}


def _words(key: str) -> dict:
    return {lang: t[key] for lang, t in i18n.tables().items() if key in t}


def _input(key: str, type_: str, text: str) -> dict:
    labels = _words(text)
    return {"key": key, "type": type_, "label": labels["en"], "labels": labels}


def _rule_entity() -> dict:
    form = [_input(key, type_, f"rules.{key}") for key, type_ in RULE_FORM.items()]
    fields = [{"key": "name", "type": "text", "role": "title", "label": _words("rules.name")},
              *({"key": k, "type": "bool" if t == "bool" else "text", "label": _words(f"rules.{k}")}
                for k, t in RULE_FORM.items() if k != "name"),
              {"key": "feeds", "type": "text", "label": _words("rules.feeds")}]
    return {"kind": "rule", "title": _words("rules.title"), "icon": "filter",
            "list": {"path": RULES, "page": "cursor"}, "detail": {"path": RULES + "/{id}"},
            "fields": fields, "layouts": ["list"], "actions": [
                {"id": "new", "method": "POST", "path": "api/hm/items/rule", "label": _words("rules.new"), "form": form},
                {"id": "edit", "method": "PATCH", "path": "api/hm/items/rule/{id}", "label": _words("rules.edit"), "form": form},
                {"id": "delete", "method": "DELETE", "path": "api/hm/items/rule/{id}", "label": _words("rules.remove")}]}


def _thread_entity() -> dict:
    window = {**_input("days", "enum", "threads.window"),
              "choices": [str(days) for days in threads.DAYS],
              "choices_texts": {str(days): _words(f"threads.days_{days}") for days in threads.DAYS}}
    form = [window if key == "days" else _input(key, type_, f"rules.{key}")
            for key, type_ in THREAD_FORM.items()]
    return {"kind": "thread", "title": _words("threads.title"), "icon": "tag",
            "list": {"path": THREAD_ITEMS, "page": "cursor"}, "detail": {"path": THREAD_ITEMS + "/{id}"}, "fields": [
                {"key": "name", "type": "text", "role": "title", "label": _words("rules.name")},
                *({"key": k, "type": "text", "label": _words(f"rules.{k}")} for k in ("words_any", "words_none", "feeds")),
                {"key": "days", "type": "number", "label": {"en": "Days back", "de": "Tage zurück", "ru": "Дней назад"}},
                {"key": "household", "type": "bool", "label": _words("rules.household")},
                {"key": "order", "type": "number", "label": {"en": "Order", "de": "Reihenfolge", "ru": "Порядок"}},
                {"key": "page", "type": "uri", "label": _words("threads.manage")}],
            "layouts": ["list"], "actions": [
                {"id": "new", "method": "POST", "path": THREAD_ITEMS, "label": _words("threads.new"), "form": form},
                {"id": "edit", "method": "PATCH", "path": THREAD_ITEMS + "/{id}", "label": _words("threads.edit"), "form": form},
                {"id": "delete", "method": "DELETE", "path": THREAD_ITEMS + "/{id}", "label": _words("rules.remove")}]}


def doc() -> dict:
    fields = [
        {"key": "title", "type": "text", "role": "title",
         "label": {"en": "Topic", "de": "Thema", "ru": "Тема"}},
        {"key": "line", "type": "text", "role": "subtitle",
         "label": {"en": "Heat and sources", "de": "Hitze und Quellen", "ru": "Накал и источники"}},
        {"key": "updated", "type": "datetime", "role": "date",
         "label": {"en": "Last article", "de": "Letzter Artikel", "ru": "Последняя статья"}},
        {"key": "burning", "type": "bool", "label": {"en": "Burning", "de": "Brennt", "ru": "Горит"}},
        {"key": "heat", "type": "number", "label": {"en": "Heat", "de": "Hitze", "ru": "Накал"}},
        {"key": "sources", "type": "number", "label": {"en": "Sources", "de": "Quellen", "ru": "Источники"}},
        {"key": "summary", "type": "text",
         "label": {"en": "Digest (machine-written)", "de": "Zusammenfassung (maschinell)", "ru": "Сводка (машинная)"}},
        # the filter's membership (spec.md §13, 1.54), so a phone filters its copy without a connection
        {"key": "thread", "type": "ref", "of": "thread", "many": True, "label": _words("threads.title")},
        {"key": "source", "type": "uri", "label": {"en": "First source", "de": "Erste Quelle", "ru": "Первый источник"}},
        # the person's own: true once they opened the topic or its article, false again when an article joins
        {"key": "read", "type": "bool", "label": {"en": "Read", "de": "Gelesen", "ru": "Прочитано"}},
    ]
    return {"schema": "hm-views/1", "entities": [{
        "kind": "topic", "title": {"en": "Now", "de": "Jetzt", "ru": "Сейчас"}, "icon": "feed",
        "list": {"path": PATH, "page": "cursor", "search": True, "window": WINDOW,
                 "filters": [{"key": "thread", "label": _words("threads.one"), "path": THREADS, "of": "thread",
                              "default_label": _words("nav.now"), "seen": THREADS + "/seen"}]}, "detail": {"path": PATH + "/{id}"},
        "fields": fields, "layouts": ["list"], "actions": [
            {"id": "read", "method": "POST", "path": "api/hm/items/topic/{id}", "label": _words("topic.mark_read")}]}, {
        "kind": "article", "title": {"en": "Sources", "de": "Quellen", "ru": "Источники"}, "icon": "link",
        "list": {"path": ARTICLES, "page": "cursor", "filters": [{"key": "topic"}], "window": WINDOW},
        "detail": {"path": ARTICLES + "/{id}"}, "fields": [
            {"key": "title", "type": "text", "role": "title", "label": {"en": "Article", "de": "Artikel", "ru": "Статья"}},
            {"key": "publisher", "type": "text", "role": "subtitle",
             "label": {"en": "Publisher", "de": "Herausgeber", "ru": "Издатель"}},
            {"key": "published", "type": "datetime", "role": "date",
             "label": {"en": "Published", "de": "Veröffentlicht", "ru": "Опубликовано"}},
            {"key": "url", "type": "uri", "label": {"en": "Open at the publisher", "de": "Beim Herausgeber öffnen",
                                                    "ru": "Открыть у издателя"}},
            {"key": "topic", "type": "ref", "of": "topic", "label": {"en": "Topic", "de": "Thema", "ru": "Тема"}}],
        "layouts": ["list"], "actions": [
            {"id": "not", "method": "POST", "path": "api/hm/items/article/{id}", "label": _words("topic.not_this")}]},
        _rule_entity(), _thread_entity()]}


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def _topics(conn, sub: str, rows) -> list[dict]:
    """Topic items, each with the threads of the person that hold it, in the tabs' order (a muted one is in none),
    and whether the person read it as it is now."""
    rows, held = list(rows), {}
    seen = topics.reads(conn, sub)
    for r in conn.execute(
            "SELECT g.topic, g.thread FROM thread_topics g JOIN threads h ON h.id = g.thread WHERE h.owner IN ('', ?) "
            f"AND g.topic IN (SELECT value FROM json_each(?)) AND {news.NOT_MUTED.format('g.topic')} "
            "ORDER BY h.owner != '', h.id", (sub, json.dumps([t["id"] for t in rows]), sub)):
        held.setdefault(r["topic"], []).append(f"hm://{mount.NAME}/thread/{r['thread']}")
    return [{**_topic(t), "thread": held.get(t["id"], []), "read": seen.get(t["id"], 0) >= t["n"]} for t in rows]


def _topic(t: dict) -> dict:
    heat = round(t["heat"], 1)
    return {"id": str(t["id"]), "title": t["headline"], "line": f"{heat:.1f} · {t['sources']}",
            "updated": iso(t["last_join_at"]), "burning": bool(t["burns"]), "heat": heat, "sources": t["sources"],
            "summary": t["d"]["summary"] if t["d"] else None,
            "source": t["sources_list"][0]["url"] if t["sources_list"] else None}


ARTICLE = ("SELECT c.id, c.url, c.title, s.topic, COALESCE(c.published_at, c.read_at) AS at, "
           "COALESCE(NULLIF(f.title, ''), f.url) AS feed FROM items c JOIN items s ON s.id = c.story "
           "AND s.topic IS NOT NULL JOIN feeds f ON f.id = c.feed_id WHERE c.state = 'qualified'")


def _article(a) -> dict:
    return {"id": str(a["id"]), "title": a["title"] or a["url"], "publisher": a["feed"],
            "published": iso(a["at"]) if a["at"] else None, "url": a["url"], "topic": f"hm://{mount.NAME}/topic/{a['topic']}"}


def _rule(r, names: dict[int, str]) -> dict:
    return {"id": str(r["id"]), "name": r["name"], **{k: r[k] or None for k in ("words_any", "words_all", "words_none", "about")},
            "min_heat": f"{r['min_heat']:g}", **{k: bool(r[k]) for k in ("do_feed", "do_alert", "do_mute")},
            "household": r["owner"] == "", "feeds": ", ".join(names[i] for i in sorted(rules.feed_ids(r)) if i in names) or None}


def _names(conn) -> dict[int, str]:
    return {f["id"]: f["title"] or f["url"] for f in conn.execute("SELECT id, title, url FROM feeds")}


def _rules(conn, rows) -> list[dict]:
    names = _names(conn)
    return [_rule(r, names) for r in rows]


def _threads(conn, rows) -> list[dict]:
    """`order` sorts as the tabs do and never moves while others come and go. `page` is the thread on the web,
    where whoever may change it finds Edit."""
    names, web = _names(conn), os.environ.get("HMNEWS_HMC_AUD", "").rstrip("/") + mount.BASE
    return [{"id": str(th["id"]), "name": th["name"], "words_any": th["words_any"] or None, "words_none": th["words_none"] or None,
             "feeds": ", ".join(names[i] for i in sorted(rules.feed_ids(th)) if i in names) or None, "days": th["days"],
             "household": th["owner"] == "", "order": th["id"] + (OWN if th["owner"] else 0),
             "page": f"{web}/threads/{th['id']}"} for th in rows]


def some(conn, sub: str, kind: str, ids: list[int]) -> list[dict]:
    """The items of these ids the person may read, as the detail path answers each."""
    held = json.dumps(ids)
    if kind == "topic":
        return _topics(conn, sub, news.drawn(conn, conn.execute(
            "SELECT * FROM topics WHERE id IN (SELECT value FROM json_each(?))", (held,))))
    if kind == "article":
        return [_article(a) for a in conn.execute(ARTICLE + " AND c.id IN (SELECT value FROM json_each(?))", (held,))]
    table, read = ("threads", _threads) if kind == "thread" else ("rules", _rules)
    return read(conn, conn.execute(f"SELECT * FROM {table} WHERE id IN (SELECT value FROM json_each(?)) "
                                   "AND owner IN ('', ?)", (held, sub)))


def hidden(conn, sub: str, ids: dict[str, list[int]]) -> set[str]:
    """`<kind>/<id>` of those a rule of the person mutes: a topic, and its articles."""
    muted = "IN (SELECT topic FROM muted WHERE owner IN ('', ?))"
    sql = {"topic": f"SELECT id FROM topics WHERE id {muted}",
           "article": f"SELECT c.id FROM items c JOIN items s ON s.id = c.story WHERE s.topic {muted}"}
    return {f"{kind}/{r[0]}" for kind, q in sql.items() if ids.get(kind) for r in conn.execute(
        q + (" AND c.id" if kind == "article" else " AND id") + " IN (SELECT value FROM json_each(?))",
        (sub, json.dumps(ids[kind])))}


class NoTopic(LookupError):
    pass


def _limit(limit: int) -> int:
    return max(1, min(limit, 100))


class NoThread(LookupError):
    pass


def thread_choices(conn, sub: str) -> dict:
    """The person's threads as the choices of the topic list's filter, in the order of the tabs, each with the
    number its tab shows; `unread` beside them is Now's."""
    ths = threads.of(conn, sub)
    n = threads.unread(conn, sub, ths, threads.articles(conn, sub, max((th["days"] for th in ths), default=0)) if ths else [])
    return {"items": [{"id": str(th["id"]), "title": th["name"], "unread": n[th["id"]]} for th in ths], "unread": n[threads.NOW]}


def _thread(conn, sub: str, thread: str):
    th = threads.one(conn, int(thread)) if thread.isdecimal() and len(thread) < 19 else None
    if th is None or th["owner"] not in ("", sub):
        raise NoThread(thread)
    return th


def thread_seen(conn, sub: str, thread: str | None) -> None:
    """The person looked at a tab on the phone; without a thread, at Now."""
    threads.seen(conn, sub, threads.NOW if thread is None else _thread(conn, sub, thread)["id"])


def thread_page(conn, sub: str, thread: str, after: str | None, limit: int, q: str = "") -> dict:
    """A thread's topics. Each is the topic as every other read answers it, under its own title: a client
    keeps one copy of an item. With `q`, those of them it finds."""
    th = _thread(conn, sub, thread)
    entries = threads.pick(th, threads.articles(conn, sub, th["days"]))[0]
    if q:
        found = search.hits(conn, q, True)
        entries = [e for e in entries if e["topic"] in found]
    got, more = threads.paged(entries, after, _limit(limit))
    held = {t["id"]: t for t in some(conn, sub, "topic", [e["topic"] for e in got if e["topic"]])}
    return {"items": [held[str(e["topic"])] for e in got if str(e["topic"]) in held], "next": more}


def page(conn, sub: str, after: str | None, limit: int, q: str = "") -> dict:
    got, more = news.topic_page(conn, sub, after, _limit(limit), only=search.hits(conn, q, True) if q else None)
    return {"items": _topics(conn, sub, got), "next": more}


def article_page(conn, sub: str, topic: str | None, after: str | None, limit: int) -> dict:
    """One topic's sources, muted or not, or, unfiltered, those of every topic the person has not muted."""
    at, args = news.cursor(after), []
    if topic is not None:
        if not topic.isdecimal() or len(topic) > 18 or not conn.execute(
                "SELECT 1 FROM topics WHERE id = ?", (int(topic),)).fetchone():
            raise NoTopic(topic)
        sql, args = ARTICLE.replace("c.state", "+c.state") + " AND s.topic = ?", [int(topic)]
    else:
        sql, args = f"{ARTICLE} AND {news.NOT_MUTED.format('s.topic')}", [sub]
    if at:
        sql, args = sql + " AND (COALESCE(c.published_at, c.read_at), c.id) < (?, ?)", [*args, *at]
    rows = conn.execute(sql + " ORDER BY COALESCE(c.published_at, c.read_at) DESC, c.id DESC LIMIT ?",
                        (*args, _limit(limit) + 1)).fetchall()
    got, more = news.paged(rows, _limit(limit), "at")
    return {"items": [_article(a) for a in got], "next": more}


def thread_items(conn, sub: str, after: str | None, limit: int) -> dict:
    """The person's threads and the household's, in the order of the tabs."""
    return _placed(conn, threads.of(conn, sub), _threads, after, limit)


def rule_page(conn, sub: str, after: str | None, limit: int) -> dict:
    """The person's rules and the household's, as the Rules page lists them."""
    return _placed(conn, rules.of(conn, sub), _rules, after, limit)


def _placed(conn, rows: list, read, after: str | None, limit: int) -> dict:
    """One page of a short list; `after` is a row's place."""
    if after is not None and not (after.isascii() and after.isdigit() and len(after) < 10):
        raise news.BadCursor(after)
    start = int(after or 0)
    end = start + _limit(limit)
    return {"items": read(conn, rows[start:end]), "next": str(end) if end < len(rows) else None}
