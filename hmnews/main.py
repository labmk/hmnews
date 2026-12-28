"""HMNews' HTTP surface.

Every route except health, the contract document and static files
authenticates itself with an hm-access/1 token, from `Authorization: Bearer`
or HMC's `hm_access` cookie. Never move this into the reverse proxy: a
Cloudflare Tunnel delivers WAN traffic on localhost, past Traefik (hmkit
blocks/architecture.md).

It runs only under HMC: the token's `apps` claim says who may open it, and the settings are
pulled from HMC (hmnews/runtime.py). The one exception is `feeds/`: an RSS reader or Home
Assistant cannot send HMC's token and no token goes into a URL, so those routes answer without
sign-in on the LAN only (`lan_only`, docs/architecture.md, Outputs).

The app answers at `/` and at `/<name>` mounted (HMNEWS_BASE_PATH, hmnews/mount.py); every route is registered
under that base. The worker is another process (hmnews/worker.py).
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import (carried, carrier, dashboard, db, hmstate, idempotency, mount, news, routing, rss, rules, runtime,
               settings, sso, sync, threads, views, web, widgets)
from .fetch import Fetcher
from .worker import user_agent

VERSION = web.VERSION   # one reader of the file (web.py), so About and the contract state the same number
CONTRACT = "2.30"


REGRANT = "hm_regrant"

def create_app(data_dir: str | Path | None = None, jwks: dict | None = None, aud: str | None = None,
               base_path: str | None = None, fetcher=None) -> FastAPI:
    data_dir = Path(data_dir or os.environ.get("HMNEWS_DATA", "/data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    if jwks is None and os.environ.get("HMNEWS_HMC_JWKS"):
        jwks = json.loads(os.environ["HMNEWS_HMC_JWKS"])
    aud = aud or os.environ.get("HMNEWS_HMC_AUD")
    base = mount.BASE if base_path is None else base_path.rstrip("/")
    if base not in ("", f"/{mount.NAME}"):
        raise SystemExit(f"the base path must be empty or /{mount.NAME}")
    # HMNews runs only under HMC: without its keys nobody could sign in and without
    # its app key there are no settings, so it refuses to start rather than serve a page nobody can open.
    if not jwks or not aud:
        raise SystemExit("HMNEWS_HMC_JWKS and HMNEWS_HMC_AUD are required: HMNews runs only under HMC")
    conn = db.connect(data_dir / "hmnews.db")
    carried.install(conn)

    @contextmanager
    def own():
        """A connection of the caller's own (sync.py, idempotency.py, Now)."""
        c = db.connect(data_dir / "hmnews.db")
        try:
            yield c
        finally:
            c.close()

    # HMC's origin as this app reaches it; unset, the audience, which is HMC's origin (spec.md §3).
    hmc_url = os.environ.get("HMNEWS_HMC_URL") or aud

    @asynccontextmanager
    async def lifespan(_):
        runtime.start(hmc_url)
        yield
        runtime.stop()

    app = FastAPI(title="HMNews", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.conn = conn
    r = APIRouter()

    def sign_in(request: Request, governor_ok: bool = False) -> tuple[str, str | None]:
        """The caller's `sub` and level. HMC's token is the only way in, from `Authorization: Bearer` or the
        `hm_access` cookie; the level is its `apps` claim, read on every request, so a change in HMC
        reaches the next one. No token is 401; a token without an HMNews entry is 403. The
        governor's token (sub "hmc") is no person, so it passes only where a route says so."""
        tok = sso.token_of(request)
        if not tok:
            raise sso.SignedOut("sign in through HMC")
        verdict, claims = sso.verify(tok, jwks, aud, int(time.time()))
        if verdict != "valid":
            raise sso.SignedOut(f"token {verdict}")
        sub = claims["sub"]
        if sub == sso.GOVERNOR_SUB:
            if governor_ok:
                return sub, None
            raise HTTPException(403, "the governor's token is not a person's")
        return sub, hmstate.level(claims, mount.NAME)

    def governor(request: Request) -> str:
        """`events`, `classify`, `file` and `kinds`: the governor's token only (spec.md §11); a person's is 403."""
        if sign_in(request, governor_ok=True)[0] != sso.GOVERNOR_SUB:
            raise HTTPException(403, "the governor's token is needed")
        return sso.GOVERNOR_SUB

    def person(request: Request) -> str:
        """The signed-in person's `sub`; the governor's token is no person (`sign_in`)."""
        sub, lv = sign_in(request)
        if lv is None:
            raise Refused()
        request.state.level = lv   # web reads it: Feeds and App settings are for admins only
        return sub

    class Refused(Exception):
        """A valid token without HMNews in its `apps` claim."""

    @app.exception_handler(Refused)
    async def _refused(request: Request, _e: Refused):
        """Sign in once more, then 403 (hmkit governance.md, hmkit#540). The `apps` claim is as old
        as `hm_access` (15 min), so a grant made in HMC after it was minted is not in it. A page GET
        drops the token, sets the one-shot `hm_regrant` marker and goes through `/_hmc/login`,
        which mints one with the current grants; refused again with the marker present is the
        403, which clears the marker, so it never loops. The API, a post and a bearer call keep
        the plain 403."""
        path = request.scope["path"]
        secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        bearer = request.headers.get("authorization", "")[:7].lower() == "bearer "
        page = (request.method in ("GET", "HEAD") and not path.startswith(f"{base}/api/")
                and "text/html" in request.headers.get("accept", ""))
        if page and not bearer and REGRANT not in request.cookies:
            here = path + ("?" + request.url.query if request.url.query else "")
            resp = RedirectResponse("/_hmc/login?next=" + quote(here, safe="/"), 303)
            resp.set_cookie(REGRANT, "1", max_age=60, path=f"{base}/", httponly=True, secure=secure,
                            samesite="lax")
            resp.delete_cookie("hm_access", path="/", secure=secure, httponly=True, samesite="lax")
            return resp
        resp = JSONResponse({"detail": f"HMC has not given you access to {mount.DISPLAY}"}, status_code=403)
        resp.delete_cookie(REGRANT, path=f"{base}/", secure=secure, httponly=True, samesite="lax")
        return resp

    @app.exception_handler(sso.SignedOut)
    async def _signed_out(request: Request, e: sso.SignedOut):
        """No valid token. The API answers 401. A page goes to HMC's sign-in and comes back (303, spec
        §3); a form post answers a page saying the session ran out, with the way back: the token
        lives 15 minutes and a phone suspends <hm-bar>'s refresh, so a long-filled form posts without
        one and a redirect would drop what was typed (web.routes' `poster` is that page). Only a
        request that asks for HTML is redirected: a browser's navigation does, a picture's or a
        script's fetch does not, and it is told 401 rather than handed the sign-in page."""
        path = request.scope["path"]
        if path.startswith(f"{base}/api/"):
            return JSONResponse({"detail": str(e)}, status_code=401)
        if request.method in ("GET", "HEAD") and "text/html" in request.headers.get("accept", ""):
            here = path + ("?" + request.url.query if request.url.query else "")
            return RedirectResponse("/_hmc/login?next=" + quote(here, safe="/"), 303)
        return JSONResponse({"detail": str(e)}, status_code=401)

    @r.get("/healthz")
    def healthz():
        conn.execute("SELECT count(*) FROM feeds").fetchone()
        return {"ok": True, "version": VERSION}

    @r.get("/.well-known/hm-app.json")
    def contract():
        return {
            "contract": CONTRACT,
            "app": mount.NAME,
            "name": "HMNews",
            "version": VERSION,
            "base_path": base or "/",
            "icon": web.ICON,
            "health": "healthz",
            "managed_by": "hmc",
            "anonymous": False,
            "sso": {"accepts": "hm-access/1"},
            "storage": {"data": "/data"},
            # Managed only (contract 2.0): HMC stores the values and the app pulls them.
            "settings": settings.items(),
            "ai": {"purposes": list(settings.PURPOSES), "gateway": True},
            # Household birth dates in App state (contract 2.11); declaration only, nothing reads them yet.
            "profile": ["birth_date"],
            # The alerts waiting for the person (hmnews/rules.py): HMC's badge is the only alert (hmnews#4).
            "badge": "api/hm/badge",
            # The headlines for HMC's widget feed, a TV included (hmnews/widgets.py).
            "widgets": "api/hm/widgets",
            # Now and Topic for a generic client (hmnews/views.py), and the numbers HMC's monitoring
            # charts (hmnews/dashboard.py), served to private callers only.
            "entities": ["topic", "digest", "article", "rule", "thread"],
            "views": "api/hm/views",
            # The last 30 days and the person's rules and threads, carried by the phone (hmnews/carried.py).
            "sync": carried.declaration(),
            # HMC's search over every app, and an item's page by its uri (hmnews/sync.py).
            "search": "api/hm/search",
            "resolve": "api/hm/resolve",
            "menu": "api/menu",
            # Routing a digested topic to another app (contract 2.6, hmnews/routing.py): the governor's token only.
            "events": "api/hm/events",
            "classify": "api/hm/classify",
            "file": "api/hm/file",
            "kinds": "api/hm/kinds",
            "observability": {"metrics": "metrics",
                              "series": [{"name": k, "meaning": v} for k, v in dashboard.SERIES.items()]},
        }

    @r.get("/api/version")
    def version(_: str = Depends(person)):
        return {"app": mount.NAME, "version": VERSION}

    def lan_only(request: Request) -> None:
        """404 unless no address the request carries is globally routable: the peer and every
        `X-Forwarded-For` entry (hmkit blocks/integrations.md, "A LAN-only gate"). A caller sends
        its own X-Forwarded-For and Cloudflare appends to it, so every entry is read. The WAN path
        reaches the app without Traefik, so this gate is the app's own."""
        seen = [request.client.host if request.client else ""]
        for h in request.headers.getlist("x-forwarded-for"):
            seen += [a.strip() for a in h.split(",")]
        for a in seen:
            try:
                if ipaddress.ip_address(a.split("%")[0]).is_global:
                    raise HTTPException(404)
            except ValueError:
                if a:   # an entry that is no address at all is not trusted to be local
                    raise HTTPException(404)

    @r.get("/feeds/dash.json")
    def dash_feed(_: None = Depends(lan_only)):
        """Home Assistant's news, in the shape `sensor.common_rss_output` carries (docs/architecture.md, Outputs)."""
        return JSONResponse(news.dash(conn), headers={"Cache-Control": "no-store"})

    @r.get("/feeds/digest.xml")
    def digest_feed(request: Request, _: None = Depends(lan_only)):
        """Every digested topic as RSS 2.0, for any reader on the LAN (docs/architecture.md, Outputs)."""
        self_url = str(request.base_url).rstrip("/") + f"{base}/feeds/digest.xml"
        return Response(rss.build(conn, self_url), media_type="application/rss+xml; charset=utf-8",
                        headers={"Cache-Control": "no-store"})

    @r.get("/feeds/rule/{rid}.xml")
    def rule_feed(rid: int, request: Request, _: None = Depends(lan_only)):
        """A rule's own feed (journey 3): the digested topics it matches. LAN only, as digest.xml;
        a rule without the feed action has none (404)."""
        rule = rules.one(conn, rid)
        if rule is None or not rule["do_feed"]:
            raise HTTPException(404)
        self_url = str(request.base_url).rstrip("/") + f"{base}/feeds/rule/{rid}.xml"
        return Response(rss.build(conn, self_url, rule=rule), media_type="application/rss+xml; charset=utf-8",
                        headers={"Cache-Control": "no-store"})

    @r.get("/feeds/thread/{tid}.xml")
    def thread_feed(tid: int, request: Request, _: None = Depends(lan_only)):
        """A thread's own feed. LAN only, as a rule's."""
        th = threads.one(conn, tid)
        if th is None:
            raise HTTPException(404)
        self_url = str(request.base_url).rstrip("/") + f"{base}/feeds/thread/{tid}.xml"
        return Response(rss.thread(conn, self_url, th), media_type="application/rss+xml; charset=utf-8",
                        headers={"Cache-Control": "no-store"})

    @r.get("/metrics")
    def metrics(_: None = Depends(lan_only)):
        """Contract §12: private callers without a token, 404 to everyone else (the same gate as feeds/)."""
        return Response(dashboard.exposition(conn, VERSION), media_type="text/plain; version=0.0.4; charset=utf-8",
                        headers={"Cache-Control": "no-store"})

    @r.get("/api/hm/views")
    def views_doc(_: str = Depends(person)):
        return views.doc()

    @r.get("/api/hm/badge")
    def badge(sub: str = Depends(person)):
        """Contract §11 `badge`: the person's waiting alerts, by id. Reading it marks nothing."""
        return {"items": [f"alert-{a['id']}" for a in rules.open_alerts(conn, sub)][:5000]}

    @r.get("/api/hm/widgets")
    def widget_cards(sub: str = Depends(person)):
        return widgets.cards(conn, sub)

    def asked(fn, *a):
        """A routing answer, its refusals as the contract's codes: 400 a cursor, kind or bound that is not
        this app's, 404 a uri that is no digest of it."""
        try:
            return fn(*a)
        except routing.BadRequest as e:
            raise HTTPException(400, str(e)) from None
        except routing.NotFound:
            raise HTTPException(404, "no such digest") from None

    @r.get("/api/menu")
    def menu(_: str = Depends(governor)):
        """HMC's menu of the app (spec.md §4 Menu): the way to the Threads pages, for whoever reads the menu."""
        return {"children": [{"id": "threads", "title": views._words("threads.title"), "kind": "link", "href": "follow"}]}

    @r.get("/api/hm/events")
    def events(after: str | None = None, limit: int = 200, _: str = Depends(governor)):
        return asked(routing.events, conn, after, limit)

    @r.post("/api/hm/classify")
    async def classify(request: Request, _: str = Depends(governor)):
        """Scores for HMC's rulesets (spec.md §11): one digest or the whole app in pages, against a basis
        this app issues or the one HMC sends back. The governor's token only: a person may not score a
        digest nobody asked about."""
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return JSONResponse({"error": "unsupported", "message": "not JSON"}, status_code=415)
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > routing.hc.CLASSIFY_MAX_BYTES:
                return JSONResponse({"error": "too_large"}, status_code=413)
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeError):
            return JSONResponse({"error": "unsupported", "message": "not JSON"}, status_code=415)
        status, payload = await run_in_threadpool(routing.classify, conn, body)
        return JSONResponse(payload, status_code=status)

    @r.get("/api/hm/kinds")
    def kinds(kind: str | None = None, after: str | None = None, limit: int = 200, _: str = Depends(governor)):
        """The kinds of topic and the apps they go to (spec.md §11 `kinds`); with `kind` the carried digests
        of that kind in pages. A route is a kind rule HMC reads; it copies nothing until a person makes it
        Live there."""
        if kind is None:
            return routing.kinds(conn)
        return asked(routing.kind_items, conn, kind, after, limit)

    @r.post("/api/hm/kinds")
    async def kind_states(request: Request, _: str = Depends(governor)):
        """HMC's state of each kind rule this app's links make (spec.md §11 `kinds`, 2.5), shown on Rules."""
        try:
            body = json.loads(await request.body())
        except (ValueError, UnicodeError):
            body = None
        if routing.hc.kind_states_errors(body):
            raise HTTPException(400, "not a list of kind rules and their states")
        await run_in_threadpool(routing.report_states, conn, body["rules"])
        return Response(status_code=204)

    @r.get("/api/hm/file")
    def file_route(uri: str = "", _: str = Depends(governor)):
        """The bytes of one carried digest, for HMC to copy it (spec.md §11 `file`). Read-only, repeatable."""
        row = asked(routing.carried, conn, uri)
        return Response(row["body"], media_type=carrier.MEDIA_TYPE, headers={
            "X-HM-Sha256": hashlib.sha256(row["body"]).hexdigest(),
            "Content-Disposition": f'attachment; filename="topic-{row["topic"]}-{row["version"]}.json"'})

    sync.routes(r, person, own)

    def caller(request: Request) -> str | None:
        try:
            return person(request)
        except (sso.SignedOut, Refused, HTTPException):
            return None

    app.add_middleware(idempotency.Idempotency, base=base, own=own, person=caller)
    web.routes(r, conn, own, base, person, fetcher or (lambda: Fetcher(user_agent())))
    app.include_router(r, prefix=base)
    app.mount(f"{base}/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    web.headers(app)
    return app

