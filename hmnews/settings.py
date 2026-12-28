"""Instance settings: what the document declares and how the app reads HMC's copy (hmkit
contract/spec.md §1 `settings`, §4 App state, §10).

HMC stores the values and edits them on its Settings page; the app only reads them
(hmnews/runtime.py). A reader never trusts the copy to be present or well formed: until the first
copy arrives, and for a value out of its bounds (HMC checks types only), it answers the declared
default, so the pages and the worker work from the first request.

Feeds, weights and sections are data, not settings: they live in the app's database and its backup.
"""
from __future__ import annotations

from typing import Any

from . import runtime

# key -> (default, low, high, label, help). Ints only: the settings schema has no float, so the
# thresholds of later phases are percentages.
INTS = {
    "poll_minutes": (30, 5, 1440, "Poll every (minutes)", "How often each feed is asked for new items."),
    "min_words": (150, 30, 2000, "Shortest article (words)",
                  "An article whose own text is shorter does not qualify: a teaser is not news read."),
    "max_age_days": (3, 1, 30, "Oldest article (days)",
                     "Older items a feed sends again are refused, so an archive never floods Now."),
    "keep_text_days": (30, 1, 365, "Keep article text (days)",
                       "The text is dropped after this; the link and the row stay."),
    "dash_per_section": (3, 1, 10, "Dashboard items per section",
                         "How many stories each section gives the LAN dashboard feed."),
    "join_threshold": (80, 50, 99, "Topic join (cosine, %)",
                       "How close an article must be to a topic's centre to join it, in percent."),
    "burn_heat": (4, 1, 50, "Burning heat", "The heat at which a topic with three or more sources burns."),
    "about_min": (55, 30, 95, "Rule subject match (cosine, %)",
                  "How close a topic must be to a rule's subject sentence to match it, in percent."),
}
# purpose -> (key, label).
PURPOSES = {
    "embed.text": ("ai_embed", "Grouping articles into topics"),
    "text.extract": ("ai_extract", "Writing one digest per topic"),
}
# purpose -> the backends it takes. Digests take any model HMC gives. Grouping stays on the house's
# own: it reads every article, and another model's vectors compare with none already kept.
CHOICES = {"embed.text": ["ollama"], "text.extract": ["ollama", "openai", "anthropic", "gemini"]}
OFF = {"backend": "none"}
STRINGS = {
    "timezone": ("UTC", "Time zone", "The zone times are shown in, as an IANA name such as Europe/Berlin."),
    "digest_language": ("en", "Digest language",
                        "The language digests are written in, as a two-letter code; sources in any language feed them."),
    "dash_sections": ("", "Dashboard sections",
                      "Feed sections the LAN dashboard feed carries, in order, comma separated "
                      "(for example: Investor, World, Germany). Empty: every section, by name."),
}

# The kinds a digest names (hmnews/digest.py) and the apps each is suggested to (contract 2.4 `kinds`).
# Shown, never routed: a suggestion becomes a rule only when an admin links it on Rules. Release has
# no app: HMC is no `ingest` target. Kinds are stored and compared in English; pages translate them.
KINDS = ("release", "event", "regulation", "deal", "other")
SUGGEST = {"release": [], "event": ["hmbi"], "regulation": ["hmfin"], "deal": ["hmtrip"], "other": []}
SUGGEST_APPS = ("hmbi", "hmfin", "hmtrip")

GROUPS = {"timezone": "look", "digest_language": "ai"}
REFS = {"timezone": "hm/timezone", "digest_language": "hm/language"}


def items() -> list[dict]:
    """The `settings` array of the document: hm-settings/1 items."""
    out = [{"key": k, "layer": "instance", "type": "int", "default": d, "label": label, "help": help,
            "group": "dashboard" if k.startswith("dash_") else "topics" if k in ("join_threshold", "burn_heat", "about_min") else "reading"}
           for k, (d, _lo, _hi, label, help) in INTS.items()]
    out += [{"key": k, "layer": "instance", "type": "string", "default": d, "label": label, "help": help,
              "group": GROUPS.get(k, "dashboard"), **({"ref": REFS[k]} if k in REFS else {})}
            for k, (d, label, help) in STRINGS.items()]
    out += [{"key": k, "layer": "instance", "type": "purpose", "ref": f"ai/{p}", "choices": CHOICES[p],
             "default": OFF, "label": label, "group": "ai"} for p, (k, label) in PURPOSES.items()]
    return out


def _purpose_ok(v: Any, choices: list[str]) -> bool:
    if not isinstance(v, dict) or set(v) - {"backend", "model", "endpoint"}:
        return False
    if v.get("backend") == "none":
        return v.get("model") is None
    return (v.get("backend") in choices and isinstance(v.get("model"), str) and bool(v["model"])
            and (v.get("endpoint") is None or isinstance(v["endpoint"], str)))


def purpose(name: str) -> dict:
    """The purpose's `{backend, model, endpoint}`, OFF unless HMC holds one it takes."""
    v = runtime.value(PURPOSES[name][0])
    return v if _purpose_ok(v, CHOICES[name]) else OFF


def value(key: str) -> Any:
    """HMC's value for a declared key, or its default when HMC holds none or one out of bounds."""
    v = runtime.value(key)
    if key in INTS:
        d, lo, hi = INTS[key][:3]
        return v if type(v) is int and lo <= v <= hi else d
    d = STRINGS[key][0]
    return v if isinstance(v, str) else d


def sections() -> list[str]:
    """`dash_sections` as a list, blanks dropped."""
    return [s.strip() for s in value("dash_sections").split(",") if s.strip()]


def zone():
    """The household's zone (hm/timezone); UTC for a name this system does not know."""
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo(value("timezone") or "UTC")
    except Exception:
        return ZoneInfo("UTC")
