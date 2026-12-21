"""`form` handler cases a dialogue cannot express (ADR 0009, step P.2):
an LLM double that proposes bad values or fails, and pure validation."""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path

import pytest

from deptbot import Session, bootstrap, load_tenant
from deptbot.config import ConfigError
from deptbot.handlers.form import FieldSpec, validate_value
from deptbot.ports import ChatRequest, LLMResponse

FORM = str(Path(__file__).resolve().parent / "configs" / "form.yaml")


class ScriptedExtractor:
    """Answers form-extraction calls with the given field values, in order."""

    def __init__(self, *answers):
        self.answers = list(answers)

    def chat(self, request: ChatRequest) -> LLMResponse:
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        names = {f.name for f in fields(request.schema)}
        assert set(answer) <= names
        return LLMResponse(content=request.schema(**answer))


def llm_form(*answers):
    cfg = load_tenant(FORM)
    orch = bootstrap(cfg)
    handler = orch.handler_for(cfg.department("contatto_llm"))
    handler.llm = ScriptedExtractor(*answers)
    return handler, Session("s", cfg.tenant)


def turn(handler, session, text):
    session.add("user", text)
    result = handler.answer(text, session)
    session.core_data.update(result.core_data)
    session.add("assistant", result.reply)
    return result


def test_invalid_value_from_model_is_not_kept():
    handler, s = llm_form({}, {"email": "not-an-email"})
    turn(handler, s, "vorrei un preventivo")
    turn(handler, s, "Anna")  # text field the double ignores: asked again
    state = s.core_data["form:contatto_llm"]
    assert state["asking"] == "nome" and state["values"] == {}


def test_model_proposal_is_validated_and_normalized():
    handler, s = llm_form({"nome": "Anna", "email": "ANNA@EXAMPLE.COM"})
    result = turn(handler, s, "sono Anna, ANNA@EXAMPLE.COM")
    assert s.core_data["form:contatto_llm"]["values"] == {
        "nome": "Anna", "email": "anna@example.com"}
    assert "Confermi" in result.reply


def test_model_failure_keeps_the_form_going():
    handler, s = llm_form({}, RuntimeError("provider down"))
    turn(handler, s, "vorrei un preventivo")
    result = turn(handler, s, "Anna")
    assert not result.exit
    assert "Come ti chiami?" in result.reply


@pytest.mark.parametrize("ftype,raw,expected", [
    ("email", " Anna@Example.COM ", "anna@example.com"),
    ("email", "anna@example", None),
    ("phone", "+39 (02) 123-4567", "+39021234567"),
    ("phone", "12", None),
    ("number", "3,5", "3,5"),
    ("number", "tre", None),
    ("text", "   ", None),
])
def test_validate_value(ftype, raw, expected):
    assert validate_value(FieldSpec(name="f", ask="?", type=ftype), raw) == expected


@pytest.mark.parametrize("raw", ["3333333333", "+39 333 333 3333", "1234567890",
                                 "0987654321", "000000"])
def test_invented_phone_is_refused(raw):
    assert validate_value(FieldSpec(name="f", ask="?", type="phone"), raw) is None


@pytest.mark.parametrize("raw", ["333 1234567", "+39 333 3334333", "02 12345678",
                                 "+44 20 7946 0958"])
def test_plausible_phone_is_kept(raw):
    assert validate_value(FieldSpec(name="f", ask="?", type="phone"), raw)


def test_choice_returns_the_configured_spelling():
    spec = FieldSpec(name="f", ask="?", type="choice", choices=["Gold", "Silver"])
    assert validate_value(spec, "gold") == "Gold"
    assert validate_value(spec, "platinum") is None


def test_form_must_send_to_a_declared_output(tmp_path):
    text = Path(FORM).read_text(encoding="utf-8").replace(
        "submit_to: lead_broken", "submit_to: nowhere")
    path = tmp_path / "t.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="output 'nowhere' is not declared"):
        load_tenant(str(path))


def test_choice_field_needs_choices(tmp_path):
    text = Path(FORM).read_text(encoding="utf-8").replace(
        "{name: telefono, ask: \"Il tuo numero?\", type: phone}",
        "{name: piano, ask: \"Quale piano?\", type: choice}")
    path = tmp_path / "t.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="type choice needs choices"):
        load_tenant(str(path))
