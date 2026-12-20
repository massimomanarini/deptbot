"""Ports: the only contracts the core depends on.

Every pluggable capability is a Protocol. The core never imports a concrete
implementation. Implementations register themselves in the component registry
(see registry.py) and are selected per-tenant via YAML config.

Do not add a port unless you can name two realistic implementations for it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass
class Doc:
    """A retrievable piece of content."""
    id: str
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Message:
    role: str  # "user" | "assistant" | "system"
    content: str


@dataclass
class ToolSpec:
    """A tool the model may call (JSON-schema parameters)."""
    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass
class ChatRequest:
    """LLM port v2: conversation-aware, structured output, optional tools."""
    messages: list[Message]
    schema: type | None = None       # dataclass type => structured output
    tools: list[ToolSpec] | None = None
    temperature: float = 0.0
    max_tokens: int | None = None


class LLMError(Exception):
    """The provider could not give an answer (network, key, invalid output)."""


@dataclass
class LLMResponse:
    content: Any                     # str, or instance of ChatRequest.schema
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


@runtime_checkable
class LLMProvider(Protocol):
    """Conversation port. `schema` (a dataclass type) forces structured output.

    Streaming is deliberately NOT part of the port yet: it is a delivery
    concern that belongs to the gateway, and no second implementation needs
    it (see DESIGN.md, design decisions). Implementations may expose their
    own streaming API as an extra.
    """

    def chat(self, request: ChatRequest) -> LLMResponse: ...


@runtime_checkable
class EmbeddingProvider(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


@runtime_checkable
class VectorStore(Protocol):
    def upsert(self, tenant: str, docs: list[Doc]) -> None: ...

    def search(self, tenant: str, query: str, k: int = 4) -> list[Doc]: ...


@runtime_checkable
class MemoryStore(Protocol):
    """Session persistence: in-memory for demos, Redis/Postgres in prod."""

    def save(self, session: Any) -> None: ...
    def load(self, session_id: str) -> Any | None: ...


@dataclass
class OutputContext:
    """Who is sending: used by outputs for templates and log lines."""
    tenant: str
    department: str
    output: str  # the output's name in the tenant's `outputs:` section


@dataclass
class OutputResult:
    ok: bool
    error: str = ""  # short reason, never the record's content


@runtime_checkable
class Output(Protocol):
    """Where collected data goes (ADR 0009): a webhook, later an email, ...

    Built as `cls(options)` with the validated `Options` model of the
    implementation. `send` must not raise for delivery problems: it returns
    OutputResult(ok=False, error=...).
    """

    def send(self, record: dict[str, Any], context: OutputContext) -> OutputResult: ...


@runtime_checkable
class Handler(Protocol):
    """A department: the unit that answers user messages.

    answer() returns a HandlerResult. The orchestrator reacts to the flags:
    - exit=True      -> back to triage for the NEXT message
    - transfer=True  -> re-triage THIS message (user changed topic)
    - core_data      -> merged into the session's core data
    """

    def answer(self, query: str, session: Any) -> "HandlerResult": ...


@dataclass
class HandlerResult:
    reply: str
    exit: bool = False       # True => orchestrator regains control (next msg)
    transfer: bool = False   # True => re-triage this same message now
    core_data: dict[str, Any] = field(default_factory=dict)
