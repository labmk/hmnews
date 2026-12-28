"""Interface translations: one JSON file per language in `hmnews/i18n/`
(hmkit blocks/i18n.md). `en.json` is the key list; a missing key falls back to
English, so a half-finished translation reads as mixed language, not as blanks.

The language comes from `Accept-Language`, and every page that uses it sends
`Vary: Accept-Language`, or the first visitor's language is cached for everyone.
Bundled only for now: no `/config/i18n` mount until somebody needs a fourth
language without a release.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).parent / "i18n"
FALLBACK = "en"


@lru_cache(maxsize=1)
def tables() -> dict[str, dict[str, str]]:
    out = {}
    for path in sorted(DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        out[path.stem] = {k: v for k, v in data["strings"].items() if v}
    return out


def pick(accept_language: str | None) -> str:
    """The first language in the header we ship, by q-value; English otherwise."""
    langs = tables()
    ranked = []
    for i, part in enumerate((accept_language or "").split(",")):
        tag, _, params = part.strip().partition(";")
        q = 1.0
        if params.strip().startswith("q="):
            try:
                q = float(params.strip()[2:])
            except ValueError:
                q = 0.0
        code = tag.strip().lower().split("-")[0]
        if code and q > 0:
            ranked.append((-q, i, code))
    for _, _, code in sorted(ranked):
        if code in langs:
            return code
    return FALLBACK


def translator(lang: str):
    langs = tables()
    table, base = langs.get(lang, {}), langs[FALLBACK]

    def t(key: str, **kw) -> str:
        s = table.get(key) or base[key]
        return s.format(**kw) if kw else s

    t.lang = lang if lang in langs else FALLBACK
    return t
