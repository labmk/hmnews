"""Who gets in (contract §3): HMC's token from the header or the cookie, the level from its `apps`
claim on every request; Feeds is for admins; the governor is no person."""
import hmc
import pytest
from conftest import AUD, JWKS, auth
from fastapi.testclient import TestClient
from hmc import sign_in
from hmnews import carrier, mount, routing
from hmnews.main import create_app

PAGE = {"accept": "text/html"}


def test_no_token_is_401_on_the_api_and_a_page_goes_to_hmcs_sign_in(client):
    assert client.get("/api/version").status_code == 401
    r = client.get("/", headers=PAGE, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/_hmc/login?next=/"


def test_the_mounted_app_sends_the_way_back_with_its_base(mounted):
    r = mounted.get("/hmnews/feeds", headers=PAGE, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/_hmc/login?next=/hmnews/feeds"


def test_a_token_without_an_hmnews_entry_is_403(client):
    assert client.get("/api/version", headers=auth("stranger")).status_code == 403
    assert client.get("/api/version", headers=auth("hmc", level="admin")).status_code == 403


def test_members_read_admins_manage(client):
    assert client.get("/", headers=auth("anna")).status_code == 200
    assert client.get("/feeds", headers=auth("anna")).status_code == 403
    assert client.get("/feeds.opml", headers=auth("anna")).status_code == 403
    assert client.post("/feeds", headers=auth("anna"), data={"url": "https://x.test/rss"}).status_code == 403
    assert client.get("/feeds", headers=auth("boss")).status_code == 200
    sign_in(client, "boss", "admin")   # the cookie path, not only the header (spec §3)
    assert client.get("/feeds").status_code == 200


def test_a_form_post_with_no_session_answers_a_page_with_the_way_back(client):
    r = client.post("/feeds", data={"url": "https://x.test/rss"})
    assert r.status_code == 401 and "/_hmc/login?next=" in r.text


def test_a_cross_site_post_is_refused(client):
    r = client.post("/feeds", headers={**auth("boss"), "origin": "https://evil.test"}, data={"url": "https://x.test/"})
    assert r.status_code == 403


def test_a_second_install_is_its_own_app(tmp_path, monkeypatch):
    """Contract 2.23 §2 rule 8: under /hmnews2 the name is hmnews2 everywhere, and a grant of the
    first install opens nothing here."""
    monkeypatch.setattr(mount, "BASE", "/hmnews2")
    monkeypatch.setattr(mount, "NAME", "hmnews2")
    monkeypatch.setattr(mount, "DISPLAY", "HMNews <Anna>")
    app = create_app(tmp_path, JWKS, AUD)
    with TestClient(app) as c:
        d = c.get("/hmnews2/.well-known/hm-app.json").json()
        assert d["app"] == "hmnews2" and d["base_path"] == "/hmnews2"
        assert c.get("/hmnews2/api/version", headers=auth("boss")).status_code == 403
        own = {"Authorization": "Bearer " + hmc.token("boss", None, apps={"hmnews2": "admin"})}
        page = c.get("/hmnews2/about", headers=own).text
        assert "/_hmc/registry/hmnews2" in page and "HMNews &lt;Anna&gt;</title>" in page and "<Anna>" not in page
        assert carrier.uri(1) == "hm://hmnews2/digest/1"
        conn = app.state.conn
        conn.execute("INSERT INTO carried (topic, version, kind, sha256, body, at) VALUES (1, 1, 'other', 'x', x'7b7d', 1)")
        assert routing.carried(conn, "hm://hmnews2/digest/1")["id"] == 1
        with pytest.raises(routing.NotFound):   # the first install's uri
            routing.carried(conn, "hm://hmnews/digest/1")
