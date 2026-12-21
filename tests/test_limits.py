"""Abuse limits of the HTTP gateway (roadmap step P.9)."""

from __future__ import annotations

import datetime
import threading
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from test_server import Clock, events, offline, say  # noqa: E402

from deptbot.server import create_app, visitor_key  # noqa: E402

T = "siti-veloci"


def setup(clock=None, client_ip="1.1.1.1", **server):
    config = offline("configs/siti-veloci.yaml", **server)
    slept = []

    async def sleep(seconds):
        slept.append(seconds)
        clock.now += seconds

    clock = clock or Clock()
    app_day = [datetime.date(2026, 1, 1)]
    app = create_app([config], clock=clock, sleep=sleep, today=lambda: app_day[0])
    calls = []
    orchestrator = app.state.tenants[T].orchestrator
    handle = orchestrator.handle
    orchestrator.handle = lambda text, session: calls.append(text) or handle(text, session)
    return SimpleNamespace(c=TestClient(app, client=(client_ip, 1)), app=app, clock=clock,
                           config=config, slept=slept, calls=calls, day=app_day)


def open_session(c) -> str:
    r = c.post(f"/v1/{T}/sessions")
    assert r.status_code == 200, r.text
    return r.json()["session_id"]


def post(c, sid, **body):
    return c.post(f"/v1/{T}/sessions/{sid}/messages", json=body)


def test_default_rate_is_ten_per_minute():
    s = setup()
    sid = open_session(s.c)  # counts as one
    for _ in range(9):
        assert post(s.c, sid, text="quanto costa?").status_code == 200
    assert post(s.c, sid, text="quanto costa?").status_code == 429
    s.clock.now += 61
    assert post(s.c, sid, text="quanto costa?").status_code == 200


def test_no_delay_by_default():
    s = setup()
    say(s.c, T, open_session(s.c), "quanto costa?")
    assert s.slept == []


def test_reply_waits_for_the_configured_time():
    s = setup(reply_delay_seconds=3)
    say(s.c, T, open_session(s.c), "quanto costa?")
    assert s.slept == [3]


def test_model_time_counts_towards_the_delay():
    s = setup(reply_delay_seconds=3)
    orchestrator = s.app.state.tenants[T].orchestrator

    def slow(text, session):
        s.clock.now += 2
        return "ok"
    orchestrator.handle = slow
    say(s.c, T, open_session(s.c), "ciao")
    assert s.slept == [1]


def test_message_sent_before_the_delayed_reply_is_refused():
    s = setup(reply_delay_seconds=3)
    sid = open_session(s.c)
    say(s.c, T, sid, "quanto costa?")
    s.clock.now -= 1  # one second before the reply is due
    assert post(s.c, sid, text="e i tempi?").status_code == 429
    assert s.calls == ["quanto costa?"]
    s.clock.now += 1
    assert post(s.c, sid, text="e i tempi?").status_code == 200


def test_parallel_message_in_the_same_session_is_refused():
    s = setup()
    sid = open_session(s.c)
    started, release = threading.Event(), threading.Event()

    def blocked(text, session):
        started.set()
        release.wait(5)
        return "ok"
    s.app.state.tenants[T].orchestrator.handle = blocked
    first = []
    thread = threading.Thread(target=lambda: first.append(post(s.c, sid, text="uno")))
    thread.start()
    try:
        assert started.wait(5)
        assert post(s.c, sid, text="due").status_code == 429
    finally:
        release.set()
        thread.join(5)
    assert first[0].status_code == 200


def test_session_limit_answers_without_the_model():
    s = setup(messages_per_session=2)
    sid = open_session(s.c)
    say(s.c, T, sid, "quanto costa?")
    say(s.c, T, sid, "quanto costa?")
    reply, _ = say(s.c, T, sid, "quanto costa?")
    assert reply == s.config.limit_reply
    assert len(s.calls) == 2
    reply, _ = say(s.c, T, open_session(s.c), "quanto costa?")
    assert "299" in reply


def test_daily_limit_stops_the_model_until_the_next_day():
    s = setup(messages_per_day=2)
    sid = open_session(s.c)
    other = TestClient(s.app, client=("2.2.2.2", 1))
    say(s.c, T, sid, "quanto costa?")
    say(s.c, T, sid, "quanto costa?")
    reply, _ = say(other, T, open_session(other), "quanto costa?")
    assert reply == s.config.limit_reply
    assert len(s.calls) == 2
    s.day[0] = datetime.date(2026, 1, 2)
    reply, _ = say(s.c, T, sid, "quanto costa?")
    assert "299" in reply


def test_one_visitor_cannot_use_up_the_day():
    s = setup(messages_per_day=10, messages_per_visitor_per_day=2)
    sid = open_session(s.c)
    for _ in range(5):
        say(s.c, T, sid, "quanto costa?")
    assert len(s.calls) == 2
    other = TestClient(s.app, client=("2.2.2.2", 1))
    reply, _ = say(other, T, open_session(other), "quanto costa?")
    assert "299" in reply


def test_menu_button_works_above_the_limit():
    s = setup(messages_per_day=1)
    sid = open_session(s.c)
    say(s.c, T, sid, "voglio essere ricontattato")
    (_, delta), (_, final) = events(post(s.c, sid, action="exit"))
    assert delta["text"] == s.config.exit_reply
    assert final["department"] is None


def test_open_sessions_are_bounded():
    s = setup(max_open_sessions=2)
    used = open_session(s.c)
    say(s.c, T, used, "quanto costa?")
    empty = open_session(s.c)
    third = open_session(s.c)  # takes the place of the empty one
    assert len(s.app.state.sessions) == 2
    assert post(s.c, empty, text="ciao").status_code == 404
    say(s.c, T, third, "quanto costa?")
    assert s.c.post(f"/v1/{T}/sessions").status_code == 503
    s.clock.now += 31 * 60  # expired sessions make room
    open_session(s.c)
    assert len(s.app.state.sessions) == 1


def test_rate_limiter_forgets_old_visitors():
    s = setup()
    for i in range(20):
        s.app.state.rate.allow(T, f"10.0.0.{i}", 10)
    s.clock.now += 61
    s.app.state.rate.allow(T, "x", 10)
    assert len(s.app.state.rate._hits) == 1


@pytest.mark.parametrize("host, key", [
    ("1.2.3.4", "1.2.3.4"),
    ("::ffff:1.2.3.4", "1.2.3.4"),
    ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
    ("2001:db8:1:2:bbbb::9", "2001:db8:1:2::/64"),
    ("testclient", "testclient"),
])
def test_visitor_key(host, key):
    assert visitor_key(SimpleNamespace(client=SimpleNamespace(host=host))) == key


def test_trusted_proxies_give_the_visitor_ip():
    """Two visitors behind one proxy are told apart, only if it is trusted."""
    middleware = pytest.importorskip("uvicorn.middleware.proxy_headers")
    for trusted, statuses in (("10.0.0.0/8", [200, 200]), ("127.0.0.1", [200, 429])):
        app = create_app([offline("configs/siti-veloci.yaml", messages_per_minute=1)])
        proxied = middleware.ProxyHeadersMiddleware(app, trusted_hosts=trusted)
        c = TestClient(proxied, client=("10.0.0.5", 1))
        assert [c.post(f"/v1/{T}/sessions", headers={"X-Forwarded-For": ip}).status_code
                for ip in ("1.1.1.1", "2.2.2.2")] == statuses
