"""Rules (docs/architecture.md, Rules): a rule matches by words (folded), feeds, heat and
an `about` sentence; an alert is raised once per topic, again only when the heat doubles, never for a
topic that does not burn; it waits on HMC's badge until the person dismisses it; mute hides topics
from Now; a rule's feed is LAN only and carries only what it matches."""
from fastapi.testclient import TestClient

from conftest import AUD, JWKS, auth, hold
from fake_web import embed
from hmnews import rules
from hmnews.main import create_app
from test_topics import LOCAL, NOW, build, by_title

BURN = {**LOCAL, "burn_heat": 3}


def add(client, who="anna", **f):
    f = {"name": "R", "do_feed": "1", **f}
    return client.post("/rules", headers=auth(who), data=f)


def rule(client, name="R"):
    return client.conn.execute("SELECT * FROM rules WHERE name = ?", (name,)).fetchone()


def topic(client, title):
    return dict(by_title(client)[title])


def test_words_are_folded_and_combine(client):
    hold(BURN)
    build(client)
    harbour, rail = topic(client, "Harbour"), topic(client, "Rail")
    def r(**f):
        return {"words_any": "", "words_all": "", "words_none": "", "feeds": "", "about": "",
                "about_vec": None, "about_model": None, "min_heat": 0, **f}
    assert rules.matches(client.conn, r(words_any="HÄRBOUR, nothing"), harbour)
    assert not rules.matches(client.conn, r(words_any="harbour"), rail)
    assert not rules.matches(client.conn, r(words_all="harbour, nothing"), harbour)
    assert not rules.matches(client.conn, r(words_any="harbour", words_none="report"), harbour)
    assert not rules.matches(client.conn, r(words_any="harbo"), harbour)   # whole words only
    assert not rules.matches(client.conn, r(min_heat=harbour["heat"] + 1), harbour)
    other = client.conn.execute("SELECT id FROM feeds WHERE url = 'https://b.test/rss'").fetchone()[0]
    assert not rules.matches(client.conn, r(feeds=str(other)), topic(client, "Orchard"))   # b has no orchard
    assert rules.matches(client.conn, r(feeds=str(other)), harbour)


def test_about_matches_by_the_model_once_embedded(client):
    hold(BURN)
    build(client)
    add(client, about="news about the rail line")
    rl = rule(client)
    assert not rules.matches(client.conn, rl, topic(client, "Rail"))   # no vector yet: nothing
    assert rules.embed_one(client.conn, embed) and not rules.embed_one(client.conn, embed)
    rl = rule(client)
    assert rules.matches(client.conn, rl, topic(client, "Rail"))
    assert not rules.matches(client.conn, rl, topic(client, "Harbour"))


def test_alert_once_again_on_double_never_without_burning(client):
    hold(BURN)
    build(client)
    add(client, words_any="harbour, orchard", do_alert="1")
    assert rules.raise_alerts(client.conn, NOW) == 1   # harbour burns; orchard has two sources
    assert rules.raise_alerts(client.conn, NOW) == 0
    tid = topic(client, "Harbour")["id"]
    client.conn.execute("UPDATE topics SET heat = heat * 2 WHERE id = ?", (tid,))
    assert rules.raise_alerts(client.conn, NOW) == 1
    assert len(rules.open_alerts(client.conn, "anna")) == 1   # one line per topic, the latest
    assert rules.open_alerts(client.conn, "ben") == []        # anna's rule, not ben's


def test_badge_waits_until_dismissed_and_reading_changes_nothing(client):
    hold(BURN)
    build(client)
    add(client, words_any="harbour", do_alert="1")
    rules.raise_alerts(client.conn, NOW)
    b = client.get("/api/hm/badge", headers=auth("anna")).json()
    assert len(b["items"]) == 1 and b["items"][0].startswith("alert-")
    page = client.get("/", headers=auth("anna")).text
    assert "Alerts" in page and "Dismiss" in page
    client.get(f"/topics/{topic(client, 'Harbour')['id']}", headers=auth("anna"))
    assert client.get("/api/hm/badge", headers=auth("anna")).json() == b   # reading is not acting
    aid = int(b["items"][0].split("-")[1])
    r = client.post(f"/alerts/{aid}/done", headers=auth("anna"))
    assert r.status_code == 200 and "Dismissed" in r.text
    assert client.get("/api/hm/badge", headers=auth("anna")).json() == {"items": []}
    assert client.get("/api/hm/badge").status_code == 401


def test_household_rule_alerts_everyone_and_each_dismisses_alone(client):
    hold(BURN)
    build(client)
    add(client, "boss", words_any="rail", do_alert="1", household="1")
    assert rule(client)["owner"] == ""
    rules.raise_alerts(client.conn, NOW)
    assert len(client.get("/api/hm/badge", headers=auth("anna")).json()["items"]) == 1
    client.post("/alerts/done", headers=auth("anna"))
    assert client.get("/api/hm/badge", headers=auth("anna")).json()["items"] == []
    assert len(client.get("/api/hm/badge", headers=auth("ben")).json()["items"]) == 1
    rid = rule(client)["id"]
    assert client.get(f"/rules/{rid}", headers=auth("anna")).status_code == 403
    assert client.post(f"/rules/{rid}/remove", headers=auth("anna")).status_code == 403


def test_a_member_cannot_make_a_household_rule(client):
    add(client, "anna", household="1")
    assert rule(client)["owner"] == "anna"


def test_mute_hides_from_now_for_the_owner_only(client):
    hold(BURN)
    build(client)
    add(client, words_any="orchard", do_feed="", do_mute="1")
    assert "Orchard report" not in client.get("/", headers=auth("anna")).text
    assert "1 topics hidden" in client.get("/", headers=auth("anna")).text
    assert "Orchard report" in client.get("/", headers=auth("ben")).text


def test_a_rule_needs_a_name_and_an_action(client):
    r = add(client, name="", do_feed="")
    assert rules.one(client.conn, 1) is None and r.status_code == 200
    r = add(client, do_feed="")
    assert "choose what the rule does" in r.text


def test_rule_feed_carries_its_matches_on_the_lan_only(client, tmp_path):
    hold(BURN)
    build(client)
    for tp in client.conn.execute("SELECT id, title FROM topics").fetchall():
        d = '{"headline": "%s", "summary": "S", "facts": []}' % tp["title"]
        client.conn.execute("UPDATE topics SET digest = ?, digest_at = ?, digest_version = 1, digest_model = 'm' "
                            "WHERE id = ?", (d, NOW, tp["id"]))
    add(client, words_any="rail")
    rid = rule(client)["id"]
    xml = client.get(f"/feeds/rule/{rid}.xml").text
    assert "Rail report" in xml and "Harbour report" not in xml and "HMNews: R" in xml
    add(client, name="Mute only", words_any="rail", do_feed="", do_mute="1")
    assert client.get(f"/feeds/rule/{rule(client, 'Mute only')['id']}.xml").status_code == 404
    app = create_app(tmp_path / "wan", JWKS, AUD)
    with TestClient(app, client=("8.8.4.4", 1)) as wan:
        assert wan.get(f"/feeds/rule/{rid}.xml").status_code == 404


def test_rules_page_lists_and_edits(client):
    hold(BURN)
    build(client)
    add(client, words_any="harbour")
    page = client.get("/rules", headers=auth("anna")).text
    assert "any of: harbour" in page and "→ Feed" in page
    rid = rule(client)["id"]
    page = client.get(f"/rules/{rid}", headers=auth("anna")).text
    assert "feeds/rule/" in page and "Harbour report" in page and "Rail report" not in page   # what it matches now
    client.post(f"/rules/{rid}", headers=auth("anna"), data={"name": "Ports", "words_any": "harbour", "do_alert": "1"})
    assert rule(client, "Ports")["do_alert"] == 1 and rule(client, "Ports")["do_feed"] == 0
    assert client.get(f"/rules/{rid}", headers=auth("ben")).status_code == 404
    client.post(f"/rules/{rid}/remove", headers=auth("anna"))
    assert rules.one(client.conn, rid) is None
