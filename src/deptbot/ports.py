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


@runtime_checkable
class LLMProvider(Protocol):
    """Completion port. `schema` (a dataclass type) forces structured output."""

    def complete(self, prompt: str, schema: type | None = None) -> Any: ...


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


@runtime_checkable
class Handler(Protocol):
    """A department: the unit that answers user messages.

    answer() returns a reply, and may set result.exit = True to hand control
    back to the orchestrator (user wants to change department or is done).
    """

    def answer(self, query: str, session: Any) -> "HandlerResult": ...


@dataclass
class HandlerResult:
    reply: str
    exit: bool = False  # True => orchestrator regains control
    core_data: dict[str, Any] = field(default_factory=dict)
