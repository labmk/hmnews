"""Widgets (contract 2.29, vendor/hmkit/contract/spec.md §11 `widgets`): the headlines for HMC's feed.

One card for Now, `headlines`, and one for each of the person's threads, `thread-<id>`: a `list` with role
`news`, and `room`, because published news is fine on a screen anyone sees. Now's order is its own: the
burning topics, then the newest, without what a rule of the person mutes. A card with nothing to show is
left out. A topic it shows stays unread.
"""
from __future__ import annotations

from . import i18n, mount, news, rules, threads, views

ROWS = 5
CARDS = 20   # the most a read may answer
REFRESH = 1800


def _row(t: dict) -> dict:
    feeds = ", ".join(s["feed"] for s in t["sources_list"])
    return {"text": (t["headline"] or t["title"])[:80], **({"sub": feeds[:80]} if feeds else {}),
            "at": views.iso(t["last_join_at"]), "uri": f"hm://{mount.NAME}/topic/{t['id']}"}


def _card(id_: str, title: dict, rows: list[dict]) -> dict:
    return {"id": id_, "title": title, "template": "list", "role": "news", "data": {"rows": rows},
            "sensitivity": "room", "refresh": REFRESH}


def cards(conn, sub: str) -> dict:
    rules.settle_mutes(conn)   # as before every list: a mute counts from the read after it was set
    hot = news.burning(conn, sub, ROWS)
    rest = news.topic_page(conn, sub, None, ROWS, less={t["id"] for t in hot})[0]
    title = {lang: t["widget.headlines"] for lang, t in i18n.tables().items() if "widget.headlines" in t}
    out = [_card("headlines", title, [_row(t) for t in (hot + rest)[:ROWS] if t["headline"] or t["title"]])]
    ths = threads.of(conn, sub)
    arts = threads.articles(conn, sub, max(th["days"] for th in ths)) if ths and news.grouped() else []
    for th in ths:
        got = threads.topics(conn, threads.pick(th, arts)[0][:ROWS])
        out.append(_card(f"thread-{th['id']}", {"en": th["name"]}, [
            {"text": t["headline"][:80], "at": views.iso(t["at"]), "uri": f"hm://{mount.NAME}/topic/{t['id']}"}
            for t in got if t["headline"]]))
    return {"cards": [c for c in out if c["data"]["rows"]][:CARDS]}
