"""Routing to other apps (docs/architecture.md, "Routing"; hmkit contract/spec.md §10, §11).

HMC copies a topic to hmbi, hmfin or hmtrip by a kind rule, with this app as the source. The app
answers HMC's `events` (a new digest's file), `file` (its bytes), `kinds` (each kind, the app a
person linked it to, and HMC's state of that rule) and `classify` (a digest scored by its topic's
vector). HMC stays model-free and this app never calls another app (hmkit blocks/federation.md).

A carried digest has no vector of its own: its topic's centre is it, the sum of the unit vectors of
the topic's stories (`topics.vsum`, normalised here). A topic of another model than the active
`embed.text` has none, and an item without a vector is not scored, never scored from a stale one
(spec.md §10: two models' vectors are never mixed).

The scoring is the reference one of hmkit's tools/mock-hmc (`demo_classify_*`), as hmarchivist's:

- zero-shot: `max_i cos(v, p_i) - cos(v, o)`, `p_i` the ruleset's prompts, `o` the fixed text "a document";
- few-shot: `v . example_centroid - v . other_centroid`;
- combined: each margin divided by its spread (population stdev over the training items).

A score only means something on the model and basis it was measured on, so the basis is issued by
this app (the source) and HMC sends it back unchanged; a supplied basis is never replaced by this
app's own examples (spec.md §11).
"""
from __future__ import annotations

import importlib.util
import json
import math
import re
import sqlite3
import statistics
from pathlib import Path

from . import carrier, db, models, mount, settings, topics

# The kit's own validator, so this app refuses a request exactly as HMC, contract-check and the mock do.
# Loaded by path: the image carries that one file (Dockerfile), and nothing else of the kit.
_PATH = Path(__file__).resolve().parent.parent / "vendor" / "hmkit" / "tools" / "hmcontract.py"
_spec = importlib.util.spec_from_file_location("hmcontract", _PATH)
hc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hc)

OTHER = "a document"  # the background every app computes the same way (spec.md §11, embed.text)
SAMPLE = 500          # digests that make the "other" centroid of a few-shot basis
PROMPT_CACHE = 1024
_PROMPTS: dict[tuple[str, str], list[float]] = {}   # (model, text) -> unit vector; a prompt is asked often
MAX_ID = 2 ** 63 - 1
STATES = ("trying", "live", "stopped")


class BadRequest(Exception):
    """A 400: a cursor the app never issued, an unknown kind, bad bounds."""


class NotFound(Exception):
    """A 404: no digest of this app at that uri."""


# --- events, file, kinds ----------------------------------------------------------------------

def own_id(uri) -> int | None:
    m = re.match(rf"^hm://{mount.NAME}/digest/(\d+)$", uri) if isinstance(uri, str) else None
    return int(m.group(1)) if m and int(m.group(1)) <= MAX_ID else None


def events(conn: sqlite3.Connection, after: str | None, limit: int) -> dict:
    """spec.md §11 `events`. The cursor is the last id; every event is kept (a household's topics are
    few), so no cursor is ever too old. A digest's vector is its topic's, which exists before the
    digest does, so no event waits for one."""
    if after is None or after == "":
        start = 0
    elif after.isascii() and after.isdigit():
        start = int(after)
        if start > conn.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]:
            raise BadRequest("a cursor this app never issued")
    else:
        raise BadRequest("a cursor this app never issued")
    rows = conn.execute("SELECT e.*, c.kind FROM events e LEFT JOIN carried c "
                        "ON e.uri = 'hm://' || ? || '/digest/' || c.id WHERE e.id > ? ORDER BY e.id LIMIT ?",
                        (mount.NAME, start, max(1, min(limit, 1000)))).fetchall()
    out = []
    for r in rows:
        ev = {"id": str(r["id"]), "at": r["at"], "type": r["type"], "sha256": r["sha256"],
              "from": {"app": mount.NAME, "uri": r["uri"], "label": r["label"]},
              "person": r["person"], "via": r["via"]}
        if r["type"] == "added" and r["kind"] in settings.KINDS:   # spec.md §11 (2.4): what kind rules route by
            ev["kind"] = r["kind"]
        out.append(ev)
    return {"events": out, "cursor": str(rows[-1]["id"] if rows else start)}


def carried(conn: sqlite3.Connection, uri: str):
    """The carried row `uri` names; NotFound for another app's, a kind of ours that is no digest, or a gone id."""
    cid = own_id(uri)
    row = conn.execute("SELECT * FROM carried WHERE id = ?", (cid,)).fetchone() if cid else None
    if row is None:
        raise NotFound()
    return row


def label(row) -> str:
    return json.loads(row["body"])["headline"]


def routes(conn: sqlite3.Connection) -> dict[str, str]:
    """`kind -> app`: where a kind of topic is copied, set on Rules (empty at first)."""
    return {r["kind"]: r["app"] for r in conn.execute("SELECT kind, app FROM route ORDER BY kind")}


def route_states(conn: sqlite3.Connection) -> dict[str, str | None]:
    """`kind -> state` of each route's kind rule in HMC (contract 2.5), None until HMC says."""
    return {r["kind"]: r["state"] for r in conn.execute("SELECT kind, state FROM route")}


def report_states(conn: sqlite3.Connection, rules: list[dict]) -> None:
    """HMC's `POST kinds`: every kind rule of this app and its state. A route HMC does not list (its
    app does not take uploads yet) has no rule there, so it has no state."""
    said = {(r["kind"], r["app"]): r["state"] for r in rules}
    with db.tx(conn):
        for r in conn.execute("SELECT kind, app FROM route").fetchall():
            conn.execute("UPDATE route SET state = ? WHERE kind = ?", (said.get((r["kind"], r["app"])), r["kind"]))


def set_route(conn: sqlite3.Connection, kind: str, app: str | None) -> None:
    """A kind has one app: a new link replaces the old one; none removes it. HMC reads the pair as a kind
    rule and copies nothing until a person starts it there."""
    if kind not in settings.KINDS or (app and app not in settings.SUGGEST_APPS):
        raise BadRequest("not a kind or not an app")
    with db.tx(conn):
        if app:
            conn.execute("INSERT INTO route (kind, app) VALUES (?, ?) ON CONFLICT(kind) DO UPDATE SET app = excluded.app, "
                         "state = CASE WHEN route.app = excluded.app THEN route.state END", (kind, app))
        else:
            conn.execute("DELETE FROM route WHERE kind = ?", (kind,))


def kinds(conn: sqlite3.Connection) -> dict:
    """spec.md §11 `kinds`: each kind, the apps suggested for it, and the app a person linked it to."""
    routed = routes(conn)
    return {"kinds": [{"kind": k, "suggest": settings.SUGGEST[k], "route": [routed[k]] if k in routed else []}
                      for k in settings.KINDS]}


def kind_items(conn: sqlite3.Connection, kind: str, after: str | None, limit: int) -> dict:
    """spec.md §11 `kinds`, one kind: each topic's newest carried digest of it, in id order, so HMC
    can copy the existing ones when a kind rule goes live; an older version of a topic is not
    copied again. `next` is the last id when more remain."""
    if kind not in settings.KINDS or not 1 <= limit <= 500 or (
            after is not None and not (after.isascii() and after.isdigit())):
        raise BadRequest("an unknown kind or bad bounds")
    rows = conn.execute("SELECT * FROM carried c WHERE kind = ? AND id > ? AND id = (SELECT MAX(id) FROM carried n WHERE n.topic = c.topic) "
                        "ORDER BY id LIMIT ?",
                        (kind, min(int(after or 0), MAX_ID), limit + 1)).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    return {"items": [{"from": {"app": mount.NAME, "uri": carrier.uri(r["id"]), "label": label(r)},
                       "sha256": r["sha256"]} for r in rows],
            "next": str(rows[-1]["id"]) if more else None}


# --- vectors ----------------------------------------------------------------------------------

def dot(a, b) -> float:
    return math.sumprod(a, b)


def centroid(vecs: list[list[float]]) -> list[float]:
    """The mean of unit vectors, scaled to length 1; zeros when there is none (or they cancel)."""
    if not vecs:
        return []
    mean = [sum(c) / len(vecs) for c in zip(*vecs)]
    norm = math.sqrt(dot(mean, mean))
    return [x / norm for x in mean] if norm > 1e-12 else [0.0] * len(mean)


def vector(vsum: bytes) -> list[float] | None:
    """A topic's centre as a unit vector; None for a sum that cancels out."""
    v = topics.unpack(vsum)
    norm = math.sqrt(dot(v, v))
    return [x / norm for x in v] if norm > 1e-12 else None


def coverage(conn: sqlite3.Connection, model: str | None) -> dict:
    """Whole-app counts under `model` (spec.md §11): carried digests, and those whose topic has a vector of it."""
    total = conn.execute("SELECT COUNT(*) FROM carried").fetchone()[0]
    scored = conn.execute("SELECT COUNT(*) FROM carried c JOIN topics t ON t.id = c.topic AND t.model = ?",
                          (model,)).fetchone()[0] if model else 0
    return {"model": model, "total": total, "scored": scored, "missing": total - scored}


def _vectors(conn, model: str, ids: list[int]) -> dict[int, list[float]]:
    out = {}
    for k in range(0, len(ids), 400):
        chunk = ids[k:k + 400]
        for r in conn.execute("SELECT c.id, t.vsum FROM carried c JOIN topics t ON t.id = c.topic AND t.model = ? "
                              f"WHERE c.id IN ({','.join('?' * len(chunk))})", (model, *chunk)):
            v = vector(r["vsum"])
            if v is not None:
                out[r["id"]] = v
    return out


def _spread(ids: list[int], n: int) -> list[int]:
    """`n` of `ids`, evenly spaced: the same ones every time, and not only the oldest."""
    if len(ids) <= n:
        return ids
    return [ids[k * len(ids) // n] for k in range(n)]


def _scorable(conn, model: str) -> list[int]:
    return [r[0] for r in conn.execute("SELECT c.id FROM carried c JOIN topics t ON t.id = c.topic AND t.model = ? "
                                       "ORDER BY c.id", (model,))]


# --- scoring ----------------------------------------------------------------------------------

def _prompt(value: dict, model: str, text: str) -> list[float]:
    v = _PROMPTS.get((model, text))
    if v is None:
        v = models.embed(value, text)
        if len(_PROMPTS) >= PROMPT_CACHE:
            _PROMPTS.clear()
        _PROMPTS[(model, text)] = v
    return v


def zero_shot(v, prompts: list[list[float]], other: list[float]) -> float:
    return max(dot(v, p) for p in prompts) - dot(v, other)


def few_shot(v, entry: dict) -> float:
    return dot(v, entry["example_centroid"]) - dot(v, entry["other_centroid"])


def score(v, entry: dict, prompts, other) -> float:
    m = entry["method"]
    if m == "zero-shot":
        value = zero_shot(v, prompts, other)
    elif m == "few-shot":
        value = few_shot(v, entry)
    else:
        value = few_shot(v, entry) / entry["scales"]["few_shot"] + zero_shot(v, prompts, other) / entry["scales"]["zero_shot"]
    return round(value, 8)


def issue_basis(conn, model: str, rule: dict, prompts, other, scored: list[int], own: dict[int, list[float]]) -> dict | None:
    """This app's basis for one ruleset, or None when it has neither a usable example nor a prompt.
    Examples are only this app's own digests with a vector; a uri it does not hold is skipped (spec.md §11)."""
    ex_ids = sorted({i for u in rule.get("examples", []) if (i := own_id(u)) in own})
    entry = {"model": model, "method": "zero-shot", "scales": {}}
    if ex_ids:
        chosen = set(ex_ids)
        rest = [i for i in scored if i not in chosen]
        pool = _spread(rest, SAMPLE)
        got = {**own, **_vectors(conn, model, [i for i in pool if i not in own])}
        ex_c = centroid([own[i] for i in ex_ids])
        if any(ex_c):   # examples that cancel out are no example
            entry.update(method="few-shot", example_centroid=ex_c,
                         other_centroid=centroid([got[i] for i in pool if i in got]) or [0.0] * len(ex_c))
            if prompts:
                train = ex_ids + _spread(rest, len(ex_ids))
                tv = {**got, **_vectors(conn, model, [i for i in train if i not in got])}
                zs = [zero_shot(tv[i], prompts, other) for i in train if i in tv]
                fs = [few_shot(tv[i], entry) for i in train if i in tv]
                sz, sf = statistics.pstdev(zs), statistics.pstdev(fs)
                if sz > 0 and sf > 0:
                    entry.update(method="combined", scales={"zero_shot": sz, "few_shot": sf})
                elif not sf > 0:   # the examples' few-shot margin has no spread: the prompts decide
                    entry = {"model": model, "method": "zero-shot", "scales": {}}
                # else the prompts' margin has none: the few-shot basis stands (a usable single method)
    if entry["method"] == "zero-shot" and not prompts:
        return None
    return entry


def classify(conn: sqlite3.Connection, body) -> tuple[int, dict]:
    """The `classify` route's answer to a body that already is JSON: (status, payload)."""
    if hc.classify_request_errors(body):   # details can carry a caller's uris: not echoed, not logged
        return 400, {"error": "invalid", "message": "invalid classify request"}
    value = settings.purpose("embed.text")
    model = models.label(value)
    if model is None:
        return 409, {"error": "embed.text is off"}
    supplied = body.get("basis")
    if supplied is not None and any(e["model"] != model for e in supplied.values()):
        return 409, {"error": "basis model differs", "code": "basis_model_mismatch"}
    paged = body.get("all") is True
    after = body.get("after")
    if after is not None and not (after.isascii() and after.isdigit()):
        return 400, {"error": "invalid", "message": "after must be a numeric item id"}
    limit = body.get("limit", 200)
    one = None
    if not paged:
        one = own_id(body["uri"])
        if not one or not conn.execute("SELECT 1 FROM carried WHERE id = ?", (one,)).fetchone():
            return 404, {"error": "not_found"}
    cov = coverage(conn, model)
    dim = None
    for r in conn.execute("SELECT vsum FROM topics WHERE model = ? LIMIT 1", (model,)):
        dim = len(topics.unpack(r["vsum"]))
    if supplied is not None and dim is not None and any(
            e["method"] != "zero-shot" and len(e["example_centroid"]) != dim for e in supplied.values()):
        return 400, {"error": "invalid", "message": "basis dimension differs from the active model"}
    if paged:
        if cov["scored"] == 0:
            return 409, {"error": "no usable vectors", "code": "no_vectors", **cov}
        lo = min(int(after), MAX_ID) if after is not None else 0
        rows = conn.execute(
            "SELECT c.*, t.vsum FROM carried c JOIN topics t ON t.id = c.topic AND t.model = ? "
            "WHERE c.id > ? ORDER BY c.id LIMIT ?", (model, lo, limit + 1)).fetchall()
    else:
        rows = conn.execute(
            "SELECT c.*, t.vsum FROM carried c JOIN topics t ON t.id = c.topic AND t.model = ? WHERE c.id = ?",
            (model, one)).fetchall()
        if not rows:
            return 409, {"error": "no usable vector", "code": "no_vectors", **cov}
    more = paged and len(rows) > limit
    rows = rows[:limit]
    last = rows[-1]["id"] if rows else None
    vecs = {r["id"]: vector(r["vsum"]) for r in rows}
    rows = [r for r in rows if vecs[r["id"]] is not None]   # a centre that cancels out is no vector
    if not paged and not rows:
        return 409, {"error": "no usable vector", "code": "no_vectors", **cov}
    rules = body["rulesets"]
    try:
        other = None
        prompts = {}
        for rule in rules:
            need = supplied is None or supplied[rule["id"]]["method"] != "few-shot"
            prompts[rule["id"]] = [_prompt(value, model, p) for p in rule.get("prompts", [])] if need else []
        if any(prompts.values()):
            other = _prompt(value, model, OTHER)
        if any(len(p) != dim for ps in prompts.values() for p in ps) or (other and len(other) != dim):
            raise models.Unavailable(f"{model}: the prompt vectors and the topic vectors differ in size")
        basis = supplied
        if basis is None:
            scored = _scorable(conn, model)
            ids = sorted({i for rule in rules for u in rule.get("examples", []) if (i := own_id(u)) is not None})
            own = _vectors(conn, model, [i for i in ids if i in set(scored)])
            basis = {}
            for rule in rules:
                entry = issue_basis(conn, model, rule, prompts[rule["id"]], other, scored, own)
                if entry is None:
                    return 409, {"error": "no usable source examples or prompts", "code": "no_examples"}
                basis[rule["id"]] = entry
        scores = {r["id"]: {rule["id"]: score(vecs[r["id"]], basis[rule["id"]], prompts[rule["id"]], other)
                            for rule in rules} for r in rows}
    except (models.Unavailable, ValueError) as e:   # ValueError: a stored vector of another size
        return 503, {"error": "unavailable", "message": str(e)}
    if models.label(settings.purpose("embed.text")) != model:   # changed while scoring: nothing is comparable
        return 409, {"error": "embedding model changed; measure again", "code": "basis_model_mismatch"}
    if not paged:
        out = {"scores": scores[one], "model": model}
        if supplied is not None:
            out["basis"] = basis
        return 200, out
    items = [{"from": {"app": mount.NAME, "uri": carrier.uri(r["id"]), "label": label(r)},
              "sha256": r["sha256"], "scores": scores[r["id"]]} for r in rows]
    return 200, {"items": items, "model": model, "basis": basis,
                 "next": str(last) if more else None,
                 **{k: cov[k] for k in ("total", "scored", "missing")}}
