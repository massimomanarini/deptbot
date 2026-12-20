"""Orchestrator tests that need a custom test double.

Conversation behavior is tested as dialogues in tests/dialogues/ (run by
tests/test_dialogues.py). This module keeps only the cases a dialogue cannot
express until roadmap step 2.4 adds scripted LLM responses: classifiers that
return what the keyword mock never would, test handlers, an injected store.

Runs with pytest, or with plain python (needs the package installed).
"""

import sys
from pathlib import Path

from deptbot import Session, bootstrap, load_tenant
from deptbot.config import DepartmentConfig, TenantConfig
from deptbot.orchestrator import Orchestrator, TriageSchema
from deptbot.ports import ChatRequest, HandlerResult, LLMResponse
from deptbot.registry import register

DEMO = str(Path(__file__).resolve().parent.parent / "configs" / "demo.yaml")


# --- a hallucinated department must not crash -----------------------------------

class BadLLM:
    def chat(self, request: ChatRequest) -> LLMResponse:
        return LLMResponse(content=TriageSchema(department="reparto_che_non_esiste",
                                                confidence=0.99))


def test_unknown_department_falls_back_gracefully():
    cfg = load_tenant(DEMO)
    bootstrap(cfg)  # registers the built-in handlers
    orch = Orchestrator(cfg, BadLLM())
    s = Session("s7", cfg.tenant)
    reply = orch.handle("voglio la luna", s)   # must not raise
    assert s.department is None
    assert reply == cfg.low_confidence_reply


# --- RAG retrieval path ---------------------------------------------------------

def test_rag_retrieves_from_store():
    from deptbot.defaults import InMemoryStore
    from deptbot.ports import Doc

    cfg = load_tenant(DEMO)
    orch = bootstrap(cfg)
    store = InMemoryStore()
    store.upsert("negozio-demo_docs", [Doc("1", "deptbot è un framework per chatbot.")])
    handler = orch.handler_for(cfg.department("documentazione"))
    handler.store = store
    result = handler.answer("cos'è deptbot?", Session("s10", cfg.tenant))
    assert result.reply  # mock LLM echoes a demo reply; retrieval path exercised


# --- transfer is bounded and never loses the session (roadmap 1.3) --------------


@register("handler", "test_always_transfer")
class AlwaysTransfer:
    """A department that says "not mine" to every message."""

    def __init__(self, dept, config):
        pass

    def answer(self, query, session):
        return HandlerResult(reply="", transfer=True)


class ScriptedTriage:
    """Classifier double: returns the scripted departments in a loop."""

    def __init__(self, *departments, confidence=0.9):
        self.departments = departments
        self.confidence = confidence
        self.calls = 0

    def chat(self, request: ChatRequest) -> LLMResponse:
        dept = self.departments[self.calls % len(self.departments)]
        self.calls += 1
        return LLMResponse(content=TriageSchema(department=dept,
                                                confidence=self.confidence))


def _ping_pong_cfg() -> TenantConfig:
    return TenantConfig(
        tenant="ping-pong",
        welcome="Ciao",
        out_of_scope_reply="fuori ambito",
        departments=[
            DepartmentConfig(id="a", handler="test_always_transfer", sticky=True),
            DepartmentConfig(id="b", handler="test_always_transfer", sticky=True),
        ],
    )


def test_two_departments_transferring_to_each_other_terminate():
    llm = ScriptedTriage("a", "b")
    orch = Orchestrator(_ping_pong_cfg(), llm)
    s = Session("pp1", "ping-pong")
    reply = orch.handle("ciao", s)          # must not raise RecursionError
    assert reply == "fuori ambito"
    assert llm.calls == 2                   # triage, then one transfer at most
    assert s.department is None             # was in triage, stays in triage


def test_declined_transfer_keeps_the_session():
    llm = ScriptedTriage("a", "b")
    orch = Orchestrator(_ping_pong_cfg(), llm)
    s = Session("pp2", "ping-pong", department="a", sticky=True,
                core_data={"order_id": "12345"})
    reply = orch.handle("ciao", s)
    assert reply == "fuori ambito"
    assert llm.calls == 1                   # sticky: only the transfer triages
    assert (s.department, s.sticky, s.core_data) == ("a", True, {"order_id": "12345"})


def test_transfer_back_to_the_same_department_is_declined():
    llm = ScriptedTriage("a")               # classifier insists on "a"
    orch = Orchestrator(_ping_pong_cfg(), llm)
    s = Session("pp3", "ping-pong", department="a", sticky=True)
    reply = orch.handle("ciao", s)
    assert reply == "fuori ambito"
    assert (s.department, s.sticky) == ("a", True)


def _run_all():
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as e:
                failed += 1
                print(f"FAIL {name}: {e}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    _run_all()
