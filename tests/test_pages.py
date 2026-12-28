"""Now, Feeds and OPML, through the pages a person uses (journeys 1, 2 and 7)."""
import re

import pytest
from conftest import auth, hold
from fake_web import article
from test_sync import tid
from test_topics import LOCAL, build

from hmnews import worker

BOSS = auth("boss")


def drain(c):
    f = c.web.fetcher()
    while worker.step(c.conn, f):
        pass


def test_add_a_site_finds_its_feed_and_now_shows_what_was_read(client):
    w = client.web
    w.put("https://gazette.test/", '<html><head><link rel="alternate" type="application/rss+xml" '
                                   'href="/rss.xml"></head><body>Front page</body></html>')
    w.feed("https://gazette.test/rss.xml", "Gazette", [
        {"title": "Harbour terminal approved", "link": "https://gazette.test/harbour"},
        {"title": "Rail teaser", "link": "https://gazette.test/rail"}])
    w.put("https://gazette.test/harbour", article("harbour"))
    w.put("https://gazette.test/rail", article("rail", words=30))
    r = client.post("/feeds", headers=BOSS, data={"url": "https://gazette.test/", "section": "World"})
    assert r.status_code == 200 and "Feed added" in r.text
    assert "Gazette" in r.text and "waiting for its first fetch" in r.text
    drain(client)
    page = client.get("/follow", headers=BOSS).text
    assert "1 of 2 read in full" in page and client.get("/feeds", headers=BOSS).url.path == "/follow"
    page = client.get("/feeds/1", headers=BOSS).text
    assert re.search(r"<dd>2</dd>.*<dd>1</dd>.*<dd>too short, a teaser</dd>", page)
    now = client.get("/", headers=auth("anna")).text
    assert "Harbour terminal approved" in now and "Rail teaser" not in now and "1 source" in now
    assert 'href="/feeds"' not in now   # Feeds is an admin's action


def test_adding_what_is_not_a_feed_says_why(client):
    client.web.put("https://plain.test/", "<html><body>No feed here</body></html>")
    r = client.post("/feeds", headers=BOSS, data={"url": "https://plain.test/"})
    assert "neither a feed nor a page that links to one" in r.text
    r = client.post("/feeds", headers=BOSS, data={"url": "http://nas.lan/rss"})
    assert "not a public address" in r.text
    assert client.conn.execute("SELECT count(*) FROM feeds").fetchone()[0] == 0


def test_opml_round_trip_keeps_sections(client):
    opml = ('<?xml version="1.0"?><opml version="2.0"><head/><body>'
            '<outline text="World"><outline type="rss" text="Gazette" xmlUrl="https://gazette.test/rss"/>'
            '<outline type="rss" text="Courier" xmlUrl="https://courier.test/feed"/></outline>'
            '<outline type="rss" text="Loose" xmlUrl="https://loose.test/rss" category="Germany"/>'
            '<outline type="rss" text="Again" xmlUrl="https://gazette.test/rss"/></body></opml>')
    r = client.post("/feeds/import", headers=BOSS, files={"opml": ("feeds.opml", opml, "text/x-opml")})
    assert "3 feeds added, 1 already on the list" in r.text
    out = client.get("/feeds.opml", headers=BOSS)
    assert out.headers["content-type"].startswith("text/x-opml")
    assert out.text.count("xmlUrl=") == 3 and '<outline text="World">' in out.text
    rows = dict(client.conn.execute("SELECT url, section FROM feeds").fetchall())
    assert rows["https://loose.test/rss"] == "Germany" and rows["https://courier.test/feed"] == "World"


def test_edit_and_remove_a_feed(client):
    client.web.feed("https://g.test/rss", "G", [])
    client.post("/feeds", headers=BOSS, data={"url": "https://g.test/rss"})
    fid = client.conn.execute("SELECT id FROM feeds").fetchone()[0]
    r = client.post(f"/feeds/{fid}", headers=BOSS, data={"section": "Investor", "weight": "2.5"})
    assert r.status_code == 200
    assert tuple(client.conn.execute("SELECT section, weight FROM feeds").fetchone()) == ("Investor", 2.5)
    assert "Remove G?" in client.get(f"/feeds/{fid}/remove", headers=BOSS).text
    client.post(f"/feeds/{fid}/remove", headers=BOSS)
    assert client.conn.execute("SELECT count(*) FROM feeds").fetchone()[0] == 0


def test_about_and_the_mounted_frame(mounted):
    r = mounted.get("/hmnews/about", headers=auth("anna"))
    assert r.status_code == 200 and 'href="/hmnews/static/app.css"' in r.text
    assert r.headers["content-security-policy"].startswith("default-src 'self'")


@pytest.fixture
def built(client):
    hold(LOCAL)
    build(client)
    return client


def test_both_sections_have_the_same_header_and_a_page_below_has_back(built):
    a = auth("anna")
    for path, on in (("/", "News"), ("/follow", "Follow")):
        page = built.get(path, headers=a).text
        assert "<h1>HMNews</h1>" in page and f'aria-current="page">{on}</a>' in page and page.count("<h1") == 1, path
    for path in ("/rules/new", "/threads/new", "/dashboard", "/about", "/muted", "/rules/routes", f"/topics/{tid(built, 'Rail')}"):
        page = built.get(path, headers=a).text
        assert 'class="b back"' in page and 'class="pill"' not in page and page.count("<h1") == 1, path


def test_follow_lists_everything_and_feeds_only_for_an_admin(built):
    built.post("/rules", headers=auth("anna"), data={"name": "Ports", "words_any": "harbour", "do_mute": "1"})
    built.post("/threads", headers=auth("anna"), data={"name": "Rails", "words_any": "rail", "days": "7"})
    page = built.get("/follow", headers=auth("anna")).text
    assert "Ports" in page and "Rails" in page and "1 threads, 1 rules" in page and 'id="feeds"' not in page and "feeds/new" not in page
    assert 'id="feeds"' in built.get("/follow", headers=BOSS).text
    for path in ("/feeds/new", "/feeds/opml", "/feeds/1"):
        assert built.get(path, headers=auth("anna")).status_code == 403


def test_a_topic_is_followed_or_muted_from_a_filled_in_form_that_keeps_nothing(built):
    t = tid(built, "Harbour")
    page = built.get(f"/topics/{t}", headers=auth("anna")).text
    assert f"/threads/new?topic={t}" in page and f"/rules/new?topic={t}" in page
    mute = built.get(f"/rules/new?topic={t}", headers=auth("anna")).text
    assert "Mute: Harbour report" in mute and re.search(r'name="do_mute" value="1" checked', mute) and 'name="do_feed" value="1">' in mute
    assert "Harbour report" in re.search(r'<textarea id="about".*?</textarea>', mute)[0]
    follow = built.get(f"/threads/new?topic={t}", headers=auth("anna")).text
    assert "Harbour" in re.search(r'<textarea id="words_any".*?</textarea>', follow)[0] and "Matches now" in follow
    assert built.conn.execute("SELECT (SELECT count(*) FROM rules) + (SELECT count(*) FROM threads)").fetchone()[0] == 0
    assert built.get("/rules/new?topic=999", headers=auth("anna")).status_code == 404


def test_order_and_unread_only_are_remembered_and_muted_topics_are_found(built):
    a = auth("anna")
    built.conn.execute("UPDATE topics SET heat = CASE WHEN title LIKE 'Harbour%' THEN 9 ELSE 1 END")
    assert "Burning now" in built.get("/?order=hot", headers=a).text
    assert "Burning now" not in built.get("/?order=new", headers=a).text
    assert "Burning now" not in built.get("/?tab=now", headers=a).text   # the choice stays
    built.get(f"/topics/{tid(built, 'Rail')}/open", headers=a, follow_redirects=False)
    page = built.get("/?unread=1", headers=a).text
    assert "Rail report" not in page and "Orchard report" in page and '<i class="dot">' in page
    assert "Rail report" in built.get("/?unread=0", headers=a).text
    built.post("/rules", headers=a, data={"name": "m", "words_any": "orchard", "do_mute": "1"})
    built.get("/?tab=now", headers=a)
    muted = built.get("/muted", headers=a).text
    assert "Orchard report" in muted and "Rail report" not in muted
