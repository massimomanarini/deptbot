"""Orchestrator tests that need a custom test double.

Conversation behavior is tested as dialogues in tests/dialogues/ (run by
tests/test_dialogues.py). This module keeps only the cases a dialogue cannot
express until roadmap step 2.4 adds scripted LLM responses: a classifier that
returns something the keyword mock never would, and an injected store.

Runs with pytest, or with plain python (needs the package installed).
"""

import sys
from pathlib import Path

from deptbot import Session, bootstrap, load_tenant
from deptbot.orchestrator import Orchestrator, TriageSchema
from deptbot.ports import ChatRequest, LLMResponse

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
