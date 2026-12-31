"""Dashboard (docs/architecture.md, Outputs): the Dashboard page, the metrics HMC scrapes (private
callers only, every declared series present) and the `topic` views a generic client draws."""
from fastapi.testclient import TestClient

from conftest import AUD, JWKS, auth, hold
from hmnews import dashboard, rules, topics
from hmnews.main import create_app
from test_topics import LOCAL, NOW, build, by_title

BURN = {**LOCAL, "burn_heat": 3}


def test_dashboard_draws_burning_with_a_heat_line_and_feed_rates(client):
    hold(BURN)
    build(client)
    tid = by_title(client)["Harbour"]["id"]
    topics.refresh(client.conn, tid)   # a second point: the line needs two
    page = client.get("/dashboard", headers=auth("anna")).text
    assert "Harbour report" in page and "Orchard report" not in page   # orchard has two sources
    assert page.count('class="spark"') >= 1 and "<polyline" in page
    assert "100 %" in page and "Topics waiting for a digest" in page


def test_metrics_declared_present_and_private_only(client, tmp_path):
    hold(BURN)
    build(client)
    doc = client.get("/.well-known/hm-app.json").json()
    declared = [s["name"] for s in doc["observability"]["series"]]
    body = client.get("/metrics").text
    for name in declared:
        assert f"# TYPE {name} gauge" in body
    n = dashboard.numbers(client.conn)
    assert n["hmnews_feeds"] == 4 and n["hmnews_topics_burning"] == 2 and n["hmnews_qualified_48h"] == 9
    app = create_app(tmp_path / "wan", JWKS, AUD)
    with TestClient(app, client=("8.8.4.4", 1)) as wan:
        assert wan.get("/metrics").status_code == 404


def test_views_validate_and_list_newest_first(client):
    from hmcontract import views_errors
    hold(BURN)
    build(client)
    app_doc = client.get("/.well-known/hm-app.json").json()
    v = client.get("/api/hm/views", headers=auth("anna")).json()
    assert views_errors(v, app_doc) == []
    for age, name in enumerate(("Harbour", "Rail", "Orchard")):
        client.conn.execute("UPDATE topics SET last_join_at = ? WHERE title LIKE ?", (NOW - age, name + "%"))
    assert v["entities"][0]["list"]["window"] == 30
    first = client.get("/api/hm/topics?limit=2", headers=auth("anna")).json()
    assert [i["title"].split()[0] for i in first["items"]] == ["Harbour", "Rail"] and first["next"]
    rest = client.get(f"/api/hm/topics?limit=2&after={first['next']}", headers=auth("anna")).json()
    assert [i["title"].split()[0] for i in rest["items"]] == ["Orchard"] and rest["next"] is None
    one = client.get(f"/api/hm/topics/{first['items'][0]['id']}", headers=auth("anna")).json()
    assert one["burning"] is True and one["sources"] == 4 and one["source"].startswith("https://")
    assert client.get("/api/hm/topics/999", headers=auth("anna")).status_code == 404
    assert client.get("/api/hm/topics?after=x", headers=auth("anna")).status_code == 400
    assert client.get("/api/hm/topics").status_code == 401
    client.post("/rules", headers=auth("anna"), data={"name": "m", "words_any": "orchard", "do_mute": "1"})
    got = client.get("/api/hm/topics", headers=auth("anna")).json()["items"]
    assert len(got) == 2   # muted for anna, as on Now


def test_native_rule_and_thread_forms_use_household_translations(client):
    views = client.get("/api/hm/views", headers=auth("anna")).json()
    forms = {(entity["kind"], action["id"]): {field["key"]: field for field in action["form"]}
             for entity in views["entities"] for action in entity.get("actions", []) if "form" in action}
    assert set(forms) == {("rule", "new"), ("rule", "edit"), ("thread", "new"), ("thread", "edit")}
    for inputs in forms.values():
        for field in inputs.values():
            assert field["label"] == field["labels"]["en"]
            assert set(field["labels"]) == {"en", "de", "ru"}

    days = forms["thread", "new"]["days"]
    assert days["choices"] == ["1", "3", "7", "30"]
    assert set(days["choices_texts"]) == set(days["choices"])
    assert days["choices_texts"]["7"] == {
        "en": "last 7 days", "de": "letzte 7 Tage", "ru": "последние 7 дней",
    }


def test_articles_page_a_topics_sources_and_nothing_else(client):
    from hmcontract import views_errors
    hold(BURN)
    build(client)
    assert views_errors(client.get("/api/hm/views", headers=auth("anna")).json(),
                        client.get("/.well-known/hm-app.json").json()) == []
    t = by_title(client)
    harbour, orchard = str(t["Harbour"]["id"]), str(t["Orchard"]["id"])
    first = client.get(f"/api/hm/articles?topic={harbour}&limit=3", headers=auth("anna")).json()
    rest = client.get(f"/api/hm/articles?topic={harbour}&limit=3&after={first['next']}", headers=auth("anna")).json()
    got = first["items"] + rest["items"]
    assert len(first["items"]) == 3 and rest["next"] is None and len(got) == 4
    assert {a["publisher"] for a in got} == {"A", "B", "C", "D"} and all(a["topic"] == f"hm://hmnews/topic/{harbour}" for a in got)
    assert all(a["url"].startswith("https://") and a["url"].endswith("/harbour") and a["published"] for a in got)
    assert set(got[0]) == {"id", "title", "publisher", "published", "url", "topic"}   # no body, no excerpt
    one = client.get(f"/api/hm/articles/{got[0]['id']}", headers=auth("anna")).json()
    assert one == got[0]
    assert all(a["topic"] == f"hm://hmnews/topic/{orchard}" for a in
               client.get(f"/api/hm/articles?topic={orchard}", headers=auth("anna")).json()["items"])
    assert len(client.get("/api/hm/articles", headers=auth("anna")).json()["items"]) == 9
    assert client.get("/api/hm/articles?topic=999", headers=auth("anna")).status_code == 404
    assert client.get("/api/hm/articles?topic=x", headers=auth("anna")).status_code == 404
    assert client.get(f"/api/hm/articles?topic={harbour}&after=x", headers=auth("anna")).status_code == 400
    assert client.get("/api/hm/articles/999", headers=auth("anna")).status_code == 404
    assert client.get("/api/hm/articles").status_code == 401
    client.conn.execute("INSERT INTO topics (model, vsum, n, title, first_at, last_join_at, created_at) "
                        "VALUES ('m', x'00', 0, 'Empty', 0, 0, 0)")
    empty = client.conn.execute("SELECT id FROM topics WHERE title = 'Empty'").fetchone()[0]
    assert client.get(f"/api/hm/articles?topic={empty}", headers=auth("anna")).json() == {"items": [], "next": None}
