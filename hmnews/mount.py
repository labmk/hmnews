"""What this install is called (hmkit contract/spec.md §2 rule 8, docs/architecture.md, Environment).

HMC serves an app under `/<name>`, and one image may be installed several times, each under its own.
Everything the app names itself by (the contract's `app`, the token's `apps` entry, the HMC app key's
name, hm:// uris, the registry link, a feed's title) is `NAME`, never a literal, so a second install under `/hmnews2`
is its own app. Loggers, metrics, threads and files on disk keep the product's name.
"""
from __future__ import annotations

import os
import re

_PATTERN = re.compile(r"/[a-z][a-z0-9]{1,23}")


def _base() -> str:
    raw = os.environ.get("HMNEWS_BASE_PATH", "").rstrip("/")
    if raw and not _PATTERN.fullmatch(raw):
        raise SystemExit(f"HMNEWS_BASE_PATH must be empty or /<name>, a lowercase letter then up to 23 of a-z0-9, got {raw!r}")
    return raw


BASE = _base()
NAME = BASE.lstrip("/") or "hmnews"
# What a person sees for this install (contract 2.23 `HMNEWS_DISPLAY_NAME`, set by HMC).
DISPLAY = os.environ.get("HMNEWS_DISPLAY_NAME", "").strip() or "HMNews"
# The name in the header, whatever the install is called (hmkit design/maui.md P2).
PRODUCT = "HMNews"
