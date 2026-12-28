"""Follow on the phone (hmnews/follow.py, sync.py): what the section reads, the threads' and rules' writes with their
feeds, the forms tried before they are kept, and the forms a topic opens. Invented data."""
from conftest import auth
from fake_web import embed
from test_sync import built, moved, rule, thread, tid, walk  # noqa: F401

from hmnews import models


def feed(client, name) -> str:
    return str(client.conn.execute("SELECT id FROM feeds WHERE url = ?", (f"https://{name}.test/rss",)).fetchone()[0])


def test_follow_reads_what_a_person_may_change(built):  # noqa: F811
    rule(built, name="Mine")
    thread(built, "boss", name="House", household="1")
    mine = built.get("/api/hm/follow", headers=auth("anna")).json()
    assert [(x["name"], x["editable"]) for x in mine["threads"] + mine["rules"]] == [("House", False), ("Mine", True)]
    assert mine["admin"] is False and mine["days"] == [1, 3, 7, 30] and "trouble" not in mine["feeds"][0]
    boss = built.get("/api/hm/follow", headers=auth("boss", "admin")).json()
    assert boss["admin"] is True and boss["threads"][0]["editable"] is True and boss["rules"] == [] and "trouble" in boss["feeds"][0]
    assert built.get("/api/hm/follow").status_code == 401


def test_a_thread_is_made_changed_and_removed_with_its_feeds(built):  # noqa: F811
    a, b = feed(built, "a"), feed(built, "b")
    path = "/api/hm/items/thread"
    r = built.post(path, headers={**auth("anna"), "Idempotency-Key": "k"}, json={"name": "Ports", "words_any": "harbour", "days": 3, "feed_ids": [a]})
    assert r.status_code == 201 and r.json()["days"] == 3 and r.headers["location"] == f"hm://hmnews/thread/{r.json()['id']}"
    one, tag = f"{path}/{r.json()['id']}", r.headers["etag"]
    at, _ = walk(built)
    kept = built.patch(one, headers={**auth("anna"), "If-Match": tag}, json={"name": "Quays", "days": "30"})
    assert kept.json()["feeds"] == r.json()["feeds"] and kept.json()["words_any"] == "harbour" and kept.json()["days"] == 30
    assert built.patch(one, headers={**auth("anna"), "If-Match": tag}, json={"name": "late"}).status_code == 412
    assert moved(walk(built, at)[1])[one.removeprefix("/api/hm/items/")]["item"]["name"] == "Quays"
    built.patch(one, headers=auth("anna"), json={"feed_ids": [b, a]})
    assert built.get("/api/hm/follow", headers=auth("anna")).json()["threads"][0]["feed_ids"] == sorted([a, b], key=int)
    built.patch(one, headers=auth("anna"), json={"feed_ids": []})
    assert built.get(one, headers=auth("anna")).json()["feeds"] is None
    for bad in ({"name": " "}, {"days": 5}, {"days": True}, {"days": "x"}, {"feed_ids": ["99999"]}, {"feed_ids": "1"}, {"feed_ids": [1]}, {"owner": "ben"}):
        assert built.patch(one, headers=auth("anna"), json=bad).status_code == 400, bad
    assert built.patch(one, headers=auth("ben"), json={"name": "x"}).status_code == 404
    assert built.delete(one, headers=auth("ben")).status_code == 404
    assert built.delete(one, headers=auth("anna")).status_code == 204
    assert built.delete(one, headers={**auth("anna"), "If-Match": tag}).status_code == 410


def test_the_households_threads_are_the_admins(built):  # noqa: F811
    path, new = "/api/hm/items/thread", {"name": "House", "household": True}
    assert built.post(path, headers=auth("anna"), json=new).status_code == 403
    one = f"{path}/{built.post(path, headers=auth('boss', 'admin'), json=new).json()['id']}"
    assert built.patch(one, headers=auth("anna"), json={"name": "x"}).status_code == 403
    assert built.delete(one, headers=auth("anna")).status_code == 403
    assert built.delete(one, headers=auth("boss", "admin")).status_code == 204


def test_a_rule_takes_its_feeds_and_keeps_those_not_named(built):  # noqa: F811
    b = feed(built, "b")
    r = rule(built, feed_ids=[b])
    assert r["feeds"] == "B"
    path = f"/api/hm/items/rule/{r['id']}"
    assert built.patch(path, headers=auth("anna"), json={"name": "x"}).json()["feeds"] == "B"
    assert built.patch(path, headers=auth("anna"), json={"feed_ids": []}).json()["feeds"] is None


def test_a_form_is_tried_and_nothing_is_kept(built, monkeypatch):  # noqa: F811
    def tried(kind, sub="anna", **f):
        return built.post(f"/api/hm/follow/try/{kind}", headers=auth(sub), json=f)
    every = tried("thread", days=30).json()
    word = tried("thread", days=30, words_none="harbour").json()
    assert every["left"] == 0 and word["left"] > 0 and word["count"] < every["count"]   # topics, and articles
    assert word["left_out"][0]["word"] == "harbour" and all("harbour" not in m["title"].lower() for m in word["matches"])
    assert tried("rule", words_any="harbour").json()["count"] == 1 and tried("rule", words_any="nowhere").json()["count"] == 0
    assert tried("rule", min_heat="hot").status_code == tried("thread", days=2).status_code == tried("rule", nope=1).status_code == 400
    assert tried("feed").status_code == 404
    said = []
    monkeypatch.setattr(models, "embed", lambda value, text: said.append(text) or embed(value, text))
    title = built.conn.execute("SELECT title FROM topics WHERE title LIKE '%arbour%'").fetchone()[0]
    first = tried("rule", about=title).json()
    assert first["waiting"] is False and first["count"] >= 1 and tried("rule", about=title).json() == first and said == [title]

    def off(value, text):
        raise models.Unavailable("off")
    monkeypatch.setattr(models, "embed", off)
    assert tried("rule", about="Something else entirely").json() == {"count": 0, "matches": [], "waiting": True}
    assert built.conn.execute("SELECT (SELECT count(*) FROM rules) + (SELECT count(*) FROM threads)").fetchone()[0] == 0


def test_a_topic_opens_both_forms(built):  # noqa: F811
    t = tid(built, "Harbour")
    got = built.get(f"/api/hm/follow/from/{t}", headers=auth("anna")).json()
    assert "Harbour" in got["thread"]["words_any"] and got["thread"]["days"] == 30
    assert got["rule"]["do_mute"] is True and got["rule"]["do_feed"] is False and got["rule"]["name"].startswith("Mute: ")
    assert built.post("/api/hm/items/thread", headers=auth("anna"), json=got["thread"]).status_code == 201
    assert built.post("/api/hm/items/rule", headers=auth("anna"), json=got["rule"]).status_code == 201
    assert built.get("/api/hm/follow/from/999", headers=auth("anna")).status_code == 404
