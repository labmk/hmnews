"""The carried copy (contract 2.25 §16: hmnews/carried.py, idempotency.py, sync.py): the walk and its
paging, what moves an item, mutes per person, the window, a restore, the write headers; and the lists'
and Now's pages. Invented data."""
import time

import pytest
from conftest import AUD, JWKS, auth, hold
from fake_web import embed
from fastapi.testclient import TestClient
from test_topics import LOCAL, NOW, build, by_title

from hmnews import carried, rules, threads, topics
from hmnews.main import create_app

BURN = {**LOCAL, "burn_heat": 3}
PATHS = {"topic": "topics", "article": "articles", "rule": "rules", "thread": "items/thread"}


@pytest.fixture
def built(client):
    hold(BURN)
    build(client)
    return client


def walk(client, since=None, limit=3, sub="anna"):
    params, out = {"limit": limit} | ({} if since is None else {"since": since}), []
    while True:
        r = client.get("/api/hm/sync", params=params, headers=auth(sub))
        assert r.status_code == 200, r.text
        body = r.json()
        out += body["changes"]
        if body["next"] is None:
            assert len({c["uri"] for c in out}) == len(out)   # one entry per item
            return body["as_of"], out
        params = {"after": body["next"], "limit": limit}


def moved(changes) -> dict:
    return {c["uri"].removeprefix("hm://hmnews/"): c for c in changes}


def tid(client, name) -> int:
    return by_title(client)[name]["id"]


def rule(client, sub="anna", **f):
    r = client.post("/api/hm/items/rule", headers=auth(sub), json={"name": "R", "do_feed": True, **f})
    assert r.status_code == 201, r.text
    return r.json()


def thread(client, sub="anna", **f) -> int:
    level = ("admin",) if f.get("household") else ()
    r = client.post("/threads", headers=auth(sub, *level), data={"name": "T", "days": "7", **f}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return int(r.headers["location"].split("/threads/")[1].split("/")[0].split("?")[0])


def held(client, tid, sub="anna") -> set[str]:
    """The topics the carried copy puts in a thread, which are those its scoped list answers."""
    ref = f"hm://hmnews/thread/{tid}"
    got = {c["item"]["title"].split()[0] for c in walk(client, sub=sub)[1] if ref in c.get("item", {}).get("thread", [])}
    r = client.get("/api/hm/topics", params={"thread": tid}, headers=auth(sub))
    assert got == ({i["title"].split()[0] for i in r.json()["items"]} if r.status_code == 200 else set())
    return got


def articles(client, name) -> set[str]:
    got = client.get(f"/api/hm/articles?topic={tid(client, name)}", headers=auth("anna")).json()["items"]
    return {f"article/{a['id']}" for a in got}


def test_declared(client):
    doc = client.get("/.well-known/hm-app.json").json()
    assert doc["sync"] == {"url": "api/hm/sync", "kinds": ["topic", "article", "rule", "thread"],
                           "window": {"topic": 30, "article": 30}}
    assert set(doc["sync"]["kinds"]) <= set(doc["entities"])
    assert client.get("/api/hm/sync").status_code == 401


def test_a_snapshot_holds_every_item_as_its_detail_path_answers_it(built):
    rule(built, about="ports", min_heat="2.5")
    thread(built, words_none="harbour")
    _, changes = walk(built)
    got = moved(changes)
    assert len(got) == len(changes) == 3 + 9 + 1 + 1
    for u, c in got.items():
        kind, id_ = u.split("/")
        assert built.get(f"/api/hm/{PATHS[kind]}/{id_}", headers=auth("anna")).json() == c["item"], u
    listed = {f"{k}/{i['id']}": i for k, p in PATHS.items()
              for i in built.get(f"/api/hm/{p}", headers=auth("anna")).json()["items"]}
    assert listed == {u: c["item"] for u, c in got.items()}


def test_changes_carry_only_what_moved(built):
    at, _ = walk(built)
    assert walk(built, at) == (at, [])
    db, harbour = built.conn, tid(built, "Harbour")
    heat = db.execute("SELECT heat FROM topics WHERE id = ?", (harbour,)).fetchone()[0]
    db.execute("UPDATE topics SET heat = ?, heat_at = 1 WHERE id = ?", (round(heat, 1) + 0.01, harbour))
    assert walk(built, at)[1] == [] or round(heat, 1) != round(heat + 0.01, 1)   # one decimal is what an item shows
    at, _ = walk(built)
    db.execute("UPDATE topics SET heat = heat - 1 WHERE id = ?", (harbour,))
    at, changes = walk(built, at)
    assert set(moved(changes)) == {f"topic/{harbour}"}
    fid = db.execute("SELECT id FROM feeds WHERE url = 'https://b.test/rss'").fetchone()[0]
    db.execute("UPDATE feeds SET title = 'Bee' WHERE id = ?", (fid,))
    at, changes = walk(built, at)
    assert len(changes) == 2 and {c["item"]["publisher"] for c in changes} == {"Bee"}
    db.execute("UPDATE feeds SET fetched_at = 5, status = 'ok' WHERE id = ?", (fid,))
    assert walk(built, at)[1] == []
    gone = {f"article/{r[0]}" for r in db.execute("SELECT id FROM items WHERE feed_id = ?", (fid,))}
    db.execute("DELETE FROM feeds WHERE id = ?", (fid,))
    at, changes = walk(built, at)
    assert {u for u, c in moved(changes).items() if c.get("deleted")} == gone
    db.execute("DELETE FROM topics WHERE id = ?", (harbour,))   # as another model does
    _, changes = walk(built, at)
    assert moved(changes)[f"topic/{harbour}"]["deleted"] and all(c.get("deleted") for c in changes)
    assert not any(c.get("deleted") for c in walk(built)[1])   # a snapshot has no tombstones


def test_another_burning_heat_moves_the_topics_it_decides(built):
    at, _ = walk(built)
    hold({"burn_heat": 100})
    _, changes = walk(built, at)
    got = {u: c["item"] for u, c in moved(changes).items()}
    assert f"topic/{tid(built, 'Harbour')}" in got and not any(i["burning"] for i in got.values())


def test_a_mute_is_a_tombstone_for_its_owner_only(built):
    at, _ = walk(built)
    ben, _ = walk(built, sub="ben")
    orchard = {f"topic/{tid(built, 'Orchard')}"} | articles(built, "Orchard")
    r = rule(built, words_any="orchard", do_mute=True)
    at, changes = walk(built, at)
    got = moved(changes)
    assert set(got) == orchard | {f"rule/{r['id']}"}
    assert all(got[u]["deleted"] and got[u]["reason"] == "revoked" for u in orchard)
    assert walk(built, ben, sub="ben") == (at, []) or not walk(built, ben, sub="ben")[1]
    assert not orchard & set(moved(walk(built)[1]))
    assert len(built.get("/api/hm/articles", headers=auth("anna")).json()["items"]) == 7
    assert built.get(f"/api/hm/topics/{tid(built, 'Orchard')}", headers=auth("anna")).status_code == 200
    r = built.patch(f"/api/hm/items/rule/{r['id']}", headers=auth("anna"), json={"do_mute": False}).json()
    at, changes = walk(built, at)
    assert set(moved(changes)) == orchard | {f"rule/{r['id']}"} and all("item" in c for c in changes)
    # the household's, and then removed
    r = rule(built, "boss", words_any="orchard", do_mute=True, household=True)
    ben, changes = walk(built, ben, sub="ben")
    assert orchard <= {u for u, c in moved(changes).items() if c.get("deleted")}
    built.delete(f"/api/hm/items/rule/{r['id']}", headers=auth("boss"))
    _, changes = walk(built, ben, sub="ben")
    assert orchard == {u for u, c in moved(changes).items() if "item" in c}


def test_a_mute_follows_its_sentence_and_the_topics_that_join(built):
    rule(built, about="news about the rail line", do_mute=True)
    at, changes = walk(built)
    assert f"topic/{tid(built, 'Rail')}" in moved(changes)   # no vector yet: it matches nothing
    assert rules.embed_one(built.conn, embed)
    at, changes = walk(built, at)
    assert moved(changes)[f"topic/{tid(built, 'Rail')}"]["reason"] == "revoked"
    rule(built, words_any="spare", do_mute=True)
    at, _ = walk(built, at)
    built.conn.execute("UPDATE topics SET title = 'Spare trees' WHERE title LIKE 'Orchard%'")
    _, changes = walk(built, at)
    assert moved(changes)[f"topic/{tid(built, 'Spare')}"]["reason"] == "revoked"


def test_a_rule_is_its_owners_and_leaves_with_the_owner(built):
    mine = rule(built)
    assert f"rule/{mine['id']}" not in moved(walk(built, sub="ben")[1])
    assert built.get(f"/api/hm/rules/{mine['id']}", headers=auth("ben")).status_code == 404
    shared = rule(built, "boss", household=True)
    ben, changes = walk(built, sub="ben")
    assert moved(changes)[f"rule/{shared['id']}"]["item"]["household"] is True
    built.patch(f"/api/hm/items/rule/{shared['id']}", headers=auth("boss"), json={"household": False})
    _, changes = walk(built, ben, sub="ben")
    assert [c.get("deleted") for c in changes] == [True]


def test_items_before_the_window_are_left_out_and_the_lists_go_on(built):
    old = NOW - 40 * 86400
    built.conn.execute("UPDATE topics SET last_join_at = ? WHERE title LIKE 'Rail%'", (old,))
    built.conn.execute("UPDATE items SET published_at = ? WHERE url LIKE '%/rail'", (old,))
    assert not ({f"topic/{tid(built, 'Rail')}"} | articles(built, "Rail")) & set(moved(walk(built)[1]))
    got = built.get("/api/hm/topics", headers=auth("anna")).json()["items"]
    assert got[-1]["title"].startswith("Rail") and len(got) == 3


def test_malformed_queries_are_400_and_an_unknown_cursor_410(built):
    at, _ = walk(built)
    for bad in ({"since": "x"}, {"after": "1.2"}, {"after": ".."}, {"limit": "0"}, {"limit": "501"}):
        assert built.get("/api/hm/sync", params=bad, headers=auth("anna")).status_code == 400, bad
    assert built.get("/api/hm/sync", params={"since": at + 1}, headers=auth("anna")).status_code == 410


def test_after_a_restore_an_earlier_cursor_is_410_whatever_was_written_since(built, tmp_path, web):
    kept, _ = walk(built)
    built.conn.execute("VACUUM INTO ?", (str(tmp_path / "copy.db"),))
    built.conn.execute("UPDATE topics SET title = 'later' WHERE title LIKE 'Rail%'")
    lost, _ = walk(built, kept)
    time.sleep(0.05)
    other = tmp_path / "restored"
    other.mkdir()
    (tmp_path / "copy.db").rename(other / "hmnews.db")
    app = create_app(other, JWKS, AUD, fetcher=web.fetcher)
    with TestClient(app) as c:
        assert c.get("/api/hm/sync", params={"since": lost}, headers=auth("anna")).status_code == 410
        app.state.conn.execute("UPDATE topics SET title = 'after' WHERE title LIKE 'Orchard%'")
        at, changes = walk(c, kept)   # the copy already knew this one
        assert len(changes) == 1 and at > lost
        assert c.get("/api/hm/sync", params={"since": lost}, headers=auth("anna")).status_code == 410


def test_items_from_before_the_log_get_their_row_at_the_next_start(built, tmp_path):
    rule(built)
    for name in carried.TRIGGERS:
        built.conn.execute(f"DROP TRIGGER {name}")
    built.conn.execute("DELETE FROM sync_log")
    assert carried.install(built.conn) == 3 + 9 + 1 and carried.install(built.conn) == 0
    assert len(walk(built)[1]) == 13


def test_the_write_headers(built):
    new = {"name": "Ports", "words_any": "harbour", "do_alert": True}
    h = {**auth("anna"), "Idempotency-Key": "one"}
    r = built.post("/api/hm/items/rule", headers=h, json=new)
    again = built.post("/api/hm/items/rule", headers=h, json=new)
    assert r.status_code == again.status_code == 201 and r.json() == again.json()
    assert built.conn.execute("SELECT count(*) FROM rules").fetchone()[0] == 1
    assert built.post("/api/hm/items/rule", headers=h, json={**new, "name": "x"}).status_code == 409
    path, tag = f"/api/hm/items/rule/{r.json()['id']}", r.headers["etag"]
    assert r.headers["location"] == f"hm://hmnews/rule/{r.json()['id']}"
    e = built.patch(path, headers={**auth("anna"), "If-Match": tag}, json={"min_heat": "2.5"})
    assert e.json()["min_heat"] == "2.5" and e.json()["words_any"] == "harbour" and e.headers["etag"] != tag
    late = built.patch(path, headers={**auth("anna"), "If-Match": tag}, json={"name": "late"})
    assert late.status_code == 412 and late.json()["current"] == e.json() and late.headers["etag"] == e.headers["etag"]
    assert built.patch(path, headers={**auth("anna"), "If-Match": "3"}, json={}).status_code == 400
    assert built.patch(path, headers=auth("anna"), json={"min_heat": "hot"}).status_code == 400
    assert built.patch(path, headers=auth("anna"), json={"owner": "ben"}).status_code == 400
    assert built.patch(path, headers=auth("anna"), json={"do_feed": "yes"}).status_code == 400
    assert built.patch(path, headers=auth("ben"), json={"name": "x"}).status_code == 404
    assert built.patch(path, headers=auth("anna"), content='{"name": "x"}').status_code == 415
    assert built.delete(path, headers={**auth("anna"), "If-Match": e.headers["etag"]}).status_code == 204
    gone = built.delete(path, headers={**auth("anna"), "If-Match": e.headers["etag"]})
    assert gone.status_code == 410 and gone.json()["tombstone"]["deleted"] is True
    assert built.delete(path, headers=auth("anna")).status_code == 404


def test_the_households_rules_are_the_admins(built):
    assert built.post("/api/hm/items/rule", headers=auth("anna"),
                      json={"name": "x", "do_feed": True, "household": True}).status_code == 403
    path = f"/api/hm/items/rule/{rule(built, 'boss', household=True)['id']}"
    assert built.patch(path, headers=auth("anna"), json={"name": "x"}).status_code == 403
    assert built.delete(path, headers=auth("anna")).status_code == 403


def test_an_edit_keeps_the_feeds_chosen_on_the_web(built):
    fid = built.conn.execute("SELECT id FROM feeds WHERE url = 'https://b.test/rss'").fetchone()[0]
    built.post("/rules", headers=auth("anna"), data={"name": "B", "feed": str(fid), "do_feed": "1"})
    rid = built.conn.execute("SELECT id FROM rules").fetchone()[0]
    at, _ = walk(built)
    assert built.patch(f"/api/hm/items/rule/{rid}", headers=auth("anna"), json={"name": "Bee"}).json()["feeds"] == "B"
    built.conn.execute("UPDATE feeds SET title = 'Bee' WHERE id = ?", (fid,))
    assert moved(walk(built, at)[1])[f"rule/{rid}"]["item"]["feeds"] == "Bee"


def test_not_this_topic_moves_the_article_and_both_topics(built):
    at, _ = walk(built)
    harbour = tid(built, "Harbour")
    aid = built.conn.execute("SELECT id FROM items WHERE topic = ? AND story = id ORDER BY id DESC", (harbour,)).fetchone()[0]
    r = built.post(f"/api/hm/items/article/{aid}", headers=auth("anna"), json={})
    new = r.json()["topic"]
    assert r.status_code == 200 and new != f"hm://hmnews/topic/{harbour}"
    _, changes = walk(built, at)
    assert {f"article/{aid}", f"topic/{harbour}", new.removeprefix("hm://hmnews/")} == set(moved(changes))
    assert built.post(f"/api/hm/items/article/{aid}", headers=auth("anna")).status_code == 400   # alone now
    assert built.post("/api/hm/items/article/999", headers=auth("anna")).status_code == 404


def test_now_is_read_a_page_at_a_time_with_the_burning_ones_first(built, monkeypatch):
    from hmnews import news
    monkeypatch.setattr(news.topic_page, "__defaults__", (None, 1, frozenset(), None, False))
    built.conn.execute("UPDATE topics SET heat = 1 WHERE title NOT LIKE 'Harbour%'")
    for age, name in enumerate(("Orchard", "Rail", "Harbour")):
        built.conn.execute("UPDATE topics SET last_join_at = ? WHERE title LIKE ?", (NOW - age, name + "%"))
    burning = [t["title"].split()[0] for t in by_title(built).values() if topics.burns(t)]
    assert burning == ["Harbour"]
    first = built.get("/", headers=auth("anna")).text
    assert first.index("Harbour report") < first.index("Orchard report") and "Rail report" not in first
    after = first.split("?after=")[1].split('"')[0]
    second = built.get(f"/?after={after}", headers=auth("anna")).text
    assert "Rail report" in second and "Harbour report" not in second and "?after=" not in second
    assert built.get("/?after=x", headers=auth("anna")).status_code == 400


def test_now_without_a_model_pages_its_stories(client):
    from test_topics import build as built_
    hold({"ai_embed": {"backend": "none"}})
    built_(client)
    from hmnews import news
    got, more = news.story_page(client.conn, None, 4)
    rest, end = news.story_page(client.conn, more, 100)
    assert len(got) == 4 and end is None and not {s["id"] for s in got} & {s["id"] for s in rest}
    assert client.get("/", headers=auth("anna")).status_code == 200


def test_a_phone_holds_the_threads_and_what_each_shows(built):
    port = thread(built, "boss", name="Port", words_any="harbour", household="1")
    rest = thread(built, "boss", name="Rest", words_none="harbour", household="1")
    mine = thread(built, name="Mine", words_any="rail")
    for sub in ("anna", "ben"):
        assert held(built, port, sub) == {"Harbour"} and held(built, rest, sub) == {"Rail", "Orchard"}
    assert held(built, mine) == {"Rail"} and held(built, mine, "ben") == set()
    a, changes = walk(built)
    b, bens = walk(built, sub="ben")
    assert f"thread/{mine}" in moved(changes) and f"thread/{mine}" not in moved(bens)
    assert not any(f"/thread/{mine}" in t for c in bens for t in c["item"].get("thread", []))
    order = {u: c["item"]["order"] for u, c in moved(changes).items() if u.startswith("thread/")}
    assert sorted(order, key=order.get) == [f"thread/{i}" for i in (port, rest, mine)]
    assert walk(built, a) == (a, [])

    # another rule: the thread, and each topic that joined or left it
    built.post(f"/threads/{mine}", headers=auth("anna"), data={"name": "Mine", "days": "7", "words_any": "orchard"})
    a, changes = walk(built, a)
    rail, orchard = f"topic/{tid(built, 'Rail')}", f"topic/{tid(built, 'Orchard')}"
    assert set(moved(changes)) == {f"thread/{mine}", rail, orchard} and held(built, mine) == {"Orchard"}
    assert walk(built, b, sub="ben")[1] == []   # another person's thread is not theirs to hear of

    # a household thread made one person's own leaves the others
    db = built.conn
    db.execute("UPDATE threads SET owner = 'anna' WHERE id = ?", (port,))
    b, bens = walk(built, b, sub="ben")
    got, harbour = moved(bens), f"topic/{tid(built, 'Harbour')}"
    assert set(got) == {f"thread/{port}", harbour} and got[f"thread/{port}"]["deleted"]
    assert got[harbour]["item"]["thread"] == [] and held(built, port) == {"Harbour"}
    a, _ = walk(built, a)

    built.post(f"/threads/{mine}/remove", headers=auth("anna"))
    a, changes = walk(built, a)
    assert moved(changes)[f"thread/{mine}"]["deleted"] and moved(changes)[orchard]["item"]["thread"] == [f"hm://hmnews/thread/{rest}"]


def test_a_thread_follows_its_articles_the_clock_and_the_mutes(built, monkeypatch):
    port = thread(built, "boss", name="Port", words_any="harbour", household="1")
    at, _ = walk(built)
    db, harbour, rail = built.conn, tid(built, "Harbour"), tid(built, "Rail")
    one = db.execute("SELECT id FROM items WHERE topic = ?", (rail,)).fetchone()[0]
    db.execute("UPDATE items SET title = 'Harbour line' WHERE id = ?", (one,))
    at, changes = walk(built, at)
    assert moved(changes)[f"topic/{rail}"]["item"]["thread"] == [f"hm://hmnews/thread/{port}"]
    assert held(built, port) == {"Harbour", "Rail"}
    r = rule(built, words_any="harbour", do_mute=True)
    assert "Harbour" not in held(built, port) and "Harbour" in held(built, port, "ben")
    assert built.get(f"/api/hm/topics/{harbour}", headers=auth("anna")).json()["thread"] == []
    built.delete(f"/api/hm/items/rule/{r['id']}", headers=auth("anna"))
    assert held(built, port) == {"Harbour", "Rail"}
    at, _ = walk(built, at)
    # nothing is written, the days pass
    monkeypatch.setattr(threads.time, "time", lambda now=time.time(): now + 8 * 86400)
    at, changes = walk(built, at)
    assert {f"topic/{harbour}", f"topic/{rail}"} <= set(moved(changes)) and held(built, port) == set()
