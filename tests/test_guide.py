"""The Italian guide says what the code does (step P.7).

- Every YAML example is a valid config, every dialogue example passes.
- The reference tables for agents list every config key with its default.
- The example plug-ins work.

Each ```yaml block of docs/guida/**/*.md is a piece of a tenant config: it
is merged into the example tenant (departments replaced by id, other
sections replaced whole) and the result must pass the same validation as
`deptbot validate`. A block with `version` and `departments` is a whole config
and is validated alone; a block with `turns` is a dialogue and is run.
"""

from __future__ import annotations

import copy
import io
import json
import re
import smtplib
import sys
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import test_dialogues
import yaml
from pydantic import BaseModel
from pydantic_core import PydanticUndefined

import deptbot.config as cfg
from deptbot import Session, bootstrap, registry
from deptbot.config import validate_tenant
from deptbot.handlers import form
from deptbot.ports import OutputContext

ROOT = Path(__file__).resolve().parent.parent
GUIDE_DIR = ROOT / "docs" / "guida"
PAGES = sorted(GUIDE_DIR.rglob("*.md"))
BASE = yaml.safe_load((ROOT / "configs" / "siti-veloci.yaml").read_text(encoding="utf-8"))


def _blocks(language: str):
    for page in PAGES:
        text = page.read_text(encoding="utf-8")
        for i, block in enumerate(re.findall(rf"```{language}\n(.*?)```", text, flags=re.S), 1):
            yield pytest.param(block, id=f"{page.relative_to(GUIDE_DIR).as_posix()}-{i}")


YAML_BLOCKS = list(_blocks("yaml"))
PLUGINS = {}
for _param in _blocks("python"):
    _code = _param.values[0]
    PLUGINS[re.match(r"# file: (\w+)\.py\n", _code).group(1)] = _code


@pytest.fixture
def plugins(monkeypatch):
    """The guide's plug-ins as importable modules, unregistered afterwards."""
    monkeypatch.setattr(registry, "_REGISTRY",
                        {port: dict(names) for port, names in registry._REGISTRY.items()})
    modules = {}
    for name, code in PLUGINS.items():
        modules[name] = types.ModuleType(name)
        exec(compile(code, f"{name}.py", "exec"), modules[name].__dict__)
        monkeypatch.setitem(sys.modules, name, modules[name])
    return modules


# --- YAML examples ------------------------------------------------------------------

def test_guide_has_examples():
    assert len(YAML_BLOCKS) >= 6


@pytest.mark.parametrize("block", YAML_BLOCKS)
def test_guide_example_is_valid(block, plugins, tmp_path):
    fragment = yaml.safe_load(block)
    assert isinstance(fragment, dict)
    if "turns" in fragment:
        path = tmp_path / "dialogue.yaml"
        path.write_text(block, encoding="utf-8")
        test_dialogues.test_dialogue(path)
        return
    _validate(fragment)


def _validate(fragment: dict) -> cfg.TenantConfig:
    if "version" in fragment and "departments" in fragment:
        return validate_tenant(copy.deepcopy(fragment), source="guide")
    config = copy.deepcopy(BASE)
    for key, value in fragment.items():
        if key == "departments":
            by_id = {d["id"]: d for d in config["departments"]}
            for dept in value:
                by_id[dept["id"]] = dept
            config["departments"] = list(by_id.values())
        elif key == "outputs":
            config[key] = {**config[key], **value}
        else:
            config[key] = value
    return validate_tenant(config, source="guide")


@pytest.mark.parametrize("block", [
    p for p in YAML_BLOCKS if "handler: form" in p.values[0]])
def test_guide_forms_can_work(block):
    """What `deptbot validate` does not check: sticky forms, known placeholders."""
    fragment = yaml.safe_load(block)
    config = _validate(fragment)
    always = {"submitted_at", "consent_at", "consent_text", "tenant", "department"}
    for dept in fragment["departments"]:
        if dept["handler"] != "form":
            continue
        assert dept["sticky"] is True
        options = config.department(dept["id"]).options
        names = {f["name"] for f in options["fields"]}
        params = config.outputs[options["submit_to"]].options.get("params") or {}
        used = set(re.findall(r"(?<!\$)\{(\w+)\}", " ".join(params.values())))
        assert used <= names | always


def test_guide_links_exist():
    missing = []
    for page in PAGES:
        for link in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", page.read_text(encoding="utf-8")):
            if not (page.parent / link).exists():
                missing.append(f"{page.name}: {link}")
    assert not missing


# --- reference tables ---------------------------------------------------------------

REFERENCE = (GUIDE_DIR / "agenti" / "riferimento.md").read_text(encoding="utf-8")
TABLES = dict(re.findall(r"<!-- model: ([\w.]+) -->\n((?:\|.*\n)+)", REFERENCE))


def _models() -> dict[str, type[BaseModel]]:
    cfg._import_builtins()
    models = {"tenant": cfg.TenantConfig, "department": cfg.DepartmentConfig,
              "output": cfg.OutputConfig, "server": cfg.ServerConfig,
              "telegram": cfg.TelegramConfig, "review": cfg.ReviewConfig,
              "form.field": form.FieldSpec, "form.consent": form.ConsentSpec}
    for port, names in registry._REGISTRY.items():
        for name, cls in names.items():
            if cls.__module__.startswith("deptbot.") and hasattr(cls, "Options"):
                models[f"{port}.{name}"] = cls.Options
    return models


def test_reference_covers_every_model():
    assert set(TABLES) == set(_models())


@pytest.mark.parametrize("name", sorted(_models()))
def test_reference_matches_the_code(name):
    """Same keys, same defaults: a new config key must be documented."""
    rows = re.findall(r"^\| `(\w+)` \| (.*?) \| ", TABLES[name], flags=re.M)
    fields = _models()[name].model_fields
    assert [key for key, _ in rows] == list(fields)
    for key, cell in rows:
        default = fields[key].get_default(call_default_factory=True)
        if default is PydanticUndefined:
            assert cell == "—", key
        elif isinstance(default, BaseModel):
            assert cell == "vedi sotto", key
        else:
            assert yaml.safe_load(cell.strip("`")) == default, key


# --- plug-in examples ---------------------------------------------------------------

def _fragment(plugin: str) -> dict:
    return next(f for p in YAML_BLOCKS
                if (f := yaml.safe_load(p.values[0])).get("plugins") == [plugin])


def _bot(plugin: str):
    fragment = _fragment(plugin)
    components = {**fragment.get("components", {}), "llm": "default"}
    config = _validate({**fragment, "components": components, "llm_options": {}})
    return bootstrap(config), Session("guide", config.tenant)


def test_plugin_disponibilita(plugins, monkeypatch):
    bot, session = _bot("plugin_disponibilita")

    def urlopen(url, timeout):
        code = url.rsplit("/", 1)[1]
        if code == "ZZ000":
            raise urllib.error.HTTPError(url, 404, "", {}, None)
        if code == "KO500":
            raise urllib.error.URLError("down")
        return io.BytesIO(json.dumps({"disponibile": code == "AB123"}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert "Qual è il codice" in bot.handle("disponibilità prodotto", session)
    assert "AB123 è disponibile" in bot.handle("ab123", session)
    assert session.core_data["product"] == "AB123"
    assert "CD456 al momento non" in bot.handle("e CD456?", session)
    assert "Non trovo" in bot.handle("ZZ000", session)
    assert "Non riesco" in bot.handle("KO500", session)
    bot.handle("un altro prodotto", session)
    assert session.department == "disponibilita"
    bot.handle("quanto costa un sito?", session)  # asked twice: changes topic
    assert session.department == "faq"


def test_plugin_email(plugins, monkeypatch):
    sent = []

    class SMTP:
        def __init__(self, host, port, timeout):
            assert host == "smtp.example.com"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, context):
            pass

        def login(self, user, password):
            if password != "ok":
                raise smtplib.SMTPAuthenticationError(535, b"no")

        def send_message(self, message):
            sent.append(message)

    monkeypatch.setattr(smtplib, "SMTP", SMTP)
    cls = registry.get("output", "email")
    output = cls(cls.Options(**_fragment("plugin_email")["outputs"]["lead"]["options"]))
    context = OutputContext(tenant="t", department="d", output="lead")
    for name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    assert "SMTP_USER" in output.send({"nome": "Anna"}, context).error
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_USER", "bot@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "bad")
    assert not output.send({"nome": "Anna"}, context).ok
    monkeypatch.setenv("SMTP_PASSWORD", "ok")
    assert output.send({"nome": "Anna"}, context).ok
    assert sent[0]["To"] == "commerciale@example.com"
    assert "nome: Anna" in sent[0].get_content()


def test_plugin_cartella(plugins, monkeypatch, tmp_path):
    folder = tmp_path / "manuali"
    folder.mkdir()
    (folder / "filtro.md").write_text(
        "Il filtro si pulisce con acqua tiepida.\n\nLa garanzia dura due anni.",
        encoding="utf-8")
    monkeypatch.setenv("KNOWLEDGE_DIR", str(tmp_path))
    bot, session = _bot("plugin_cartella")
    assert "Risposta demo" in bot.handle("come si pulisce il filtro?", session)
    assert session.department == "manuali"
    store = bot.handler_for(bot.config.department("manuali")).store
    assert [d.text for d in store.search("manuali", "quanto dura la garanzia?")] == [
        "La garanzia dura due anni."]
    assert store.search("manuali", "biciclette") == []
