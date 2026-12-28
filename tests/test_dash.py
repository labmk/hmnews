"""The LAN dashboard feed hmaut reads instead of its three Google News sensors (docs/architecture.md, Outputs):
the shape `sensor.common_rss_output` carries, and the LAN-only gate (kit integrations.md)."""
from fastapi.testclient import TestClient

from conftest import AUD, JWKS, hold
from fake_web import article
from hmnews import worker
from hmnews.main import create_app


def drain(c):
    f = c.web.fetcher()
    while worker.step(c.conn, f):
        pass


def setup(client):
    w = client.web
    w.feed("https://g.test/rss", "G", [{"title": f"World {i}", "link": f"https://g.test/w{i}"} for i in range(4)])
    w.feed("https://m.test/rss", "M", [{"title": "Markets [live]", "link": "https://m.test/m"}])
    for i, topic in enumerate(["harbour", "rail", "orchard", "harbour"]):
        w.put(f"https://g.test/w{i}", article(topic, words=300 + 200 * i))
    w.put("https://m.test/m", article("bonds"))
    client.post("/feeds", headers={"Authorization": "Bearer " + __import__("conftest").token("boss")},
                data={"url": "https://g.test/rss", "section": "World"})
    client.post("/feeds", headers={"Authorization": "Bearer " + __import__("conftest").token("boss")},
                data={"url": "https://m.test/rss", "section": "Investor"})
    drain(client)


def test_shape_and_order(client):
    setup(client)
    hold({"dash_sections": "Investor, World, Germany", "dash_per_section": 2})
    d = client.get("/feeds/dash.json").json()
    assert set(d) == {"items", "text", "updated"} and d["updated"].endswith("Z")
    assert [i["section"] for i in d["items"]] == ["Investor", "World", "World"]
    assert all(set(i) == {"section", "headline", "url"} for i in d["items"])
    assert d["text"].startswith("### Investor\n- [Markets (live)](https://m.test/m)\n\n### World\n- [")
    assert "Germany" not in d["text"]   # a section with nothing read is left out, as the automation did


def test_without_sections_every_section_by_name(client):
    setup(client)
    assert [i["section"] for i in client.get("/feeds/dash.json").json()["items"]][:1] == ["Investor"]


def test_the_gate_reads_every_address(tmp_path, web):
    app = create_app(tmp_path, JWKS, AUD, fetcher=web.fetcher)
    with TestClient(app, client=("10.0.0.5", 1)) as lan:
        assert lan.get("/feeds/dash.json").status_code == 200
        assert lan.get("/feeds/dash.json", headers={"x-forwarded-for": "192.168.1.4, 10.0.0.2"}).status_code == 200
        # Cloudflare appends: a caller's own private entry does not hide the public one
        assert lan.get("/feeds/dash.json", headers={"x-forwarded-for": "10.0.0.9, 8.8.8.8"}).status_code == 404
        assert lan.get("/feeds/dash.json", headers={"x-forwarded-for": "not-an-ip"}).status_code == 404
    with TestClient(app, client=("8.8.4.4", 1)) as wan:
        assert wan.get("/feeds/dash.json").status_code == 404
