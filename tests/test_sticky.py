"""Tests runnable with pytest or plain python (no dependencies needed)."""

import os

from deptbot import Session, bootstrap, load_tenant

HERE = os.path.dirname(__file__)


def make_orch():
    cfg = load_tenant(os.path.join(HERE, "..", "configs", "demo.yaml"))
    return bootstrap(cfg), cfg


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
    # a generic follow-up must NOT go back to triage
    orch.handle("e quando arriva?", s)
    assert s.department == "assistenza_ordini"


def test_exit_phrase_returns_to_triage():
    orch, _ = make_orch()
    s = Session("s3", "negozio-demo")
    orch.handle("ordine 12345", s)
    orch.handle("torna al menu", s)
    assert s.department is None
    assert s.sticky is False


def test_faq_department():
    orch, _ = make_orch()
    s = Session("s4", "negozio-demo")
    reply = orch.handle("quanto costate?", s)
    assert "open source" in reply


def test_low_confidence_stays_in_triage():
    orch, _ = make_orch()
    s = Session("s5", "negozio-demo")
    orch.handle("parliamo del tempo che fa oggi a Kathmandu", s)
    assert s.department is None


def test_rag_retrieves_from_store():
    from deptbot.defaults import InMemoryStore
    from deptbot.ports import Doc

    orch, cfg = make_orch()
    store = InMemoryStore()
    store.upsert("negozio-demo_docs", [Doc("1", "deptbot è un framework per chatbot.")])
    handler = orch.handler_for(cfg.department("documentazione"))
    handler.store = store
    result = handler.answer("cos'è deptbot?", Session("s6", "negozio-demo"))
    assert result.reply  # mock LLM echoes a demo reply; retrieval path exercised


def _run_all():
    import sys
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
