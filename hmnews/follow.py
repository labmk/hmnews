"""What the phone's Follow section reads beside the views (docs/architecture.md, "Follow on the phone"): threads and
rules with the feeds they name, what a form that is not saved yet would match, and the form a topic opens.

The walk's items stay as they are: a phone holds them from before, and a feed's number says nothing without the list
of feeds, which only this answer carries."""
from __future__ import annotations

import re
import time
from functools import lru_cache

from . import digest, models, news, rules, settings, threads, topics, views

SHOWN = 10   # of the matches, and of what a word left out


def feeds(conn, admin: bool) -> list[dict]:
    """Every feed by section and name, as the forms list them; whether one fails is for whoever can repair it."""
    return [{"id": str(f["id"]), "title": f["title"] or f["url"],
             **({"trouble": bool(f["fetched_at"] and f["status"] and f["status"] != "ok")} if admin else {})}
            for f in conn.execute("SELECT id, title, url, status, fetched_at FROM feeds ORDER BY section, title, id")]


def page(conn, sub: str, admin: bool) -> dict:
    def listed(rows, items: list[dict]) -> list[dict]:
        return [{**it, "feed_ids": [str(i) for i in sorted(rules.feed_ids(r))], "editable": r["owner"] == sub or admin}
                for r, it in zip(rows, items)]
    ths, rls = threads.of(conn, sub), rules.of(conn, sub)
    return {"admin": admin, "days": list(threads.DAYS), "feeds": feeds(conn, admin),
            "threads": listed(ths, views._threads(conn, ths)), "rules": listed(rls, views._rules(conn, rls))}


def try_thread(conn, sub: str, f: dict, chosen: list[str]) -> dict:
    """What a thread of these words would hold now. Raises threads.Invalid."""
    look = threads.looks(f, chosen)
    got, out = threads.pick(look, threads.articles(conn, sub, look["days"]))
    return {"count": len(got), "matches": [{"title": a["title"] or a["url"]} for a in got[:SHOWN]],
            "left": len(out), "left_out": [{"title": a["title"] or a["url"], "word": a["word"]} for a in out[:SHOWN]]}


@lru_cache(maxsize=256)
def _vector(label: str, about: str) -> bytes:
    """One sentence's vector while its form is open; a failure raises and is not kept."""
    return topics.pack(models.embed(settings.purpose("embed.text"), about))


def _about(conn, about: str) -> tuple[bytes | None, str | None]:
    """The vector of a rule's sentence: a saved rule's, or a new one. None while the model does not answer."""
    label = models.label(settings.purpose("embed.text"))
    if label is None:
        return None, None
    held = conn.execute("SELECT about_vec FROM rules WHERE about = ? AND about_model = ? AND about_vec IS NOT NULL LIMIT 1",
                        (about, label)).fetchone()
    if held:
        return held[0], label
    try:
        return _vector(label, about), label
    except (models.Off, models.TooLong, models.Unavailable):
        return None, label


def try_rule(conn, f: dict, chosen: list[str]) -> dict:
    """The topics of the last day a rule of these fields matches. `waiting` when its sentence cannot be judged now, so
    a person does not read "no match" for it. Raises rules.Invalid."""
    try:
        heat = min(100.0, max(0.0, float(f.get("min_heat") or 0)))
    except ValueError:
        raise rules.Invalid("the minimum heat is a number") from None
    about = (f.get("about") or "").strip()[:300]
    vec, label = _about(conn, about) if about else (None, None)
    if about and vec is None:
        return {"count": 0, "matches": [], "waiting": True}
    rule = {**{k: (f.get(k) or "").strip()[:500] for k in ("words_any", "words_all", "words_none")}, "about": about,
            "about_vec": vec, "about_model": label, "min_heat": heat, "feeds": ",".join(chosen)}
    hits = [tp for tp in news.topics(conn, int(time.time()) - news.DAY) if rules.matches(conn, rule, tp)]
    return {"count": len(hits), "matches": [{"title": tp["headline"]} for tp in hits[:SHOWN]], "waiting": False}


def names(tp: dict) -> tuple[str, str]:
    """(headline, words that name it) of the topic a form is opened from: who and where its digest found, else the
    longest words of its headline. The person sees them in the form and takes away what is too wide."""
    d = digest.of(tp)
    head = d["headline"] if d else tp["title"]
    found = [*(d.get("who") or []), d.get("where") or ""] if d else []
    found = [w.replace(",", " ").strip() for w in found if w and w.strip()]
    if not found:
        found = sorted({w for w in re.findall(r"[^\W\d_][\w-]{4,}", head)}, key=lambda w: (-len(w), w))[:3]
    return head, ", ".join(found[:5])


def thread_from(tp: dict) -> dict:
    """The thread form a topic's Follow opens."""
    head, words = names(tp)
    return {"name": words.split(",")[0][:threads.NAME] or head[:threads.NAME], "words_any": words[:threads.WORDS], "days": 30}


def mute_from(tp: dict, name: str) -> dict:
    """The rule form a topic's Mute opens; `name` is the page's wording with `{topic}` in it."""
    head, words = names(tp)
    return {"name": name.format(topic=head)[:80], "do_feed": False, "do_mute": True,
            **({"about": head[:300]} if news.grouped() else {"words_any": words})}
