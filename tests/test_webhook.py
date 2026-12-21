"""`webhook` output connector (ADR 0009, roadmap step P.1).

Runs against a local HTTP server that records what it receives and answers
with scripted status codes.
"""

from __future__ import annotations

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from deptbot.outputs.webhook import WebhookOutput
from deptbot.ports import OutputContext

CTX = OutputContext(tenant="t", department="contatto", output="lead")
RECORD = {"nome": "Anna Rossi", "email": "anna@example.com", "telefono": None}


class Server:
    def __init__(self):
        self.requests: list[dict] = []
        self.statuses: list[int] = []   # answered in order; then 200
        self.delay = 0.0
        server = self

        class H(BaseHTTPRequestHandler):
            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length).decode() if length else ""
                server.requests.append({
                    "method": self.command, "path": self.path, "body": body,
                    "headers": dict(self.headers)})
                if server.delay:
                    import time
                    time.sleep(server.delay)
                status = server.statuses.pop(0) if server.statuses else 200
                self.send_response(status)
                self.end_headers()

            do_GET = do_POST = _handle

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/hook"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def server():
    s = Server()
    yield s
    s.httpd.shutdown()


def output(**options) -> WebhookOutput:
    out = WebhookOutput(WebhookOutput.Options.model_validate(options))
    out.backoff_seconds = 0
    return out


def test_post_json_with_mapped_params(server):
    out = output(url=server.url, params={"full_name": "{nome}", "mail": "{email}",
                                         "phone": "{telefono}", "source": "chatbot"})
    assert out.send(RECORD, CTX).ok
    req, = server.requests
    assert req["method"] == "POST"
    assert req["headers"]["Content-Type"] == "application/json"
    assert json.loads(req["body"]) == {"full_name": "Anna Rossi", "mail": "anna@example.com",
                                       "phone": "", "source": "chatbot"}


def test_post_without_params_sends_the_whole_record(server):
    assert output(url=server.url).send(RECORD, CTX).ok
    assert json.loads(server.requests[0]["body"]) == {
        "nome": "Anna Rossi", "email": "anna@example.com", "telefono": ""}


def test_post_form_encoded(server):
    out = output(url=server.url, body="form", params={"email": "{email}"})
    assert out.send(RECORD, CTX).ok
    req, = server.requests
    assert req["headers"]["Content-Type"] == "application/x-www-form-urlencoded"
    assert urllib.parse.parse_qs(req["body"]) == {"email": ["anna@example.com"]}


def test_get_puts_params_in_query_string(server):
    out = output(url=server.url + "?k=1", method="get", params={"email": "{email}"})
    assert out.send(RECORD, CTX).ok
    req, = server.requests
    assert req["method"] == "GET"
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(req["path"]).query) == {
        "k": ["1"], "email": ["anna@example.com"]}


def test_secrets_come_from_environment(server, monkeypatch):
    monkeypatch.setenv("HOOK_KEY", "s3cret")
    monkeypatch.setenv("HOOK_TOKEN", "tok")
    out = output(url=server.url + "?key=${HOOK_KEY}",
                 headers={"Authorization": "Bearer ${HOOK_TOKEN}"})
    assert out.send(RECORD, CTX).ok
    req, = server.requests
    assert "key=s3cret" in req["path"]
    assert req["headers"]["Authorization"] == "Bearer tok"


def test_missing_secret_fails_without_sending(server, monkeypatch):
    monkeypatch.delenv("HOOK_KEY", raising=False)
    result = output(url=server.url + "?key=${HOOK_KEY}").send(RECORD, CTX)
    assert not result.ok and "HOOK_KEY" in result.error
    assert server.requests == []


def test_5xx_is_retried_then_succeeds(server):
    server.statuses = [500, 503]
    assert output(url=server.url, retries=2).send(RECORD, CTX).ok
    assert len(server.requests) == 3


def test_5xx_gives_up_after_retries(server):
    server.statuses = [500, 500, 500]
    result = output(url=server.url, retries=1).send(RECORD, CTX)
    assert not result.ok and result.error == "HTTP 500"
    assert len(server.requests) == 2


def test_4xx_is_not_retried(server):
    server.statuses = [400]
    result = output(url=server.url, retries=3).send(RECORD, CTX)
    assert not result.ok and result.error == "HTTP 400"
    assert len(server.requests) == 1


def test_timeout_is_a_failure(server):
    server.delay = 0.5
    result = output(url=server.url, timeout_seconds=0.1, retries=0).send(RECORD, CTX)
    assert not result.ok and "network error" in result.error


def test_unreachable_host_is_a_failure():
    result = output(url="http://127.0.0.1:9/hook", retries=0).send(RECORD, CTX)
    assert not result.ok and "network error" in result.error


def test_failure_log_has_no_personal_data(server, caplog):
    server.statuses = [400]
    output(url=server.url, retries=0).send(RECORD, CTX)
    assert "output=lead" in caplog.text
    assert "anna" not in caplog.text.lower()


def test_whole_url_from_environment(server, monkeypatch):
    monkeypatch.setenv("LEAD_URL", server.url)
    assert output(url="${LEAD_URL}").send(RECORD, CTX).ok
    monkeypatch.setenv("LEAD_URL", "not a url")
    result = output(url="${LEAD_URL}").send(RECORD, CTX)
    assert not result.ok and "LEAD_URL" in result.error
    assert len(server.requests) == 1


# --- secrets and visitor text ---------------------------------------------------------

@pytest.mark.parametrize("options", [
    {"params": {"n": "{nome}"}},
    {"params": {"n": "{nome}"}, "body": "form"},
    {"params": {"n": "{nome}"}, "method": "GET"},
    {},
    {"method": "GET"},
], ids=["json", "form", "get", "json-whole-record", "get-whole-record"])
@pytest.mark.parametrize("text", ["${HOOK_KEY}", "{${HOOK_KEY}}", "{email}${HOOK_KEY}"])
def test_visitor_text_is_never_expanded(server, monkeypatch, options, text):
    monkeypatch.setenv("HOOK_KEY", "s3cret")
    assert output(url=server.url, **options).send({"nome": text, "email": "x@y.it"}, CTX).ok
    req, = server.requests
    assert "s3cret" not in req["path"] + req["body"] + str(req["headers"])
    assert text in urllib.parse.unquote_plus(req["path"] + req["body"])


def test_visitor_text_cannot_split_a_variable(server, monkeypatch):
    """Two fields side by side must not form a ${NAME} together."""
    monkeypatch.setenv("HOOK_KEY", "s3cret")
    out = output(url=server.url, params={"x": "{a}{b}"})
    assert out.send({"a": "${HOOK_", "b": "KEY}"}, CTX).ok
    assert json.loads(server.requests[0]["body"]) == {"x": "${HOOK_KEY}"}


def test_unknown_variable_in_visitor_text_does_not_block_the_send(server, monkeypatch, caplog):
    monkeypatch.delenv("NOPE", raising=False)
    assert output(url=server.url, params={"n": "{nome}"}).send({"nome": "${NOPE}"}, CTX).ok
    assert "NOPE" not in caplog.text


def test_secret_in_params_template(server, monkeypatch):
    monkeypatch.setenv("HOOK_KEY", "s3{cr}et")  # braces in a secret are kept
    out = output(url=server.url, params={"auth": "k=${HOOK_KEY};{nome}"})
    assert out.send(RECORD, CTX).ok
    assert json.loads(server.requests[0]["body"]) == {"auth": "k=s3{cr}et;Anna Rossi"}
