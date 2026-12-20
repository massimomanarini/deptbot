"""Default LLM implementation: deterministic mock, zero dependencies.

Good for tests and demos. Register a real provider (mistral, openai, ollama,
...) in your own package:

    @register("llm", "mistral")
    class MistralLLM:
        def complete(self, prompt, schema=None): ...
"""

from __future__ import annotations

import re
from dataclasses import fields, is_dataclass

from deptbot.ports import Doc
from deptbot.registry import register

MOCK_REPLIES = [
    "Risposta demo: tutto funziona. (Sostituisci LLMProvider con un provider reale.)"
]


@register("vector_store", "in_memory")
class InMemoryStore:
    """Keyword-match store so RAG works in the demo without dependencies."""

    def __init__(self, config=None, *args, **kwargs):
        self.collections: dict[str, list[Doc]] = {}

    def upsert(self, tenant: str, docs: list[Doc]) -> None:
        self.collections.setdefault(tenant, []).extend(docs)

    def search(self, tenant: str, query: str, k: int = 4) -> list[Doc]:
        words = set(re.findall(r"\w+", query.lower()))
        scored = [
            (sum(w in d.text.lower() for w in words), d)
            for d in self.collections.get(tenant, [])
        ]
        scored = [(s, d) for s, d in scored if s > 0]
        scored.sort(key=lambda x: -x[0])
        return [d for _, d in scored[:k]]


@register("llm", "default")
class MockLLM:
    """Echo/deterministic LLM: classifies by keyword for the demo, echoes otherwise."""

    def __init__(self, config=None, *args, **kwargs):
        pass

    def complete(self, prompt: str, schema: type | None = None):
        if is_dataclass(schema) and "department" in {f.name for f in fields(schema)}:
            return self._triage(prompt, schema)
        return MOCK_REPLIES[0]

    @staticmethod
    def _triage(prompt: str, schema: type):
        import re

        m = re.search(r"Messaggio: ['\"](.*)['\"]", prompt)
        msg = (m.group(1) if m else "").lower()
        if "ordine" in msg or "spedizion" in msg:
            oid = re.search(r"\d{4,}", msg)
            return schema(
                department="assistenza_ordini",
                confidence=0.9,
                core_data={"order_id": oid.group(0)} if oid else {},
            )
        if "faq" in msg or "cost" in msg or "prezzo" in msg:
            return schema(department="faq", confidence=0.8, core_data={})
        return schema(department=None, confidence=0.1, core_data={})
