"""The routes a phone reads and writes: the walk, the lists and items of the views, and the actions its
outbox sends (carried.py, views.py, idempotency.py).

Each runs on a connection of its own (`own`): a walk must not read inside a write another request has
open on the shared one.
"""
from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from . import carried, follow, i18n, mount, news, rules, search, threads, topics, views


def routes(r: APIRouter, person, own) -> None:

    @r.get("/api/hm/sync")
    def walk(since: str | None = None, after: str | None = None, limit: str = "200", sub: str = Depends(person)):
        with own() as conn:
            status, body = carried.walk(conn, sub, since, after, limit)
        return JSONResponse(body, status_code=status)

    def listed(read, after: str | None, limit: str) -> dict:
        if not (limit.isascii() and limit.isdigit() and len(limit) < 10):
            raise HTTPException(400, "limit is a number")
        with own() as conn:
            if after is None:
                carried.settle(conn)
            try:
                return read(conn, after, int(limit))
            except views.NoTopic:
                raise HTTPException(404, "no such topic") from None
            except views.NoThread:
                raise HTTPException(404, "no such thread") from None
            except news.BadCursor:
                raise HTTPException(400, "after is not a cursor of this list") from None

    def one(sub: str, kind: str, id_: str) -> dict:
        with own() as conn:
            got = views.some(conn, sub, kind, [int(id_)]) if id_.isdecimal() and len(id_) < 19 else []
        if not got:
            raise HTTPException(404, f"no such {kind}")
        return got[0]

    @r.get("/api/hm/topics")
    def topics_list(thread: str | None = None, q: str | None = None, after: str | None = None,
                    limit: str = str(views.PAGE), sub: str = Depends(person)):
        """`q` searches the thread, or without one all news (hmnews/search.py)."""
        q = search.asked(q)
        return listed(lambda c, a, n: views.page(c, sub, a, n, q) if thread is None
                      else views.thread_page(c, sub, thread, a, n, q), after, limit)

    @r.get("/api/hm/search")
    def app_search(q: str = "", limit: str = str(search.ROWS), sub: str = Depends(person)):
        """Contract §11 `search`, for HMC's search over every app."""
        q = search.asked(q)
        if not q:
            raise HTTPException(400, "q is empty")
        return listed(lambda c, a, n: search.rows(c, sub, q, n), None, limit)

    @r.get("/api/hm/resolve")
    def resolve(uri: str = "", sub: str = Depends(person)):
        """Contract §11 `resolve`: an item's name and its page. An article opens at its publisher, through the
        route that marks its topic read."""
        m = re.fullmatch(rf"hm://{mount.NAME}/([a-z]+)/([\w.:-]{{1,128}})", uri, re.ASCII)
        if m is None:
            raise HTTPException(400, f"not an item of {mount.NAME}")
        kind, id_ = m[1], m[2]
        if kind not in ("topic", "digest", "article", "rule", "thread"):
            raise HTTPException(404, f"no such {kind}")
        of = id_
        if kind == "digest":   # one version of a topic's digest (hmnews/carrier.py)
            with own() as conn:
                row = conn.execute("SELECT topic FROM carried WHERE id = ?", (id_,)).fetchone()
            of = str(row["topic"]) if row else ""
        item = one(sub, "topic" if kind == "digest" else kind, of)
        if kind == "article":
            path = f"topics/{item['topic'].rsplit('/', 1)[1]}/open?article={id_}"
        else:
            path = f"{'topics' if kind == 'digest' else kind + 's'}/{of}"
        return {"uri": uri, "label": item.get("title") or item.get("name") or mount.DISPLAY, "url": path, "kind": kind}

    @r.get("/api/hm/threads")
    def threads_list(sub: str = Depends(person)):
        return listed(lambda c, a, n: views.thread_choices(c, sub), None, "1")

    @r.post("/api/hm/threads/seen")
    def thread_seen(request: Request, thread: str | None = None, sub: str = Depends(person)):
        """A tab was looked at (contract 2.30, a filter's `seen`): its number starts again from now."""
        same_site(request)
        with own() as conn:
            try:
                views.thread_seen(conn, sub, thread)
            except views.NoThread:
                raise HTTPException(404, "no such thread") from None
        return Response(status_code=204)

    @r.get("/api/hm/items/thread")
    def thread_items(after: str | None = None, limit: str = str(views.PAGE), sub: str = Depends(person)):
        return listed(lambda c, a, n: views.thread_items(c, sub, a, n), after, limit)

    @r.get("/api/hm/items/thread/{tid}")
    def thread_item(tid: str, sub: str = Depends(person)):
        return one(sub, "thread", tid)

    @r.get("/api/hm/topics/{tid}")
    def topic_item(tid: str, sub: str = Depends(person)):
        return one(sub, "topic", tid)

    @r.get("/api/hm/articles")
    def articles_list(topic: str | None = None, after: str | None = None, limit: str = str(views.PAGE),
                      sub: str = Depends(person)):
        return listed(lambda c, a, n: views.article_page(c, sub, topic, a, n), after, limit)

    @r.get("/api/hm/articles/{aid}")
    def article_item(aid: str, sub: str = Depends(person)):
        return one(sub, "article", aid)

    @r.get("/api/hm/rules")
    def rules_list(after: str | None = None, limit: str = str(views.PAGE), sub: str = Depends(person)):
        return listed(lambda c, a, n: views.rule_page(c, sub, a, n), after, limit)

    @r.get("/api/hm/rules/{rid}")
    def rule_item(rid: str, sub: str = Depends(person)):
        return one(sub, "rule", rid)

    # --- the actions -------------------------------------------------------------------------

    async def form(request: Request) -> dict:
        """A JSON object. Its content type makes a browser ask first, so another site cannot send one."""
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "application/json only")
        try:
            body = json.loads(await request.body())
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise HTTPException(400, "a JSON object")
        return body

    def same_site(request: Request) -> None:
        if request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none"):
            raise HTTPException(403, "cross-site write")

    def guarded(conn, sub: str, request: Request, kind: str, id_: str) -> JSONResponse | None:
        try:
            return carried.guard(conn, sub, request.headers.get("if-match"), kind, id_)
        except carried.NotFound:
            raise HTTPException(404, f"no such {kind}") from None

    def answer(conn, sub: str, kind: str, id_: int, status: int = 200) -> JSONResponse:
        made = {"Location": carried.uri(f"{kind}/{id_}")} if status == 201 else {}
        return JSONResponse(views.some(conn, sub, kind, [id_])[0], status_code=status,
                            headers={**carried.etag(conn, sub, kind, id_), **made})

    def household(request: Request) -> None:
        if request.state.level != "admin":
            raise HTTPException(403, f"what is for the household is kept by {mount.DISPLAY}'s admins")

    def fields(form: dict, body: dict, held: dict | None = None) -> dict:
        """The form's keys over what the item holds, so an edit may carry only what it changes."""
        kinds = {"string": str, "bool": bool, "enum": (str, int)}
        for k, v in body.items():
            if k not in form or not (v is None or isinstance(v, kinds[form[k]])) or (form[k] == "enum" and isinstance(v, bool)):
                raise HTTPException(400, f"{k[:40]}: not a value of this form")
        return {**(held or {}), **body}

    def chosen(conn, body: dict) -> list[str] | None:
        """`feed_ids` beside the form's own keys, taken out of `body`: the feeds by number, as `follow` lists them. None
        when it is absent, so a client that knows nothing of them changes nothing."""
        if "feed_ids" not in body:
            return None
        ids = body.pop("feed_ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) and i.isascii() and i.isdigit() and len(i) < 19 for i in ids):
            raise HTTPException(400, "feed_ids: a list of feeds")
        held = {str(r[0]) for r in conn.execute("SELECT id FROM feeds")}
        if not held.issuperset(ids):
            raise HTTPException(400, "feed_ids: no such feed")
        return ids

    def save(conn, sub: str, f: dict, feeds: list[str], rid: int | None = None, of=rules) -> int:
        try:
            return of.save(conn, "" if f.get("household") else sub, f, feeds, rid)
        except of.Invalid as e:
            raise HTTPException(400, str(e)) from None

    def edited(conn, sub: str, request: Request, kind: str, id_: str, body: dict, of, form: dict):
        """An edit of a thread or a rule. Feeds the body does not name stay."""
        refused = guarded(conn, sub, request, kind, id_)
        if refused is not None:
            return refused
        ids = chosen(conn, body)
        held = of.one(conn, int(id_))
        f = fields(form, body, {**dict(held), "household": held["owner"] == ""})
        if held["owner"] == "" or f["household"]:
            household(request)
        save(conn, sub, f, [str(i) for i in rules.feed_ids(held)] if ids is None else ids, int(id_), of)
        return answer(conn, sub, kind, int(id_))

    # --- Follow on the phone (hmnews/follow.py) ----------------------------------------------

    @r.get("/api/hm/follow")
    def follow_page(request: Request, sub: str = Depends(person)):
        with own() as conn:
            return follow.page(conn, sub, request.state.level == "admin")

    @r.get("/api/hm/follow/from/{tid}")
    def follow_from(tid: str, request: Request, sub: str = Depends(person)):
        """The forms a topic opens: `thread` for Follow, `rule` for Mute. Nothing is kept."""
        one(sub, "topic", tid)
        t = i18n.translator(i18n.pick(request.headers.get("accept-language")))
        with own() as conn:
            tp = dict(conn.execute("SELECT * FROM topics WHERE id = ?", (int(tid),)).fetchone())
        return {"thread": follow.thread_from(tp), "rule": follow.mute_from(tp, t("rules.mute_name"))}

    @r.post("/api/hm/follow/try/{kind}")
    async def follow_try(kind: str, request: Request, sub: str = Depends(person)):
        """What the form as typed would match. Keeps nothing, so it takes no key and no revision."""
        if kind not in ("thread", "rule"):
            raise HTTPException(404, "no such form")
        body = await form(request)

        def look() -> dict:
            with own() as conn:
                ids = chosen(conn, body) or []
                f = fields(views.THREAD_FORM if kind == "thread" else views.RULE_FORM, body)
                carried.settle(conn)
                try:
                    return follow.try_thread(conn, sub, f, ids) if kind == "thread" else follow.try_rule(conn, f, ids)
                except (threads.Invalid, rules.Invalid) as e:
                    raise HTTPException(400, str(e)) from None
        return await run_in_threadpool(look)

    @r.post("/api/hm/items/topic/{tid}")
    def topic_read(tid: str, request: Request, sub: str = Depends(person)):
        """*Mark as read*: the topic with the articles it has now. A second one changes nothing."""
        same_site(request)
        with own() as conn:
            refused = guarded(conn, sub, request, "topic", tid)
            if refused is not None:
                return refused
            topics.mark_read(conn, sub, int(tid), conn.execute("SELECT n FROM topics WHERE id = ?", (int(tid),)).fetchone()[0])
            return answer(conn, sub, "topic", int(tid))

    @r.post("/api/hm/items/article/{aid}")
    def article_not_this(aid: str, request: Request, sub: str = Depends(person)):
        """*Not this topic*: the story moves out into a topic of its own."""
        same_site(request)
        with own() as conn:
            refused = guarded(conn, sub, request, "article", aid)
            if refused is not None:
                return refused
            if topics.not_this(conn, int(aid)) is None:
                raise HTTPException(400, "this article is a copy, or alone in its topic")
            return answer(conn, sub, "article", int(aid))

    @r.post("/api/hm/items/rule")
    async def rule_new(request: Request, sub: str = Depends(person)):
        return created(request, sub, "rule", await form(request), rules, views.RULE_FORM)

    @r.post("/api/hm/items/thread")
    async def thread_new(request: Request, sub: str = Depends(person)):
        return created(request, sub, "thread", await form(request), threads, views.THREAD_FORM)

    def created(request: Request, sub: str, kind: str, body: dict, of, form_: dict) -> JSONResponse:
        with own() as conn:
            ids = chosen(conn, body) or []
            f = fields(form_, body)
            if f.get("household"):
                household(request)
            return answer(conn, sub, kind, save(conn, sub, f, ids, of=of), 201)

    @r.patch("/api/hm/items/rule/{rid}")
    async def rule_edit(rid: str, request: Request, sub: str = Depends(person)):
        body = await form(request)
        with own() as conn:
            return edited(conn, sub, request, "rule", rid, body, rules, views.RULE_FORM)

    @r.patch("/api/hm/items/thread/{tid}")
    async def thread_edit(tid: str, request: Request, sub: str = Depends(person)):
        body = await form(request)
        with own() as conn:
            return edited(conn, sub, request, "thread", tid, body, threads, views.THREAD_FORM)

    @r.delete("/api/hm/items/thread/{tid}")
    def thread_delete(tid: str, request: Request, sub: str = Depends(person)):
        same_site(request)
        with own() as conn:
            refused = guarded(conn, sub, request, "thread", tid)
            if refused is not None:
                return refused
            if threads.one(conn, int(tid))["owner"] == "":
                household(request)
            threads.remove(conn, int(tid))
            return Response(status_code=204, headers=carried.etag(conn, sub, "thread", int(tid)))

    @r.delete("/api/hm/items/rule/{rid}")
    def rule_delete(rid: str, request: Request, sub: str = Depends(person)):
        same_site(request)
        with own() as conn:
            refused = guarded(conn, sub, request, "rule", rid)
            if refused is not None:
                return refused
            if rules.one(conn, int(rid))["owner"] == "":
                household(request)
            conn.execute("DELETE FROM rules WHERE id = ?", (int(rid),))
            return Response(status_code=204, headers=carried.etag(conn, sub, "rule", int(rid)))
