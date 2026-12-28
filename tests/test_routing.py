"""Routing topics to other apps (docs/architecture.md, "Routing"): a digest's carried file is a valid
`hm-news/1` with no article text; `file` answers its bytes with the sha256 its event named; the event
carries the digest's kind; `kinds` lists a link set on Rules and pages the carried rows of a kind;
`classify` scores by the topic's vector; and the Share menu offers *Send to an hm app* only under
`<hm-bar>`, hidden until HMC answers. Every governor route refuses a person (403) and a stranger (401)."""
import hashlib
import json

import pytest
from hmcontract import (app_menu_errors, classify_all_errors, classify_errors, events_errors, file_errors, kind_items_errors,
                        kinds_errors, news_errors, routing_doc_errors)

from conftest import auth, hold
from fake_web import embed
from hmnews import carrier, digest, models
from test_digest import BOTH, Model, digest_all
from test_topics import NOW, build, by_title

KINDS = {"harbour": "event", "rail": "deal", "orchard": "weather"}   # orchard: a kind outside the list


class Kinded(Model):
    """`Model`, answering each topic with its kind from KINDS."""
    def __call__(self, prompt, job, check=None):
        got, ms, model = super().__call__(prompt, job, check)
        got["kind"] = KINDS[got["headline"].split()[0].lower()]
        return got, ms, model


@pytest.fixture
def digested(client, monkeypatch):
    monkeypatch.setattr(models, "embed", embed)   # the prompts of `classify` are embedded by the same stand-in
    hold(BOTH)
    build(client)
    digest_all(client, Kinded())
    return client


def gov(path, client, **kw):
    return client.get(path, headers=auth("hmc"), **kw)


def carried_of(client, title):
    tid = by_title(client)[title]["id"]
    return client.conn.execute("SELECT * FROM carried WHERE topic = ?", (tid,)).fetchone()


def test_a_digest_carries_a_valid_file_without_article_text(digested):
    row = carried_of(digested, "Harbour")
    doc = json.loads(row["body"])
    assert news_errors(doc) == []
    assert doc["kind"] == "event" and doc["machine_written"] is True and doc["language"] == "en"
    assert doc["topic"] == f"hm://hmnews/topic/{row['topic']}" and doc["facts"] == ["A fact from two excerpts."]
    assert len(doc["sources"]) == 4 and {s["feed"] for s in doc["sources"]} == {"A", "B", "C", "D"}
    assert row["sha256"] == hashlib.sha256(row["body"]).hexdigest() and row["body"] == carrier.encode(doc)
    for (text,) in digested.conn.execute("SELECT text FROM items WHERE text IS NOT NULL"):
        assert text[:80] not in row["body"].decode()   # links, never the articles
    assert json.loads(carried_of(digested, "Orchard")["body"])["kind"] == "other"   # outside the list
    assert digested.conn.execute("SELECT count(*) FROM carried").fetchone()[0] == 3


def test_a_new_digest_version_is_a_new_file_and_the_same_one_the_same_bytes(digested):
    t = by_title(digested)["Harbour"]
    d = digest.of(t)
    first = carrier.build(digested.conn, t["id"], d, NOW)[1]
    assert carrier.build(digested.conn, t["id"], d, NOW)[1] == first
    assert carrier.build(digested.conn, t["id"], d, NOW + 60)[1] != first   # `published` is the digest's time
    a = carrier.add(digested.conn, t["id"], d, 2, NOW)
    assert a != carried_of(digested, "Harbour")["id"] and carrier.latest(digested.conn, t["id"])["id"] == a


def test_events_carry_the_kind_and_validate(digested):
    r = gov("/api/hm/events", digested)
    body = r.json()
    assert r.status_code == 200 and events_errors(body, "hmnews") == []
    assert sorted(e["kind"] for e in body["events"]) == ["deal", "event", "other"]
    e = next(e for e in body["events"] if e["kind"] == "event")
    assert e["type"] == "added" and e["via"] == "bot" and e["person"] == "hmnews" and e["from"]["label"] == "Harbour digest"
    assert e["from"]["uri"].startswith("hm://hmnews/digest/")
    again = gov(f"/api/hm/events?after={body['cursor']}", digested).json()
    assert again["events"] == [] and again["cursor"] == body["cursor"]
    part = gov("/api/hm/events?limit=1", digested).json()
    assert len(part["events"]) == 1 and len(gov(f"/api/hm/events?after={part['cursor']}", digested).json()["events"]) == 2
    assert gov("/api/hm/events?after=999", digested).status_code == 400 and gov("/api/hm/events?after=x", digested).status_code == 400


def test_file_answers_the_bytes_with_the_events_sha256(digested):
    events = gov("/api/hm/events", digested).json()["events"]
    for e in events:
        r = gov("/api/hm/file", digested, params={"uri": e["from"]["uri"]})
        assert file_errors(r.status_code, r.headers, r.content, e["sha256"]) == []
        assert r.headers["content-type"] == carrier.MEDIA_TYPE and news_errors(json.loads(r.content)) == []
        assert r.headers["content-disposition"].startswith('attachment; filename="topic-')
    assert gov("/api/hm/file", digested, params={"uri": "hm://hmnews/digest/999"}).status_code == 404
    assert gov("/api/hm/file", digested, params={"uri": "hm://hmbi/photo/1"}).status_code == 404
    assert gov("/api/hm/file", digested).status_code == 404


def test_every_governor_route_refuses_a_person_and_a_stranger(digested):
    uri = gov("/api/hm/events", digested).json()["events"][0]["from"]["uri"]
    calls = [("get", "/api/hm/events", {}), ("get", f"/api/hm/file?uri={uri}", {}), ("get", "/api/hm/kinds", {}),
             ("post", "/api/hm/kinds", {"json": {"rules": []}}),
             ("post", "/api/hm/classify", {"json": {"uri": uri, "rulesets": [{"id": "a", "prompts": ["x"]}]}})]
    for verb, path, kw in calls:
        call = getattr(digested, verb)
        assert call(path, headers=auth("anna"), **kw).status_code == 403, path
        assert call(path, headers=auth("boss"), **kw).status_code == 403, path   # an admin is a person
        assert call(path, **kw).status_code == 401, path


def test_kinds_lists_the_link_set_on_rules_and_pages_a_kind(digested):
    body = gov("/api/hm/kinds", digested).json()
    assert kinds_errors(body) == []
    assert {k["kind"]: k["suggest"] for k in body["kinds"]} == {
        "release": [], "event": ["hmbi"], "regulation": ["hmfin"], "deal": ["hmtrip"], "other": []}
    assert all(k["route"] == [] for k in body["kinds"])   # a suggestion is no link
    assert digested.post("/rules/routes", headers=auth("anna"), data={"route_event": "hmbi"}).status_code == 403
    assert digested.post("/rules/routes", headers=auth("boss"), data={"route_event": "hmtree"}).status_code == 400
    r = digested.post("/rules/routes", headers=auth("boss"), data={"route_event": "hmbi", "route_deal": "hmtrip"},
                      follow_redirects=False)
    assert r.status_code == 303
    routes = {k["kind"]: k["route"] for k in gov("/api/hm/kinds", digested).json()["kinds"]}
    assert routes["event"] == ["hmbi"] and routes["deal"] == ["hmtrip"] and routes["other"] == []
    page = gov("/api/hm/kinds", digested, params={"kind": "event"}).json()
    assert kind_items_errors(page, "hmnews") == [] and len(page["items"]) == 1 and page["next"] is None
    assert page["items"][0]["from"]["label"] == "Harbour digest"
    assert page["items"][0]["sha256"] == carried_of(digested, "Harbour")["sha256"]
    assert gov("/api/hm/kinds", digested, params={"kind": "regulation"}).json() == {"items": [], "next": None}
    assert gov("/api/hm/kinds", digested, params={"kind": "nope"}).status_code == 400
    assert gov("/api/hm/kinds", digested, params={"kind": "event", "limit": 0}).status_code == 400
    # a newer digest of the same topic replaces the older one: Copy existing sends each topic once
    t = by_title(digested)["Harbour"]
    old = page["items"][0]["from"]["uri"]
    carrier.add(digested.conn, t["id"], digest.of(t), 2, NOW)
    page = gov("/api/hm/kinds", digested, params={"kind": "event", "limit": 1}).json()
    assert len(page["items"]) == 1 and page["next"] is None and page["items"][0]["from"]["uri"] != old
    # unlinking removes the pair
    digested.post("/rules/routes", headers=auth("boss"), data={"route_event": ""})
    assert {k["kind"]: k["route"] for k in gov("/api/hm/kinds", digested).json()["kinds"]}["event"] == []


def test_hmcs_state_of_a_link_shows_on_rules(digested):
    digested.post("/rules/routes", headers=auth("boss"), data={"route_event": "hmbi"})
    page = digested.get("/rules/routes", headers=auth("boss")).text
    assert "Send to apps" in page and 'name="route_event"' in page and "Waiting for HMC" in page
    assert '<option value="hmbi" selected>' in page and "Suggested: hmfin" in page
    bad = digested.post("/api/hm/kinds", headers=auth("hmc"), json={"rules": [{"kind": "event", "app": "hmbi", "state": "maybe"}]})
    assert bad.status_code == 400
    for state, shown in (("trying", "Trying"), ("live", "Live"), ("stopped", "Stopped")):
        ok = digested.post("/api/hm/kinds", headers=auth("hmc"), json={"rules": [{"kind": "event", "app": "hmbi", "state": state}]})
        assert ok.status_code == 204
        assert f'<span class="chip">{shown}</span>' in digested.get("/rules/routes", headers=auth("boss")).text
    # another app for the kind forgets the state; a rule HMC does not list has none
    digested.post("/rules/routes", headers=auth("boss"), data={"route_event": "hmfin"})
    assert "Waiting for HMC" in digested.get("/rules/routes", headers=auth("boss")).text
    # a member sees the links and cannot change them
    member = digested.get("/rules/routes", headers=auth("anna")).text
    assert "Send to apps" in member and 'name="route_event"' not in member and "Only admins change these links." in member


def test_classify_scores_a_digest_by_its_topics_vector(digested):
    uris = {e["kind"]: e["from"]["uri"] for e in gov("/api/hm/events", digested).json()["events"]}
    rs = [{"id": "port", "prompts": ["harbour terminal dredging"]}, {"id": "apples", "prompts": ["orchard frost harvest"]}]
    one = digested.post("/api/hm/classify", headers=auth("hmc"), json={"uri": uris["event"], "rulesets": rs})
    assert one.status_code == 200 and classify_errors(one.json()) == []
    got = one.json()
    assert got["model"] == "ollama/bge-m3" and got["scores"]["port"] > got["scores"]["apples"]
    other = digested.post("/api/hm/classify", headers=auth("hmc"), json={"uri": uris["other"], "rulesets": rs}).json()
    assert other["scores"]["apples"] > other["scores"]["port"]
    everything = digested.post("/api/hm/classify", headers=auth("hmc"), json={"all": True, "limit": 2, "rulesets": rs})
    body = everything.json()
    assert everything.status_code == 200 and classify_all_errors(body, app="hmnews", limit=2) == []
    assert (body["total"], body["scored"], body["missing"]) == (3, 3, 0) and len(body["items"]) == 2 and body["next"]
    assert {i["from"]["uri"] for i in body["items"]} <= set(uris.values())
    rest = digested.post("/api/hm/classify", headers=auth("hmc"),
                         json={"all": True, "limit": 2, "after": body["next"], "rulesets": rs, "basis": body["basis"]}).json()
    assert len(rest["items"]) == 1 and rest["next"] is None
    scored = {i["from"]["uri"]: i["scores"] for i in body["items"] + rest["items"]}
    assert scored[uris["event"]] == got["scores"]   # one and all agree
    assert digested.post("/api/hm/classify", headers=auth("hmc"), json={"uri": "hm://hmnews/digest/999", "rulesets": rs}).status_code == 404
    assert digested.post("/api/hm/classify", headers=auth("hmc"), json={"uri": uris["event"], "rulesets": []}).status_code == 400


def test_classify_without_a_vector_or_with_the_model_off(digested):
    uri = gov("/api/hm/events", digested).json()["events"][0]["from"]["uri"]
    rs = [{"id": "a", "prompts": ["harbour"]}]
    digested.conn.execute("UPDATE topics SET model = 'ollama/other'")   # a topic of another model has no vector
    r = digested.post("/api/hm/classify", headers=auth("hmc"), json={"uri": uri, "rulesets": rs})
    assert r.status_code == 409 and r.json()["code"] == "no_vectors"
    r = digested.post("/api/hm/classify", headers=auth("hmc"), json={"all": True, "rulesets": rs})
    assert r.status_code == 409 and r.json()["code"] == "no_vectors" and r.json()["scored"] == 0
    hold({"ai_embed": {"backend": "none"}})
    assert digested.post("/api/hm/classify", headers=auth("hmc"), json={"uri": uri, "rulesets": rs}).status_code == 409
    notjson = digested.post("/api/hm/classify", headers={**auth("hmc"), "Content-Type": "text/plain"}, content=b"x")
    assert notjson.status_code == 415


def test_the_menu_links_to_threads(client):
    body = gov("api/menu", client).json()
    assert app_menu_errors(body) == [] and [n["href"] for n in body["children"]] == ["follow"]
    assert client.get("/api/menu", headers=auth("boss", "admin")).status_code == 403
    assert client.get("/api/menu").status_code == 401


def test_the_document_declares_the_routes(client):
    doc = client.get("/.well-known/hm-app.json").json()
    assert doc["contract"] == "2.30" and doc["entities"] == ["topic", "digest", "article", "rule", "thread"]
    assert (doc["events"], doc["classify"], doc["file"], doc["kinds"]) == (
        "api/hm/events", "api/hm/classify", "api/hm/file", "api/hm/kinds")
    assert doc["profile"] == ["birth_date"]
    assert routing_doc_errors(doc) == []


def test_topic_news_json_is_the_latest_file_for_a_person(digested):
    tid = by_title(digested)["Harbour"]["id"]
    r = digested.get(f"/topics/{tid}/news.json", headers=auth("anna"))
    assert r.status_code == 200 and r.headers["content-type"] == carrier.MEDIA_TYPE
    assert r.content == carried_of(digested, "Harbour")["body"] and news_errors(r.json()) == []
    assert digested.get(f"/topics/{tid}/news.json").status_code == 401
    assert digested.get(f"/topics/{tid}/news.json", headers=auth("hmc")).status_code == 403
    assert digested.get("/topics/999/news.json", headers=auth("anna")).status_code == 404


def test_the_share_menu_offers_send_to_an_hm_app_only_under_hm_bar_and_hidden(digested):
    tid = by_title(digested)["Harbour"]["id"]
    page = digested.get(f"/topics/{tid}", headers=auth("anna")).text
    assert "<hm-bar></hm-bar>" in page and "static/hm-bar.js" in page   # the bar is what finds HMC
    assert '<details class="share" hidden' in page and f'data-news="/topics/{tid}/news.json"' in page
    assert '<button type="button" role="menuitem" data-share="hmc" hidden disabled>Send to an hm app…</button>' in page
    assert 'data-share="native" hidden' in page and 'data-share="copy" hidden' in page
    js = digested.get("/static/app.js").text
    assert "/_hmc/share" in js and "bar.live" in js and "navigator.share" in js and "multipart/form-data" in js
    # no digest, no file, no menu
    digested.conn.execute("DELETE FROM carried WHERE topic = ?", (tid,))
    assert 'class="share"' not in digested.get(f"/topics/{tid}", headers=auth("anna")).text
