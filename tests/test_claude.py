"""`claude` LLM adapter, `--llm` override and `deptbot check` (step P.10).

The real SDK runs against a local fake Messages API.
"""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from deptbot import Session, bootstrap, load_tenant
from deptbot.cli import main
from deptbot.config import ConfigError, TenantConfig
from deptbot.llm.claude import ClaudeLLM
from deptbot.orchestrator import TriageSchema
from deptbot.ports import ChatRequest, LLMError, Message

ROOT = Path(__file__).resolve().parent.parent
FAQ_BOT = str(ROOT / "configs" / "massimo-manarini.yaml")
HI = [Message(role="user", content="ciao")]


class FakeClaude:
    def __init__(self):
        self.requests: list[dict] = []
        self.replies: list[tuple] = []  # (status, text or error message, stop_reason)
        api = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                api.requests.append({"path": self.path, "body": body,
                                     "key": self.headers.get("Authorization")})
                status, text, stop = api.replies.pop(0)
                if status == 200:
                    # like the real models: a thinking block comes first
                    out = {"id": "msg_1", "type": "message", "role": "assistant",
                           "model": body["model"], "stop_reason": stop,
                           "stop_sequence": None,
                           "content": [{"type": "thinking", "thinking": "", "signature": "s"},
                                       {"type": "text", "text": text}],
                           "usage": {"input_tokens": 10, "output_tokens": 5}}
                else:
                    out = {"type": "error", "error": {"type": "x", "message": text}}
                data = json.dumps(out).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def say(self, text, status=200, stop="end_turn"):
        self.replies.append((status, text if isinstance(text, str) else json.dumps(text), stop))


@pytest.fixture
def api(monkeypatch):
    a = FakeClaude()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{a.httpd.server_port}")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    yield a
    a.httpd.shutdown()


def test_plain_chat(api):
    api.say("Ciao!")
    history = [Message("system", "regole"), Message("assistant", "tagliato"), *HI]
    assert ClaudeLLM().chat(ChatRequest(messages=history)).content == "Ciao!"
    req, = api.requests
    assert (req["path"], req["key"]) == ("/v1/messages", "Bearer k")
    assert req["body"]["system"] == "regole"
    assert req["body"]["messages"] == [{"role": "user", "content": "ciao"}]
    assert "temperature" not in req["body"]


def test_structured_output_is_strict_and_keeps_free_form_data(api):
    api.say({"department": "ordini", "confidence": 0.9,
             "core_data": [{"key": "order_id", "value": "123"}]})
    out = ClaudeLLM().chat(ChatRequest(messages=HI, schema=TriageSchema)).content
    assert out == TriageSchema("ordini", 0.9, {"order_id": "123"})
    schema = api.requests[0]["body"]["output_config"]["format"]["schema"]
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["department", "confidence", "core_data"]
    assert schema["properties"]["core_data"]["anyOf"][0]["type"] == "array"


@pytest.mark.parametrize("bad", [("nope", "end_turn"), ("", "schema_enforcement_failed"),
                                 ("[1]", "end_turn")])
def test_invalid_structured_output_is_asked_again_once(api, bad):
    good = {"department": None, "confidence": 0, "core_data": None}
    api.say(bad[0], stop=bad[1])
    api.say(good)
    llm = ClaudeLLM()
    assert llm.chat(ChatRequest(messages=HI, schema=TriageSchema)).content == TriageSchema()
    api.say(bad[0], stop=bad[1])
    api.say(bad[0], stop=bad[1])
    with pytest.raises(LLMError, match="invalid structured output"):
        llm.chat(ChatRequest(messages=HI, schema=TriageSchema))


@pytest.mark.parametrize("stop", ["max_tokens", "refusal"])
def test_unfinished_answer_raises(api, stop):
    api.say("mez", stop=stop)
    with pytest.raises(LLMError, match=stop):
        ClaudeLLM().chat(ChatRequest(messages=HI))


def test_api_error_says_why_and_is_not_retried(api):
    api.say("invalid x-api-key", status=401)
    with pytest.raises(LLMError, match="HTTP 401: invalid x-api-key"):
        ClaudeLLM().chat(ChatRequest(messages=HI))
    assert len(api.requests) == 1


def test_missing_key_raises_without_calling(api, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        ClaudeLLM().chat(ChatRequest(messages=HI))
    assert api.requests == []


# --- trying a tenant on Claude without editing it ------------------------------------

def test_override_replaces_provider_and_its_options():
    before = load_tenant(FAQ_BOT)
    assert before.components["llm"] == "openai_compatible"
    cfg = load_tenant(FAQ_BOT, llm="claude", model="claude-haiku-5-5")
    assert cfg.components["llm"] == "claude"
    assert cfg.llm_options["model"] == "claude-haiku-5-5"
    assert "base_url" not in cfg.llm_options
    same = load_tenant(FAQ_BOT, llm="openai_compatible", model="m")
    assert same.llm_options["api_key_env"] == "MISTRAL_API_KEY"
    with pytest.raises(ConfigError, match="nope"):
        load_tenant(FAQ_BOT, llm="nope")


def test_whole_turn_on_claude(api):
    cfg = load_tenant(FAQ_BOT, llm="claude")
    cfg.department("chi_sono").options["reply"] = "fixed"  # the example composes them
    api.say({"department": "chi_sono", "confidence": 1, "core_data": None})
    api.say({"entry": 1})
    reply = bootstrap(cfg).handle("chi è?", Session("s", cfg.tenant))
    assert reply == cfg.department("chi_sono").options["faq"][0][1]
    assert len(api.requests) == 2


def test_faq_fallback_to_keywords_is_logged(api, caplog):
    cfg = load_tenant(FAQ_BOT, llm="claude")
    api.say({"department": "chi_sono", "confidence": 1, "core_data": None})
    api.say("credit balance is too low", status=400)
    with caplog.at_level(logging.WARNING):
        bootstrap(cfg).handle("chi è Massimo Manarini?", Session("s", cfg.tenant))
    assert "using keywords" in caplog.text and "credit balance" in caplog.text


def test_check_command(api, capsys):
    api.say({"department": "chi_sono", "confidence": 1, "core_data": None})
    assert main(["check", FAQ_BOT, "--llm", "claude"]) == 0
    assert "OK claude (claude-sonnet-5-6) ha risposto" in capsys.readouterr().out
    api.say("invalid x-api-key", status=401)
    assert main(["check", FAQ_BOT, "--llm", "claude"]) == 1
    assert "invalid x-api-key" in capsys.readouterr().out
    assert main(["check", FAQ_BOT, "--llm", "default"]) == 1  # the mock proves nothing
    assert "modello finto" in capsys.readouterr().out


def test_default_options():
    assert ClaudeLLM(TenantConfig(tenant="t")).options.model == "claude-sonnet-5-6"
