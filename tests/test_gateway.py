"""`text.extract` and `embed.text` go through HMC's gateway (hmnews/hmai.py, contract 2.19 to 2.21): an HTTP
stand-in for `POST /_hmc/ai/run` and `/_hmc/ai/embed` answers what a test queues and records what it was sent."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from hmnews import hmai, models

KEY = "hma_" + "t" * 43


class Hmc:
    def __init__(self):
        self.replies, self.seen = [], []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.seen.append({"path": self.path, "auth": self.headers["Authorization"], **body})
                status, out = outer.replies.pop(0)
                data = json.dumps(out).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def ok(output: dict | str, rung="basic", nxt=None):
    return 200, {"output": output if isinstance(output, str) else json.dumps(output), "rung": rung,
                 "model": "ollama/qwen3:30b", "usage": {"in": 1, "out": 1}, "cost": None, "next": nxt}


@pytest.fixture
def hmc(monkeypatch):
    h = Hmc()
    monkeypatch.setattr(models, "_GATE", [hmai.Gateway(h.url, KEY, timeout=5)])
    yield h
    h.server.shutdown()


def test_a_call_sends_purpose_job_and_input_and_answers_the_model(hmc):
    hmc.replies = [ok({"headline": "H"})]
    got, ms, model = models.generate_json("Write it.", "topic:7:1")
    assert got == {"headline": "H"} and model == "ollama/qwen3:30b" and ms >= 0
    sent = hmc.seen[0]
    assert (sent["path"], sent["auth"], sent["purpose"], sent["job"], sent["rung"]) == (
        "/_hmc/ai/run", f"Bearer {KEY}", "text.extract", "topic:7:1", "basic")
    assert sent["input"] == {"prompt": "Write it.", "format": "json"}


def test_an_answer_the_app_rejects_climbs_to_the_next_rung(hmc):
    hmc.replies = [ok({"headline": ""}, nxt="advanced"), ok({"headline": "H"}, rung="advanced")]
    got, _, _ = models.generate_json("p", "topic:7:1", lambda g: "" if g["headline"] else "no headline")
    assert got == {"headline": "H"}
    assert [s["rung"] for s in hmc.seen] == ["basic", "next"] and {s["job"] for s in hmc.seen} == {"topic:7:1"}


def test_failures_end_as_invalid_unavailable_or_off(hmc):
    hmc.replies = [(422, {"error": "unusable", "why": "not JSON", "attempts": []})]
    with pytest.raises(models.Invalid, match="not JSON"):
        models.generate_json("p", "j")
    hmc.replies = [ok({"headline": ""}, nxt=None)]   # rejected at the top of the ladder
    with pytest.raises(models.Invalid, match="no headline"):
        models.generate_json("p", "j", lambda g: "no headline")
    hmc.replies = [(409, {"error": "no_model"})]
    with pytest.raises(models.Off):
        models.generate_json("p", "j")
    hmc.replies = [(403, {"error": "forbidden"})]
    with pytest.raises(models.Unavailable, match="refused"):
        models.generate_json("p", "j")


def test_an_unreachable_hmc_or_no_address_is_unavailable(monkeypatch):
    monkeypatch.setattr(models, "_GATE", [hmai.Gateway("http://127.0.0.1:9", KEY, timeout=2)])
    with pytest.raises(models.Unavailable):
        models.generate_json("p", "j")
    monkeypatch.setattr(models, "_GATE", [None])
    with pytest.raises(models.Unavailable, match="no HMC address"):
        models.generate_json("p", "j")


def test_embed_goes_through_the_gateway_and_maps_its_refusals(hmc):
    local = {"backend": "ollama", "model": "m", "endpoint": None}
    hmc.replies = [(200, {"vectors": [[3.0, 4.0]], "model": "ollama/m"})]
    assert models.embed(local, "hi") == [0.6, 0.8]
    sent = hmc.seen[0]
    assert (sent["path"], sent["auth"], sent["purpose"], sent["input"]) == (
        "/_hmc/ai/embed", f"Bearer {KEY}", "embed.text", {"texts": ["hi"]})
    assert sent["job"].startswith("embed:") and len(sent["job"]) == len("embed:") + 32
    hmc.replies = [(200, {"vectors": [[3.0, 4.0]], "model": "ollama/m"})]
    models.embed(local, "hi")
    assert hmc.seen[1]["job"] == sent["job"]   # the same text is the same item on HMC's meter
    for status, want in ((413, models.TooLong), (409, models.Off), (502, models.Unavailable)):
        hmc.replies = [(status, {"error": "x"})]
        with pytest.raises(want):
            models.embed(local, "hi")
    hmc.replies = [(200, {"vectors": [[0, 0]]})]
    with pytest.raises(models.Unavailable):
        models.embed(local, "hi")
    hmc.replies = [(200, {"vectors": []})]
    with pytest.raises(models.Unavailable, match="not an embedding"):
        models.embed(local, "hi")
    with pytest.raises(models.Unavailable, match="not offered"):
        models.embed({"backend": "openai", "model": "m"}, "hi")


def test_embed_without_a_gateway_is_unavailable(monkeypatch):
    monkeypatch.setattr(models, "_GATE", [None])
    with pytest.raises(models.Unavailable, match="no HMC address"):
        models.embed({"backend": "ollama", "model": "m"}, "hi")


def test_a_busy_machine_is_waited_for_and_is_no_failure(hmc, monkeypatch, caplog):
    from hmnews import worker
    monkeypatch.setattr(models._GATE[0], "patience", 0)
    monkeypatch.setattr(worker, "_embed_after", 0.0)
    monkeypatch.setattr(worker, "_digest_after", 0.0)
    busy = 503, {"error": "busy", "detail": "another model has the machine"}
    hmc.replies = [busy, busy]
    with pytest.raises(models.Busy):
        models.generate_json("p", "topic:7:1")
    with pytest.raises(models.Busy):
        models.embed({"backend": "ollama", "model": "m"}, "t")
    assert [s.get("rung") for s in hmc.seen][0] == "basic" and len(hmc.seen) == 2

    def raising(*a, **kw):
        raise models.Busy("busy")
    monkeypatch.setattr(worker.topics, "embed_one", raising)
    monkeypatch.setattr(worker.digest, "write_one", raising)
    now = worker.time.monotonic()
    assert worker.embed_step(None) is worker.digest_step(None) is False
    assert max(worker._embed_after, worker._digest_after) - now < 60 and not caplog.records
