"""`Idempotency-Key` on every action the views declare (contract spec.md §16 Writes).

A phone's outbox sends each operation with a UUID it chose. The answer is kept under (person, key)
for `KEEP_DAYS`, and a repeat gets it back without the action running again. The same key with another
method, path or body is 409 and runs nothing; a 5xx is not kept, so the retry runs.

A middleware and not a wrapper per route: the actions are named by method and path in the views
document, which is what this matches. A request without a valid token goes on to the route, which
refuses it.
"""
from __future__ import annotations

import hashlib
import json
import re
import time

from starlette.requests import Request

ACTIONS = re.compile(r"^/api/hm/items/[a-z]+(/[^/]+)?/?$")
WRITES = {"POST", "PUT", "PATCH", "DELETE"}
KEEP_DAYS = 30
KEPT = ("content-type", "etag", "location")


class Idempotency:
    def __init__(self, app, base: str, own, person):
        """`own()` is a context with a connection of its own; `person(request)` a `sub`, or None."""
        self.app, self.base, self.own, self.person = app, base, own, person

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or scope["method"] not in WRITES or not scope["path"].startswith(self.base)
                or not ACTIONS.match(scope["path"][len(self.base):])):
            return await self.app(scope, receive, send)
        request = Request(scope)
        op = request.headers.get("idempotency-key")
        sub = self.person(request) if op is not None else None
        if sub is None:
            return await self.app(scope, receive, send)
        if not (0 < len(op) <= 200 and op.isprintable()):
            return await _send(send, *_error(400, "malformed Idempotency-Key"))
        raw, more = b"", True
        while more:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return
            raw, more = raw + msg.get("body", b""), msg.get("more_body", False)
        asked = hashlib.sha256(b"\n".join((scope["method"].encode(), scope["path"].encode(),
                                           scope.get("query_string", b""), raw))).hexdigest()
        with self.own() as conn:
            done = conn.execute("SELECT * FROM idempotent_op WHERE sub = ? AND op = ?", (sub, op)).fetchone()
        if done is not None:
            if done["asked"] != asked:
                return await _send(send, *_error(409, "this Idempotency-Key was used for another request"))
            return await _send(send, done["status"], [(k.encode(), v.encode("latin-1")) for k, v
                                                      in json.loads(done["headers"]).items()], done["body"])
        sent = False

        async def again():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": raw, "more_body": False}

        status, headers, body = 500, [], b""

        async def capture(msg):
            nonlocal status, headers, body
            if msg["type"] == "http.response.start":
                status, headers = msg["status"], list(msg.get("headers", []))
            elif msg["type"] == "http.response.body":
                body += msg.get("body", b"")

        await self.app(scope, again, capture)
        if status < 500:
            keep = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in headers
                    if k.decode("latin-1").lower() in KEPT}
            now = int(time.time())
            with self.own() as conn:
                conn.execute("DELETE FROM idempotent_op WHERE at < ?", (now - KEEP_DAYS * 86400,))
                conn.execute("INSERT OR IGNORE INTO idempotent_op (sub, op, asked, status, headers, body, at) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?)", (sub, op, asked, status, json.dumps(keep), body, now))
        await _send(send, status, headers, body)


def _error(status: int, text: str) -> tuple[int, list, bytes]:
    return status, [(b"content-type", b"application/json")], json.dumps({"error": text}).encode()


async def _send(send, status: int, headers: list, body: bytes) -> None:
    if status != 204 and not any(k.lower() == b"content-length" for k, _ in headers):
        headers = [*headers, (b"content-length", str(len(body)).encode())]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
