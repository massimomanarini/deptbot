"""`openai_compatible` LLM adapter and LLM failures (roadmap step P.4).

The adapter runs against a local fake chat-completions server.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from deptbot import Session, bootstrap, load_tenant
from deptbot.config import TenantConfig
from deptbot.llm.openai_compatible import OpenAICompatibleLLM
from deptbot.ports import ChatRequest, LLMError, LLMResponse, Message

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Pick:
    entry: int | None = None


class FakeAPI:
    def __init__(self):
        self.requests: list[dict] = []
        self.replies: list[tuple[int, str]] = []  # (status, content)
        api = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                api.requests.append({"path": self.path, "body": body,
                                     "auth": self.headers.get("Authorization")})
                status, content = api.replies.pop(0) if api.replies else (200, "ok")
                self.send_response(status)
                self.end_headers()
                if status == 200:
                    self.wfile.write(json.dumps(
                        {"choices": [{"message": {"content": content}}]}).encode())

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("TEST_LLM_KEY", "k")
    a = FakeAPI()
    yield a
    a.httpd.shutdown()


def adapter(api) -> OpenAICompatibleLLM:
    cfg = TenantConfig(tenant="t", llm_options={
        "base_url": api.url, "model": "m", "api_key_env": "TEST_LLM_KEY"})
    llm = OpenAICompatibleLLM(cfg)
    llm.retry_pause_seconds = 0
    return llm


HI = [Message(role="user", content="ciao")]


def test_plain_chat(api):
    api.replies = [(200, "Ciao!")]
    assert adapter(api).chat(ChatRequest(messages=HI)).content == "Ciao!"
    req, = api.requests
    assert req["path"] == "/v1/chat/completions"
    assert req["auth"] == "Bearer k"
    assert req["body"]["model"] == "m"
    assert req["body"]["messages"] == [{"role": "user", "content": "ciao"}]
    assert "response_format" not in req["body"]


def test_structured_output_is_validated(api):
    api.replies = [(200, '{"entry": 3}')]
    out = adapter(api).chat(ChatRequest(messages=HI, schema=Pick)).content
    assert out == Pick(entry=3)
    fmt = api.requests[0]["body"]["response_format"]
    assert fmt["type"] == "json_schema"
    assert "entry" in fmt["json_schema"]["schema"]["properties"]


def test_invalid_structured_output_is_asked_again(api):
    api.replies = [(200, "not json"), (200, '{"entry": 1}')]
    assert adapter(api).chat(ChatRequest(messages=HI, schema=Pick)).content == Pick(1)


def test_invalid_structured_output_twice_raises(api):
    api.replies = [(200, '{"entry": "x"}'), (200, "nope")]
    with pytest.raises(LLMError, match="invalid structured output"):
        adapter(api).chat(ChatRequest(messages=HI, schema=Pick))


def test_missing_key_raises_without_calling(api, monkeypatch):
    monkeypatch.delenv("TEST_LLM_KEY")
    with pytest.raises(LLMError, match="TEST_LLM_KEY"):
        adapter(api).chat(ChatRequest(messages=HI))
    assert api.requests == []


def test_5xx_retried_once(api):
    api.replies = [(503, ""), (200, "ok")]
    assert adapter(api).chat(ChatRequest(messages=HI)).content == "ok"


def test_401_not_retried(api):
    api.replies = [(401, "")]
    with pytest.raises(LLMError, match="HTTP 401"):
        adapter(api).chat(ChatRequest(messages=HI))
    assert len(api.requests) == 1


# --- what the bot does when the provider fails -------------------------------------

class DownLLM:
    def chat(self, request: ChatRequest) -> LLMResponse:
        raise LLMError("down")


def test_llm_error_gives_error_reply_and_keeps_session():
    from deptbot.orchestrator import Orchestrator

    cfg = load_tenant(str(ROOT / "configs" / "demo.yaml"))
    orch = bootstrap(cfg)
    s = Session("s", cfg.tenant)
    orch.handle("ordine 12345", s)
    before = (s.department, s.sticky, dict(s.core_data))
    s.department, s.sticky = None, False  # in triage: the next turn calls the LLM
    reply = Orchestrator(cfg, DownLLM()).handle("quanto costate?", s)
    assert reply == cfg.error_reply
    assert (s.department, s.sticky) == (None, False)
    assert s.core_data == before[2]


class PickLLM:
    def __init__(self, entry):
        self.entry = entry

    def chat(self, request: ChatRequest) -> LLMResponse:
        return LLMResponse(content=request.schema(entry=self.entry))


def faq_handler(llm):
    cfg = load_tenant(str(ROOT / "configs" / "siti-veloci.yaml"))
    cfg.components["llm"], cfg.llm_options = "default", {}
    cfg.department("faq").options["reply"] = "fixed"  # the example composes them
    orch = bootstrap(cfg)
    handler = orch.handler_for(cfg.department("faq"))
    handler.llm = llm
    return handler, cfg


def test_faq_llm_match_returns_the_entry_text_verbatim():
    handler, cfg = faq_handler(PickLLM(2))
    s = Session("s", cfg.tenant)
    s.add("user", "e quello base?")
    assert handler.answer("e quello base?", s).reply == handler.faq[1][1]


def test_faq_llm_none_applies_transfers():
    handler, cfg = faq_handler(PickLLM(0))
    s = Session("s", cfg.tenant)
    s.add("user", "fate anche app?")
    assert handler.answer("fate anche app?", s).transfer


def test_faq_llm_failure_falls_back_to_keywords():
    handler, cfg = faq_handler(DownLLM())
    s = Session("s", cfg.tenant)
    s.add("user", "quanto costa?")
    assert "299" in handler.answer("quanto costa?", s).reply
