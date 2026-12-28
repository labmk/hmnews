"""Every request HMNews makes to the outside: feeds, pages, robots.txt (docs/architecture.md, Processing pipeline).

A FEED NAMES THE URLS THE WORKER OPENS, so a feed must not be able to point it at the LAN: every
hop of every redirect is resolved first and refused (`blocked`) unless all its addresses are
globally routable. Redirects are followed here, one hop at a time, never by the client, or the
check would see only the first hop. What is left is the window between this resolution and the
client's own; an attacker who controls a feed's DNS can still race it, and the page it reaches
is only read, never shown raw.

Limits per request: 15 s, 5 MB (streamed, cut off past the cap), 5 redirects, 2 s between two
requests to one host. `robots.txt` is honoured per host and cached a day; one that cannot be
fetched allows everything, as `urllib.robotparser` does for a 404.
"""
from __future__ import annotations

import ipaddress
import socket
import time
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

TIMEOUT = 15.0
MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5
SPACING = 2.0
ROBOTS_TTL = 86400


class Refused(Exception):
    """A request not made or not finished; `reason` is the code stored on the item or feed."""
    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason, self.detail = reason, detail


class Transient(Refused):
    """Worth trying again later: a timeout, a 429 or a 5xx."""


@dataclass
class Response:
    url: str
    status: int
    headers: dict = field(default_factory=dict)
    body: bytes = b""

    @property
    def type(self) -> str:
        return self.headers.get("content-type", "").split(";")[0].strip().lower()

    def text(self) -> str:
        enc = "utf-8"
        for part in self.headers.get("content-type", "").split(";")[1:]:
            k, _, v = part.strip().partition("=")
            if k.lower() == "charset" and v:
                enc = v.strip('"')
        return self.body.decode(enc, "replace") if _known(enc) else self.body.decode("utf-8", "replace")


def _known(enc: str) -> bool:
    try:
        "".encode(enc)
        return True
    except LookupError:
        return False


def _global(host: str) -> bool:
    """True when every address `host` resolves to is globally routable."""
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    addrs = {i[4][0] for i in infos}
    return bool(addrs) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs)


class Fetcher:
    """One per process. `transport` and `resolve` are the tests' seams: a mock transport serves the
    fixtures and `resolve` says which hosts count as global."""

    def __init__(self, user_agent: str, transport: httpx.BaseTransport | None = None,
                 resolve=_global, spacing: float = SPACING, clock=time.monotonic, sleep=time.sleep):
        self.client = httpx.Client(transport=transport, timeout=TIMEOUT, follow_redirects=False,
                                   headers={"User-Agent": user_agent})
        self.ua, self.resolve, self.spacing, self.clock, self.sleep = user_agent, resolve, spacing, clock, sleep
        self._last: dict[str, float] = {}
        self._robots: dict[str, tuple[float, RobotFileParser | None]] = {}

    def close(self) -> None:
        self.client.close()

    def get(self, url: str, accept: str = "*/*", headers: dict | None = None, robots: bool = True,
            max_bytes: int = MAX_BYTES) -> Response:
        """GET `url`, following at most MAX_REDIRECTS, each hop checked. A 304 is returned as is."""
        for _ in range(MAX_REDIRECTS + 1):
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise Refused("blocked", f"not an http(s) URL: {url[:200]}")
            if not self.resolve(parts.hostname):
                raise Refused("blocked", f"{parts.hostname} is not a public address")
            if robots and not self.allowed(url):
                raise Refused("robots", parts.hostname)
            resp = self._one(url, {"Accept": accept, **(headers or {})}, max_bytes)
            if resp.status in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                url = urljoin(url, resp.headers["location"])
                continue
            return resp
        raise Refused("http", "too many redirects")

    def _one(self, url: str, headers: dict, max_bytes: int) -> Response:
        host = urlsplit(url).hostname or ""
        wait = self._last.get(host, -1e9) + self.spacing - self.clock()
        if wait > 0:
            self.sleep(wait)
        self._last[host] = self.clock()
        try:
            with self.client.stream("GET", url, headers=headers) as r:
                if r.status_code == 429 or r.status_code >= 500:
                    raise Transient("http", str(r.status_code))
                chunks, size = [], 0
                for chunk in r.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise Refused("too_big", f"over {max_bytes // 1048576} MB")
                    chunks.append(chunk)
                return Response(str(r.url), r.status_code, {k.lower(): v for k, v in r.headers.items()},
                                b"".join(chunks))
        except httpx.TimeoutException:
            raise Transient("http", "timeout")
        except httpx.HTTPError as e:
            raise Transient("http", type(e).__name__)

    def allowed(self, url: str) -> bool:
        """robots.txt says this user agent may fetch `url`."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        at, rp = self._robots.get(origin, (-1e9, None))
        if self.clock() - at > ROBOTS_TTL:
            rp = RobotFileParser()
            try:
                r = self.get(origin + "/robots.txt", accept="text/plain", robots=False, max_bytes=512 * 1024)
                if r.status in (401, 403):
                    rp.disallow_all = True
                elif r.status == 200:
                    rp.parse(r.text().splitlines())
                    rp.modified()   # can_fetch answers False until a parser is marked read
                else:
                    rp.allow_all = True
            except Refused:
                rp.allow_all = True
            self._robots[origin] = (self.clock(), rp)
        return rp.can_fetch(self.ua, url)
