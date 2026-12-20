"""Tests runnable with pytest or plain python, with ZERO dependencies.

Configs are built programmatically (not via YAML) so the suite exercises
the core behavior without PyYAML installed. The demo (examples/run_demo.py)
is the only entry point that needs PyYAML.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from deptbot import Session, bootstrap  # noqa: E402
from deptbot.config import DepartmentConfig, TenantConfig  # noqa: E402
from deptbot.orchestrator import Orchestrator, TriageSchema  # noqa: E402
from deptbot.ports import ChatRequest, LLMResponse  # noqa: E402


def make_cfg() -> TenantConfig:
    return TenantConfig(
        tenant="negozio-demo",
        welcome="Ciao! Come posso aiutarti?",
        components={"llm": "default", "vector_store": "in_memory"},
        departments=[
            DepartmentConfig(
                id="assistenza_ordini",
                handler="custom",
                description="Stato e problemi con ordini e spedizioni",
                sticky=True,
                exit_phrases=["menu", "torna al menu"],
            ),
            DepartmentConfig(
                id="faq",
                handler="faq",
                description="Domande generali su prezzi, orari, costi",
                sticky=False,
                options={"faq": [
                    ["quanto costate?", "La demo di deptbot è gratuita: è un progetto open source."],
                    ["quali sono gli orari?", "Siamo aperti dal lunedì al venerdì, 9-18."],
                ]},
            ),
            DepartmentConfig(
                id="documentazione",
                handler="rag",
                description="Informazioni dai documenti e manuali",
                options={"collection": "negozio-demo_docs"},
            ),
        ],
    )


def make_orch():
    cfg = make_cfg()
    return bootstrap(cfg), cfg


# --- triage and sticky ------------------------------------------------------

def test_triage_routes_to_order_support_with_core_data():
    orch, _ = make_orch()
    s = Session("s1", "negozio-demo")
    reply = orch.handle("dov'è il mio ordine 12345?", s)
    assert s.department == "assistenza_ordini"
    assert s.sticky is True
    assert s.core_data["order_id"] == "12345"
    assert "12345" in reply


def test_sticky_session_stays_in_department():
    orch, _ = make_orch()
    s = Session("s2", "negozio-demo")
    orch.handle("il mio ordine 12345 non è arrivato", s)
    orch.handle("e quando arriva?", s)
    assert s.department == "assistenza_ordini"


# --- BUGFIX 1: sticky:false must not trap the user ---------------------------

def test_non_sticky_department_retroutes_each_message():
    orch, _ = make_orch()
    s = Session("s3", "negozio-demo")
    orch.handle("quanto costate?", s)                       # -> faq (non-sticky)
    assert s.department == "faq"
    reply = orch.handle("dov'è il mio ordine 12345?", s)    # must reach orders
    assert s.department == "assistenza_ordini"
    assert "12345" in reply


# --- BUGFIX 2: data given later must reach the session -----------------------

def test_followup_core_data_reaches_session():
    orch, _ = make_orch()
    s = Session("s4", "negozio-demo")
    orch.handle("ho un problema con un ordine", s)   # no id yet
    assert s.core_data.get("order_id") is None
    orch.handle("è il 12345", s)                     # id given later
    assert s.core_data["order_id"] == "12345"
    orch.handle("quando arriva?", s)
    assert s.department == "assistenza_ordini"        # no loop asking the id


# --- BUGFIX 3: exit phrases must match exactly -------------------------------

def test_exit_phrase_returns_to_triage():
    orch, _ = make_orch()
    s = Session("s5", "negozio-demo")
    orch.handle("ordine 12345", s)
    orch.handle("torna al menu", s)
    assert s.department is None


def test_exit_phrase_needs_exact_match():
    orch, _ = make_orch()
    s = Session("s6", "negozio-demo")
    orch.handle("il mio ordine 12345 non è arrivato", s)
    orch.handle("ho un altro ordine da chiedere", s)   # contains "altro"...
    assert s.department == "assistenza_ordini"          # ...but must NOT exit


# --- BUGFIX 4: unknown department must not crash ------------------------------

class BadLLM:
    def chat(self, request: ChatRequest) -> LLMResponse:
        return LLMResponse(content=TriageSchema(department="reparto_che_non_esiste",
                                                confidence=0.99))


def test_unknown_department_falls_back_gracefully():
    orch = Orchestrator(make_cfg(), BadLLM())
    s = Session("s7", "negozio-demo")
    reply = orch.handle("voglio la luna", s)   # must not raise
    assert s.department is None
    assert reply  # low-confidence reply


# --- transfer_to_triage: user changes topic mid-conversation ------------------

def test_transfer_retroutes_same_message():
    orch, _ = make_orch()
    s = Session("s8", "negozio-demo")
    orch.handle("il mio ordine 12345 non è arrivato", s)      # sticky: orders
    reply = orch.handle("ma quanto costate?", s)              # topic change
    assert s.department == "faq"                               # re-triaged
    assert "open source" in reply                              # same message answered


# --- FAQ and RAG ---------------------------------------------------------------

def test_faq_department():
    orch, _ = make_orch()
    s = Session("s9", "negozio-demo")
    reply = orch.handle("quanto costate?", s)
    assert "open source" in reply


def test_rag_retrieves_from_store():
    from deptbot.defaults import InMemoryStore
    from deptbot.ports import Doc

    orch, cfg = make_orch()
    store = InMemoryStore()
    store.upsert("negozio-demo_docs", [Doc("1", "deptbot è un framework per chatbot.")])
    handler = orch.handler_for(cfg.department("documentazione"))
    handler.store = store
    result = handler.answer("cos'è deptbot?", Session("s10", "negozio-demo"))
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
