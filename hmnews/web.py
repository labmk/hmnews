"""The pages. Two sections: News (Now and the person's threads, a strip under the header) and Follow (threads, rules
and feeds on one page); below them Topic, the forms, Dashboard and About. Server-rendered and usable with JavaScript
off (hmkit blocks/architecture.md). Three scripts, all enhancement only: the vendored <hm-bar> and bars.js, and
static/app.js.

The chrome is the kit's (hmkit design/maui.md, bars.py): HMC's mark, the name with one line under it, then options and
the account menu; sections, search and the corner button stand at the bottom of a phone.

Every URL is relative to the base path, built by `url()`, so the same page is right at `/` and
at `/<name>` (contract §2 rule 2).
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import time
from datetime import datetime
from email.parser import BytesParser
from email.policy import HTTP
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from . import carried, carrier, dashboard, digest, feeds, follow, i18n, models, mount, news, routing, rules, search, settings, sso, threads, topics
from .bars import Bars

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'")

# THE ICON'S URL CARRIES ITS HASH (hmkit contract §1 `icon`): HMC's tile and the phone cache the
# picture by URL, so a new drawing is a new URL; the plain path keeps working.
ICON = "static/icon.svg?v=" + hashlib.sha256(
    (Path(__file__).parent / "static" / "icon.svg").read_bytes()).hexdigest()[:10]

# THE SHARED SET: hmkit ui/icons.json, vendored byte-identical (design-check), because this app
# renders in Python and cannot import icons.js.
KIT_ICONS = json.loads((Path(__file__).parent / "static" / "icons.json").read_text(encoding="utf-8"))["icons"]
NOW = "?tab=now"   # Now itself: the bare address opens the tab the person used last
MAX_OPML = 2 * 1024 * 1024


def icon(name: str) -> str:
    return (f'<svg class="ico" viewBox="0 0 24 24" width="20" height="20" fill="currentColor" '
            f'aria-hidden="true" focusable="false">{KIT_ICONS[name]}</svg>')


def _e(s) -> str:
    return html.escape(str(s), quote=True)


# One reader of the file, shared with main.py: the About page and the contract state the same number.
VERSION = (Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()


def when(ts: int | None) -> str:
    """The app's one date formatter (locale-check: formatter): European, in the household's zone."""
    if not ts:
        return ""
    return datetime.fromtimestamp(ts, settings.zone()).strftime("%d.%m.%Y %H:%M")


class SessionLost(Exception):
    """A form post that arrived with no valid HMC token. It carries the page to answer with:
    a FastAPI dependency cannot return a response."""
    def __init__(self, response: HTMLResponse):
        self.response = response


def headers(app: FastAPI) -> None:
    @app.exception_handler(SessionLost)
    async def _session_lost(request: Request, exc: SessionLost):
        return exc.response

    @app.middleware("http")
    async def _csp(request: Request, call_next):
        resp = await call_next(request)
        if resp.headers.get("content-type", "").startswith("text/html"):
            resp.headers["Content-Security-Policy"] = CSP
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["Referrer-Policy"] = "same-origin"
        return resp


def routes(r: APIRouter, conn, own, base: str, person, fetcher) -> None:
    """`fetcher()` makes the Fetcher that adding a feed discovers it with (docs/user.md, Add and look after feeds);
    polling is the worker's."""
    def url(path: str) -> str:
        return f"{base}/{path.lstrip('/')}"

    def bars(t) -> Bars:
        return Bars(icon, {"home": "HMC", "back": t("nav.back"), "sections": t("nav.sections"),
                           "search": t("nav.search"), "close": t("search.close"), "options": t("nav.options")})

    def acct_menu(t) -> str:
        """The far right: exactly Account, About, App settings for admins, Reload, Sign out (hmkit blocks/ui.md, "Behind
        the account button"). HMNews has no page of its own for a person, so Account goes straight to HMC's. Reload is
        a script action, hidden until bars.js runs. Sign out is HMC's own form, which clears both cookies."""
        b = bars(t)
        return b.menu("account", t("menu.label"),
                      b.link(t("menu.account"), "/_hmc/account") + b.link(t("menu.about"), url("about"))
                      # HMC's page for HMNews, for its admins only: HMC refuses it to anyone else
                      + (b.link(t("menu.app_settings"), f"/_hmc/registry/{mount.NAME}") if getattr(t, "admin", False) else "")
                      + f'<button type="button" role="menuitem" data-reload hidden>{_e(t("menu.reload"))}</button>'
                      f'<form method="post" action="/_hmc/logout" role="none">'
                      f'<button type="submit" role="menuitem">{_e(t("menu.signout"))}</button></form>', cls="acct")

    def tools(t) -> str:
        """The corner of News: what a person starts from here, the most used first (P8)."""
        b = bars(t)
        return b.menu("tools", t("nav.tools"), b.link(t("threads.new"), url("threads/new")) + b.link(t("rules.new"), url("rules/new"))
                      + b.RULE + b.link(t("nav.dashboard"), url("dashboard")), cls="corner")

    def page(t, title: str, body: str, status: int = 200, back: bool | str = False, msg: str = "", error: str = "",
             section: str = "news", place: str = "", context: str = "", subjects=(), options: str = "", find: str = "",
             corner: str = "", cls: str = "") -> HTMLResponse:
        """The frame of every page. A section's page carries the app's name and `context` under it. `back`: a page below
        one, so Back and that page's title stand there; True leads to Now, a path to that path (never history.back():
        a shared link has no history). `place`: what bars.js keeps the scroll position under.
        `msg`: the line after a redirect (?msg=, kit); `error`: the same line as an error."""
        head = bars(t).header(
            title if back else mount.PRODUCT, context, back=url(NOW if back is True else back) if back else "",
            sections=() if back else [(t("nav.news"), url(NOW), section == "news", None), (t("nav.follow"), url("follow"), section == "follow", None)],
            subjects=subjects, subjects_label=t("threads.title"), options=options, find=find, corner=corner,
            account=acct_menu(t), offline=t("nav.offline"))
        note = (f'<p class="notice" role="status">{_e(msg)}</p>' if msg else "") + \
               (f'<p class="notice error" role="alert">{_e(error)}</p>' if error else "")
        return HTMLResponse(f"""<!doctype html>
<html lang="{t.lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{_e(title)} · {_e(mount.DISPLAY)}</title>
<link rel="icon" href="{url(ICON)}">
<link rel="stylesheet" href="{url('static/tokens.css')}">
<link rel="stylesheet" href="{url('static/primitives.css')}">
<link rel="stylesheet" href="{url('static/hm-bar.css')}">
<link rel="stylesheet" href="{url('static/bars.css')}">
<link rel="stylesheet" href="{url('static/app.css')}">
<script type="module" src="{url('static/hm-bar.js')}"></script>
<script defer src="{url('static/bars.js')}"></script>
<script defer src="{url('static/app.js')}"></script>
</head><body class="{cls}" data-app="{_e(mount.NAME)}"{f' data-place="{_e(place)}"' if place else ""}>
<hm-bar></hm-bar>
{head}
<main>{note}{body}</main>
</body></html>""", status_code=status, headers={"Vary": "Accept-Language"})

    def poster(request: Request) -> str:
        """`person` for a form post. Signed out, it answers a page, not JSON: the session ran
        out, go back and press again, or sign in again through HMC and come back to the report.
        <hm-bar> renews the token before a post (hmkit 5.79.4); this is what shows when it could
        not, or with JavaScript off."""
        try:
            return person(request)
        except sso.SignedOut:
            pass
        t = lang(request)
        back = url("follow")
        login = "/_hmc/login?next=" + quote(back, safe="")
        raise SessionLost(page(t, t("signin.lost_title"),
                               f"<p>{_e(t('signin.lost_body'))}</p><div class=\"actions\">"
                               f'<a class="btn btn-primary" href="{_e(back)}">{_e(t("signin.lost_back"))}</a>'
                               f'<a class="btn" href="{_e(login)}">{_e(t("signin.lost_login"))}</a></div>',
                               status=401, back="follow"))

    def same_origin(request: Request) -> None:
        """A form post from another site is refused. The browser sends Origin on every
        cross-site POST; Sec-Fetch-Site says the same where it is supported."""
        site = request.headers.get("sec-fetch-site")
        if site and site not in ("same-origin", "none"):
            raise HTTPException(403, "cross-site form post")
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            raise HTTPException(403, "cross-site form post")

    async def form(request: Request) -> dict[str, str]:
        raw = (await request.body()).decode("utf-8", "replace")
        return {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}

    def lang(request: Request):
        t = i18n.translator(i18n.pick(request.headers.get("accept-language")))
        t.admin = getattr(request.state, "level", None) == "admin"   # set by main.person
        return t

    def admin(request: Request) -> None:
        if getattr(request.state, "level", None) != "admin":
            raise HTTPException(403, f"feeds are managed by {mount.DISPLAY}'s admins")

    def back_to(path: str, **q) -> RedirectResponse:
        qs = "&".join(f"{k}={quote(str(v), safe='')}" for k, v in q.items())
        return RedirectResponse(url(path) + (f"?{qs}" if qs else ""), 303)

    def message(t, request: Request) -> tuple[str, str]:
        """The line after a redirect: ?msg=<key> from the app's own words, ?error=<text> as given."""
        m = request.query_params.get("msg", "")
        msg = ""
        if m in ("added", "saved", "removed", "moved", "rule_saved", "rule_removed", "dismissed", "routes_saved",
                 "thread_saved", "thread_removed", "threads_started"):
            msg = t(f"msg.{m}")
        elif m == "imported":
            msg = t("msg.imported", added=request.query_params.get("added", "0"),
                    skipped=request.query_params.get("skipped", "0"))
        return msg, request.query_params.get("error", "")[:300]

    def story_html(t, s: dict) -> str:
        n = len(s["sources"])
        src = "".join(f'<li><a href="{_e(x["url"])}" rel="noopener noreferrer">{_e(x["feed"])}</a></li>'
                      for x in s["sources"])
        count = t("now.source") if n == 1 else t("now.sources", n=n)
        return (f'<article class="story"><h2><a href="{_e(s["url"])}" rel="noopener noreferrer">'
                f'{_e(s["title"] or s["url"])}</a></h2>'
                f'<p class="meta">{_e(when(s["published_at"] or s["read_at"]))} · {_e(count)}</p>'
                f'<ul class="sources" aria-label="{_e(count)}">{src}</ul></article>')

    def headline(tid: int, text: str, source: bool, article: int | None = None) -> str:
        """A topic's headline: one tap opens the article at its publisher, through the route that marks the topic
        read (topic_open). `article`: the one a thread names it by. Without a source it opens the Topic page."""
        if not source:
            return f'<h2><a href="{url(f"topics/{tid}")}">{_e(text)}</a></h2>'
        path = f"topics/{tid}/open" + (f"?article={article}" if article else "")
        return f'<h2><a href="{url(path)}" rel="noopener noreferrer">{_e(text)}</a></h2>'

    def topic_link(t, tid: int, n: int) -> str:
        """The Topic page's own control on a row: how many sources it has."""
        return (f'<a class="topic-link" href="{url(f"topics/{tid}")}">'
                f'{_e(t("now.source") if n == 1 else t("now.sources", n=n))}</a>')

    def topic_html(t, tp: dict, seen: int | None) -> str:
        """One topic on Now, in a thread or among what a search found: the headline opens the article, the number of
        sources the Topic page; heat and a chip for new, updated or burning; the sources link out, one per feed."""
        n = tp["sources"]
        chips = ""
        if tp["burns"]:
            chips += f'<span class="chip burn">{_e(t("topic.burning"))}</span>'
        if seen is None:
            chips += f'<span class="chip">{_e(t("topic.new"))}</span>'
        elif tp["n"] > seen:
            chips += f'<span class="chip">{_e(t("topic.updated"))}</span>'
        count = t("now.source") if n == 1 else t("now.sources", n=n)
        src = "".join(f'<li><a href="{_e(x["url"])}" rel="noopener noreferrer">{_e(x["feed"])}</a></li>'
                      for x in tp["sources_list"])
        summary = (f'<p class="digest">{_e(tp["d"]["summary"])} <small class="machine">{_e(t("digest.machine"))}</small></p>'
                   if tp["d"] else "")
        return (f'<article class="story">{headline(tp["id"], tp["headline"], bool(tp["sources_list"]), tp.get("article"))}'
                f'<p class="meta">{chips} {_e(t("topic.heat", heat=f"{tp['heat']:.1f}"))} · {topic_link(t, tp["id"], n)} · {_e(when(tp["last_join_at"]))}</p>'
                f'{summary}<ul class="sources" aria-label="{_e(count)}">{src}</ul></article>')

    def more_html(t, after: str | None, path: str = "") -> str:
        """The next page of a list, a plain link: it never grows on its own."""
        return (f'<div class="actions"><a class="btn" href="{_e(url(path))}{"&amp;" if "?" in path else "?"}after={_e(after)}">{_e(t("now.more"))}</a></div>'
                if after else "")

    def choices(request: Request) -> dict[str, bool]:
        """What the options menu holds: the newest first instead of the hottest, and only what is unread. The address
        decides, else what this browser chose last."""
        kept = request.cookies.get(f"{mount.NAME}_view", "")
        q = request.query_params
        return {"new": q["order"] == "new" if "order" in q else "new" in kept,
                "unread": q["unread"] == "1" if "unread" in q else "unread" in kept}

    def keep(resp: HTMLResponse, pick: dict[str, bool]) -> HTMLResponse:
        resp.set_cookie(f"{mount.NAME}_view", ".".join(k for k, v in pick.items() if v) or "-", max_age=365 * news.DAY,
                        path=(base or "") + "/", httponly=True, samesite="lax")
        return resp

    def options_menu(t, path: str, pick: dict[str, bool], th=None, edit: bool = False) -> str:
        """Order and unread only (P3); a thread is by its newest article always, and can be changed from here."""
        b, q = bars(t), "&" if "?" in path else "?"
        rows = ""
        if th is None:
            rows = (b.link(t("options.hot"), url(f"{path}{q}order=hot"), on=not pick["new"])
                    + b.link(t("options.new"), url(f"{path}{q}order=new"), on=pick["new"]) + b.RULE)
        rows += b.link(t("options.unread"), url(f"{path}{q}unread={'0' if pick['unread'] else '1'}"), on=pick["unread"])
        rows += b.link(t("options.muted"), url("muted"))
        if edit:
            rows += b.RULE + b.link(t("threads.edit"), url(f"threads/{th['id']}/edit"))
        return b.menu("options", t("nav.options"), rows, dot=pick["unread"] or (th is None and pick["new"]))

    def topics_now(t, c, sub: str, after: str | None, since: int, pick: dict[str, bool]) -> str:
        """The burning topics, hottest first, then every other one by its last article; or all by their last article.
        The alerts, the burning ones and the hints stand on the first page only."""
        if after is None:
            carried.settle(c)
        only = news.unread(c, sub) if pick["unread"] else None
        hot = [] if pick["new"] else [tp for tp in news.burning(c, sub) if only is None or tp["id"] in only]
        got, more = news.topic_page(c, sub, after, less={tp["id"] for tp in hot}, only=only)
        seen = topics.reads(c, sub)
        rows = "".join(topic_html(t, tp, seen.get(tp["id"])) for tp in got)
        if after is not None:
            return (rows or f'<p class="empty">{_e(t("now.end"))}</p>') + more_html(t, more)
        body = alerts_html(t, sub)
        if hot:
            body += (f'<section><h2 class="group" data-context="{_e(t("topic.burning_now"))}">{_e(t("topic.burning_now"))}</h2>'
                     + "".join(topic_html(t, tp, seen.get(tp["id"])) for tp in hot) + "</section>"
                     + (f'<section><h2 class="group" data-context="{_e(t("now.newest"))}">{_e(t("now.newest"))}</h2>{rows}</section>' if rows else ""))
        else:
            body += rows or f'<p class="empty">{_e(t("now.all_read" if only is not None else "now.empty"))}</p>'
        body += more_html(t, more)
        muted = news.muted_count(c, sub, int(time.time()) - news.WINDOW * news.DAY)
        if muted:
            body += f'<p class="hint"><a href="{url("muted")}">{_e(t("now.muted", n=muted))}</a></p>'
        waiting = news.ungrouped(c, since)
        if waiting:
            body += f'<p class="hint">{_e(t("now.grouping", n=waiting))}</p>'
        return body

    def stories_now(t, c, after: str | None) -> str:
        got, more = news.story_page(c, after)
        lead = f'<p class="hint">{_e(t("now.no_model"))}</p>' if after is None else ""
        return (lead + ("".join(story_html(t, x) for x in got)
                        or f'<p class="empty">{_e(t("now.empty" if after is None else "now.end"))}</p>') + more_html(t, more))

    def strip(t, c, sub: str, current: int, arts: list[dict] | None = None) -> tuple[list, int]:
        """(Now and the person's threads for the strip under the header, each with how many topics got news since its
        last look; that number for `current`). Links, so they work with JavaScript off. No strip without a thread."""
        ths = threads.of(c, sub)
        days = max((th["days"] for th in ths), default=1)
        got = threads.unread(c, sub, ths, (threads.articles(c, sub, days) if ths else []) if arts is None else arts)
        return [(t("nav.now"), url(NOW), current == threads.NOW, got[threads.NOW])] + [
            (th["name"], url(f"threads/{th['id']}"), th["id"] == current, got[th["id"]]) for th in ths], got.get(current, 0)

    def news_word(t, name: str, n: int) -> str:
        """The line under the name: where the person is and what came since their last look."""
        return f"{name}, {t('threads.unread', n=n) if n else t('now.nothing_new')}"

    @r.get("/", response_class=HTMLResponse)
    def now_page(request: Request, after: str | None = None, sub: str = Depends(person)):
        """Now. The bare address, which is how HMC opens the app, goes to the tab the person used last."""
        t = lang(request)
        if not request.query_params:
            tab = threads.last(conn, sub)
            if tab != threads.NOW:
                return back_to(f"threads/{tab}")
        since = int(time.time()) - news.DAY
        pick, subjects, n = choices(request), [], 0
        if not conn.execute("SELECT 1 FROM feeds LIMIT 1").fetchone():
            body = (f'<p class="empty">{_e(t("now.no_feeds"))} ' +
                    (f'<a href="{url("feeds/new")}">{_e(t("now.add_feeds"))}</a>' if t.admin else _e(t("now.ask_admin", app=mount.DISPLAY)))
                    + "</p>")
        else:
            try:
                with own() as c:   # its mutes are settled in a write of their own (carried.settle)
                    body = topics_now(t, c, sub, after, since, pick) if news.grouped() else stories_now(t, c, after)
                    if news.grouped() or threads.of(c, sub):
                        subjects, n = strip(t, c, sub, threads.NOW)
                    if after is None:
                        threads.seen(c, sub, threads.NOW)
            except news.BadCursor:
                raise HTTPException(400, "after is not a cursor of this list") from None
        msg, _ = message(t, request)
        b = bars(t)
        return keep(page(t, t("now.title"), body, msg=msg, subjects=subjects, place="now", cls="news",
                         context=news_word(t, t("now.title"), n), corner=tools(t),
                         options=options_menu(t, NOW, pick) if news.grouped() else "",
                         find=b.find(url("search"), t("search.hint_all"), close=url(NOW))), pick)

    @r.get("/muted", response_class=HTMLResponse)
    def muted_page(request: Request, after: str | None = None, sub: str = Depends(person)):
        """The topics a mute rule keeps from Now, last joined first, so a rule that takes too much is found."""
        t = lang(request)
        with own() as c:
            if after is None:
                carried.settle(c)
            try:
                got, more = news.topic_page(c, sub, after, muted=True)
            except news.BadCursor:
                raise HTTPException(400, "after is not a cursor of this list") from None
            seen = topics.reads(c, sub)
        body = ("".join(topic_html(t, tp, seen.get(tp["id"])) for tp in got)
                or f'<p class="empty">{_e(t("muted.none" if after is None else "now.end"))}</p>') + more_html(t, more, "muted")
        return page(t, t("options.muted"), body, back=True, context=t("muted.why"))

    @r.get("/follow", response_class=HTMLResponse)
    def follow_page(request: Request, sub: str = Depends(person)):
        """What the person set up, on one page: threads, rules and, for an admin, the household's feeds. Each line says
        what it does; its form is a page of its own."""
        t = lang(request)
        msg, error = message(t, request)
        ths, rls = threads.of(conn, sub), rules.of(conn, sub)
        fs = conn.execute("SELECT * FROM feeds ORDER BY section, title, id").fetchall()
        def group(key: str, title: str, rows: str, empty: str) -> str:
            return (f'<section id="{key}"><h2 class="group" data-context="{_e(title)}">{_e(title)}</h2>'
                    + (f'<ul class="list rows">{rows}</ul>' if rows else f'<p class="empty">{_e(empty)}</p>'))
        def row(path: str, name: str, what: str, house: bool = False, warn: str = "") -> str:
            chip = f'<span class="chip">{_e(t("rules.household_chip"))}</span>' if house else ""
            return (f'<li><a class="row-link" href="{url(path)}"><span class="grow"><strong>{_e(name)}</strong>'
                    f'<small>{_e(what)}</small>{f"<small class=warn>{_e(warn)}</small>" if warn else ""}</span>{chip}</a></li>')
        start = ""
        if t.admin and not any(th["owner"] == "" for th in ths):
            start = (f'<form class="actions" method="post" action="{url("threads/start")}"><button class="btn" type="submit">'
                     f'{_e(t("threads.start"))}</button></form><p class="hint">{_e(t("threads.start_hint"))}</p>')
        body = group("threads", t("threads.title"), "".join(
            row(f"threads/{th['id']}/edit" if can_edit(request, sub, th) else f"threads/{th['id']}", th["name"], thread_summary(t, th), th["owner"] == "")
            for th in ths), t("threads.empty")) + start + "</section>"
        body += group("rules", t("rules.title"), "".join(
            row(f"rules/{rl['id']}", rl["name"], rule_summary(t, rl), rl["owner"] == "",
                t("rules.about_waiting") if rl["about"].strip() and rl["about_vec"] is None else "") if can_edit(request, sub, rl)
            else f'<li class="row-link"><span class="grow"><strong>{_e(rl["name"])}</strong><small>{_e(rule_summary(t, rl))}</small></span>'
                 f'<span class="chip">{_e(t("rules.household_chip"))}</span></li>'
            for rl in rls), t("rules.empty")) + (f'<p class="hint"><a href="{url("rules/routes")}">{_e(t("routes.title"))}</a></p></section>')
        if t.admin:
            body += group("feeds", t("feeds.title"), "".join(
                row(f"feeds/{f['id']}", f["title"] or f["url"], feed_summary(t, f), warn=feed_trouble(t, f)) for f in fs),
                t("feeds.empty")) + "</section>"
        b = bars(t)
        add = (b.link(t("threads.new"), url("threads/new")) + b.link(t("rules.new"), url("rules/new"))
               + (b.link(t("feeds.add"), url("feeds/new")) + b.RULE + b.link(t("feeds.opml_menu"), url("feeds/opml")) if t.admin else ""))
        counts = [t("follow.threads", n=len(ths)), t("follow.rules", n=len(rls))] + ([t("follow.feeds", n=len(fs))] if t.admin else [])
        return page(t, t("nav.follow"), body, msg=msg, error=error, section="follow", place="follow", context=", ".join(counts),
                    corner=b.menu("add", t("nav.add"), add, cls="corner"),
                    find=b.find(url("search"), t("search.hint_all"), close=url("follow")))

    def alerts_html(t, sub: str) -> str:
        """The person's waiting alerts above Now, each with Dismiss; they are the badge's items."""
        got = rules.open_alerts(conn, sub)
        if not got:
            return ""
        rows = "".join(
            f'<li class="story">{headline(a["topic"], a["headline"], a["sources"] > 0)}'
            f'<p class="meta"><span class="chip burn">{_e(t("topic.burning"))}</span> '
            f'{_e(t("alerts.line", rule=a["rule"], heat=f"{a['heat']:.1f}", when=when(a["at"])))} · {topic_link(t, a["topic"], a["sources"])}</p>'
            f'<form method="post" action="{url(f"alerts/{a["id"]}/done")}">'
            f'<button class="btn" type="submit">{_e(t("alerts.dismiss"))}</button></form></li>' for a in got)
        every = (f'<form method="post" action="{url("alerts/done")}"><button class="btn" type="submit">'
                 f'{_e(t("alerts.dismiss_all"))}</button></form>' if len(got) > 1 else "")
        return (f'<section class="alerts" aria-label="{_e(t("alerts.title"))}"><h2>{_e(t("alerts.title"))}</h2>'
                f'<ul class="list">{rows}</ul>{every}</section>')

    @r.post("/alerts/{aid}/done")
    def alert_done(aid: int, request: Request):
        sub = poster(request)
        same_origin(request)
        rules.dismiss(conn, sub, [aid])
        return back_to("", msg="dismissed")

    @r.post("/alerts/done")
    def alerts_done(request: Request):
        sub = poster(request)
        same_origin(request)
        rules.dismiss(conn, sub, [a["id"] for a in rules.open_alerts(conn, sub)])
        return back_to("", msg="dismissed")

    def can_edit(request: Request, sub: str, rule) -> bool:
        """A person edits their own rules; an admin also the household's."""
        return rule["owner"] == sub or (rule["owner"] == "" and getattr(request.state, "level", None) == "admin")

    def rule_summary(t, r) -> str:
        bits = []
        for key in ("words_any", "words_all", "words_none"):
            if r[key].strip():
                bits.append(t(f"rules.sum_{key}", w=r[key].strip()))
        if r["about"].strip():
            bits.append(t("rules.sum_about", about=r["about"].strip()))
        if rules.feed_ids(r):
            bits.append(t("rules.sum_feeds", n=len(rules.feed_ids(r))))
        if r["min_heat"]:
            bits.append(t("rules.sum_heat", heat=f"{r['min_heat']:g}"))
        acts = [t(f"rules.do_{a}") for a in ("feed", "alert", "mute") if r[f"do_{a}"]]
        return " · ".join(bits or [t("rules.sum_every")]) + " → " + ", ".join(acts)

    def rule_form(t, request: Request, r=None, filled: dict | None = None) -> str:
        """One form for a new rule and for an edit: what matches, the gate, what it does."""
        v = (lambda k: r[k]) if r else (lambda k: (filled or {"do_feed": 1, "min_heat": 0}).get(k, ""))
        action = url(f"rules/{r['id']}") if r else url("rules")
        chosen = rules.feed_ids(r) if r else set()

        def text(key: str, hint: bool = True, area: bool = False) -> str:
            field = (f'<textarea id="{key}" name="{key}" rows="2" maxlength="300">{_e(v(key))}</textarea>' if area else
                     f'<input id="{key}" name="{key}" value="{_e(v(key))}" maxlength="{80 if key == "name" else 500}"'
                     + (" required" if key == "name" else "") + ">")
            return (f'<div class="field"><label for="{key}">{_e(t(f"rules.{key}"))}</label>{field}'
                    + (f'<p class="hint">{_e(t(f"rules.{key}_hint"))}</p>' if hint else "") + "</div>")

        def box(key: str) -> str:
            on = " checked" if v(key) else ""
            return (f'<label class="check"><input type="checkbox" name="{key}" value="1"{on}> '
                    f'{_e(t(f"rules.{key}"))}<span class="hint"> {_e(t(f"rules.{key}_hint"))}</span></label>')

        fs = conn.execute("SELECT id, title, url FROM feeds ORDER BY section, title, id").fetchall()
        feed_boxes = "".join(
            f'<label class="check"><input type="checkbox" name="feed" value="{f["id"]}"'
            f'{" checked" if f["id"] in chosen else ""}> {_e(f["title"] or f["url"])}</label>' for f in fs)
        household = ""
        if getattr(request.state, "level", None) == "admin":
            on = " checked" if r is not None and r["owner"] == "" else ""
            household = (f'<label class="check"><input type="checkbox" name="household" value="1"{on}> '
                         f'{_e(t("rules.household"))}<span class="hint"> {_e(t("rules.household_hint"))}</span></label>')
        return (f'<form method="post" action="{action}">{text("name", hint=False)}'
                f'<fieldset><legend>{_e(t("rules.match"))}</legend>'
                f'{text("words_any")}{text("words_all")}{text("words_none")}{text("about", area=True)}'
                + (f'<details><summary>{_e(t("rules.feeds"))}</summary><p class="hint">{_e(t("rules.feeds_hint"))}</p>'
                   f'{feed_boxes}</details>' if fs else "")
                + f'<div class="field"><label for="min_heat">{_e(t("rules.min_heat"))}</label>'
                f'<input id="min_heat" name="min_heat" type="number" min="0" max="100" step="0.5" value="{float(v("min_heat") or 0):g}">'
                f'<p class="hint">{_e(t("rules.min_heat_hint"))}</p></div></fieldset>'
                f'<fieldset><legend>{_e(t("rules.does"))}</legend>{box("do_feed")}{box("do_alert")}{box("do_mute")}</fieldset>'
                f'{household}<div class="actions"><button class="btn btn-primary" type="submit">{_e(t("rules.save"))}</button>'
                + (f'<a class="btn" href="{url(f"rules/{r["id"]}/remove")}">{_e(t("rules.remove"))}</a>' if r else "")
                + "</div></form>")

    @r.get("/rules")
    def rules_page(_: str = Depends(person)):
        return RedirectResponse(url("follow") + "#rules", 303)

    @r.get("/rules/new", response_class=HTMLResponse)
    def rule_new_page(request: Request, topic: int | None = None, sub: str = Depends(person)):
        """An empty form; from a topic's Mute, one that already says what to hide. Nothing is kept before Save."""
        t = lang(request)
        _, error = message(t, request)
        filled = {}
        if topic is not None:
            filled = {"min_heat": 0, **follow.mute_from(one_topic(topic), t("rules.mute_name"))}
        lead = f'<p class="meta">{_e(t("rules.mute_lead" if filled else "rules.lead"))}</p>'
        return page(t, t("rules.new"), lead + rule_form(t, request, filled=filled), back=f"topics/{topic}" if topic else "follow#rules", error=error)

    @r.get("/rules/routes", response_class=HTMLResponse)
    def routes_page(request: Request, _: str = Depends(person)):
        t = lang(request)
        msg, error = message(t, request)
        return page(t, t("routes.title"), routes_html(t), back="follow#rules", msg=msg, error=error)

    def routes_html(t) -> str:
        """*Send to apps*: per kind its linked app and HMC's state of the rule that link makes. A link
        copies nothing until someone makes the rule Live in HMC, so a person only declares where a kind
        belongs. A select in a plain form, so it works with JavaScript off; only an admin may submit it
        (the links are the household's)."""
        linked, states = routing.routes(conn), routing.route_states(conn)
        mine = getattr(t, "admin", False)
        rows = []
        for k in settings.KINDS:
            app, state = linked.get(k), states.get(k)
            suggest = (t("routes.suggest", app=", ".join(settings.SUGGEST[k])) if settings.SUGGEST[k]
                       else t("routes.no_suggest"))
            if mine:
                opts = "".join(f'<option value="{_e(a)}"{" selected" if a == app else ""}>{_e(a)}</option>'
                               for a in settings.SUGGEST_APPS)
                field = (f'<select id="route_{k}" name="route_{k}"><option value="">{_e(t("routes.none"))}</option>'
                         f'{opts}</select>')
            else:
                field = f'<span>{_e(app or t("routes.none"))}</span>'
            shown = (t(f"routes.state_{state}") if state in routing.STATES else t("routes.state_waiting")) if app else ""
            rows.append(f'<li class="story"><div class="field"><label for="route_{k}">{_e(t(f"kind.{k}"))}</label>'
                        f'{field}<p class="hint">{_e(t(f"kind.{k}_hint"))} {_e(suggest)}</p></div>'
                        + (f'<p class="meta"><span class="chip">{_e(shown)}</span></p>' if shown else "") + "</li>")
        tail = (f'<div class="actions"><button class="btn btn-primary" type="submit">{_e(t("routes.save"))}</button></div>'
                if mine else f'<p class="hint">{_e(t("routes.admins"))}</p>')
        inner = f'<ul class="list">{"".join(rows)}</ul>{tail}'
        form = f'<form method="post" action="{url("rules/routes")}">{inner}</form>' if mine else inner
        return f'<section id="routes"><p class="meta">{_e(t("routes.lead"))}</p>{form}</section>'

    async def rule_fields(request: Request) -> tuple[dict, list[str]]:
        raw = (await request.body()).decode("utf-8", "replace")
        q = parse_qs(raw, keep_blank_values=True)
        return {k: v[0] for k, v in q.items()}, q.get("feed", [])

    def owner_of(request: Request, sub: str, f: dict) -> str:
        return "" if f.get("household") and getattr(request.state, "level", None) == "admin" else sub

    @r.post("/rules")
    async def rules_add(request: Request):
        sub = poster(request)
        same_origin(request)
        f, fs = await rule_fields(request)
        try:
            rules.save(conn, owner_of(request, sub, f), f, fs)
        except rules.Invalid as e:
            return back_to("rules/new", error=lang(request)("error.rule", why=str(e)))
        return back_to("follow", msg="rule_saved")

    @r.post("/rules/routes")
    async def routes_save(request: Request):
        """Link each kind to an app, or to none. Registered before `/rules/{rid}`, which would take `routes`
        for a rule id. Admins only: the links are the household's, and HMC reads each as a kind rule."""
        poster(request)
        same_origin(request)
        admin(request)
        f = await form(request)
        try:
            for k in settings.KINDS:
                if f"route_{k}" in f:   # a kind the form did not carry is left as it is
                    routing.set_route(conn, k, f[f"route_{k}"] or None)
        except routing.BadRequest:
            raise HTTPException(400, "a kind or an app this page does not offer") from None
        return back_to("rules/routes", msg="routes_saved")

    def editable(request: Request, sub: str, rid: int):
        rl = rules.one(conn, rid)
        if rl is None or rl["owner"] not in ("", sub):
            raise HTTPException(404, "no such rule")
        if not can_edit(request, sub, rl):
            raise HTTPException(403, f"household rules are kept by {mount.DISPLAY}'s admins")
        return rl

    @r.get("/rules/{rid}", response_class=HTMLResponse)
    def rule_page(rid: int, request: Request, sub: str = Depends(person)):
        """One rule's form, and the topics of the last day it matches now, so a rule is tried before
        anyone waits for its first alert."""
        t = lang(request)
        msg, error = message(t, request)
        rl = editable(request, sub, rid)
        hits = [tp for tp in news.topics(conn, int(time.time()) - news.DAY) if rules.matches(conn, rl, tp)][:10]
        now_list = ("".join(f'<li><a href="{url(f"topics/{tp["id"]}")}">{_e(tp["headline"])}</a> '
                            f'<span class="meta">{_e(t("topic.heat", heat=f"{tp['heat']:.1f}"))}</span></li>' for tp in hits)
                    or f'<li class="empty">{_e(t("rules.matches_none"))}</li>')
        feed = (f'<p class="hint">{_e(t("rules.feed_url"))}: <code>{_e(url(f"feeds/rule/{rid}.xml"))}</code></p>' if rl["do_feed"] else "")
        body = (f'{rule_form(t, request, rl)}{feed}'
                f'<section><h2>{_e(t("rules.matches_now"))}</h2><ul class="help">{now_list}</ul></section>')
        return page(t, rl["name"], body, back="follow#rules", msg=msg, error=error)

    @r.post("/rules/{rid}")
    async def rule_save(rid: int, request: Request):
        sub = poster(request)
        same_origin(request)
        rl = editable(request, sub, rid)
        f, fs = await rule_fields(request)
        owner = rl["owner"] if getattr(request.state, "level", None) != "admin" else owner_of(request, sub, f)
        try:
            rules.save(conn, owner, f, fs, rid)
        except rules.Invalid as e:
            return back_to(f"rules/{rid}", error=lang(request)("error.rule", why=str(e)))
        return back_to("follow", msg="rule_saved")

    @r.get("/rules/{rid}/remove", response_class=HTMLResponse)
    def rule_remove_page(rid: int, request: Request, sub: str = Depends(person)):
        t = lang(request)
        rl = editable(request, sub, rid)
        body = (f'<div class="confirm-page"><h2>{_e(t("rules.remove_title", rule=rl["name"]))}</h2>'
                f'<p>{_e(t("rules.remove_body"))}</p><form class="actions" method="post" '
                f'action="{url(f"rules/{rid}/remove")}"><button class="btn btn-danger" type="submit">'
                f'{_e(t("rules.remove"))}</button><a class="btn" href="{url(f"rules/{rid}")}">{_e(t("feeds.cancel"))}</a>'
                f'</form></div>')
        return page(t, t("rules.remove"), body, back=f"rules/{rid}")

    @r.post("/rules/{rid}/remove")
    def rule_remove(rid: int, request: Request):
        sub = poster(request)
        same_origin(request)
        editable(request, sub, rid)
        conn.execute("DELETE FROM rules WHERE id = ?", (rid,))
        return back_to("follow", msg="rule_removed")

    # --- threads (hmnews/threads.py), kept beside the rules -----------------------------------------

    def thread_of(sub: str, tid: int):
        th = threads.one(conn, tid)
        if th is None or th["owner"] not in ("", sub):
            raise HTTPException(404, "no such thread")
        return th

    def thread_edit(request: Request, sub: str, tid: int):
        th = thread_of(sub, tid)
        if not can_edit(request, sub, th):
            raise HTTPException(403, f"household threads are kept by {mount.DISPLAY}'s admins")
        return th

    def thread_summary(t, th) -> str:
        bits = [t(f"rules.sum_{k}", w=w if len(w) <= 120 else w[:120].rsplit(",", 1)[0] + "…")
                for k in ("words_any", "words_none") if (w := th[k].strip())]
        if rules.feed_ids(th):
            bits.append(t("rules.sum_feeds", n=len(rules.feed_ids(th))))
        return " · ".join([*(bits or [t("threads.sum_every")]), t(f"threads.days_{th['days']}")])

    def tried_html(t, sub: str, look: dict) -> str:
        """What a thread would list and leave out now, so a word is tried before it is kept."""
        with own() as c:
            carried.settle(c)
            got, out = threads.pick(look, threads.articles(c, sub, look["days"]))
        def line(a: dict, word: str = "") -> str:
            chip = f'<span class="chip">{_e(word)}</span> ' if word else ""
            return f'<li>{chip}<a href="{_e(a["url"])}" rel="noopener noreferrer">{_e(a["title"] or a["url"])}</a></li>'
        return (f'<h2>{_e(t("threads.match_n", n=len(got)))}</h2><ul class="help">{"".join(map(line, got[:10]))}</ul>'
                + (f'<h2>{_e(t("threads.left", n=len(out)))}</h2>'
                   f'<ul class="help">{"".join(line(a, a["word"]) for a in out[:10])}</ul>' if out else ""))

    def thread_form(t, request: Request, sub: str, v: dict, tid: int | None = None) -> str:
        """One form for a new thread and an edit, holding `v`; *Show matches* answers it again with what the
        words find, and app.js does so while the person types."""
        def text(key: str, hint: str) -> str:
            return (f'<div class="field"><label for="{key}">{_e(t(f"rules.{key}"))}</label>'
                    f'<textarea id="{key}" name="{key}" rows="3" maxlength="{threads.WORDS}">{_e(v.get(key) or "")}</textarea>'
                    f'<p class="hint">{_e(hint)}</p></div>')
        fs = conn.execute("SELECT id, title, url FROM feeds ORDER BY section, title, id").fetchall()
        chosen, days = rules.feed_ids(v), int(v["days"])
        boxes = "".join(f'<label class="check"><input type="checkbox" name="feed" value="{f["id"]}"'
                        f'{" checked" if f["id"] in chosen else ""}> {_e(f["title"] or f["url"])}</label>' for f in fs)
        opts = "".join(f'<option value="{d}"{" selected" if d == days else ""}>{_e(t(f"threads.days_{d}"))}</option>'
                       for d in threads.DAYS)
        household = ""
        if getattr(request.state, "level", None) == "admin":
            household = (f'<label class="check"><input type="checkbox" name="household" value="1"'
                         f'{" checked" if v.get("owner") == "" else ""}> {_e(t("rules.household"))}'
                         f'<span class="hint"> {_e(t("threads.household_hint"))}</span></label>')
        return (f'<form method="post" action="{url(f"threads/{tid}" if tid else "threads")}" data-try="{url("threads/try")}">'
                + (f'<input type="hidden" name="id" value="{tid}">' if tid else "")
                + f'<div class="field"><label for="name">{_e(t("rules.name"))}</label>'
                f'<input id="name" name="name" value="{_e(v.get("name") or "")}" maxlength="{threads.NAME}" required></div>'
                + text("words_any", t("threads.words_any_hint")) + text("words_none", t("threads.words_none_hint"))
                + (f'<details{" open" if chosen else ""}><summary>{_e(t("rules.feeds"))}</summary>'
                   f'<p class="hint">{_e(t("rules.feeds_hint"))}</p>{boxes}</details>' if fs else "")
                + f'<div class="field"><label for="days">{_e(t("threads.window"))}</label>'
                f'<select id="days" name="days">{opts}</select></div>{household}'
                f'<div class="actions"><button class="btn btn-primary" type="submit">{_e(t("rules.save"))}</button>'
                f'<button class="btn" type="submit" formaction="{url("threads/try")}" formnovalidate>{_e(t("threads.try"))}</button>'
                + (f'<a class="btn" href="{url(f"threads/{tid}/remove")}">{_e(t("rules.remove"))}</a>' if tid else "")
                + f'</div></form><section id="tried" aria-live="polite">{v.get("tried", "")}</section>')

    @r.get("/threads")
    def threads_page(_: str = Depends(person)):
        return RedirectResponse(url("follow") + "#threads", 303)

    @r.get("/threads/new", response_class=HTMLResponse)
    def thread_new_page(request: Request, topic: int | None = None, sub: str = Depends(person)):
        """An empty form; from a topic's Follow, one that already looks for that subject."""
        t = lang(request)
        _, error = message(t, request)
        v = {"days": 7, "feeds": ""}
        if topic is not None:
            v |= follow.thread_from(one_topic(topic))
            v["tried"] = tried_html(t, sub, {**threads.looks({"words_any": v["words_any"], "days": "30"}, [])})
        return page(t, t("threads.new"), f'<p class="meta">{_e(t("threads.lead"))}</p>{thread_form(t, request, sub, v)}',
                    back=f"topics/{topic}" if topic else "follow#threads", error=error)

    @r.post("/threads")
    async def threads_add(request: Request):
        sub = poster(request)
        same_origin(request)
        f, fs = await rule_fields(request)
        try:
            tid = threads.save(conn, owner_of(request, sub, f), f, fs)
        except threads.Invalid as e:
            return back_to("threads/new", error=lang(request)("error.thread", why=str(e)))
        return back_to(f"threads/{tid}", msg="thread_saved")

    @r.post("/threads/start")
    def threads_start(request: Request):
        poster(request)
        same_origin(request)
        admin(request)
        threads.starters(conn)
        return back_to("follow", msg="threads_started")

    @r.post("/threads/try", response_class=HTMLResponse)
    async def threads_try(request: Request):
        """The form as typed, with what it finds; only the findings when app.js asks. Keeps nothing."""
        sub = poster(request)
        same_origin(request)
        t = lang(request)
        f, fs = await rule_fields(request)
        try:
            look = threads.looks(f, fs)
        except threads.Invalid as e:
            raise HTTPException(400, str(e)) from None
        tried = await run_in_threadpool(tried_html, t, sub, look)
        if request.headers.get("x-hm-part") == "tried":
            return HTMLResponse(tried)
        tid = int(f["id"]) if f.get("id", "").isdecimal() and len(f["id"]) < 19 else None
        if tid is not None:
            thread_edit(request, sub, tid)
        v = {**look, "name": f.get("name", ""), "owner": owner_of(request, sub, f), "tried": tried}
        title = t("threads.edit" if tid else "threads.new")
        return page(t, title, thread_form(t, request, sub, v, tid), back=f"threads/{tid}" if tid else "follow#threads")

    @r.get("/threads/{tid}", response_class=HTMLResponse)
    def thread_page(tid: int, request: Request, after: str | None = None, sub: str = Depends(person)):
        """One thread: its topics by their newest matching article, and how many an excluded word left out."""
        t = lang(request)
        msg, _ = message(t, request)
        th = thread_of(sub, tid)
        pick = choices(request)
        with own() as c:
            if after is None:
                carried.settle(c)
            arts = threads.articles(c, sub, max(x["days"] for x in threads.of(c, sub)))
            entries, out = threads.pick(th, arts)
            if pick["unread"] and news.grouped():
                fresh = news.unread(c, sub)
                entries = [e for e in entries if e["topic"] in fresh]
            try:
                got, more = threads.paged(entries, after)
            except news.BadCursor:
                raise HTTPException(400, "after is not a cursor of this list") from None
            if news.grouped():
                seen = topics.reads(c, sub)
                rows = "".join(topic_html(t, tp, seen.get(tp["id"])) for tp in threads.topics(c, got))
            else:
                rows = "".join(story_html(t, x) for x in threads.stories(c, got))
            subjects, n = strip(t, c, sub, tid, arts)
            nothing = ""
            if not rows and after is None:
                older, _ = threads.pick({**dict(th), "days": 30}, threads.articles(c, sub, 30)) if not pick["unread"] else ([], None)
                nothing = (f'<div class="empty nothing"><p><strong>{_e(t("threads.quiet", thread=th["name"]))}</strong></p>'
                           + (f'<p>{_e(t("threads.quiet_last", when=when(older[0]["at"])))}</p>' if older else "") + "</div>")
            if after is None:
                threads.seen(c, sub, tid)
        left = f' · <a href="{url(f"threads/{tid}/left")}">{_e(t("threads.left", n=len(out)))}</a>' if out else ""
        body = ((rows or nothing or f'<p class="empty">{_e(t("now.end"))}</p>') + more_html(t, more, f"threads/{tid}")
                + f'<p class="hint">{_e(t(f"threads.days_{th["days"]}"))}{left}<br>{_e(t("rules.feed_url"))}: '
                f'<code>{_e(url(f"feeds/thread/{tid}.xml"))}</code></p>')
        b = bars(t)
        return keep(page(t, th["name"], body, msg=msg, subjects=subjects, place=f"thread-{tid}", cls="news",
                         context=news_word(t, th["name"], n), corner=tools(t),
                         options=options_menu(t, f"threads/{tid}", pick, th, can_edit(request, sub, th)),
                         find=b.find(url("search"), t("search.hint_thread", thread=th["name"]), close=url(f"threads/{tid}"), hidden=[("thread", tid)])), pick)

    @r.get("/search", response_class=HTMLResponse)
    def search_page(request: Request, q: str = "", thread: int | None = None, tab: int | None = None,
                    after: str | None = None, sub: str = Depends(person)):
        """Search (hmnews/search.py): `thread` is searched, or all news without it. `tab` is the thread it was opened
        from, where Close goes back to and which the other control searches again. A plain form, one page a time."""
        t = lang(request)
        q = search.asked(q)
        th = thread_of(sub, thread) if thread else None
        came = th or (thread_of(sub, tab) if tab else None)
        body, more = "", None
        if q:
            with own() as c:
                if after is None:
                    carried.settle(c)
                found, grouped = search.hits(c, q), news.grouped()
                try:
                    if th:
                        entries, _ = threads.pick(th, threads.articles(c, sub, th["days"]))
                        got, more = threads.paged([e for e in entries if e["topic" if grouped else "story"] in found], after)
                        got = threads.topics(c, got) if grouped else threads.stories(c, got)
                    else:
                        got, more = (news.topic_page(c, sub, after, only=found) if grouped
                                     else news.story_page(c, after, only=found))
                except news.BadCursor:
                    raise HTTPException(400, "after is not a cursor of this list") from None
                seen = topics.reads(c, sub)
            body = "".join(topic_html(t, x, seen.get(x["id"])) if grouped else story_html(t, x) for x in got) or \
                f'<p class="empty">{_e(t("search.none" if after is None else "now.end", q=q))}</p>'
        def here(**keys) -> str:
            return "search?" + urlencode({k: v for k, v in {"q": q, **keys}.items() if v})
        scope = ""
        if came:
            other = (here(tab=came["id"]), t("search.all")) if th else (here(thread=came["id"]), t("search.only", thread=came["name"]))
            scope = (f'<p class="meta scope">{_e(t("search.in", thread=came["name"]) if th else t("search.in_all"))} · '
                     f'<a class="topic-link" href="{_e(url(other[0]))}">{_e(other[1])}</a></p>')
        b = bars(t)
        find = b.find(url("search"), t("search.hint_thread", thread=th["name"]) if th else t("search.hint_all"), q=q, open_=True,
                      close=url(f"threads/{came['id']}" if came else NOW),
                      hidden=[("thread" if th else "tab", came["id"])] if came else ())
        body = scope + body + more_html(t, more, here(thread=thread, tab=None if th else tab))
        return page(t, t("nav.search"), body, find=find, cls="news", place="",
                    context=t("search.in", thread=came["name"]) if th else t("search.in_all"))

    @r.get("/threads/{tid}/left", response_class=HTMLResponse)
    def thread_left(tid: int, request: Request, after: str | None = None, sub: str = Depends(person)):
        """The articles an excluded word took, each with the word, so a wrong word is easy to find."""
        t = lang(request)
        th = thread_of(sub, tid)
        names = {f["id"]: f["title"] or f["url"] for f in conn.execute("SELECT id, title, url FROM feeds")}
        _, out = threads.pick(th, threads.articles(conn, sub, th["days"]))
        try:
            got, more = threads.paged(out, after)
        except news.BadCursor:
            raise HTTPException(400, "after is not a cursor of this list") from None
        rows = "".join(f'<li class="story"><h2><a href="{_e(a["url"])}" rel="noopener noreferrer">{_e(a["title"] or a["url"])}</a></h2>'
                       f'<p class="meta"><span class="chip">{_e(a["word"])}</span> {_e(names.get(a["feed_id"], ""))} · '
                       f'{_e(when(a["at"]))}</p></li>' for a in got)
        body = (f'<p class="meta">{_e(t("threads.left_lead", thread=th["name"]))}</p>'
                + (f'<ul class="list">{rows}</ul>' if rows else f'<p class="empty">{_e(t("now.end"))}</p>')
                + more_html(t, more, f"threads/{tid}/left"))
        return page(t, t("threads.left", n=len(out)), body, back=f"threads/{tid}")

    @r.get("/threads/{tid}/edit", response_class=HTMLResponse)
    def thread_edit_page(tid: int, request: Request, sub: str = Depends(person)):
        t = lang(request)
        _, error = message(t, request)
        th = thread_edit(request, sub, tid)
        v = {**dict(th), "tried": tried_html(t, sub, dict(th))}
        return page(t, t("threads.edit"), thread_form(t, request, sub, v, tid),
                    back=f"threads/{tid}", error=error)

    @r.post("/threads/{tid}")
    async def thread_save(tid: int, request: Request):
        sub = poster(request)
        same_origin(request)
        th = thread_edit(request, sub, tid)
        f, fs = await rule_fields(request)
        owner = th["owner"] if getattr(request.state, "level", None) != "admin" else owner_of(request, sub, f)
        try:
            threads.save(conn, owner, f, fs, tid)
        except threads.Invalid as e:
            return back_to(f"threads/{tid}/edit", error=lang(request)("error.thread", why=str(e)))
        return back_to(f"threads/{tid}", msg="thread_saved")

    @r.get("/threads/{tid}/remove", response_class=HTMLResponse)
    def thread_remove_page(tid: int, request: Request, sub: str = Depends(person)):
        t = lang(request)
        th = thread_edit(request, sub, tid)
        body = (f'<div class="confirm-page"><h2>{_e(t("rules.remove_title", rule=th["name"]))}</h2>'
                f'<p>{_e(t("threads.remove_body"))}</p><form class="actions" method="post" '
                f'action="{url(f"threads/{tid}/remove")}"><button class="btn btn-danger" type="submit">'
                f'{_e(t("rules.remove"))}</button><a class="btn" href="{url(f"threads/{tid}/edit")}">{_e(t("feeds.cancel"))}</a>'
                f'</form></div>')
        return page(t, t("rules.remove"), body, back=f"threads/{tid}/edit")

    @r.post("/threads/{tid}/remove")
    def thread_remove(tid: int, request: Request):
        sub = poster(request)
        same_origin(request)
        thread_edit(request, sub, tid)
        threads.remove(conn, tid)
        return back_to("follow", msg="thread_removed")

    def one_topic(tid: int):
        tp = conn.execute("SELECT * FROM topics WHERE id = ?", (tid,)).fetchone()
        if not tp:
            raise HTTPException(404, "no such topic")
        return dict(tp)

    @r.get("/topics/{tid}/news.json")
    def topic_news(tid: int, _: str = Depends(person)):
        """The topic's newest `hm-news/1` file (hmnews/carrier.py), for the Share menu to send to an
        hm app: the same bytes HMC's `file` answers for that digest. 404 while it has no digest."""
        row = carrier.latest(conn, tid)
        if row is None:
            raise HTTPException(404, "this topic has no digest to send")
        return Response(row["body"], media_type=carrier.MEDIA_TYPE, headers={"Cache-Control": "no-store"})

    @r.get("/topics/{tid}/open")
    def topic_open(tid: int, article: int | None = None, sub: str = Depends(person)):
        """A headline's tap: the topic is read, and the browser goes on to the article. Only to an address stored for
        this topic, so the route never sends anyone where a link asks it to; without one, to the Topic page."""
        tp = one_topic(tid)
        topics.mark_read(conn, sub, tid, tp["n"])
        return RedirectResponse(news.opened(conn, tid, article) or url(f"topics/{tid}"), 303,
                                headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    @r.get("/topics/{tid}", response_class=HTMLResponse)
    def topic_page(tid: int, request: Request, sub: str = Depends(person)):
        """A topic: every article with its similarity to the centre (joins are explainable), the
        heat in one line, and *not this topic* per story. Opening it marks it read for this person."""
        t = lang(request)
        msg, _ = message(t, request)
        tp = one_topic(tid)
        tp["burns"] = topics.burns(tp)
        arts = news.articles(conn, tid)
        topics.mark_read(conn, sub, tid, tp["n"])
        rows = []
        for a in arts:
            story = a["id"] == a["story"]
            sim = f'{round((a["similarity"] or 0) * 100)} %' if story else t("topic.copy")
            move = (f'<form method="post" action="{url(f"topics/{tid}/not/{a["id"]}")}">'
                    f'<button class="btn" type="submit">{_e(t("topic.not_this"))}</button></form>'
                    if story and tp["n"] > 1 and not tp["closed"] else "")
            rows.append(f'<li class="story"><h2><a href="{_e(a["url"])}" rel="noopener noreferrer">{_e(a["title"] or a["url"])}</a></h2>'
                        f'<p class="meta">{_e(a["feed"])} · {_e(when(a["at"]))} · '
                        f'<span title="{_e(t("topic.similarity"))}">{_e(sim)}</span></p>{move}</li>')
        cont = ""
        if tp["continues"]:
            cont = f'<p class="hint"><a href="{url(f"topics/{tp["continues"]}")}">{_e(t("topic.continues"))}</a></p>'
        line = t("topic.heat_line", heat=f"{tp['heat']:.1f}", n=tp["sources"])
        d = digest.of(tp)
        head = d["headline"] if d else tp["title"]
        acts = (f'<div class="actions"><a class="btn" href="{url(f"threads/new?topic={tid}")}">{_e(t("topic.follow"))}</a>'
                f'<a class="btn" href="{url(f"rules/new?topic={tid}")}">{_e(t("topic.mute"))}</a>{share_menu(t, tid, head, d)}</div>')
        body = (f'<h2 class="title">{_e(head)}</h2><p class="meta">'
                + (f'<span class="chip burn">{_e(t("topic.burning"))}</span> ' if tp["burns"] else "")
                + f'{_e(line)}</p>{cont}{digest_html(t, tp, d, arts)}{acts}'
                + f'<h2>{_e(t("topic.articles"))}</h2><ul class="list">{"".join(rows)}</ul>')
        tab = threads.one(conn, threads.last(conn, sub))
        return page(t, t("topic.title"), body, back=f"threads/{tab['id']}" if tab else True, msg=msg, cls="topic",
                    context=t("now.source") if tp["sources"] == 1 else t("now.sources", n=tp["sources"]))

    def share_menu(t, tid: int, head: str, d: dict | None) -> str:
        """The kit's Share menu (hmkit blocks/mobile.md, "Sharing a file from a page"), for a topic with a
        digest: *Share…* where the browser can share, else *Copy link*, and *Send to an hm app…* only when
        `<hm-bar>` found HMC. Every item is `hidden` and app.js shows what the browser can do, because a
        control that does nothing is worse than none (this page works with JavaScript off). A tap opens
        the menu and the file is read then, so the item that needs its bytes is a second tap with them in hand."""
        if d is None or carrier.latest(conn, tid) is None:
            return ""
        label = _e(t("share.button"))
        return (f'<details class="share" hidden data-title="{_e(head)}" data-text="{_e(d["summary"])}" '
                f'data-news="{_e(url(f"topics/{tid}/news.json"))}" data-copied="{_e(t("share.copied"))}" '
                f'data-failed="{_e(t("share.failed"))}">'
                f'<summary class="btn" aria-haspopup="menu" aria-expanded="false">{icon("share")}{label}</summary>'
                f'<div class="sharemenu" role="menu" aria-label="{label}">'
                f'<button type="button" role="menuitem" data-share="native" hidden>{_e(t("share.native"))}</button>'
                f'<button type="button" role="menuitem" data-share="copy" hidden>{_e(t("share.copy"))}</button>'
                f'<button type="button" role="menuitem" data-share="hmc" hidden disabled>{_e(t("share.hmc"))}</button>'
                f'<p class="hint" role="status" data-share-state></p></div></details>')

    def digest_html(t, tp: dict, d: dict | None, arts: list[dict]) -> str:
        """The digest, marked machine-written, each fact with links to the articles it came from;
        without one, why not (docs/architecture.md, Model fit)."""
        if d is None:
            if models.label(settings.purpose("text.extract")) is None:
                why = t("digest.no_model")
            elif tp["digest_error"]:
                why = t("digest.failed", why=tp["digest_error"])
            elif tp["sources"] < digest.MIN_SOURCES:
                why = t("digest.one_source")
            else:
                why = t("digest.waiting")
            return f'<p class="hint">{_e(why)}</p>'
        by_id = {a["id"]: a for a in arts}
        facts = "".join(
            f'<li>{_e(f["text"])} ' + " ".join(
                f'<a href="{_e(by_id[i]["url"])}" rel="noopener noreferrer">{_e(by_id[i]["feed"])}</a>'
                for i in f["from"] if i in by_id) + "</li>" for f in d["facts"])
        extra = " · ".join(x for x in (d.get("where") or "", ", ".join(d.get("who") or [])) if x)
        return (f'<section class="digest"><p>{_e(d["summary"])}</p>'
                + (f'<ul class="facts-list">{facts}</ul>' if facts else "")
                + (f'<p class="meta">{_e(extra)}</p>' if extra else "")
                + f'<p class="machine">{_e(t("digest.machine_long", model=tp["digest_model"], when=when(tp["digest_at"])))}</p>'
                + "</section>")

    @r.post("/topics/{tid}/not/{item_id}")
    def topic_not_this(tid: int, item_id: int, request: Request):
        sub = poster(request)
        same_origin(request)
        one_topic(tid)
        new = topics.not_this(conn, item_id)
        if new is None:
            raise HTTPException(409, "that article is not a story of a topic with others")
        topics.mark_read(conn, sub, tid, one_topic(tid)["n"])
        return RedirectResponse(url(f"topics/{tid}") + "?msg=moved", 303)

    def feed_summary(t, f) -> str:
        """What a feed's line on Follow says: its section and how much of what it offers was read in full."""
        read = t("feeds.read_n", n=f["qualified"], of=f["offered"]) if f["fetched_at"] else t("feeds.waiting")
        return " · ".join(x for x in (f["section"], read) if x)

    def feed_trouble(t, f) -> str:
        return f["status"] if f["fetched_at"] and f["status"] and f["status"] != "ok" else ""

    @r.get("/feeds")
    def feeds_page(request: Request, _: str = Depends(person)):
        admin(request)
        return RedirectResponse(url("follow") + "#feeds", 303)

    @r.get("/feeds/new", response_class=HTMLResponse)
    def feed_new_page(request: Request, _: str = Depends(person)):
        admin(request)
        t = lang(request)
        _, error = message(t, request)
        body = (f'<p class="meta">{_e(t("feeds.lead"))}</p><form method="post" action="{url("feeds")}">'
                f'<div class="field"><label for="url">{_e(t("feeds.url"))}</label>'
                f'<input id="url" name="url" type="url" required inputmode="url" autocomplete="off">'
                f'<p class="hint">{_e(t("feeds.url_hint"))}</p></div>'
                f'<div class="field"><label for="section">{_e(t("feeds.section"))}</label>'
                f'<input id="section" name="section" maxlength="60">'
                f'<p class="hint">{_e(t("feeds.section_hint"))}</p></div>'
                f'<button class="btn btn-primary" type="submit">{_e(t("feeds.add"))}</button></form>')
        return page(t, t("feeds.add"), body, back="follow#feeds", error=error)

    @r.get("/feeds/opml", response_class=HTMLResponse)
    def feeds_opml_page(request: Request, _: str = Depends(person)):
        """The whole list as one file, in and out, and the addresses other devices on the LAN read."""
        admin(request)
        t = lang(request)
        _, error = message(t, request)
        body = (f'<form method="post" action="{url("feeds/import")}" enctype="multipart/form-data">'
                f'<div class="field"><label for="opml">{_e(t("feeds.import_file"))}</label>'
                f'<input id="opml" name="opml" type="file" accept=".opml,.xml,text/xml,text/x-opml" required></div>'
                f'<div class="actions"><button class="btn btn-primary" type="submit">{_e(t("feeds.import"))}</button>'
                f'<a class="btn" href="{url("feeds.opml")}" download>{_e(t("feeds.export"))}</a></div></form>'
                f'<p class="hint">{_e(t("feeds.dash"))}: <code>{_e(url("feeds/dash.json"))}</code><br>'
                f'{_e(t("feeds.digest"))}: <code>{_e(url("feeds/digest.xml"))}</code></p>')
        return page(t, t("feeds.opml_menu"), body, back="follow#feeds", error=error)

    @r.get("/feeds/{fid:int}", response_class=HTMLResponse)
    def feed_page(fid: int, request: Request, _: str = Depends(person)):
        """One feed: what it gave, why others were refused, its section and weight."""
        admin(request)
        t = lang(request)
        msg, error = message(t, request)
        f = one_feed(fid)
        facts = [(t("feeds.col_last"), when(f["fetched_at"]) or t("feeds.waiting")), (t("feeds.col_offered"), f["offered"]),
                 (t("feeds.col_qualified"), f["qualified"])]
        if feed_trouble(t, f):
            facts.append((t("feeds.trouble"), f["status"]))
        if f["last_reason"]:
            facts.append((t("feeds.col_refused"), t(f'reason.{f["last_reason"]}')))
        body = (f'<p class="meta"><a href="{_e(f["site"] or f["url"])}" rel="noopener noreferrer">{_e(f["site"] or f["url"])}</a></p>'
                '<dl class="facts">' + "".join(f"<dt>{_e(k)}</dt><dd>{_e(v)}</dd>" for k, v in facts) + "</dl>"
                f'<form method="post" action="{url(f"feeds/{fid}")}">'
                f'<div class="field"><label for="section">{_e(t("feeds.section"))}</label>'
                f'<input id="section" name="section" value="{_e(f["section"])}" maxlength="60"><p class="hint">{_e(t("feeds.section_hint"))}</p></div>'
                f'<div class="field"><label for="weight">{_e(t("feeds.weight"))}</label>'
                f'<input id="weight" name="weight" type="number" min="0" max="3" step="0.5" value="{f["weight"]:g}"></div>'
                f'<div class="actions"><button class="btn btn-primary" type="submit">{_e(t("feeds.save"))}</button>'
                f'<a class="btn" href="{url(f"feeds/{fid}/remove")}">{_e(t("feeds.remove"))}</a></div></form>')
        return page(t, f["title"] or f["url"], body, back="follow#feeds", msg=msg, error=error)

    @r.post("/feeds")
    async def feeds_add(request: Request):
        poster(request)
        same_origin(request)
        admin(request)
        f = await form(request)
        url_ = (f.get("url") or "").strip()
        try:
            # off the event loop: a slow site must not hold every other page
            feed_url, title = await run_in_threadpool(feeds.discover, fetcher(), url_)
            feeds.add(conn, feed_url, f.get("section", "")[:60], title)
        except feeds.Invalid as e:
            return back_to("feeds/new", error=lang(request)("error.add", why=str(e)))
        return back_to("follow", msg="added")

    @r.post("/feeds/import")
    async def feeds_import(request: Request):
        poster(request)
        same_origin(request)
        admin(request)
        raw = await request.body()
        try:
            data = _multipart_file(request.headers.get("content-type", ""), raw, "opml")
            added, skipped = feeds.import_opml(conn, data)
        except feeds.Invalid as e:
            return back_to("feeds/opml", error=lang(request)("error.import", why=str(e)))
        return back_to("follow", msg="imported", added=added, skipped=skipped)

    @r.get("/feeds.opml")
    def feeds_export(request: Request, _: str = Depends(person)):
        admin(request)
        return Response(feeds.export_opml(conn), media_type="text/x-opml",
                        headers={"Content-Disposition": f'attachment; filename="{mount.NAME}-feeds.opml"'})

    def one_feed(fid: int):
        f = conn.execute("SELECT * FROM feeds WHERE id = ?", (fid,)).fetchone()
        if not f:
            raise HTTPException(404, "no such feed")
        return f

    @r.post("/feeds/{fid}")
    async def feed_save(fid: int, request: Request):
        poster(request)
        same_origin(request)
        admin(request)
        one_feed(fid)
        f = await form(request)
        try:
            weight = min(3.0, max(0.0, float(f.get("weight", "1"))))
        except ValueError:
            weight = 1.0
        conn.execute("UPDATE feeds SET section = ?, weight = ? WHERE id = ?",
                     (f.get("section", "").strip()[:60], weight, fid))
        return RedirectResponse(url("follow") + "?msg=saved#feeds", 303)

    @r.get("/feeds/{fid}/remove", response_class=HTMLResponse)
    def feed_remove_page(fid: int, request: Request, _: str = Depends(person)):
        """The confirmation as a page: it works with JavaScript off and from a shared link."""
        admin(request)
        t = lang(request)
        f = one_feed(fid)
        name = f["title"] or f["url"]
        body = (f'<div class="confirm-page"><h2>{_e(t("feeds.remove_title", feed=name))}</h2>'
                f'<p>{_e(t("feeds.remove_body"))}</p><form class="actions" method="post" '
                f'action="{url(f"feeds/{fid}/remove")}"><button class="btn btn-danger" type="submit">'
                f'{_e(t("feeds.remove"))}</button><a class="btn" href="{url(f"feeds/{fid}")}">{_e(t("feeds.cancel"))}</a>'
                f'</form></div>')
        return page(t, t("feeds.remove"), body, back=f"feeds/{fid}")

    @r.post("/feeds/{fid}/remove")
    def feed_remove(fid: int, request: Request):
        poster(request)
        same_origin(request)
        admin(request)
        one_feed(fid)
        conn.execute("DELETE FROM feeds WHERE id = ?", (fid,))
        return back_to("follow", msg="removed")

    @r.get("/dashboard", response_class=HTMLResponse)
    def dashboard_page(request: Request, _: str = Depends(person)):
        """Journey 6: heat of the burning topics over 48 hours, the queue, model time, and per feed
        how much of what it offered was read in full. The numbers are hmnews/dashboard.py's, the
        same Prometheus scrapes."""
        t = lang(request)
        now = int(time.time())
        q = dashboard.queue(conn)
        embed_ms, digest_ms = dashboard.model_ms(conn, now)
        hot = "".join(
            f'<li class="story">{headline(tp["id"], tp["headline"], bool(tp["sources_list"]))}'
            f'<p class="meta">{_e(t("topic.heat", heat=f"{tp['heat']:.1f}"))} · '
            f'{topic_link(t, tp["id"], tp["sources"])}</p>{dashboard.sparkline(tp["points"], now)}</li>'
            for tp in dashboard.burning(conn, now))
        ms = lambda v: t("dash.ms", ms=v) if v is not None else t("dash.none")
        facts = (f'<dl class="facts"><dt>{_e(t("dash.q_reading"))}</dt><dd>{q["reading"]}</dd>'
                 f'<dt>{_e(t("dash.q_grouping"))}</dt><dd>{q["grouping"]}</dd>'
                 f'<dt>{_e(t("dash.q_digest"))}</dt><dd>{q["digest"]}</dd>'
                 f'<dt>{_e(t("dash.embed_ms"))}</dt><dd>{_e(ms(embed_ms))}</dd>'
                 f'<dt>{_e(t("dash.digest_ms"))}</dt><dd>{_e(ms(digest_ms))}</dd></dl>')
        rows = "".join(
            f'<tr><td>{_e(f["name"])}</td><td class="num">{f["offered"]}</td><td class="num">{f["qualified"]}</td>'
            f'<td class="num">{"" if f["rate"] is None else f"{f['rate']} %"}</td>'
            f'<td>{_e(t(f"reason.{f['last_reason']}") if f["last_reason"] else "")}</td></tr>'
            for f in dashboard.feeds(conn, now))
        table = (f'<div class="scroll"><table class="feeds"><thead><tr><th>{_e(t("feeds.col_feed"))}</th>'
                 f'<th class="num">{_e(t("feeds.col_offered"))}</th><th class="num">{_e(t("feeds.col_qualified"))}</th>'
                 f'<th class="num">{_e(t("dash.rate"))}</th><th>{_e(t("feeds.col_refused"))}</th></tr></thead>'
                 f'<tbody>{rows}</tbody></table></div>' if rows else f'<p class="empty">{_e(t("feeds.empty"))}</p>')
        body = (f'<p class="meta">{_e(t("dash.lead"))}</p>'
                f'<h2>{_e(t("dash.burning"))}</h2>'
                + (f'<ul class="list">{hot}</ul>' if hot else f'<p class="empty">{_e(t("dash.none_burning"))}</p>')
                + f'<h2>{_e(t("dash.work"))}</h2>{facts}<h2>{_e(t("dash.feeds"))}</h2>{table}')
        return page(t, t("dash.title"), body, back=True)

    @r.get("/about", response_class=HTMLResponse)
    def about_page(request: Request, _: str = Depends(person)):
        """About (hmkit design/webapp.md §7c): what this is, which build, installed or in a browser, and
        how to use it. app.js reads the version again `no-store` from `healthz`."""
        t = lang(request)
        help_ = "".join(f"<li>{_e(t(f'about.help_{n}', app=mount.DISPLAY))}</li>" for n in (1, 2, 3, 4))
        # The grouping model and what it costs per article, measured on the articles of the last
        # day (the embedding cost per article).
        avg, cnt = conn.execute("SELECT avg(embed_ms), count(embed_ms) FROM items WHERE read_at >= ?",
                                (int(time.time()) - news.DAY,)).fetchone()
        model = models.label(settings.purpose("embed.text")) or t("about.no_model")
        cost = t("about.embed_cost", ms=round(avg), n=cnt) if cnt else ""
        body = (f'<dl class="facts"><dt>{_e(t("about.version"))}</dt>'
                f'<dd id="about-version" data-health="{_e(url("healthz"))}">{_e(VERSION)}</dd>'
                f'<dt>{_e(t("about.running"))}</dt>'
                f'<dd id="about-mode" data-installed="{_e(t("about.installed"))}">{_e(t("about.browser"))}</dd>'
                f'<dt>{_e(t("about.grouping"))}</dt><dd>{_e(model)}{_e(" · " + cost if cost else "")}</dd></dl>'
                f'<h2>{_e(t("about.help"))}</h2><ul class="help">{help_}</ul>')
        resp = page(t, t("about.title", app=mount.DISPLAY), body, back=True)
        resp.headers["Cache-Control"] = "no-store"
        return resp


def _multipart_file(content_type: str, raw: bytes, name: str) -> bytes:
    """One uploaded file's bytes from a multipart/form-data body, without python-multipart."""
    if not content_type.lower().startswith("multipart/form-data"):
        raise feeds.Invalid("send the file as a form upload")
    if len(raw) > MAX_OPML:
        raise feeds.Invalid("the file is larger than 2 MB")
    msg = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + raw)
    for part in msg.iter_parts():
        if part.get_param("name", header="content-disposition") == name:
            return part.get_payload(decode=True) or b""
    raise feeds.Invalid("no file was sent")
