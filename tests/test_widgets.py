"""Widgets (contract 2.22 §11, hmnews/widgets.py), checked by hmcontract's own validator: Now's order,
muted topics left out, and nothing marked read."""
from conftest import auth, hold
from hmcontract import widgets_errors
from test_rules import add
from test_topics import LOCAL, build, by_title

A = auth("anna")


def rows(client, h=A):
    body = client.get("/api/hm/widgets", headers=h).json()
    assert widgets_errors(body) == []
    return [r["text"].split()[0] for c in body["cards"] for r in c["data"]["rows"]]


def test_headlines_are_nows_and_fit_a_room(client):
    hold({**LOCAL, "burn_heat": 3})
    assert client.get("/api/hm/widgets").status_code == 401
    assert rows(client) == []
    build(client)
    assert client.get("/.well-known/hm-app.json").json()["widgets"] == "api/hm/widgets"
    assert rows(client)[0] == "Harbour" and set(rows(client)) == {"Harbour", "Rail", "Orchard"}
    card = client.get("/api/hm/widgets", headers=A).json()["cards"][0]
    assert card["sensitivity"] == "room"
    assert card["data"]["rows"][0]["uri"] == f"hm://hmnews/topic/{by_title(client)['Harbour']['id']}"
    assert client.conn.execute("SELECT count(*) FROM topic_reads").fetchone()[0] == 0
    add(client, words_any="orchard", do_feed="", do_mute="1")
    assert "Orchard" not in rows(client) and "Orchard" in rows(client, auth("ben"))
