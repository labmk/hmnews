"""One tap opens the article and reads the topic; a search finds what the lists show; the same for a phone and HMC."""
import re

import pytest
import test_rules
from conftest import auth, hold
from test_sync import moved, thread, tid, walk
from test_topics import LOCAL, NOW, build, by_title

from hmnews import search

A = auth("anna")


@pytest.fixture
def built(client):
    hold(LOCAL)
    build(client)
    return client


def found(client, q, path="search", h=A, **params) -> set[str]:
    r = client.get(f"/{path}", params={"q": q, **params}, headers=h)
    assert r.status_code == 200, r.text
    return {w for w in ("Harbour", "Rail", "Orchard") if f"{w} report" in r.text}


def test_a_headline_opens_its_article_and_reads_the_topic(built):
    t = tid(built, "Harbour")
    page = built.get("/", headers=A).text
    assert f'/topics/{t}/open" rel="noopener noreferrer">' in page and f'class="topic-link" href="/topics/{t}">4 sources</a>' in page
    r = built.get(f"/topics/{t}/open", headers=A, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "https://d.test/harbour" and r.headers["cache-control"] == "no-store"
    assert built.get("/", headers=A).text.count('class="chip">new</span>') == 2
    assert built.get("/", headers=auth("ben")).text.count('class="chip">new</span>') == 3


def test_it_leads_only_to_a_web_address_of_that_topic(built):
    t, other = tid(built, "Harbour"), tid(built, "Rail")
    ids = {u: i for i, u in built.conn.execute("SELECT id, url FROM items")}
    def to(topic, article):
        return built.get(f"/topics/{topic}/open", params={"article": article}, headers=A, follow_redirects=False).headers["location"]
    assert to(t, ids["https://c.test/harbour"]) == "https://c.test/harbour"
    assert to(t, ids["https://a.test/rail"]) == "https://d.test/harbour"   # another topic's article
    built.conn.execute("UPDATE items SET url = 'javascript:alert(1)//' || id WHERE url LIKE '%rail'")
    assert to(other, ids["https://a.test/rail"]) == f"/topics/{other}"
    assert built.get("/topics/999/open", headers=A).status_code == 404
    assert built.get(f"/topics/{t}/open", follow_redirects=False).status_code == 401


def test_a_thread_opens_the_article_it_names(built):
    th = thread(built, feed=str(
        built.conn.execute("SELECT id FROM feeds WHERE url = 'https://c.test/rss'").fetchone()[0]))
    page = built.get(f"/threads/{th}", headers=A).text
    path = re.search(r'href="(/topics/\d+/open\?article=\d+)"[^>]*>Harbour report from c<', page)[1]
    assert built.get(path, headers=A, follow_redirects=False).headers["location"] == "https://c.test/harbour"


def test_every_word_must_be_found_in_what_the_lists_show(built):
    assert found(built, "harbour") == {"Harbour"}
    assert all('role="search"' in built.get(p, headers=A).text for p in ("/", "/follow")) and 'role="search"' not in built.get("/rules/new", headers=A).text
    assert found(built, "HÁRB from") == {"Harbour"}           # folded, and inside a longer word
    assert found(built, "harbour rail") == set()
    assert found(built, "ai") == set() and found(built, "rai") == {"Rail"}   # two letters are a whole word or nothing
    built.conn.execute("UPDATE items SET title = 'Quay opens' WHERE url = 'https://d.test/harbour'")
    assert found(built, "quay") == {"Harbour"}                # by one article's title alone
    built.conn.execute("UPDATE topics SET digest = ? WHERE title LIKE 'Orchard%'",
                       ('{"headline": "Orchard report", "summary": "Apples freeze.", "facts": [], "where": null, "who": []}',))
    assert found(built, "apples") == {"Orchard"}
    assert "Nothing found for" in built.get("/search?q=%3Cb%3E", headers=A).text
    assert "&lt;b&gt;" in built.get("/search?q=%3Cb%3E", headers=A).text


def test_muting_and_threads_bound_a_search(built):
    th = thread(built, words_none="harbour")
    assert found(built, "report") == {"Harbour", "Rail", "Orchard"}
    assert found(built, "report", thread=th) == {"Rail", "Orchard"} == found(built, "report", "api/hm/topics", thread=th)
    assert built.get("/search?q=x&thread=99", headers=A).status_code == 404
    page = built.get(f"/search?q=report&thread={th}", headers=A).text
    assert f'href="/search?q=report&amp;tab={th}"' in page and f'href="/threads/{th}" aria-label="Close search"' in page
    test_rules.add(built, "anna", words_any="rail", do_mute="1")
    assert found(built, "report") == {"Harbour", "Orchard"} and "Rail" in found(built, "report", h=auth("ben"))


def test_more_keeps_the_question(built, monkeypatch):
    from hmnews import news
    monkeypatch.setattr(news.topic_page, "__defaults__", (None, 1, frozenset(), None, False))
    for age, name in enumerate(("Orchard", "Rail", "Harbour")):
        built.conn.execute("UPDATE topics SET last_join_at = ? WHERE title LIKE ?", (NOW - age, name + "%"))
    seen, path = [], "/search?q=report+from"
    while path:
        page = built.get(path, headers=A).text
        seen.append(re.search(r"(\w+) report", page)[1])
        more = re.search(r'href="(/search\?q=report\+from&amp;after=[^"]+)"', page)
        path = more and more[1].replace("&amp;", "&")
    assert seen == ["Orchard", "Rail", "Harbour"]


def test_without_a_model_it_finds_stories(client):
    build(client)
    assert found(client, "rail") == {"Rail"} and found(client, "report from a") == {"Harbour", "Rail", "Orchard"}


def test_a_phone_marks_a_topic_read(built):
    t = tid(built, "Harbour")
    topic = next(v for v in built.get("/api/hm/views", headers=A).json()["entities"] if v["kind"] == "topic")
    assert topic["list"]["search"] is True and {"key": "read", "type": "bool"}.items() <= next(
        f for f in topic["fields"] if f["key"] == "read").items()
    act = topic["actions"][0]
    assert (act["id"], act["method"], act["path"]) == ("read", "POST", "api/hm/items/topic/{id}")
    at, changes = walk(built)
    was = moved(changes)[f"topic/{t}"]
    tag = f'"{was["rev"]}"'
    assert was["item"]["read"] is False
    path = f"/api/hm/items/topic/{t}"
    r = built.post(path, headers={**A, "If-Match": tag})
    assert r.status_code == 200 and r.json()["read"] is True and r.headers["etag"] != tag
    assert built.post(path, headers={**A, "If-Match": tag}).status_code == 412
    at, changes = walk(built, at)
    assert {u: c["item"]["read"] for u, c in moved(changes).items()} == {f"topic/{t}": True}
    built.post(path, headers=A)
    assert walk(built, at)[1] == [], "a second one moves nothing"
    assert built.get(f"/api/hm/topics/{t}", headers=auth("ben")).json()["read"] is False
    built.conn.execute("UPDATE topics SET n = n + 1 WHERE id = ?", (t,))   # another article joined
    assert moved(walk(built, at)[1])[f"topic/{t}"]["item"]["read"] is False
    assert built.post("/api/hm/items/topic/999", headers=A).status_code == 404


def test_topics_read_before_the_field_existed_reach_a_phone(built, tmp_path):
    from hmnews import carried, db
    t = tid(built, "Rail")
    built.post(f"/api/hm/items/topic/{t}", headers=A)
    at, _ = walk(built)
    built.conn.execute("DELETE FROM migrations WHERE n = 10")
    db.migrate(built.conn)
    carried.install(built.conn)
    assert set(moved(walk(built, at)[1])) == {f"topic/{t}"} and walk(built, at, sub="ben")[1] == []


def test_hmcs_search_and_the_page_of_a_hit(built):
    doc = built.get("/.well-known/hm-app.json").json()
    assert (doc["search"], doc["resolve"]) == ("api/hm/search", "api/hm/resolve")
    body = built.get("/api/hm/search", params={"q": "harbour"}, headers=A).json()
    t = tid(built, "Harbour")
    uri = f"hm://hmnews/topic/{t}"
    assert body["partial"] is False and [r["from"] for r in body["rows"]] == [
        {"app": "hmnews", "uri": uri, "label": by_title(built)["Harbour"]["title"]}]
    assert len(built.get("/api/hm/search?q=report&limit=2", headers=A).json()["rows"]) == 2
    assert built.get("/api/hm/search?q=%20", headers=A).status_code == 400
    assert built.get("/api/hm/search?q=x").status_code == 401
    def resolve(u, h=A):
        return built.get("/api/hm/resolve", params={"uri": u}, headers=h)
    assert resolve(uri).json() == {"uri": uri, "label": body["rows"][0]["from"]["label"], "url": f"topics/{t}", "kind": "topic"}
    a = built.conn.execute("SELECT id FROM items WHERE url = 'https://b.test/harbour'").fetchone()[0]
    assert resolve(f"hm://hmnews/article/{a}").json()["url"] == f"topics/{t}/open?article={a}"
    assert resolve("hm://hmnews/topic/999").status_code == 404
    assert resolve("hm://hmnews/feed/1").status_code == resolve("hm://hmnews/topic/x").status_code == 404
    assert resolve("hm://hmtrip/trip/1").status_code == resolve("harbour").status_code == 400
    built.conn.execute("INSERT INTO carried VALUES (7, ?, 1, 'news', '', '', 0)", (t,))
    assert resolve("hm://hmnews/digest/7").json()["url"] == f"topics/{t}" and resolve("hm://hmnews/digest/8").status_code == 404
    th = thread(built)
    assert resolve(f"hm://hmnews/thread/{th}").json()["url"] == f"threads/{th}"
    assert resolve(f"hm://hmnews/thread/{th}", auth("ben")).status_code == 404


def test_a_question_is_one_bounded_line():
    assert search.asked("  a\n b ") == "a b" and search.asked(None) == "" and len(search.asked("x" * 999)) == search.LONGEST
