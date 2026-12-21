"""HTTP gateway (roadmap step P.5).

The pilot's dialogues run again through the HTTP API, plus the gateway's own
rules: tenants, origins, limits, expiry, the exit action.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from deptbot import load_tenant  # noqa: E402
from deptbot.defaults import MemoryOutput  # noqa: E402
from deptbot.server import create_app  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HTTP_DIALOGUES = sorted((ROOT / "tests" / "dialogues" / "siti-veloci").glob("*.yaml")) + \
    sorted((ROOT / "tests" / "dialogues" / "form").glob("*.yaml"))


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def offline(path: str, **server):
    """A tenant config with the mock LLM and memory outputs, as in dialogues."""
    config = load_tenant(str(ROOT / path))
    config.components["llm"], config.llm_options = "default", {}
    for output in config.outputs.values():
        if output.type != "memory":
            output.type, output.options = "memory", {}
    for key, value in server.items():
        setattr(config.server, key, value)
    return config


def client(*configs, clock=None) -> TestClient:
    return TestClient(create_app(list(configs), clock=clock or Clock()))


def events(response) -> list[tuple[str, dict]]:
    out = []
    for block in response.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n"))
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def say(c: TestClient, tenant: str, sid: str, text: str, **headers):
    r = c.post(f"/v1/{tenant}/sessions/{sid}/messages", json={"text": text}, headers=headers)
    assert r.status_code == 200, r.text
    (e1, delta), (e2, final) = events(r)
    assert (e1, e2) == ("delta", "final")
    return delta["text"], final["department"]


@pytest.mark.parametrize("path", HTTP_DIALOGUES, ids=lambda p: p.stem)
def test_dialogue_over_http(path):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    config = offline(data["config"])
    clock = Clock()
    c = client(config, clock=clock)
    MemoryOutput.sent.clear()
    sid = c.post(f"/v1/{config.tenant}/sessions").json()["session_id"]
    for turn in data["turns"]:
        clock.now += 10  # a person's pace; the rate limit has its own tests
        reply, department = say(c, config.tenant, sid, turn["user"])
        expect = turn.get("expect") or {}
        if "department" in expect:
            assert department == expect["department"], (turn["user"], reply)
        for text in expect.get("reply_contains") or []:
            assert text in reply, (turn["user"], reply)


def test_create_session_returns_welcome():
    config = offline("configs/siti-veloci.yaml")
    r = client(config).post("/v1/siti-veloci/sessions")
    assert r.status_code == 200
    assert r.json()["welcome"] == config.welcome
    assert len(r.json()["session_id"]) >= 20


def test_unknown_tenant_is_404():
    assert client(offline("configs/siti-veloci.yaml")).post("/v1/nope/sessions").status_code == 404


def test_session_of_another_tenant_is_not_valid():
    c = client(offline("configs/siti-veloci.yaml"), offline("configs/demo.yaml"))
    sid = c.post("/v1/siti-veloci/sessions").json()["session_id"]
    r = c.post(f"/v1/negozio-demo/sessions/{sid}/messages", json={"text": "ciao"})
    assert r.status_code == 404


def test_origin_not_allowed_is_403():
    config = offline("configs/siti-veloci.yaml", allowed_origins=["https://www.example.com"])
    c = client(config)
    ok = c.post("/v1/siti-veloci/sessions", headers={"Origin": "https://www.example.com"})
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == "https://www.example.com"
    bad = c.post("/v1/siti-veloci/sessions", headers={"Origin": "https://evil.example"})
    assert bad.status_code == 403


def test_message_too_long_is_413():
    c = client(offline("configs/siti-veloci.yaml", max_message_chars=10))
    sid = c.post("/v1/siti-veloci/sessions").json()["session_id"]
    r = c.post(f"/v1/siti-veloci/sessions/{sid}/messages", json={"text": "x" * 11})
    assert r.status_code == 413


def test_rate_limit_is_429():
    c = client(offline("configs/siti-veloci.yaml", messages_per_minute=3))
    sid = c.post("/v1/siti-veloci/sessions").json()["session_id"]  # 1
    say(c, "siti-veloci", sid, "quanto costa?")                     # 2
    say(c, "siti-veloci", sid, "e i tempi?")                        # 3
    r = c.post(f"/v1/siti-veloci/sessions/{sid}/messages", json={"text": "ciao"})
    assert r.status_code == 429


def test_idle_session_expires():
    clock = Clock()
    c = client(offline("configs/siti-veloci.yaml", session_idle_minutes=30), clock=clock)
    sid = c.post("/v1/siti-veloci/sessions").json()["session_id"]
    clock.now += 29 * 60
    say(c, "siti-veloci", sid, "quanto costa?")
    clock.now += 31 * 60
    r = c.post(f"/v1/siti-veloci/sessions/{sid}/messages", json={"text": "ciao"})
    assert r.status_code == 404


def test_exit_action_leaves_the_form():
    c = client(offline("configs/siti-veloci.yaml"))
    sid = c.post("/v1/siti-veloci/sessions").json()["session_id"]
    _, department = say(c, "siti-veloci", sid, "voglio essere ricontattato")
    assert department == "contatto"
    r = c.post(f"/v1/siti-veloci/sessions/{sid}/messages", json={"action": "exit"})
    (_, delta), (_, final) = events(r)
    assert final["department"] is None


def test_history_is_bounded():
    config = offline("configs/siti-veloci.yaml", history_messages=4)
    app = create_app([config], clock=Clock())
    c = TestClient(app)
    sid = c.post("/v1/siti-veloci/sessions").json()["session_id"]
    for _ in range(5):
        say(c, "siti-veloci", sid, "quanto costa?")
    entry = app.state.sessions.get("siti-veloci", sid, 3600)
    assert len(entry.session.history) == 4


def test_deleted_session_is_gone():
    c = client(offline("configs/siti-veloci.yaml"))
    sid = c.post("/v1/siti-veloci/sessions").json()["session_id"]
    assert c.delete(f"/v1/siti-veloci/sessions/{sid}").status_code == 204
    r = c.post(f"/v1/siti-veloci/sessions/{sid}/messages", json={"text": "ciao"})
    assert r.status_code == 404


def test_widget_config_and_script_are_served():
    config = offline("configs/siti-veloci.yaml", privacy_url="https://example.com/privacy")
    c = client(config)
    cfg = c.get("/v1/siti-veloci/widget-config").json()
    assert cfg["privacy_url"] == "https://example.com/privacy"
    assert c.get("/widget.js").status_code == 200
    assert c.get("/healthz").json() == {"ok": True}


def test_demo_page_only_when_asked():
    config = offline("configs/siti-veloci.yaml")
    assert client(config).get("/demo/siti-veloci").status_code == 404
    page = TestClient(create_app([config], demo=True)).get("/demo/siti-veloci")
    assert page.status_code == 200
    assert 'data-tenant="siti-veloci"' in page.text
