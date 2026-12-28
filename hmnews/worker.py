"""The worker: poll, read, qualify, drop old text (docs/architecture.md, Processing pipeline). A container of
its own (hm-deploy.json `sidecars`), so a hung site never stalls a page:

    python -m hmnews.worker            run
    python -m hmnews.worker --alive    the probe: exit 0 when the loop beat within ALIVE seconds

One step at a time, in one thread: a due feed first (polling is cheap and feeds new work), then
one waiting item, then one story to embed and place in a topic (hmnews/topics.py), then one
topic's digest (hmnews/digest.py), and heat worked out again where it is due. A model that does not answer is left alone for EMBED_BACKOFF
seconds, and one whose machine is busy for BUSY_BACKOFF, so reading goes on meanwhile. The loop writes its heartbeat to /data/worker.alive after every step.
"""
from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

from . import db, digest, feeds, models, reader, rules, runtime, topics
from .fetch import Fetcher

log = logging.getLogger("hmnews.worker")
IDLE = 5.0
ALIVE = 300
EMBED_BACKOFF = 300.0
BUSY_BACKOFF = 30.0   # HMC keeps a waiting job's place for two minutes
_embed_after = 0.0
_digest_after = 0.0
PRUNE_EVERY = 3600


def user_agent() -> str:
    v = (Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()
    return f"HMNews/{v} (household news reader; reads each article once)"


def step(conn, fetcher: Fetcher, now: int | None = None) -> bool:
    """One unit of work; False when there was none."""
    fid = feeds.due(conn, now)
    if fid is not None:
        n = feeds.poll(conn, fetcher, fid, now)
        log.info("feed %s: %s new", fid, n)
        return True
    item = reader.next_waiting(conn, now)
    if item is not None:
        state = reader.read(conn, fetcher, item, now)
        log.info("item %s: %s", item["id"], state)
        return True
    topics.refresh_due(conn, now)
    rules.alerts_step(conn, now)
    return embed_step(conn, now) or digest_step(conn, now)


def embed_step(conn, now: int | None = None, embed=models.embed) -> bool:
    global _embed_after
    if time.monotonic() < _embed_after:
        return False
    try:
        return topics.embed_one(conn, now, embed) or rules.embed_one(conn, embed)
    except models.Busy:
        _embed_after = time.monotonic() + BUSY_BACKOFF
        return False
    except models.Unavailable as e:
        log.warning("embed.text: %s", e)
        _embed_after = time.monotonic() + EMBED_BACKOFF
        return False


def digest_step(conn, now: int | None = None, generate=models.generate_json) -> bool:
    global _digest_after
    if time.monotonic() < _digest_after:
        return False
    try:
        return digest.write_one(conn, now, generate)
    except models.Busy:
        _digest_after = time.monotonic() + BUSY_BACKOFF
        return False
    except models.Unavailable as e:
        log.warning("text.extract: %s", e)
        _digest_after = time.monotonic() + EMBED_BACKOFF
        return False


def run(data_dir: Path) -> None:
    conn = db.connect(data_dir / "hmnews.db")
    runtime.start()
    reader.release_stale(conn)
    fetcher = Fetcher(user_agent())
    beat, pruned = data_dir / "worker.alive", 0.0
    while True:
        try:
            busy = step(conn, fetcher)
            if time.time() - pruned > PRUNE_EVERY:
                reader.drop_old_text(conn)
                topics.prune_heat(conn)
                pruned = time.time()
        except Exception:   # one bad step must not end the loop; the next one runs
            log.exception("step failed")
            busy = False
        beat.touch()
        if not busy:
            time.sleep(IDLE)


def alive(data_dir: Path) -> bool:
    try:
        return time.time() - (data_dir / "worker.alive").stat().st_mtime < ALIVE
    except OSError:
        return False


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    data_dir = Path(os.environ.get("HMNEWS_DATA", "/data"))
    if "--alive" in argv:
        return 0 if alive(data_dir) else 1
    run(data_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

