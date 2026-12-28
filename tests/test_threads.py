"""News threads (hmnews/threads.py): which article matches, one line per topic at its newest match, tabs with
what is new, the bare address opening the last tab, who sees and keeps a thread, and the thread's feed,
native list and widget card. The three invented stories are test_topics.build's."""
import re
import xml.etree.ElementTree as ET

import pytest
from hmcontract import filter_errors, views_errors, widgets_errors

import test_rules
from conftest import auth, hold
from hmnews import threads
from test_topics import LOCAL, NOW, build

A, B, BOSS = auth("anna"), auth("ben"), auth("boss", "admin")
TH = {"id": 1, "feeds": "", "words_any": "", "words_none": "", "days": 7}


def art(id_, title, summary="", url="https://a.test/x", feed=1, topic=None, age=60):
    return {"id": id_, "title": title, "summary": summary, "url": url, "feed_id": feed, "topic": topic or id_,
            "story": id_, "at": NOW - age, "read_at": NOW - age}


def titles(th, arts):
    return [e["title"] for e in threads.pick({**TH, **th}, arts, NOW)[0]]


@pytest.fixture
def grouped(monkeypatch):
    monkeypatch.setattr("hmnews.news.grouped", lambda: True)


def new(client, h=A, **f):
    r = client.post("/threads", data={"name": "T", "days": "7", **f}, headers=h, follow_redirects=False)
    assert r.status_code == 303, r.text
    return int(re.search(r"/threads/(\d+)", r.headers["location"])[1])


def listed(client, tid, h=A, path="threads/{}"):
    html = client.get("/" + path.format(tid), headers=h).text
    return {w for w in ("Harbour", "Rail", "Orchard") if f"{w} report" in html}


def test_words_are_whole_folded_and_exclusion_wins(grouped):
    arts = [art(1, "New LLM beats the last"), art(2, "Said the mayor"), art(3, "Köln öffnet Hafen"),
            art(4, "Plain title", summary="about an LLM"), art(5, "Plain", url="https://a.test/inland/bahn-100.html"),
            art(6, "Old LLM", age=8 * 86400)]
    assert titles({"words_none": "ai, llm"}, arts) == ["Said the mayor", "Köln öffnet Hafen", "Plain"]
    assert titles({"words_any": "koln, inland"}, arts) == ["Köln öffnet Hafen", "Plain"]
    assert titles({"words_any": "mayor", "words_none": "said"}, arts) == []
    got, out = threads.pick({**TH, "words_any": "beats, mayor", "words_none": "llm"}, arts, NOW)
    assert [(a["id"], a["word"]) for a in out] == [(1, "llm")], "only what the thread would have listed is left out"
    assert titles({"feeds": "2"}, arts) == []


def test_a_topic_is_listed_once_at_its_newest_match(grouped):
    arts = [art(3, "AI and the port", topic=9, age=10), art(2, "Port opens", topic=9, age=20), art(1, "Port planned", topic=9, age=30)]
    assert titles({"words_none": "ai"}, arts) == ["Port opens"]


def test_an_excluded_article_leaves_the_thread_and_stays_in_now(client):
    hold(LOCAL)
    build(client)
    tid = new(client, words_none="harbour")
    assert listed(client, tid) == {"Rail", "Orchard"}
    assert "Harbour report" in client.get("/?tab=now", headers=A).text
    left = client.get(f"/threads/{tid}/left", headers=A).text
    assert "Harbour report from a" in left and '<span class="chip">harbour</span>' in left
    assert f"threads/{tid}/left" in client.get(f"/threads/{tid}", headers=A).text


def test_a_muted_topic_is_in_no_thread(client):
    hold(LOCAL)
    build(client)
    tid = new(client)
    test_rules.add(client, "anna", words_any="rail", do_mute="1")
    assert listed(client, tid) == {"Harbour", "Orchard"}


def test_tabs_count_what_is_new_and_the_last_one_opens(client):
    hold(LOCAL)
    build(client)
    assert 'class="subjects"' not in client.get("/", headers=A).text, "one tab is no strip"
    tid = new(client, name="Port", words_any="harbour")
    now = client.get("/?tab=now", headers=A).text
    assert re.search(rf'threads/{tid}">Port<span class="n">1<', now)
    assert client.get("/", headers=A, follow_redirects=False).status_code == 200, "Now was last"
    client.get(f"/threads/{tid}", headers=A)
    r = client.get("/", headers=A, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith(f"/threads/{tid}")
    assert re.search(rf'threads/{tid}">Port</a>', client.get("/?tab=now", headers=A).text)
    client.get(f"/threads/{tid}", headers=A)
    client.post(f"/threads/{tid}/remove", headers=A)
    assert client.get("/", headers=A, follow_redirects=False).status_code == 200, "a removed thread is not the last tab"


def test_who_sees_and_keeps_a_thread(client):
    mine, house = new(client, name="Mine"), new(client, BOSS, name="House", household="1")
    assert client.get(f"/threads/{mine}", headers=B).status_code == 404
    assert client.get(f"/threads/{house}", headers=B).status_code == 200
    for path in ("edit", "remove"):
        assert client.get(f"/threads/{house}/{path}", headers=B).status_code == 403
    assert client.post(f"/threads/{house}", data={"name": "X", "days": "7"}, headers=B).status_code == 403
    assert client.post(f"/threads/{house}/remove", headers=B).status_code == 403
    assert client.post(f"/threads/{mine}/remove", headers=BOSS).status_code == 404
    forged = new(client, B, name="Forged", household="1")
    assert threads.one(client.conn, forged)["owner"] == "ben"
    client.post(f"/threads/{mine}", data={"name": "Renamed", "days": "3"}, headers=A)
    assert tuple(threads.one(client.conn, mine))[1:3] == ("anna", "Renamed")


def test_a_bad_thread_is_refused(client):
    for f in ({"name": ""}, {"days": "9"}, {"days": "x"}, {"words_any": "x" * 1501}):
        r = client.post("/threads", data={"name": "T", "days": "7", **f}, headers=A, follow_redirects=False)
        assert "error=" in r.headers["location"], f
    assert not threads.of(client.conn, "anna")
    tid = new(client)
    assert client.get(f"/threads/{tid}?after=x", headers=A).status_code == 400


def test_trying_words_keeps_nothing(client):
    hold(LOCAL)
    build(client)
    f = {"name": "", "days": "7", "words_none": "harbour"}
    whole = client.post("/threads/try", data=f, headers=A).text
    assert "Matches now: 2" in whole and "4 left out" in whole and ">harbour</textarea>" in whole
    part = client.post("/threads/try", data=f, headers={**A, "x-hm-part": "tried"}).text
    assert "Matches now: 2" in part and "<form" not in part
    assert client.post("/threads/try", data={"days": "9"}, headers=A).status_code == 400
    assert not threads.of(client.conn, "anna")


def test_the_feed_links_the_matching_article_on_the_lan(client):
    hold(LOCAL)
    build(client)
    tid = new(client, words_any="harbour")
    items = ET.fromstring(client.get(f"/feeds/thread/{tid}.xml").content).findall("channel/item")
    assert [i.findtext("link") for i in items] == ["https://a.test/harbour"]
    assert items[0].findtext("title") == "Harbour report from a"
    assert client.get("/feeds/thread/999.xml").status_code == 404
    assert client.get(f"/feeds/thread/{tid}.xml", headers={"X-Forwarded-For": "8.8.8.8", "CF-Connecting-IP": "8.8.8.8"}).status_code in (403, 404)


def test_the_native_list_filters_by_thread(client):
    hold(LOCAL)
    build(client)
    tid = new(client, name="No port", words_none="harbour")
    assert views_errors(client.get("/api/hm/views", headers=A).json()) == []
    assert client.get("/api/hm/threads", headers=A).json() == {
        "items": [{"id": str(tid), "title": "No port", "unread": 2}], "unread": 3}
    assert client.get("/api/hm/threads").status_code == 401
    got, after = [], None
    while True:
        r = client.get("/api/hm/topics", params={"thread": tid, "limit": 1, **({"after": after} if after else {})}, headers=A).json()
        got += [i["title"].split()[0] for i in r["items"]]
        after = r["next"]
        if not after:
            break
    assert sorted(got) == ["Orchard", "Rail"]
    for bad in ("999", "x"):
        assert client.get(f"/api/hm/topics?thread={bad}", headers=A).status_code == 404
    assert client.get(f"/api/hm/topics?thread={tid}", headers=B).status_code == 404


def test_a_tab_looked_at_on_the_phone_starts_counting_again(client):
    hold(LOCAL)
    build(client)
    tid = new(client, words_any="rail")
    seen = "/api/hm/threads/seen"
    counts = lambda: (lambda b: (b["unread"], b["items"][0]["unread"]))(client.get("/api/hm/threads", headers=A).json())
    assert filter_errors(client.get("/api/hm/threads", headers=A).json()) == [] and counts() == (3, 1) == counts()
    for _ in range(2):   # said twice is said once
        assert client.post(seen, params={"thread": tid}, headers=A).status_code == 204
    assert counts() == (3, 0)
    assert client.post(seen, headers=A).status_code == 204 and counts() == (0, 0)
    for bad, h in (("999", A), ("x", A), (str(tid), B)):
        assert client.post(seen, params={"thread": bad}, headers=h).status_code == 404
    assert client.post(seen).status_code == 401
    assert client.post(seen, headers={**A, "Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_each_thread_with_news_is_a_card(client):
    hold(LOCAL)
    build(client)
    tid = new(client, name="Port", words_any="harbour")
    new(client, name="Empty", words_any="nothing")
    body = client.get("/api/hm/widgets", headers=A).json()
    assert widgets_errors(body) == []
    assert [(c["id"], c["role"]) for c in body["cards"]] == [("headlines", "news"), (f"thread-{tid}", "news")]
    assert body["cards"][1]["title"] == {"en": "Port"} and len(body["cards"][1]["data"]["rows"]) == 1


def test_starters_are_added_once_by_an_admin(client):
    assert client.post("/threads/start", headers=A).status_code == 403
    client.post("/threads/start", headers=BOSS)
    client.post("/threads/start", headers=BOSS)
    assert [t["name"] for t in threads.of(client.conn, "anna")] == ["HN without AI", "Today in Germany", "Markets"]
    hn = client.conn.execute("SELECT id FROM feeds WHERE url = ?", (threads.HACKER_NEWS,)).fetchone()[0]
    assert threads.of(client.conn, "anna")[0]["feeds"] == str(hn)
    for words in (threads.AI, threads.GERMANY, threads.MARKETS):
        assert len(words) <= threads.WORDS
