"""The model calls, through the purposes (hmkit contract/spec.md §10).

HMNews asks for a purpose, never a model: HMC's Models section holds each purpose's
`{backend, model, endpoint}` and HMNews pulls it (hmnews/settings.py). Digests take any backend,
grouping only `ollama` (docs/architecture.md, Model fit). `none` keeps the app reading and listing;
it says why topics are missing.

Both calls go through HMC's AI gateway (`hmnews/hmai.py`): `text.extract` through `/_hmc/ai/run` (contract
2.19, 2.20), `embed.text` through `/_hmc/ai/embed` (contract 2.21). HMC picks the model, climbs the ladder
and meters the call; the app holds no provider code, no provider endpoint and no provider key.

The embedding call is HMArchivist's (`hmarchivist/models.py` `embed`, `unit`), kept the same so a
fix in one is a fix in both.
"""
from __future__ import annotations

import hashlib
import json
import math
import time

from . import hmai, settings


class Unavailable(Exception):
    """The model did not answer, or answered something that is not what was asked."""


class Busy(Unavailable):
    """Another model has HMC's machine for now: the item waits its turn, nothing failed."""


def label(value: dict) -> str | None:
    """`<backend>/<model>`, the id a vector carries; None when the purpose is off."""
    return None if value.get("backend", "none") == "none" else f"{value['backend']}/{value['model']}"


def embed(value: dict, text: str) -> list[float]:
    """One `embed.text` call through HMC's gateway (contract 2.21): the unit vector of `text` on the
    purpose's model. Normalised again here, so a dot product of two is their cosine whatever answered.
    The text's hash names the job on HMC's meter, so the same text twice is one item.
    Raises Off, TooLong or Unavailable."""
    if value.get("backend") not in settings.CHOICES["embed.text"]:
        raise Unavailable(f"backend {value.get('backend')!r} is not offered here")
    gate = gateway()
    if gate is None:
        raise Unavailable("HMC's AI gateway is not reachable: no HMC address or app key in the environment")
    try:
        got = gate.embed("embed.text", [text], job="embed:" + hashlib.sha256(text.encode()).hexdigest()[:32])
    except hmai.NoModel as e:
        raise Off(str(e)) from None
    except hmai.TooLong as e:
        raise TooLong(f"{label(value)}: {e}") from None
    except hmai.Busy as e:
        raise Busy(str(e)) from None
    except hmai.Error as e:
        raise Unavailable(f"{label(value)} did not answer: {e}") from None
    try:
        return unit(got["vectors"][0], got.get("model") or label(value))
    except (KeyError, IndexError, TypeError) as e:
        raise Unavailable(f"{label(value)} answered something that is not an embedding") from e


def unit(vec, who: str = "the model") -> list[float]:
    """`vec` scaled to length 1; Unavailable for anything that is not a finite, nonzero list of numbers."""
    try:
        v = [float(x) for x in vec]
        norm = math.sqrt(sum(x * x for x in v))
    except (TypeError, ValueError, OverflowError) as e:
        raise Unavailable(f"{who} answered something that is not an embedding") from e
    if not v or not math.isfinite(norm) or norm == 0:
        raise Unavailable(f"{who} answered an empty or zero embedding")
    return [x / norm for x in v]


_GATE: list = []   # the gateway client, made on first use from HMNEWS_HMC_URL and HMNEWS_HMC_APP_KEY


def gateway():
    """HMC's AI gateway client; None when the pod's environment does not carry HMC's address and key."""
    if not _GATE:
        try:
            _GATE.append(hmai.from_env("HMNEWS"))
            _GATE[0].patience = 0   # the worker has feeds to read meanwhile, and asks again (worker.py)
        except KeyError:
            _GATE.append(None)
    return _GATE[0]


def generate_json(prompt: str, job: str, check=None) -> tuple[dict, int, str]:
    """One `text.extract` call asking for JSON through the gateway: the parsed object, the
    milliseconds it took and the answering model (`<backend>/<model>`). `job` names the work item
    (at most 128 characters). `check(object)` returns "" to accept or a few words naming what is
    wrong; HMC then tries the next rung of the ladder with the same job. Raises Off when the purpose
    is off, Unavailable when HMC does not answer or refuses, Invalid when no rung gave a usable answer."""
    gate = gateway()
    if gate is None:
        raise Unavailable("HMC's AI gateway is not reachable: no HMC address or app key in the environment")
    parsed: dict = {}

    def usable(r: dict) -> str:
        try:
            got = json.loads(r["output"])
        except (ValueError, KeyError, TypeError):
            return "not JSON"
        if not isinstance(got, dict):
            return "not a JSON object"
        why = check(got) if check else ""
        if not why:
            parsed["got"] = got
        return why

    t0 = time.monotonic()
    try:
        done = gate.climb("text.extract", {"prompt": prompt, "format": "json"}, job, usable)
    except hmai.NoModel:
        raise Off("the purpose is off in HMC") from None
    except hmai.Busy as e:
        raise Busy(str(e)) from None
    except hmai.Refused as e:   # the app key or the purpose declaration is refused: not a thing a retry fixes
        raise Unavailable(f"HMC refused the call: {e}") from None
    except hmai.Error as e:
        raise Unavailable(f"HMC's AI gateway did not answer: {e}") from None
    ms = int((time.monotonic() - t0) * 1000)
    if done["answer"] is None:
        raise Invalid(f"no model gave a usable answer: {done['why']}"[:300])
    return parsed["got"], ms, done["answer"].get("model") or "hmc"


class Off(Unavailable):
    """HMC says the purpose is off: the app does what it does for a purpose set to `none`. An
    Unavailable, so the worker backs off an embedding HMC will not make; a digest catches it first."""


class TooLong(Unavailable):
    """The model refused the input as longer than its context (the gateway's 413)."""


class Invalid(Exception):
    """The model answered, but not what was asked: retried once, then the topic says why."""
