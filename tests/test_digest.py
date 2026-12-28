"""The digest JSON validates, every fact cites an article, `none`
shows headlines; the RSS validates as RSS 2.0; a request carrying a global address answers 404."""
import re
import xml.etree.ElementTree as ET

import feedparser
from fastapi.testclient import TestClient

from conftest import AUD, JWKS, auth, hold
from fake_web import article, embed
from hmnews import digest, feeds, models, topics, worker
from hmnews.main import create_app
from test_topics import LOCAL, NOW, _read, build, by_title

BOTH = {**LOCAL, "ai_extract": {"backend": "ollama", "model": "qwen3:30b", "endpoint": None}}


class Model:
    """A stand-in for the gateway call (`models.generate_json`): answers from the excerpt ids in the
    prompt, or what a test queues. Each queued answer is one rung of the ladder: `check` rejects it
    and the next is tried, and Invalid when none is left."""
    def __init__(self, *answers):
        self.answers, self.prompts, self.jobs, self.queued = list(answers), [], [], bool(answers)

    def __call__(self, prompt, job, check=None):
        self.prompts.append(prompt)
        self.jobs.append(job)
        while self.answers:
            a = self.answers.pop(0)
            if isinstance(a, Exception):
                raise a
            if check is None or not check(a):
                return a, 5, "ollama/qwen3:30b"
        if self.queued:
            raise models.Invalid("no model gave a usable answer")
        ids = [int(i) for i in re.findall(r"^\[(\d+)\]", prompt, re.M)]
        subject = re.search(r"^\[\d+\] (\w+)", prompt, re.M).group(1)
        return {"headline": f"{subject} digest", "summary": f"What the sources say about {subject}.",
                "facts": [{"text": "A fact from two excerpts.", "from": ids[:2]},
                          {"text": "A fact citing nothing given.", "from": [999999]}],
                "where": "Nordhaven", "who": ["The council"]}, 5, "ollama/qwen3:30b"


def digest_all(client, model, now=NOW):
    while digest.write_one(client.conn, now, model):
        pass


def test_digest_validates_and_every_fact_cites(client):
    hold(BOTH)
    build(client)
    model = Model()
    digest_all(client, model)
    t = by_title(client)
    assert t["Orchard"]["digest_version"] == 1 and t["Harbour"]["digest_version"] == 1
    d = digest.of(t["Harbour"])
    assert d["headline"] == "Harbour digest" and len(d["facts"]) == 1   # the uncited fact is dropped
    ids = {r[0] for r in client.conn.execute("SELECT id FROM items")}
    assert set(d["facts"][0]["from"]) <= ids
    assert 'with the code "en"' in model.prompts[0] and model.prompts[0].count("\n[") <= digest.HEADS
    assert len(model.prompts) == 3   # one call per topic, never per article
    page = client.get(f"/topics/{t['Harbour']['id']}", headers=auth("anna")).text
    assert "Harbour digest" in page and "Machine-written" in page and "A fact from two excerpts." in page
    assert "machine-written" in client.get("/", headers=auth("anna")).text


def test_an_unusable_answer_climbs_the_ladder_then_the_topic_says_why(client):
    hold(BOTH)
    build(client)
    tid = by_title(client)["Harbour"]["id"]
    model = Model({"headline": ""}, {"headline": "Second rung", "summary": "Fine."})   # the first rung's answer fails check
    assert digest.write_one(client.conn, NOW, model)
    assert digest.of(client.conn.execute("SELECT * FROM topics WHERE id = ?", (tid,)).fetchone())["headline"] == "Second rung"
    assert model.jobs == [f"topic:{tid}:1"]   # one job per digest, the ladder is HMC's
    model = Model({"headline": ""}, {"summary": "no headline"})
    assert digest.write_one(client.conn, NOW, model)   # the next due topic: no rung gave a usable answer
    bad = client.conn.execute("SELECT * FROM topics WHERE digest_error IS NOT NULL").fetchone()
    assert bad["digest"] is None and bad["digest_articles"] > 0
    page = client.get(f"/topics/{bad['id']}", headers=auth("anna")).text
    assert "could not be used" in page and "rel=\"noopener noreferrer\"" in page   # headlines still there


def test_a_hosted_model_writes_digests(client):
    hold({**LOCAL, "ai_extract": {"backend": "anthropic", "model": "claude-haiku-5-5", "endpoint": None}})
    build(client)
    digest_all(client, Model())
    assert by_title(client)["Harbour"]["digest_version"] == 1


def test_a_purpose_HMC_says_is_off_writes_nothing(client):
    hold(BOTH)
    build(client)
    assert not digest.write_one(client.conn, NOW, Model(models.Off("off")))
    assert client.conn.execute("SELECT count(*) FROM topics WHERE digest IS NOT NULL OR digest_error IS NOT NULL").fetchone()[0] == 0


def test_without_a_model_topics_show_headlines_and_say_why(client):
    hold(LOCAL)
    build(client)
    assert not digest.write_one(client.conn, NOW, Model())
    tid = by_title(client)["Harbour"]["id"]
    assert "digests need a model" in client.get(f"/topics/{tid}", headers=auth("anna")).text


def test_a_grown_topic_gets_a_new_digest_version(client):
    hold(BOTH)
    build(client)
    digest_all(client, Model())
    w = client.web
    w.feed("https://e.test/rss", "E", [{"title": f"Orchard report from e{i}", "link": f"https://e.test/o{i}"}
                                       for i in range(2)])
    for i in range(2):
        w.put(f"https://e.test/o{i}", article("orchard", variant=20 + i))
    feeds.add(client.conn, "https://e.test/rss")
    f = w.fetcher()
    while _read(client, f, NOW):
        pass
    while topics.embed_one(client.conn, NOW, embed):
        pass
    topics.refresh_due(client.conn, NOW + 1)
    digest_all(client, Model())
    assert by_title(client)["Orchard"]["digest_version"] == 2


def test_digest_rss_is_rss_2_and_carries_no_article_text(client):
    hold(BOTH)
    build(client)
    digest_all(client, Model())
    r = client.get("/feeds/digest.xml")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/rss+xml")
    root = ET.fromstring(r.content)
    ch = root.find("channel")
    assert root.tag == "rss" and root.get("version") == "2.0"
    assert all(ch.find(k) is not None and ch.find(k).text for k in ("title", "link", "description"))
    items = ch.findall("item")
    assert len(items) == 3
    for it in items:
        assert it.find("title").text and it.find("description").text and it.find("pubDate").text
        assert it.find("guid").get("isPermaLink") == "false" and re.fullmatch(r"hmnews-topic-\d+-v1", it.find("guid").text)
    parsed = feedparser.parse(r.content)
    assert not parsed.bozo and parsed.version == "rss20" and len(parsed.entries) == 3
    assert "Part 1 of the" not in r.text   # the articles' own text never leaves
    assert "Machine-written digest" in r.text


def test_digest_rss_is_lan_only(tmp_path, web):
    app = create_app(tmp_path, JWKS, AUD, fetcher=web.fetcher)
    with TestClient(app, client=("10.0.0.5", 1)) as lan:
        assert lan.get("/feeds/digest.xml").status_code == 200
        assert lan.get("/feeds/digest.xml", headers={"x-forwarded-for": "1.1.1.1"}).status_code == 404
    with TestClient(app, client=("2a00:1450::1", 1)) as wan:
        assert wan.get("/feeds/digest.xml").status_code == 404


def test_the_dashboard_feed_takes_the_digests_headline(client):
    hold(BOTH)
    build(client)
    digest_all(client, Model())
    heads = [i["headline"] for i in client.get("/feeds/dash.json").json()["items"]]
    assert heads[:2] == ["Harbour digest", "Rail digest"]


def test_the_worker_digests_after_it_embeds(client, monkeypatch):
    hold(BOTH)
    monkeypatch.setattr(models, "embed", embed)
    build(client)
    assert worker.digest_step(client.conn, NOW, Model())
