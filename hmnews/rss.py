"""`feeds/digest.xml`: every digested topic, newest digest first, as RSS 2.0 (docs/architecture.md, Outputs).

An item is one topic: the digest's headline, its summary and facts, the source links. Never the
article text: the app republishes nothing but its own digest. The guid is stable per topic and
digest version, so an updated topic reappears once in a reader. The link is the first source's
article: a reader on the LAN cannot open the app's own pages without HMC's sign-in.
"""
from __future__ import annotations

import html
import xml.etree.ElementTree as ET
from email.utils import formatdate

from . import digest, mount, news, rules, threads

MACHINE = "Machine-written digest by {model}; check a fact at its source."


def build(conn, self_url: str, limit: int = 50, rule=None) -> bytes:
    """The digest feed, or with `rule` that rule's own feed: the digested topics it matches."""
    rss, ch = _channel(f"{mount.DISPLAY}: {rule['name']}" if rule else f"{mount.DISPLAY} digests", self_url,
                       "One machine-written digest per news topic, with its sources.")
    if rule is None:
        topics = digest.digested(conn, limit)
    else:   # a rule is matched over the last 200 digests, so a narrow one still fills its feed
        topics = [t for t in digest.digested(conn, 200) if rules.matches(conn, rule, t)][:limit]
    if topics:
        ET.SubElement(ch, "lastBuildDate").text = formatdate(topics[0]["digest_at"], usegmt=True)
    for t in topics:
        d = t["d"]
        it = ET.SubElement(ch, "item")
        ET.SubElement(it, "title").text = d["headline"]
        if t["sources_list"]:
            ET.SubElement(it, "link").text = t["sources_list"][0]["url"]
        ET.SubElement(it, "description").text = _body(t, d)
        g = ET.SubElement(it, "guid", isPermaLink="false")
        g.text = f"{mount.NAME}-topic-{t['id']}-v{t['digest_version']}"
        ET.SubElement(it, "pubDate").text = formatdate(t["digest_at"], usegmt=True)
    return _written(rss)


def thread(conn, self_url: str, th, limit: int = 50) -> bytes:
    """A thread's feed: its topics, each under its newest matching article's title and linked to that
    article, with the digest where there is one. The owner's mutes count, the household's on a household
    thread. The guid is the topic's, so an article joining it does not repeat it in a reader."""
    rss, ch = _channel(f"{mount.DISPLAY}: {th['name']}", self_url, "The headlines of one thread, newest first.")
    rules.settle_mutes(conn)
    entries = threads.pick(th, threads.articles(conn, th["owner"], th["days"]))[0][:limit]
    if entries:
        ET.SubElement(ch, "lastBuildDate").text = formatdate(entries[0]["at"], usegmt=True)
    grouped = news.grouped()
    drawn = {t["id"]: t for t in threads.topics(conn, entries)} if grouped else {}
    for e in entries:
        t = drawn.get(e["topic"])
        it = ET.SubElement(ch, "item")
        ET.SubElement(it, "title").text = e["title"] or e["url"]
        ET.SubElement(it, "link").text = e["url"]
        if t and t["d"]:
            ET.SubElement(it, "description").text = _body(t, t["d"])
        g = ET.SubElement(it, "guid", isPermaLink="false")
        g.text = f"{mount.NAME}-thread-{th['id']}-{'topic' if t else 'story'}-{e['topic'] if t else e['story']}"
        ET.SubElement(it, "pubDate").text = formatdate(e["at"], usegmt=True)
    return _written(rss)


def _channel(title: str, self_url: str, about: str) -> tuple[ET.Element, ET.Element]:
    rss = ET.Element("rss", version="2.0")
    ch = ET.SubElement(rss, "channel")
    for tag, text in (("title", title), ("link", self_url), ("description", about)):
        ET.SubElement(ch, tag).text = text
    return rss, ch


def _written(rss: ET.Element) -> bytes:
    return b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(rss, encoding="unicode").encode()


def _body(t: dict, d: dict) -> str:
    """The item's HTML (escaped once more by the XML writer, as RSS 2.0 descriptions are)."""
    e = lambda s: html.escape(str(s), quote=True)
    facts = "".join(f"<li>{e(f['text'])}</li>" for f in d["facts"])
    srcs = "".join(f'<li><a href="{e(s["url"])}">{e(s["feed"])}: {e(s["title"])}</a></li>' for s in t["sources_list"])
    return (f"<p>{e(d['summary'])}</p>" + (f"<ul>{facts}</ul>" if facts else "")
            + f"<p>Sources:</p><ul>{srcs}</ul><p><em>{e(MACHINE.format(model=t['digest_model']))}</em></p>")
