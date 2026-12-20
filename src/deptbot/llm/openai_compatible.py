"""`openai_compatible` LLM: any chat-completions API (roadmap step P.4).

Default settings point at Mistral's API (an EU provider; the vendor choice is
open question Q1). Configure it in the tenant:

    components:
      llm: openai_compatible
    llm_options:
      base_url: "https://api.mistral.ai/v1"
      model: "mistral-small-latest"
      api_key_env: MISTRAL_API_KEY     # the key itself stays in the environment

- Structured output: the dataclass in ChatRequest.schema is sent as a JSON
  schema (`response_format: json_schema`) and the answer is validated in
  code; an invalid answer is asked again once, then LLMError.
- Errors (no key, network, timeout, 4xx/5xx, invalid output) raise LLMError,
  never return a half answer. 429 and 5xx are retried once.
- Tools are not supported yet (ChatRequest.tools is ignored).

Standard library HTTP: no extra dependency.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from dataclasses import is_dataclass
from typing import Any

from pydantic import Field, TypeAdapter, ValidationError

from deptbot.config import HandlerOptions, TenantConfig
from deptbot.ports import ChatRequest, LLMError, LLMResponse
from deptbot.registry import register

log = logging.getLogger("deptbot.llm")


@register("llm", "openai_compatible")
class OpenAICompatibleLLM:
    class Options(HandlerOptions):
        base_url: str = "https://api.mistral.ai/v1"
        model: str = "mistral-small-latest"
        api_key_env: str = Field(default="MISTRAL_API_KEY", pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
        timeout_seconds: float = Field(default=20.0, gt=0, le=120)
        max_tokens: int = Field(default=600, gt=0)

    retry_pause_seconds: float = 1.0

    def __init__(self, config: TenantConfig | None = None, *args, **kwargs):
        raw = config.llm_options if config is not None else {}
        self.options = self.Options.model_validate(raw)
        self.tenant = config.tenant if config is not None else ""

    def chat(self, request: ChatRequest) -> LLMResponse:
        body: dict[str, Any] = {
            "model": self.options.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens or self.options.max_tokens,
        }
        adapter = None
        if request.schema is not None:
            if not is_dataclass(request.schema):
                raise LLMError("schema must be a dataclass type")
            adapter = TypeAdapter(request.schema)
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": request.schema.__name__,
                                "schema": adapter.json_schema(), "strict": False},
            }
        for attempt in (1, 2):
            text = self._post(body)
            if adapter is None:
                return LLMResponse(content=text)
            try:
                return LLMResponse(content=adapter.validate_python(json.loads(text)))
            except (ValueError, ValidationError) as e:
                log.warning("invalid structured output (attempt %d): tenant=%s %s",
                            attempt, self.tenant, type(e).__name__)
        raise LLMError("the model returned invalid structured output twice")

    def _post(self, body: dict[str, Any]) -> str:
        key = os.environ.get(self.options.api_key_env)
        if not key:
            raise LLMError(f"environment variable {self.options.api_key_env} is not set")
        request = urllib.request.Request(
            self.options.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Accept": "application/json",
                     "Authorization": f"Bearer {key}"},
            method="POST")
        error = ""
        for attempt in (1, 2):
            if attempt == 2:
                time.sleep(self.retry_pause_seconds)
            try:
                with urllib.request.urlopen(request, timeout=self.options.timeout_seconds) as r:
                    data = json.loads(r.read().decode("utf-8"))
                return data["choices"][0]["message"]["content"] or ""
            except urllib.error.HTTPError as e:
                error = f"HTTP {e.code}"
                if e.code != 429 and e.code < 500:
                    break
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                error = f"network error: {getattr(e, 'reason', e)}"
            except (ValueError, KeyError, IndexError, TypeError):
                error = "unexpected response format"
                break
        raise LLMError(error)
