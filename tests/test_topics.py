"""Three invented stories in nine articles from four feeds form three
topics; heat matches the formula by hand; a single-source topic never burns. And the model rules:
`none` lists stories, a hosted backend counts as none for grouping, a new model dissolves the open topics."""
import time

from conftest import auth, hold
from fake_web import article, embed
from hmnews import feeds, reader, topics

LOCAL = {"ai_embed": {"backend": "ollama", "model": "bge-m3", "endpoint": None}}
NOW = int(time.time())


def build(client, now=NOW):
    """Four feeds; harbour in all four, rail in three, orchard in two: nine articles."""
    w = client.web
    plan = {"a": ["harbour", "rail", "orchard"], "b": ["harbour", "rail"], "c": ["harbour", "rail"],
            "d": ["harbour", "orchard"]}
    for n, (feed, subjects) in enumerate(plan.items()):
        items = []
        for subject in subjects:
            link = f"https://{feed}.test/{subject}"
            items.append({"title": f"{subject.title()} report from {feed}", "link": link,
                          "ts": now - 3600 * (n + 1)})
            w.put(link, article(subject, variant=n + 1))
        w.feed(f"https://{feed}.test/rss", feed.upper(), items)
        fid = feeds.add(client.conn, f"https://{feed}.test/rss", "World")
        if feed == "a":
            client.conn.execute("UPDATE feeds SET weight = 2 WHERE id = ?", (fid,))
    f = w.fetcher()
    while _read(client, f, now):
        pass
    while topics.embed_one(client.conn, now, embed):
        pass


def _read(client, f, now):
    """One poll or one read, as the worker's step does before it embeds."""
    fid = feeds.due(client.conn, now)
    if fid is not None:
        feeds.poll(client.conn, f, fid, now)
        return True
    item = reader.next_waiting(client.conn, now)
    if item is None:
        return False
    reader.read(client.conn, f, item, now)
    return True


def by_title(client):
    return {r["title"].split()[0]: dict(r) for r in client.conn.execute("SELECT * FROM topics")}


def test_nine_articles_four_feeds_three_topics(client):
    hold(LOCAL)
    build(client)
    assert client.conn.execute("SELECT count(*) FROM items WHERE state = 'qualified'").fetchone()[0] == 9
    t = by_title(client)
    assert set(t) == {"Harbour", "Rail", "Orchard"}
    assert (t["Harbour"]["n"], t["Rail"]["n"], t["Orchard"]["n"]) == (4, 3, 2)
    # heat by hand: feed a (weight 2) published 1 h ago, b 2 h, c 3 h, d 4 h; half-life 6 h
    h = lambda hours: 0.5 ** (hours / 6)
    assert abs(t["Harbour"]["heat"] - (2 * h(1) + h(2) + h(3) + h(4))) < 1e-9
    assert abs(t["Orchard"]["heat"] - (2 * h(1) + h(4))) < 1e-9
    assert t["Harbour"]["sources"] == 4 and t["Orchard"]["sources"] == 2


def test_a_single_source_never_burns_however_hot(client):
    hold({**LOCAL, "burn_heat": 1})
    w = client.web
    w.feed("https://solo.test/rss", "Solo", [{"title": f"Bonds {i}", "link": f"https://solo.test/{i}"}
                                             for i in range(3)])
    for i in range(3):
        w.put(f"https://solo.test/{i}", article("bonds", variant=i + 1))
    feeds.add(client.conn, "https://solo.test/rss")
    client.conn.execute("UPDATE feeds SET weight = 3")
    f = w.fetcher()
    while _read(client, f, NOW):
        pass
    while topics.embed_one(client.conn, NOW, embed):
        pass
    tp = client.conn.execute("SELECT * FROM topics").fetchone()
    assert tp["n"] == 3 and tp["heat"] >= 3 and not topics.burns(tp)


def test_burning_needs_three_sources(client):
    hold({**LOCAL, "burn_heat": 3})
    build(client)
    t = by_title(client)
    assert topics.burns(t["Harbour"]) and topics.burns(t["Rail"]) and not topics.burns(t["Orchard"])


def test_without_a_local_model_now_lists_stories(client):
    hold({"ai_embed": {"backend": "openai", "model": "text-embedding-3-small", "endpoint": None}})
    build(client)   # grouping reads every article: a hosted backend counts as none
    assert client.conn.execute("SELECT count(*) FROM topics").fetchone()[0] == 0
    page = client.get("/", headers=auth("anna")).text
    assert "Topics need a model" in page and "Harbour report from a" in page


def test_now_by_topic_and_the_topic_page(client):
    hold(LOCAL)
    build(client)
    for age, name in enumerate(("Harbour", "Rail", "Orchard")):   # by the last article, newest first
        client.conn.execute("UPDATE topics SET last_join_at = ? WHERE title LIKE ?", (NOW - age, name + "%"))
    page = client.get("/", headers=auth("anna")).text
    assert page.index("Harbour report") < page.index("Rail report") < page.index("Orchard report")
    assert page.count('class="chip">new</span>') == 3
    tid = by_title(client)["Harbour"]["id"]
    tp = client.get(f"/topics/{tid}", headers=auth("anna")).text
    assert tp.count('rel="noopener noreferrer"') == 4 and "Heat " in tp and "100 %" in tp
    page = client.get("/", headers=auth("anna")).text
    assert page.count('class="chip">new</span>') == 2   # read by anna, still new for ben
    assert client.get("/", headers=auth("ben")).text.count('class="chip">new</span>') == 3


def test_a_grown_topic_comes_back_updated(client):
    hold(LOCAL)
    build(client)
    tid = by_title(client)["Orchard"]["id"]
    client.get(f"/topics/{tid}", headers=auth("anna"))
    w = client.web
    w.feed("https://e.test/rss", "E", [{"title": "Orchard report from e", "link": "https://e.test/o"}])
    w.put("https://e.test/o", article("orchard", variant=9))
    feeds.add(client.conn, "https://e.test/rss")
    f = w.fetcher()
    while _read(client, f, NOW):
        pass
    while topics.embed_one(client.conn, NOW, embed):
        pass
    page = client.get("/", headers=auth("anna")).text
    assert 'class="chip">updated</span>' in page


def test_not_this_topic_moves_the_story_and_keeps_the_pair(client):
    hold(LOCAL)
    build(client)
    tid = by_title(client)["Rail"]["id"]
    item = client.conn.execute("SELECT id FROM items WHERE topic = ? ORDER BY id DESC", (tid,)).fetchone()[0]
    r = client.post(f"/topics/{tid}/not/{item}", headers=auth("anna"))
    assert r.status_code == 200 and "a topic of its own" in r.text
    assert client.conn.execute("SELECT n FROM topics WHERE id = ?", (tid,)).fetchone()[0] == 2
    assert client.conn.execute("SELECT topic FROM negatives").fetchone()[0] == tid
    assert client.conn.execute("SELECT count(*) FROM topics").fetchone()[0] == 4


def test_a_new_model_dissolves_the_open_topics(client):
    hold(LOCAL)
    build(client)
    hold({"ai_embed": {"backend": "ollama", "model": "nomic-embed-text", "endpoint": None}})
    while topics.embed_one(client.conn, NOW, embed):
        pass
    models = {r[0] for r in client.conn.execute("SELECT model FROM topics")}
    assert models == {"ollama/nomic-embed-text"}
    assert client.conn.execute("SELECT count(*) FROM topics").fetchone()[0] == 3


def test_topics_close_after_72_hours_and_a_successor_continues(client):
    hold(LOCAL)
    build(client)
    later = NOW + 73 * 3600
    w = client.web
    w.feed("https://e.test/rss", "E", [{"title": "Harbour report from e", "link": "https://e.test/h", "ts": later}])
    w.put("https://e.test/h", article("harbour", variant=9))
    feeds.add(client.conn, "https://e.test/rss")
    f = w.fetcher()
    while _read(client, f, later):
        pass
    while topics.embed_one(client.conn, later, embed):
        pass
    new = client.conn.execute("SELECT * FROM topics ORDER BY id DESC").fetchone()
    assert new["n"] == 1 and new["continues"] is not None
    assert client.conn.execute("SELECT closed FROM topics WHERE id = ?", (new["continues"],)).fetchone()[0] == 1


def test_the_dashboard_feed_carries_the_hottest_topics(client):
    hold({**LOCAL, "dash_per_section": 2})
    build(client)
    d = client.get("/feeds/dash.json").json()
    assert [i["headline"].split()[0] for i in d["items"]] == ["Harbour", "Rail"]


def test_about_names_the_model_and_its_cost(client):
    hold(LOCAL)
    build(client)
    page = client.get("/about", headers=auth("anna")).text
    assert "ollama/bge-m3" in page and "ms per article, 9 articles in the last day" in page
