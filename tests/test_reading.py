"""A teaser is refused `too_short`, a full page qualifies, a
syndicated copy dedupes into one story with both sources; and the refusals a feed is measured by."""
import re
import time

from conftest import hold
from fake_web import article
from hmnews import feeds, reader, worker


def drain(c):
    f = c.web.fetcher()
    while worker.step(c.conn, f):
        pass


def state(c, url):
    return c.conn.execute("SELECT state, reason, story, id FROM items WHERE url = ?", (url,)).fetchone()


def test_teaser_refused_full_page_qualifies_copy_dedupes(client):
    w = client.web
    w.feed("https://gazette.test/rss", "Gazette", [
        {"title": "Harbour terminal approved", "link": "https://gazette.test/harbour"},
        {"title": "Rail returns", "link": "https://gazette.test/rail?utm_source=rss"},
    ])
    w.feed("https://courier.test/feed", "Courier", [
        {"title": "Nordhaven gets a terminal", "link": "https://courier.test/2026/terminal"},
    ])
    w.put("https://gazette.test/harbour", article("harbour"))
    w.put("https://gazette.test/rail", article("rail", words=40))
    w.put("https://courier.test/2026/terminal", article("harbour"))   # the same text, syndicated
    feeds.add(client.conn, "https://gazette.test/rss", "World")
    feeds.add(client.conn, "https://courier.test/feed", "World")
    drain(client)

    harbour = state(client, "https://gazette.test/harbour")
    assert harbour["state"] == "qualified"
    rail = state(client, "https://gazette.test/rail")   # the tracking parameter is gone from the key
    assert (rail["state"], rail["reason"]) == ("refused", "too_short")
    copy = state(client, "https://courier.test/2026/terminal")
    assert copy["state"] == "qualified" and copy["story"] == harbour["id"]
    g = client.conn.execute("SELECT offered, qualified, last_reason FROM feeds WHERE url LIKE '%gazette%'").fetchone()
    assert tuple(g) == (2, 1, "too_short")


def test_poll_twice_adds_nothing_twice(client):
    w = client.web
    w.feed("https://gazette.test/rss", "Gazette", [{"title": "A", "link": "https://gazette.test/harbour"}])
    w.put("https://gazette.test/harbour", article("harbour"))
    fid = feeds.add(client.conn, "https://gazette.test/rss")
    f = w.fetcher()
    assert feeds.poll(client.conn, f, fid) == 1
    assert feeds.poll(client.conn, f, fid) == 0


def test_refusals(client):
    w = client.web
    now = time.time()
    w.feed("https://mixed.test/rss", "Mixed", [
        {"title": "Wall", "link": "https://mixed.test/wall"},
        {"title": "Ld", "link": "https://mixed.test/ld"},
        {"title": "Old", "link": "https://mixed.test/old", "ts": now - 10 * 86400},
        {"title": "Pdf", "link": "https://mixed.test/doc.pdf"},
        {"title": "Lan", "link": "http://printer.lan/status"},
        {"title": "Hop", "link": "https://mixed.test/hop"},
        {"title": "Same", "link": "https://mixed.test/same", "summary": re.sub(r"<[^>]+>", " ", SAME)},
    ])
    w.put("https://mixed.test/wall", article("rail", words=120, extra="<p>Subscribe to continue reading.</p>"))
    w.put("https://mixed.test/ld", article("orchard", head='<script type="application/ld+json">'
                                                           '{"isAccessibleForFree": false}</script>'))
    w.put("https://mixed.test/old", article("rail"))
    w.put("https://mixed.test/doc.pdf", "%PDF-1.7", "application/pdf")
    w.put("https://mixed.test/hop", "http://router.lan/", status=302)   # a redirect into the LAN
    w.put("https://mixed.test/same", SAME)   # the feed's summary is the whole text again
    feeds.add(client.conn, "https://mixed.test/rss")
    drain(client)
    got = {r["url"].rsplit("/", 1)[-1]: r["reason"] for r in client.conn.execute("SELECT url, reason FROM items")}
    assert got == {"wall": "paywall", "ld": "paywall", "old": "too_old", "doc.pdf": "not_html",
                   "status": "blocked", "hop": "blocked", "same": "summary_only"}
    assert not [h for h in w.hits if ".lan" in h]   # the LAN was never asked


SAME = article("orchard", words=200)


def test_robots_txt_is_honoured(client):
    w = client.web
    w.put("https://shy.test/robots.txt", "User-agent: *\nDisallow: /news/\n", "text/plain")
    w.feed("https://shy.test/rss", "Shy", [{"title": "x", "link": "https://shy.test/news/1"}])
    w.put("https://shy.test/news/1", article("rail"))
    feeds.add(client.conn, "https://shy.test/rss")
    drain(client)
    assert client.conn.execute("SELECT reason FROM items").fetchone()[0] == "robots"
    assert "https://shy.test/news/1" not in w.hits


def test_min_words_comes_from_hmc(client):
    hold({"min_words": 2000})
    w = client.web
    w.feed("https://g.test/rss", "G", [{"title": "x", "link": "https://g.test/a"}])
    w.put("https://g.test/a", article("harbour", words=400))
    feeds.add(client.conn, "https://g.test/rss")
    drain(client)
    assert client.conn.execute("SELECT reason FROM items").fetchone()[0] == "too_short"


def test_a_failing_feed_backs_off_and_recovers(client):
    w = client.web
    fid = feeds.add(client.conn, "https://down.test/rss")
    f = w.fetcher()
    now = int(time.time())
    feeds.poll(client.conn, f, fid, now)
    row = client.conn.execute("SELECT failures, next_at, status FROM feeds").fetchone()
    assert row["failures"] == 1 and row["next_at"] == now + 2 * 30 * 60 and "404" in row["status"]
    w.feed("https://down.test/rss", "Down", [])
    feeds.poll(client.conn, f, fid, now)
    assert client.conn.execute("SELECT failures FROM feeds").fetchone()[0] == 0


def test_old_text_is_dropped(client):
    w = client.web
    w.feed("https://g.test/rss", "G", [{"title": "x", "link": "https://g.test/a"}])
    w.put("https://g.test/a", article("harbour"))
    feeds.add(client.conn, "https://g.test/rss")
    drain(client)
    assert reader.drop_old_text(client.conn, int(time.time()) + 31 * 86400) == 1
    row = client.conn.execute("SELECT text, state, url FROM items").fetchone()
    assert row["text"] is None and row["state"] == "qualified"


def test_simhash_near_copies():
    """A copy with one word changed is the same story; another story is far."""
    a = re.sub(r"<[^>]+>", " ", article("harbour", words=600))
    b = a.replace("day 10:", "day 11:")
    assert reader.distance(reader.simhash(a), reader.simhash(b)) <= reader.SIMHASH_MAX
    other = re.sub(r"<[^>]+>", " ", article("rail", words=600))
    assert reader.distance(reader.simhash(a), reader.simhash(other)) > 10
