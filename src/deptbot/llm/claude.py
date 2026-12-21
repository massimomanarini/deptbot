"""`claude` LLM: Anthropic's Claude API (roadmap step P.10).

    components:
      llm: claude
    llm_options:
      model: "claude-sonnet-5-6"        # e.g. claude-haiku-5-5: cheaper
      api_key_env: ANTHROPIC_API_KEY    # the key itself stays in the environment

Or, without editing the tenant: `deptbot serve CONFIG --llm claude`.
Needs the extra `deptbot[claude]` (the official `anthropic` SDK).

The direct API has no EU-only processing: see docs/OPEN_QUESTIONS.md, Q1.

- Structured output: ChatRequest.schema is sent as a strict JSON schema
  (`output_config.format`) and the answer is validated in code; an invalid
  answer is asked again once, then LLMError.
- The model thinks before answering and that counts towards `max_tokens`, so
  the limit is generous; `effort` controls how much it thinks.
- ChatRequest.temperature is not sent: current Claude models reject it.
- Every failure raises LLMError. The SDK retries 429, 5xx and network errors.
- One log line per answer (model, time, tokens), never the message text.
- Tools are not supported yet (ChatRequest.tools is ignored).
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import is_dataclass
from typing import Any, Literal

from pydantic import Field, TypeAdapter, ValidationError

from deptbot.config import ConfigError, HandlerOptions, TenantConfig
from deptbot.ports import ChatRequest, LLMError, LLMResponse, Message
from deptbot.registry import register

log = logging.getLogger("deptbot.llm")


@register("llm", "claude")
class ClaudeLLM:
    class Options(HandlerOptions):
        model: str = "claude-sonnet-5-6"
        api_key_env: str = Field(default="ANTHROPIC_API_KEY", pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
        # null for models without effort levels (Haiku 4.5)
        effort: Literal["low", "medium", "high"] | None = "low"
        timeout_seconds: float = Field(default=30.0, gt=0, le=120)
        max_tokens: int = Field(default=4000, gt=0, le=16000)

    def __init__(self, config: TenantConfig | None = None, *args, **kwargs):
        try:
            import anthropic
        except ImportError:
            raise ConfigError('llm "claude" needs an extra package: '
                              'pip install -e ".[claude]" in the deptbot folder') from None
        self._sdk = anthropic
        self._client = None
        raw = config.llm_options if config is not None else {}
        self.options = self.Options.model_validate(raw)
        self.tenant = config.tenant if config is not None else ""

    def chat(self, request: ChatRequest) -> LLMResponse:
        system, messages = _split(request.messages)
        body: dict[str, Any] = {
            "model": self.options.model,
            "max_tokens": request.max_tokens or self.options.max_tokens,
            "messages": messages,
        }
        if system:
            body["system"] = system
        output: dict[str, Any] = {}
        if self.options.effort:
            output["effort"] = self.options.effort
        adapter, pairs = None, set()
        if request.schema is not None:
            if not is_dataclass(request.schema):
                raise LLMError("schema must be a dataclass type")
            adapter = TypeAdapter(request.schema)
            schema, pairs = _strict_schema(adapter.json_schema())
            output["format"] = {"type": "json_schema", "schema": schema}
        if output:
            body["output_config"] = output

        for attempt in (1, 2):
            text = self._create(body)
            if adapter is None:
                if text:
                    return LLMResponse(content=text)
                raise LLMError("the model returned an empty answer")
            try:
                data = json.loads(text or "")
                for name in pairs:
                    if data.get(name) is not None:
                        data[name] = {p["key"]: p["value"] for p in data[name]}
                return LLMResponse(content=adapter.validate_python(data))
            except (ValueError, ValidationError, AttributeError, KeyError, TypeError) as e:
                log.warning("invalid structured output (attempt %d): tenant=%s %s",
                            attempt, self.tenant, type(e).__name__)
        raise LLMError("the model returned invalid structured output twice")

    def _create(self, body: dict[str, Any]) -> str | None:
        """The answer's text; None if the output did not match the schema."""
        sdk = self._sdk
        started = time.monotonic()
        try:
            response = self._connect().messages.create(**body)
        except sdk.APIStatusError as e:
            raise LLMError(f"HTTP {e.status_code}: {_reason(e)}") from None
        except sdk.APITimeoutError:
            raise LLMError("timeout") from None
        except sdk.APIConnectionError as e:
            raise LLMError(f"network error: {e.__cause__ or e}") from None
        except sdk.AnthropicError as e:
            raise LLMError(f"{type(e).__name__}: {e}") from None
        log.info("claude answered: tenant=%s model=%s ms=%d tokens_in=%d tokens_out=%d",
                 self.tenant, response.model, (time.monotonic() - started) * 1000,
                 response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason == "schema_enforcement_failed":
            return None
        if response.stop_reason != "end_turn":
            raise LLMError(f"no usable answer (stop reason: {response.stop_reason})")
        return next((b.text for b in reversed(response.content) if b.type == "text"), "")

    def _connect(self):
        if self._client is None:
            key = os.environ.get(self.options.api_key_env, "").strip()
            if not key:
                raise LLMError(f"environment variable {self.options.api_key_env} is not set")
            self._client = self._sdk.Anthropic(
                api_key=key, timeout=self.options.timeout_seconds, max_retries=1)
        return self._client


def _reason(e: Any) -> str:
    """The API's own explanation (wrong key, no credit, unknown model...)."""
    body = e.body if isinstance(e.body, dict) else {}
    error = body.get("error")
    return str((error.get("message") if isinstance(error, dict) else None) or e.message)[:300]


def _split(messages: list[Message]) -> tuple[str, list[dict[str, str]]]:
    """System text apart; the conversation must open with a user message, and
    a history cut to its last N messages can start with the bot's."""
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    chat = [{"role": m.role, "content": m.content} for m in messages
            if m.role != "system" and m.content.strip()]
    while chat and chat[0]["role"] != "user":
        chat.pop(0)
    return system, chat


def _strict_schema(schema: dict[str, Any]) -> tuple[dict[str, Any], set[str]]:
    """The JSON schema of a flat dataclass in the strict form Claude requires:
    every key required, no additional ones. Free-form dicts cannot be strict:
    they travel as a list of key/value pairs, and their names are returned."""
    pairs: set[str] = set()
    properties = {}
    for name, prop in schema.get("properties", {}).items():
        prop = {k: v for k, v in prop.items() if k not in ("default", "title")}
        options = prop.get("anyOf", [prop])
        for i, option in enumerate(options):
            if option.get("type") == "object":
                pairs.add(name)
                options[i] = _PAIRS
        properties[name] = prop if "anyOf" in prop else options[0]
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}, pairs


_PAIRS = {"type": "array", "items": {
    "type": "object",
    "properties": {"key": {"type": "string"}, "value": {"type": "string"}},
    "required": ["key", "value"], "additionalProperties": False}}
