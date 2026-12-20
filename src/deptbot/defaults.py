"""Default implementations: deterministic mock LLM, zero dependencies.

Good for tests and demos. Register a real provider (mistral, openai, ollama,
...) in your own package:

    @register("llm", "mistral")
    class MistralLLM:
        def chat(self, request): ...
"""

from __future__ import annotations

import re
from dataclasses import dataclass, fields, is_dataclass

from deptbot.config import HandlerOptions
from deptbot.ports import ChatRequest, Doc, LLMResponse, OutputContext, OutputResult
from deptbot.registry import register

MOCK_REPLY = "Risposta demo: tutto funziona. (Sostituisci LLMProvider con un provider reale.)"

TRIAGE_FIELDS = {"department", "confidence", "core_data"}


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


@register("output", "memory")
class MemoryOutput:
    """Keeps sent records in memory: for tests and demos, never production.

    `MemoryOutput.sent[(tenant, output name)]` lists the records. With
    `fail: true` every send fails, to test the failure path.
    """

    sent: dict[tuple[str, str], list[dict]] = {}

    class Options(HandlerOptions):
        fail: bool = False

    def __init__(self, options: "MemoryOutput.Options"):
        self.options = options

    def send(self, record: dict, context: OutputContext) -> OutputResult:
        if self.options.fail:
            return OutputResult(ok=False, error="memory output set to fail")
        self.sent.setdefault((context.tenant, context.output), []).append(dict(record))
        return OutputResult(ok=True)


@register("llm", "default")
class MockLLM:
    """Deterministic LLM for tests and demos, no network.

    - Triage: keyword rules for the demo tenant; for any other tenant, the
      department whose description and examples share the most words with
      the message.
    - Form extraction (`form` handler, `extract: llm`): emails and phone
      numbers by pattern; the field being asked gets the rest of a short
      answer ("sono Anna" -> nome = Anna).
    - Anything else: a fixed demo reply.
    """

    def __init__(self, config=None, *args, **kwargs):
        self.config = config

    def chat(self, request: ChatRequest) -> LLMResponse:
        schema = request.schema
        if is_dataclass(schema) and TRIAGE_FIELDS <= {f.name for f in fields(schema)}:
            return LLMResponse(content=self._triage(request, schema))
        if is_dataclass(schema) and hasattr(schema, "__deptbot_form__"):
            return LLMResponse(content=self._form(request, schema))
        return LLMResponse(content=MOCK_REPLY)

    def _triage(self, request: ChatRequest, schema: type) -> object:
        # classify on the LAST user message (which is the current one)
        user_msgs = [m.content for m in request.messages if m.role == "user"]
        msg = (user_msgs[-1] if user_msgs else "").lower()
        known = {d.id for d in self.config.departments} if self.config else None
        rule = self._demo_rules(msg)
        if known is None or rule.department in known:
            return schema(department=rule.department, confidence=rule.confidence,
                          core_data=rule.core_data)
        return self._by_examples(msg, request, schema)

    @staticmethod
    def _demo_rules(msg: str):
        @dataclass
        class Rule:
            department: str | None
            confidence: float
            core_data: dict

        if "ordine" in msg or "spedizion" in msg:
            oid = re.search(r"\d{4,}", msg)
            return Rule("assistenza_ordini", 0.9,
                        {"order_id": oid.group(0)} if oid else {})
        if "faq" in msg or "cost" in msg or "prezzo" in msg or "orari" in msg:
            return Rule("faq", 0.8, {})
        if "manual" in msg or "document" in msg:
            return Rule("documentazione", 0.8, {})
        return Rule(None, 0.1, {})

    def _by_examples(self, msg: str, request: ChatRequest, schema: type) -> object:
        # departments offered to the classifier (a transfer excludes one)
        system = request.messages[0].content if request.messages else ""
        offered = set(re.findall(r"^- ([\w-]+):", system, flags=re.M))
        words = _content_words(msg)
        best, score = None, 0
        for dept in self.config.departments:
            if dept.id not in offered:
                continue
            vocab = _content_words(" ".join([dept.description, *dept.examples]))
            s = sum(1 for w in words if any(_same_word(w, v) for v in vocab))
            if s > score:
                best, score = dept.id, s
        if best is None:
            return schema(department=None, confidence=0.1, core_data={})
        return schema(department=best, confidence=0.8, core_data={})

    @staticmethod
    def _form(request: ChatRequest, schema: type) -> object:
        info = schema.__deptbot_form__
        user_msgs = [m.content for m in request.messages if m.role == "user"]
        msg = user_msgs[-1] if user_msgs else ""
        found: dict[str, str] = {}
        rest = msg
        for name, ftype in info["fields"].items():
            pattern = {"email": MOCK_EMAIL, "phone": MOCK_PHONE}.get(ftype)
            m = pattern.search(rest) if pattern else None
            if m:
                found[name] = m.group(0).strip()
                rest = rest.replace(m.group(0), " ")
        asked = info.get("asking")
        if asked and asked not in found and info["fields"].get(asked) == "text":
            rest = MOCK_INTRO.sub("", rest.strip(" .,!")).strip(" .,!")
            if rest and len(rest.split()) <= 4:
                found[asked] = rest
        return schema(**found)


MOCK_EMAIL = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[A-Za-z]{2,}")
MOCK_PHONE = re.compile(r"\+?\d[\d .-]{5,}\d")
MOCK_INTRO = re.compile(r"^(mi chiamo|sono|il mio nome è|io sono)\s+", re.I)
STOPWORDS = {"della", "delle", "dello", "degli", "sono", "come", "cosa", "quale",
             "quali", "questo", "questa", "vorrei", "posso", "avete", "fate",
             "fare", "voglio", "avere", "anche", "molto", "your", "with", "what",
             "have", "that", "this"}


def _content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower())
            if len(w) >= 4 and w not in STOPWORDS}


def _same_word(a: str, b: str) -> bool:
    """Crude Italian stemming: same first five letters (costa/costi/costo)."""
    return a[:5] == b[:5] if min(len(a), len(b)) >= 5 else a == b
