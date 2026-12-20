"""Tenant config validation (ADR 0006, roadmap step 2.1).

One test per error the loader must catch, plus: every shipped config loads,
and `deptbot validate` reports the same errors from the command line.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from deptbot.cli import main as cli_main
from deptbot.config import ConfigError, load_tenant

ROOT = Path(__file__).resolve().parent.parent
SHIPPED = sorted((ROOT / "configs").glob("*.yaml")) + sorted(
    (ROOT / "tests" / "configs").glob("*.yaml"))

VALID = """\
version: 1
tenant: test-config
components:
  llm: default
  vector_store: in_memory
departments:
  - id: ordini
    handler: custom
    sticky: true
    exit_phrases: ["menu"]
  - id: faq
    handler: faq
    options:
      faq:
        - ["quanto costate?", "Niente."]
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "tenant.yaml"
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def load_error(tmp_path: Path, text: str) -> str:
    with pytest.raises(ConfigError) as exc:
        load_tenant(str(write(tmp_path, text)))
    return str(exc.value)


# --- valid configs ----------------------------------------------------------------

@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_shipped_configs_load(path):
    load_tenant(str(path))


def test_valid_config_loads_with_typed_options(tmp_path):
    cfg = load_tenant(str(write(tmp_path, VALID)))
    assert cfg.version == 1
    assert cfg.department("faq").options["faq"] == [("quanto costate?", "Niente.")]
    assert cfg.department("ordini").sticky is True


# --- one test per error -------------------------------------------------------------

def test_typo_in_department_key_fails(tmp_path):
    err = load_error(tmp_path, VALID.replace("sticky: true", "stiky: true"))
    assert "stiky" in err
    assert "unknown key" in err
    assert "ordini" in err          # names the department


def test_unknown_tenant_key_fails(tmp_path):
    err = load_error(tmp_path, VALID.replace("tenant: test-config",
                                             "tenant: test-config\nwelcom: Ciao"))
    assert "welcom" in err and "unknown key" in err


def test_unknown_option_key_fails(tmp_path):
    err = load_error(tmp_path, VALID.replace("      faq:\n", "      fac:\n"))
    assert "fac" in err and "faq" in err


def test_handler_key_outside_options_fails(tmp_path):
    err = load_error(tmp_path, VALID.replace("    options:\n      faq:", "    faq:"))
    assert "unknown key" in err and "faq" in err


def test_unregistered_handler_fails(tmp_path):
    err = load_error(tmp_path, VALID.replace("handler: custom", "handler: custon"))
    assert "custon" in err and "handler" in err


def test_unregistered_component_fails(tmp_path):
    err = load_error(tmp_path, VALID.replace("vector_store: in_memory",
                                             "vector_store: qdrant"))
    assert "qdrant" in err and "vector_store" in err


def test_duplicate_department_id_fails(tmp_path):
    err = load_error(tmp_path, VALID.replace("id: faq", "id: ordini"))
    assert "duplicate" in err and "ordini" in err


def test_sticky_department_without_exit_phrase_fails(tmp_path):
    text = VALID.replace('    exit_phrases: ["menu"]\n', "")
    text = text.replace("tenant: test-config", "tenant: test-config\nexit_phrases: []")
    err = load_error(tmp_path, text)
    assert "ordini" in err and "exit phrase" in err


def test_sticky_department_uses_tenant_exit_phrases(tmp_path):
    cfg = load_tenant(str(write(tmp_path, VALID.replace('    exit_phrases: ["menu"]\n', ""))))
    assert cfg.department("ordini").exit_phrases == []
    assert "menu" in cfg.exit_phrases


def test_unknown_version_fails(tmp_path):
    err = load_error(tmp_path, VALID.replace("version: 1", "version: 2"))
    assert "version" in err


def test_missing_plugin_fails(tmp_path):
    err = load_error(tmp_path, "plugins: [modulo_che_non_esiste]\n" + VALID)
    assert "modulo_che_non_esiste" in err


def test_plugin_registers_a_handler(tmp_path, monkeypatch):
    (tmp_path / "acme_plugin.py").write_text(textwrap.dedent("""\
        from deptbot.config import HandlerOptions
        from deptbot.ports import HandlerResult
        from deptbot.registry import register

        @register("handler", "acme")
        class AcmeHandler:
            class Options(HandlerOptions):
                greeting: str = "ciao"

            def __init__(self, dept, config):
                self.greeting = dept.options["greeting"]

            def answer(self, query, session):
                return HandlerResult(reply=self.greeting)
        """), encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    text = "plugins: [acme_plugin]\n" + VALID.replace(
        "handler: custom", "handler: acme\n    options: {greeting: salve}")
    cfg = load_tenant(str(write(tmp_path, text)))
    assert cfg.department("ordini").options == {"greeting": "salve"}


def test_not_a_mapping_fails(tmp_path):
    err = load_error(tmp_path, "- just\n- a list\n")
    assert "mapping" in err


# --- deptbot validate ------------------------------------------------------------------

def test_validate_command_accepts_shipped_configs(capsys):
    assert cli_main(["validate", *map(str, SHIPPED)]) == 0
    assert "OK" in capsys.readouterr().out


def test_validate_command_reports_errors(tmp_path, capsys):
    bad = write(tmp_path, VALID.replace("sticky: true", "stiky: true"))
    assert cli_main(["validate", str(bad)]) == 1
    assert "stiky" in capsys.readouterr().out


# --- outputs (ADR 0009, step P.1) -------------------------------------------------

OUTPUTS = """\
outputs:
  lead:
    type: webhook
    options:
      url: "https://hooks.example.com/lead"
      method: post
"""


def test_output_loads_with_validated_options(tmp_path):
    cfg = load_tenant(str(write(tmp_path, VALID + OUTPUTS)))
    assert cfg.outputs["lead"].options["method"] == "POST"
    assert cfg.outputs["lead"].options["retries"] == 2


def test_unknown_output_type_fails(tmp_path):
    err = load_error(tmp_path, VALID + OUTPUTS.replace("type: webhook", "type: telegraph"))
    assert "outputs.lead: type:" in err and "telegraph" in err


def test_output_bad_option_fails(tmp_path):
    err = load_error(tmp_path, VALID + OUTPUTS.replace("method: post", "metod: post"))
    assert "outputs.lead: options.metod: unknown key" in err


def test_output_url_must_be_http(tmp_path):
    err = load_error(tmp_path, VALID + OUTPUTS.replace("https://hooks", "ftp://hooks"))
    assert "outputs.lead: options.url" in err


def test_faq_entries_as_question_answer_mappings(tmp_path):
    text = VALID.replace('        - ["quanto costate?", "Niente."]',
                         '        - question: "quanto costate?"\n          answer: "Niente."')
    cfg = load_tenant(str(write(tmp_path, text)))
    assert cfg.department("faq").options["faq"] == [("quanto costate?", "Niente.")]


def test_faq_entry_mapping_needs_both_keys(tmp_path):
    text = VALID.replace('        - ["quanto costate?", "Niente."]',
                         '        - question: "quanto costate?"\n          risposta: "Niente."')
    assert "needs exactly `question` and `answer`" in load_error(tmp_path, text)
