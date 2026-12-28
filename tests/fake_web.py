"""The invented web the suite reads: feeds and article pages served by an httpx MockTransport.
Every article is made up here (no real article and no person's data in a fixture).

Hosts ending in `.lan` resolve as private, every other host as public, so the address check runs
without DNS."""
from __future__ import annotations

import hashlib
import random
import time
from email.utils import formatdate

import httpx

from hmnews.fetch import Fetcher

TOPICS = {
    "harbour": "The harbour authority of Nordhaven approved a second container terminal on Tuesday after a long "
               "debate about dredging, noise and the cost to the city budget. Council members argued over the "
               "share paid by the port operator, the timeline for the dredging work and the protection of the "
               "salt marsh north of the quay. ",
    "rail": "The regional rail company of Westmark announced that the night trains between Ostburg and Lindau will "
            "run again from March with new sleeping cars, after two years of repairs to the mountain tunnel and "
            "a dispute with the infrastructure owner about track access charges. ",
    "orchard": "Apple growers in the Vellen valley reported the smallest harvest in a decade after a late frost in "
               "April destroyed most blossoms, and the cooperative asked the province for emergency credit to "
               "pay seasonal workers and keep the cold stores running through the winter. ",
    "bonds": "The treasury of the Republic of Eskeland sold ten-year bonds at the highest yield since its "
             "currency reform, as investors priced in a longer period of tight credit and the central bank "
             "signalled that it would keep reducing its holdings of government paper through the spring. ",
}


def article(topic: str, words: int = 400, extra: str = "", head: str = "", variant: int = 0) -> str:
    """An invented article on `topic`. `variant` > 0 writes the same subject in other words (the
    sentence's words shuffled), so two variants are two articles, not one story's copies."""
    base = TOPICS[topic]
    body, n = [], 0
    while n < words:   # each paragraph distinct: the extractor drops repeated ones
        text = base
        if variant:
            w = base.split()
            random.Random(variant * 1000 + len(body)).shuffle(w)
            text = " ".join(w)
        p = f"Part {len(body) + 1} of the {topic} report, on day {len(body) * 7 + 3}: {text}"
        body.append(f"<p>{p}</p>")
        n += len(p.split())
    return (f'<!doctype html><html lang="en"><head><title>{topic.title()} story</title>{head}</head><body>'
            f'<nav><a href="/">Home</a> <a href="/sport">Sport</a></nav><article><h1>{topic.title()} news</h1>'
            f'{"".join(body)}{extra}</article><footer>Invented Gazette</footer></body></html>')


def rss(title: str, items: list[dict]) -> str:
    out = []
    for it in items:
        pub = formatdate(it.get("ts", time.time()), usegmt=True)
        out.append(f'<item><title>{it["title"]}</title><link>{it["link"]}</link>'
                   f'<description>{it.get("summary", "")}</description><pubDate>{pub}</pubDate></item>')
    return (f'<?xml version="1.0"?><rss version="2.0"><channel><title>{title}</title>'
            f'<link>https://{title.lower().replace(" ", "")}.test/</link>{"".join(out)}</channel></rss>')


class Web:
    def __init__(self):
        self.pages: dict[str, tuple[int, str, str]] = {}
        self.hits: list[str] = []

    def put(self, url: str, body: str, ctype: str = "text/html; charset=utf-8", status: int = 200):
        self.pages[url] = (status, ctype, body)

    def feed(self, url: str, title: str, items: list[dict]):
        self.put(url, rss(title, items), "application/rss+xml")

    def handler(self, request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        self.hits.append(u)
        if u in self.pages:
            status, ctype, body = self.pages[u]
            headers = {"content-type": ctype}
            if status in (301, 302):
                headers["location"] = body
                body = ""
            return httpx.Response(status, headers=headers, content=body.encode())
        return httpx.Response(404, headers={"content-type": "text/plain"}, content=b"not here")

    def fetcher(self) -> Fetcher:
        return Fetcher("HMNews/test", transport=httpx.MockTransport(self.handler),
                       resolve=lambda host: not host.endswith(".lan"), spacing=0)


def embed(value: dict, text: str) -> list[float]:
    """A stand-in for `embed.text`: one axis per invented subject, named in every article, plus a
    little noise from the text itself, so articles on one subject are close and others far."""
    axes = [1.0 if k in text.lower() else 0.0 for k in TOPICS]
    noise = [b / 255 * 0.1 for b in hashlib.sha256(text.encode()).digest()[:4]]
    v = axes + noise
    norm = sum(x * x for x in v) ** 0.5
    return [x / norm for x in v]
