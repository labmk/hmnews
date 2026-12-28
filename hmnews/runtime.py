"""Instance settings, pulled from HMC (hmkit contract/spec.md §4 App state).

HMC is the one store: the document declares `settings` (hmnews/settings.py), HMC's Settings page
edits them, and this module holds the copy `hmnews/hmstate.py` keeps current by a long poll.
Nothing here writes a value and nothing reaches the database. Every reader reads the copy at each
use, so the next poll or the next page already has a new value. The web process and the worker
each hold their own copy (`start`).

`on_first(fn)` registers `fn()`, called once when the first copy arrives. The app serves before
it (hmkit 6.16.2: HMC reads the document from the running app, so waiting for HMC first was a
deadlock, hmtrip 2.42.0).
"""
from __future__ import annotations

import os
from typing import Any

from . import hmstate, mount

STATE = None
_first: list = []


class _Pulled(hmstate.AppState):
    def refresh(self, wait=0):
        first = self.version is None
        changed = super().refresh(wait)
        if changed and first:
            print(f"[settings] first copy from HMC, {len(self.settings)} key(s)", flush=True)
            for fn in _first:
                try:
                    fn()
                except Exception as e:      # a reaction failing must not stop the poll
                    print(f"[settings] hook failed: {type(e).__name__}", flush=True)
        return changed


class Fixed:
    """A copy that never changes: the tests' stand-in for HMC (`use`)."""
    def __init__(self, values: dict, people: list | None = None):
        self.settings, self.people, self.version = dict(values), list(people or []), "fixed"

    def stop(self):
        pass


def use(values: dict | None = None, people: list | None = None) -> None:
    """Tests only: hold `values` as HMC's copy."""
    global STATE
    STATE = Fixed(values or {}, people)


def reset() -> None:
    """Tests only: forget the copy, the hook and any poll thread."""
    global STATE
    if STATE is not None:
        STATE.stop()
    STATE = None
    _first.clear()


def start(url: str | None = None) -> None:
    """The first copy and then the long poll, on a thread (hmstate.AppState.start): returns at
    once, every value at its default until the copy. Call it after the hook is registered. `url` is
    HMC's origin when HMNEWS_HMC_URL is not set (the audience is that origin, spec.md §3).
    Without it and HMNEWS_HMC_APP_KEY HMNews refuses to start: it runs only under HMC.
    A second process that reads a setting calls this for its own copy."""
    global STATE
    if STATE is not None:
        return
    STATE = _Pulled(os.environ.get("HMNEWS_HMC_URL") or url, os.environ.get("HMNEWS_HMC_APP_KEY"),
                    mount.NAME)
    STATE.start()


def stop() -> None:
    if STATE is not None:
        STATE.stop()


def on_first(fn) -> None:
    _first.append(fn)


def value(key: str) -> Any:
    """The typed value HMC holds (its default when nothing is set), None when unset."""
    return STATE.settings.get(key) if STATE is not None else None


def copied() -> bool:
    """True once the first copy from HMC is held."""
    return STATE is not None and STATE.version is not None
