"""Telegram channel (roadmap step P.11, ADR 0010)."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
import yaml

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from test_server import HTTP_DIALOGUES, Clock, offline, say  # noqa: E402

from deptbot.config import ConfigError, TelegramConfig, load_tenant  # noqa: E402
from deptbot.defaults import MemoryOutput  # noqa: E402
from deptbot.gateway import Gateway  # noqa: E402
from deptbot.server import create_app  # noqa: E402
from deptbot.telegram import (  # noqa: E402
    TelegramAPI, TelegramChannel, TelegramError, split_text, telegram_channels)

TOKEN = "123:secret-TOKEN"
CONFIG = "configs/siti-veloci.yaml"


class FakeAPI:
    def __init__(self):
        self.calls, self.errors = [], []

    def call(self, method, http_timeout=15, **params):
        self.calls.append((method, params))
        if method == "sendMessage" and self.errors:
            raise self.errors.pop(0)

    def sent(self, chat=1):
        return [p["text"] for m, p in self.calls if m == "sendMessage" and p["chat_id"] == chat]


def setup(config=None, **server):
    config = config or offline(CONFIG, **server)
    config.telegram = config.telegram or TelegramConfig()
    clock, slept = Clock(), []

    async def sleep(seconds):
        slept.append(seconds)
        clock.now += seconds

    gateway = Gateway([config], clock=clock)
    api = FakeAPI()
    channel = TelegramChannel(gateway, gateway.tenants[config.tenant], api, sleep)
    return SimpleNamespace(channel=channel, api=api, clock=clock, slept=slept,
                           gateway=gateway, config=config)


def update(text=None, chat=1, kind="private", **message):
    if text is not None:
        message["text"] = text
    return {"update_id": 1, "message": {"chat": {"id": chat, "type": kind}, **message}}


def deliver(s, *updates):
    """All the updates arrive together; returns when every reply is sent."""
    async def main():
        for u in updates:
            s.channel.receive(u)
        while s.channel._tasks:
            await asyncio.gather(*s.channel._tasks)
    asyncio.run(main())


def ask(s, text, chat=1):
    before = len(s.api.sent(chat))
    deliver(s, update(text, chat))
    return "\n".join(s.api.sent(chat)[before:])


@pytest.mark.parametrize("path", HTTP_DIALOGUES, ids=lambda p: p.stem)
def test_dialogue_over_telegram(path):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    s = setup(offline(data["config"]))
    MemoryOutput.sent.clear()
    for turn in data["turns"]:
        s.clock.now += 10
        reply = ask(s, turn["user"])
        for text in (turn.get("expect") or {}).get("reply_contains") or []:
            assert text in reply, (turn["user"], reply)


# -- commands ------------------------------------------------------------------------

def test_start_gives_welcome_notice_and_privacy_link():
    s = setup()
    reply = ask(s, "/start campagna-volantino")
    assert reply.startswith(s.config.welcome.strip())
    assert s.config.telegram.notice in reply
    assert "https://example.com/privacy" in reply


def test_start_forgets_the_conversation():
    s = setup()
    ask(s, "voglio essere ricontattato")
    ask(s, "/start")
    assert len(s.gateway.sessions) == 0
    assert "299" in ask(s, "quanto costa?")


def test_menu_leaves_the_form():
    s = setup()
    ask(s, "voglio essere ricontattato")
    assert ask(s, "/menu@siti_veloci_bot") == s.config.exit_reply
    assert "299" in ask(s, "quanto costa?")


def test_chats_do_not_share_a_conversation():
    s = setup()
    ask(s, "voglio essere ricontattato", chat=1)
    assert "299" in ask(s, "quanto costa?", chat=2)


def test_expired_session_starts_again():
    s = setup()
    ask(s, "voglio essere ricontattato")
    s.clock.now += 31 * 60
    assert "299" in ask(s, "quanto costa?")
    assert len(s.channel._sessions) == 1


def test_photo_is_not_supported_and_groups_are_ignored():
    s = setup()
    deliver(s, update(photo=[{}]))
    assert s.api.sent() == [s.config.telegram.unsupported_reply]
    deliver(s, update("quanto costa?", chat=-5, kind="group"))
    assert s.api.sent(-5) == []


# -- limits --------------------------------------------------------------------------

def test_messages_sent_together_are_answered_in_order():
    s = setup()
    deliver(s, update("quanto costa?"), update("voglio essere ricontattato"))
    first, second = s.api.sent()
    assert "299" in first
    assert "299" not in second


def test_flood_gets_one_warning():
    s = setup(messages_per_minute=2)
    deliver(s, *[update("quanto costa?") for _ in range(20)])
    sent = s.api.sent()
    assert len(sent) == 3
    assert sent.count(s.config.telegram.slow_down_reply) == 1


def test_waiting_messages_are_bounded():
    s = setup(messages_per_minute=100)
    deliver(s, *[update("quanto costa?") for _ in range(20)])
    assert len(s.api.sent()) == 5 + 1  # warning included


def test_reply_delay_applies_to_every_message():
    s = setup(reply_delay_seconds=3)
    deliver(s, update("quanto costa?"), update("quanto costa?"))
    assert s.slept == [3, 3]


def test_too_long_message_does_not_reach_the_model():
    s = setup(max_message_chars=10)
    assert ask(s, "x" * 11) == s.config.telegram.too_long_reply
    assert len(s.gateway.sessions) == 0


def test_start_does_not_reset_the_visitor_daily_limit():
    s = setup(messages_per_visitor_per_day=1)
    ask(s, "quanto costa?")
    ask(s, "/start")
    assert ask(s, "quanto costa?") == s.config.limit_reply.strip()


def test_too_many_open_sessions():
    s = setup(max_open_sessions=1)
    ask(s, "quanto costa?", chat=1)
    assert ask(s, "quanto costa?", chat=2) == s.config.error_reply


def test_unexpected_failure_answers_and_does_not_silence_the_chat():
    s = setup()
    orchestrator = s.channel.tenant.orchestrator
    handle, orchestrator.handle = orchestrator.handle, lambda *a: 1 / 0
    assert ask(s, "quanto costa?") == s.config.error_reply
    orchestrator.handle = handle
    assert "299" in ask(s, "quanto costa?")


# -- sending -------------------------------------------------------------------------

def test_send_waits_when_telegram_says_so():
    s = setup()
    s.api.errors = [TelegramError(429, "too many", retry_after=7)]
    assert "299" in ask(s, "quanto costa?")
    assert s.slept == [7]


def test_blocked_bot_is_not_retried():
    s = setup()
    s.api.errors = [TelegramError(403, "blocked")]
    ask(s, "quanto costa?")
    assert len(s.api.sent()) == 1


def test_split_text():
    assert split_text("ciao") == ["ciao"]
    assert split_text("") == []
    assert split_text("uno due\ntre quattro", 12) == ["uno due", "tre quattro"]
    assert split_text("a" * 25, 10) == ["a" * 10, "a" * 10, "a" * 5]


# -- start-up and the real client ----------------------------------------------------

def test_token_never_goes_in_the_config(tmp_path):
    text = open(CONFIG, encoding="utf-8").read().replace(
        "token_env: TELEGRAM_BOT_TOKEN", f'token_env: "{TOKEN}"')
    path = tmp_path / "c.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as e:
        load_tenant(str(path))
    assert "BotFather" in str(e.value) and "secret" not in str(e.value)


def test_channels_need_a_token_each(monkeypatch, capsys):
    a, b = offline(CONFIG), offline("configs/massimo-manarini.yaml")
    gateway = Gateway([a, b, offline("configs/demo.yaml")])
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert telegram_channels(gateway, TelegramAPI) == []
    assert "spento" in capsys.readouterr().out
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "not a secret token")
    with pytest.raises(ConfigError) as e:
        telegram_channels(gateway, TelegramAPI)
    assert "not a secret" not in str(e.value)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    with pytest.raises(ConfigError, match="stesso bot"):
        telegram_channels(gateway, TelegramAPI)
    b.telegram.token_env = "OTHER"
    monkeypatch.setenv("OTHER", "456:other")
    assert [c.name for c in telegram_channels(gateway, TelegramAPI)] == \
        ["siti-veloci", "massimo-manarini"]


class FakeTelegram:
    """Telegram's HTTP side: a queue of updates, confirmed through `offset`."""

    def __init__(self):
        self.updates, self.requests, self.poll_errors = [], [], []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                method = self.path.rsplit("/", 1)[1]
                fake.requests.append((self.path, body))
                status, answer = 200, {"ok": True, "result": True}
                if not self.path.startswith(f"/bot{TOKEN}/"):
                    status, answer = 401, {"ok": False, "description": "Unauthorized"}
                elif method == "getMe":
                    answer["result"] = {"username": "siti_veloci_bot"}
                elif method == "getUpdates" and fake.poll_errors:
                    status = fake.poll_errors.pop(0)
                    answer = {"ok": False, "description": "no"}
                elif method == "getUpdates":
                    fake.updates = [u for u in fake.updates if u["update_id"] >= body["offset"]]
                    answer["result"] = fake.updates
                    if not fake.updates:
                        time.sleep(0.02)
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def bodies(self, method):
        return [b for p, b in list(self.requests) if p.endswith("/" + method)]


@pytest.fixture
def telegram():
    fake = FakeTelegram()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


def wait_for(condition):
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def test_served_next_to_the_website_with_one_daily_cap(telegram, monkeypatch, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    config = offline(CONFIG, messages_per_day=2)
    app = create_app([config], telegram_api=lambda t: TelegramAPI(t, telegram.url))
    telegram.poll_errors = [502]  # a passing failure
    telegram.updates = [{**update("quanto costa?"), "update_id": 41}]
    with TestClient(app) as web:
        wait_for(lambda: telegram.bodies("sendMessage"))
        wait_for(lambda: any(b["offset"] == 42 for b in telegram.bodies("getUpdates")))
        sid = web.post("/v1/siti-veloci/sessions").json()["session_id"]
        assert "299" in say(web, "siti-veloci", sid, "quanto costa?")[0]
        assert say(web, "siti-veloci", sid, "quanto costa?")[0] == config.limit_reply
    assert len(telegram.bodies("sendMessage")) == 1  # answered once
    assert "299" in telegram.bodies("sendMessage")[0]["text"]
    assert [c["command"] for c in telegram.bodies("setMyCommands")[0]["commands"]] == \
        ["start", "menu", "privacy"]
    assert "https://t.me/siti_veloci_bot" in capsys.readouterr().out


def test_refused_token_stops_telegram_and_is_not_shown(telegram, monkeypatch, capsys, caplog):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "9:wrong")
    app = create_app([offline(CONFIG)], telegram_api=lambda t: TelegramAPI(t, telegram.url))
    out = []
    with TestClient(app) as web:
        wait_for(lambda: out.append(capsys.readouterr().out) or "rifiutato" in "".join(out))
        assert web.get("/healthz").status_code == 200
    assert "wrong" not in "".join(out) + caplog.text


def test_errors_never_contain_the_token():
    with pytest.raises(TelegramError) as e:
        TelegramAPI(TOKEN, "http://127.0.0.1:1").call("getMe")
    assert e.value.code == 0 and "secret" not in str(e.value)
    assert e.value.__cause__ is None
