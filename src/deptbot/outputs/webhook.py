"""`webhook` output: send a record to a URL with GET or POST (ADR 0009).

    outputs:
      lead_webhook:
        type: webhook
        options:
          url: "https://hooks.example.com/lead?key=${LEAD_WEBHOOK_KEY}"
          method: POST        # GET: parameters in the query string
          body: json          # POST: json or form
          params: {email: "{email}", source: "chatbot"}
          headers: {Authorization: "Bearer ${LEAD_WEBHOOK_TOKEN}"}
          timeout_seconds: 5
          retries: 2

- `params` values are templates over the record: "{email}". A field that is
  missing or empty gives an empty string. Without `params` the whole record
  is sent as is.
- `${NAME}` in the url, headers and params is replaced by the environment
  variable NAME when sending, so secrets never live in the YAML. Only the
  tenant's own text is expanded, never what a visitor wrote. A missing
  variable fails the send and names the variable, never a value.
- Retries on network errors, timeouts and 5xx answers; a 4xx is final.

Standard library only: the core adds no dependency for this.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Literal

from pydantic import Field, field_validator

from deptbot.config import HandlerOptions
from deptbot.ports import OutputContext, OutputResult
from deptbot.registry import register
from deptbot.text import render

log = logging.getLogger("deptbot.outputs.webhook")

ENV_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
USER_AGENT = "deptbot-webhook/1"


class MissingSecret(Exception):
    pass


def expand_env(text: str) -> str:
    def sub(m: re.Match) -> str:
        value = os.environ.get(m.group(1))
        if value is None:
            raise MissingSecret(m.group(1))
        return value
    return ENV_VAR.sub(sub, text)


def fill(template: str, record: dict[str, Any]) -> str:
    """A `params` template with its `${NAME}` and `{field}` filled in.

    Only a `${NAME}` written in the template is a secret's name. The record
    holds text typed by visitors: it must never be expanded, or "${API_KEY}"
    given as a name would send the key out."""
    parts = ENV_VAR.split(template)  # text, NAME, text, NAME, ..., text
    return "".join(expand_env("${%s}" % part) if i % 2 else render(part, record)
                   for i, part in enumerate(parts))


@register("output", "webhook")
class WebhookOutput:
    class Options(HandlerOptions):
        url: str = Field(min_length=1)
        method: Literal["GET", "POST"] = "POST"
        body: Literal["json", "form"] = "json"
        params: dict[str, str] | None = None
        headers: dict[str, str] = Field(default_factory=dict)
        timeout_seconds: float = Field(default=5.0, gt=0, le=60)
        retries: int = Field(default=2, ge=0, le=5)

        @field_validator("method", mode="before")
        @classmethod
        def _upper(cls, v: Any) -> Any:
            return v.upper() if isinstance(v, str) else v

        @field_validator("url")
        @classmethod
        def _http_url(cls, v: str) -> str:
            if not v.startswith(("https://", "http://", "${")):
                raise ValueError("must start with https:// or http://, "
                                 "or be an environment variable such as ${LEAD_URL}")
            return v

    # pause before retry n (seconds); tests set it to 0
    backoff_seconds: float = 0.5

    def __init__(self, options: "WebhookOutput.Options"):
        self.options = options

    def send(self, record: dict[str, Any], context: OutputContext) -> OutputResult:
        try:
            request = self._request(record)
        except MissingSecret as e:
            return self._fail(context, f"environment variable {e.args[0]} is not set "
                                       "or not valid")

        error = ""
        for attempt in range(self.options.retries + 1):
            if attempt:
                time.sleep(self.backoff_seconds * attempt)
            try:
                with urllib.request.urlopen(request, timeout=self.options.timeout_seconds) as r:
                    status = r.status
            except urllib.error.HTTPError as e:
                status = e.code
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                error = f"network error: {getattr(e, 'reason', e)}"
                continue
            if 200 <= status < 300:
                return OutputResult(ok=True)
            error = f"HTTP {status}"
            if status < 500:
                break  # a 4xx will not get better by retrying
        return self._fail(context, error)

    def _request(self, record: dict[str, Any]) -> urllib.request.Request:
        o = self.options
        if o.params is None:
            params = {k: "" if v is None else str(v) for k, v in record.items()}
        else:
            params = {k: fill(v, record) for k, v in o.params.items()}
        url = expand_env(o.url)
        if not url.startswith(("https://", "http://")):
            raise MissingSecret(f"{o.url} (not an http or https address)")
        headers = {k: expand_env(v) for k, v in o.headers.items()}
        headers.setdefault("User-Agent", USER_AGENT)

        if o.method == "GET":
            sep = "&" if urllib.parse.urlsplit(url).query else "?"
            return urllib.request.Request(
                url + sep + urllib.parse.urlencode(params), headers=headers, method="GET")
        if o.body == "json":
            data = json.dumps(params).encode()
            headers.setdefault("Content-Type", "application/json")
        else:
            data = urllib.parse.urlencode(params).encode()
            headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
        return urllib.request.Request(url, data=data, headers=headers, method="POST")

    @staticmethod
    def _fail(context: OutputContext, error: str) -> OutputResult:
        # never log the record: it holds personal data
        log.warning("output failed: tenant=%s department=%s output=%s error=%s",
                    context.tenant, context.department, context.output, error)
        return OutputResult(ok=False, error=error)
