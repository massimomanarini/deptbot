"""FAQ replies written by the model, `reply: composed` (roadmap step P.13, ADR 0012).

Python tests, not dialogues: they need a scripted model. Whole turns run
through the orchestrator on the shipped example.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from deptbot import Session, bootstrap, load_tenant
from deptbot.config import ConfigError, validate_tenant
from deptbot.handlers.faq import ComposedReply, _unsupported
from deptbot.orchestrator import TriageSchema
from deptbot.ports import ChatRequest, LLMError, LLMResponse

ROOT = Path(__file__).resolve().parent.parent


class Scripted:
    """Triage always picks `faq`; composed replies come from the script."""

    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []

    def chat(self, request: ChatRequest) -> LLMResponse:
        if request.schema is TriageSchema:
            return LLMResponse(content=TriageSchema("faq", 0.9, {}))
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return LLMResponse(content=reply)


def bot(*replies):
    cfg = load_tenant(str(ROOT / "configs" / "siti-veloci.yaml"))
    cfg.components["llm"], cfg.llm_options = "default", {}
    orch = bootstrap(cfg)
    orch.llm = orch.handler_for(cfg.department("faq")).llm = llm = Scripted(*replies)
    answers = [answer for _, answer in cfg.department("faq").options["faq"]]
    return orch, Session("s", cfg.tenant), llm, answers


def test_reply_is_the_models_and_sees_facts_and_conversation():
    first = "Per un ristorante ti direi Silver, a 399 euro: hai fino a 5 pagine."
    second = "Sì, è pronto in 48 ore da quando ci mandi testi e immagini."
    orch, session, llm, answers = bot(ComposedReply([3], first), ComposedReply([6], second))
    assert orch.handle("ho un ristorante, quale mi consigli?", session) == first
    assert orch.handle("e fate in fretta?", session) == second
    system, *history = llm.requests[1].messages
    assert all(answer in system.content for answer in answers)
    assert "ho un ristorante" not in system.content
    assert "Parli a nome di Siti Veloci" in system.content
    assert [m.content for m in history] == [
        "ho un ristorante, quale mi consigli?", first, "e fate in fretta?"]


@pytest.mark.parametrize("invented", [
    "Per te facciamo 250 €!",                             # a price from nowhere
    "Per te Silver con il 5% di sconto.",                 # 5 is a number of pages
    "Silver ti costa solo 5 euro.",
    "Silver costa 399 €, scrivici su siti-gratis.example.com",
    "",
    "bla " * 500,
])
def test_unsupported_reply_is_replaced_by_the_entry(invented, caplog):
    orch, session, _, answers = bot(ComposedReply([3], invented))
    with caplog.at_level(logging.WARNING):
        assert orch.handle("mi fai uno sconto?", session) == answers[2]
    assert "composed reply not sent" in caplog.text
    assert "sconto" not in caplog.text  # no message text in the log


def test_several_entries_fall_back_together():
    orch, session, _, answers = bot(ComposedReply([3, 4, 3], "Insieme fanno 998 €."))
    assert orch.handle("silver più gold?", session) == f"{answers[2]}\n\n{answers[3]}"


def test_a_figure_of_an_entry_not_named_is_refused():
    orch, session, _, answers = bot(ComposedReply([2], "Bronze costa 399 €."))
    assert orch.handle("bronze?", session) == answers[1]


def test_no_entry_applies_transfers():
    orch, session, *_ = bot(ComposedReply([], "Certo, facciamo anche app!"))
    assert orch.handle("fate anche app?", session) == orch.config.out_of_scope_reply


@pytest.mark.parametrize("failure", [LLMError("down"), ComposedReply([99], "Ciao")])
def test_unusable_model_falls_back_to_keywords(failure):
    orch, session, *_ = bot(failure)
    assert "299" in orch.handle("quanto costa?", session)


@pytest.mark.parametrize("reply, source, ok", [
    ("Costa 1200 euro", "Il prezzo è 1.200,00 €", True),
    ("Costa € 1.200", "Il prezzo è 1200 euro", True),
    ("Costa 12 €", "Il prezzo è 1.200 €", False),
    ("Costa 1,5 €", "Il prezzo è 15 €", False),
    ("Sconto del 10 per cento", "Sconto del 10%", True),
    ("Vedi example.com/contatti.", "Vedi https://www.example.com/contatti", True),
    ("Vedi example.co", "Vedi https://example.com", False),
    ("Scrivi a info@example.com", "Scrivi a studio@example.com", False),
    ("Lavora con M3BS e 045web", "Partner: 045web srl, M3BS Holding", True),
])
def test_figures_and_addresses(reply, source, ok):
    assert (_unsupported(reply, source) == "") is ok


@pytest.mark.parametrize("options, message", [
    ({"reply": "composed"}, "needs `match: llm`"),
    ({"match": "llm", "instructions": "Dai del tu"}, "needs `reply: composed`"),
])
def test_incoherent_options_are_refused(options, message):
    with pytest.raises(ConfigError, match=message):
        validate_tenant({"tenant": "t", "departments": [
            {"id": "faq", "handler": "faq", "options": {**options, "faq": [["a", "b"]]}}]})


def test_real_adapters_carry_the_schema():
    """A list of numbers survives the strict schema of the `claude` LLM."""
    from pydantic import TypeAdapter

    from deptbot.llm.claude import _strict_schema

    adapter = TypeAdapter(ComposedReply)
    schema, pairs = _strict_schema(adapter.json_schema())
    assert schema["properties"]["entries"] == {"type": "array", "items": {"type": "integer"}}
    assert not pairs
    assert adapter.validate_python({"entries": [1, 2], "reply": "x"}) == ComposedReply([1, 2], "x")
