"""Tenant configuration: strict Pydantic models and the YAML loader (ADR 0006).

- Every model forbids unknown keys: a typo such as `stiky: true` is a load
  error that names the key and the department, not a silently ignored option.
- Handler settings live under the department's `options:` key and are
  validated against the handler class's `Options` model (a HandlerOptions
  subclass). A handler without an `Options` model takes no options.
- `load_tenant` imports the tenant's `plugins`, then checks that every
  handler, component and output name is registered, and that departments
  send only to declared outputs. Models built in Python get the
  structural checks only (unique ids, exit phrases for sticky departments).

PyYAML is the only parser: hand-rolled YAML parsing is a bug factory.
"""

from __future__ import annotations

import importlib
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .registry import get

CONFIG_VERSION = 1
DEFAULT_EXIT_PHRASES = ("menu", "torna al menu", "esci")
DEFAULT_EXIT_REPLY = ("Perfetto, ti riporto al menu principale. "
                      "Dimmi pure su cosa posso aiutarti.")


class ConfigError(ValueError):
    """A tenant config that cannot be loaded. The message says where and why."""


class HandlerOptions(BaseModel):
    """Base class for a handler's `Options` model: strict, like the config."""

    model_config = ConfigDict(extra="forbid")


class DepartmentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    handler: str = Field(min_length=1)  # registry name of a Handler implementation
    description: str = ""               # used by the triage classifier
    examples: list[str] = Field(default_factory=list)  # few-shot examples
    sticky: bool = False                # session stays here until explicit exit
    extract: list[str] = Field(default_factory=list)   # core data fields
    exit_phrases: list[str] = Field(default_factory=list)  # else the tenant's
    options: dict[str, Any] = Field(default_factory=dict)  # handler's Options


class OutputConfig(BaseModel):
    """One entry of the tenant's `outputs:` section (ADR 0009)."""

    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1)  # registry name of an Output implementation
    options: dict[str, Any] = Field(default_factory=dict)  # the output's Options


class ServerConfig(BaseModel):
    """How the HTTP gateway serves this tenant (`server:` section)."""

    model_config = ConfigDict(extra="forbid")

    # sites allowed to embed the widget, e.g. "https://www.example.com";
    # empty = any origin (development only)
    allowed_origins: list[str] = Field(default_factory=list)
    max_message_chars: int = Field(default=1000, gt=0, le=10000)
    messages_per_minute: int = Field(default=10, gt=0)   # per visitor (IP)
    # no reply is sent sooner than this after its message; 0 = at once
    reply_delay_seconds: float = Field(default=0, ge=0, le=30)
    # above these the reply is the tenant's `limit_reply`, without the model
    messages_per_session: int = Field(default=50, gt=0)
    messages_per_visitor_per_day: int = Field(default=100, gt=0)
    messages_per_day: int = Field(default=500, gt=0)     # whole tenant
    max_open_sessions: int = Field(default=500, gt=0)    # held in memory
    session_idle_minutes: int = Field(default=30, gt=0)  # then the session is deleted
    history_messages: int = Field(default=20, ge=4)      # kept per session
    privacy_url: str = ""                                # shown by the widget
    title: str = "Assistente"                            # widget header


class TelegramConfig(BaseModel):
    """The tenant's Telegram bot (`telegram:` section, ADR 0010)."""

    model_config = ConfigDict(extra="forbid")

    # NAME of the environment variable holding the bot token, never the token
    token_env: str = "TELEGRAM_BOT_TOKEN"
    welcome: str = ""  # reply to /start; empty = the tenant's `welcome`
    # added to the welcome, with the link to `server.privacy_url` when set
    notice: str = "Stai parlando con un assistente automatico."
    privacy_label: str = "Informativa sulla privacy:"
    unsupported_reply: str = "Per ora so leggere solo messaggi di testo."
    too_long_reply: str = "Il messaggio è troppo lungo: puoi scriverlo più breve?"
    slow_down_reply: str = ("Stai scrivendo troppo in fretta: aspetta un momento "
                            "e riprova.")
    # descriptions in Telegram's command menu
    start_label: str = "Ricomincia da capo"
    menu_label: str = "Torna al menu principale"
    privacy_command_label: str = "Informativa sulla privacy"

    @field_validator("token_env")
    @classmethod
    def _a_name(cls, v: str) -> str:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", v):
            # the value is not repeated: it may be a token pasted by mistake
            raise ValueError("must be the NAME of an environment variable, such as "
                             "TELEGRAM_BOT_TOKEN. Never write the token in this file: "
                             "if you did, revoke it with @BotFather")
        return v


class ReviewConfig(BaseModel):
    """Conversations kept for a while, to improve the bot (`review:`, ADR 0011)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    retention_days: int = Field(default=30, ge=1, le=90)  # then they are deleted
    # added to the welcome while enabled: visitors must know
    notice: str = Field(default="Per migliorare il servizio, questa conversazione viene "
                                "conservata per un periodo limitato.", min_length=1)


class TenantConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = CONFIG_VERSION
    tenant: str = Field(min_length=1)
    plugins: list[str] = Field(default_factory=list)  # modules imported on load
    welcome: str = "Ciao! Come posso aiutarti?"
    low_confidence_reply: str = "Non sono sicuro di aver capito, puoi riformulare?"
    # reply when a department says "not mine" and no other department takes it
    out_of_scope_reply: str = "Mi dispiace, su questo non posso aiutarti."
    # exit phrases for departments that declare none, and the exit reply
    exit_phrases: list[str] = Field(default_factory=lambda: list(DEFAULT_EXIT_PHRASES))
    exit_reply: str = DEFAULT_EXIT_REPLY
    # reply when the LLM provider fails; the session is left as it was
    error_reply: str = ("Scusa, ho un problema tecnico momentaneo. "
                        "Riprova tra qualche istante.")
    # reply when a `server:` message limit is reached (conversation or day)
    limit_reply: str = ("Per ora non posso continuare: ho raggiunto il numero massimo "
                        "di messaggi. Puoi usare i contatti indicati sul sito.")
    components: dict[str, str] = Field(default_factory=dict)  # port -> impl name
    llm_options: dict[str, Any] = Field(default_factory=dict)  # the llm's Options
    outputs: dict[str, OutputConfig] = Field(default_factory=dict)  # name -> output
    departments: list[DepartmentConfig] = Field(default_factory=list)
    server: ServerConfig = Field(default_factory=ServerConfig)
    telegram: TelegramConfig | None = None  # None = not on Telegram
    review: ReviewConfig = Field(default_factory=ReviewConfig)

    @model_validator(mode="after")
    def _check_departments(self) -> TenantConfig:
        seen: set[str] = set()
        for dept in self.departments:
            if dept.id in seen:
                raise ValueError(f"duplicate department id {dept.id!r}")
            seen.add(dept.id)
            if dept.sticky and not (dept.exit_phrases or self.exit_phrases):
                raise ValueError(
                    f"sticky department {dept.id!r} has no exit phrase: set its "
                    "exit_phrases or the tenant's, or users can never leave it"
                )
        return self

    def department(self, dept_id: str) -> DepartmentConfig | None:
        return next((d for d in self.departments if d.id == dept_id), None)


# -- loading -------------------------------------------------------------------------

def load_tenant(path: str, *, llm: str | None = None,
                model: str | None = None) -> TenantConfig:
    """Load, validate and cross-check a tenant YAML file. Raises ConfigError.

    `llm` and `model` replace the file's choice (`deptbot serve --llm`), to try
    a tenant on another provider without editing it."""
    import yaml

    try:
        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"{path}: {e}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: a tenant config must be a mapping of keys")
    if llm:
        components = raw.get("components") or {}
        if components.get("llm", "default") != llm:
            raw["llm_options"] = {}  # they belong to the other provider
        raw["components"] = {**components, "llm": llm}
    if model:
        raw["llm_options"] = {**(raw.get("llm_options") or {}), "model": model}
    return validate_tenant(raw, source=path)


def validate_tenant(raw: dict[str, Any], source: str = "<config>") -> TenantConfig:
    """Validate a parsed tenant config. Imports its plugins first."""
    for module in raw.get("plugins") or []:
        try:
            importlib.import_module(module)
        except ImportError as e:
            raise ConfigError(f"{source}: plugins: cannot import {module!r} ({e})") from None
    _import_builtins()

    try:
        config = TenantConfig.model_validate(raw)
    except ValidationError as e:
        raise ConfigError(_format(source, raw, e)) from None

    errors = _check_registry(config)
    if errors:
        raise ConfigError(f"{source}:\n" + "\n".join(f"  - {e}" for e in errors))
    return config


def _import_builtins() -> None:
    import deptbot.defaults  # registers the in_memory store and mock llm
    import deptbot.handlers  # noqa: F401  (registers faq, rag, custom)
    import deptbot.outputs  # noqa: F401  (registers webhook)
    import deptbot.llm  # noqa: F401  (registers claude, openai_compatible)


def _check_registry(config: TenantConfig) -> list[str]:
    """Names must be registered; department options must fit the handler."""
    errors = []
    for port, name in config.components.items():
        try:
            get(port, name)
        except KeyError as e:
            errors.append(f"components.{port}: {e.args[0]}")
    llm_name = config.components.get("llm", "default")
    try:
        llm_cls = get("llm", llm_name)
    except KeyError:
        pass  # reported above when listed in components
    else:
        errors += _validate_options("llm_options", llm_cls, _LLMOptions(config))
    for name, output in config.outputs.items():
        where = f"outputs.{name}"
        try:
            cls = get("output", output.type)
        except KeyError as e:
            errors.append(f"{where}: type: {e.args[0]}")
            continue
        errors += _validate_options(where, cls, output)
    for dept in config.departments:
        where = f"department {dept.id!r}"
        try:
            cls = get("handler", dept.handler)
        except KeyError as e:
            errors.append(f"{where}: handler: {e.args[0]}")
            continue
        errors += _validate_options(where, cls, dept)
        if not errors:
            errors += _check_references(where, cls, dept, config)
    return errors


class _LLMOptions:
    """Adapter so the tenant's `llm_options` validate like other options."""

    def __init__(self, config: TenantConfig):
        self._config = config

    @property
    def options(self) -> dict[str, Any]:
        return self._config.llm_options

    @options.setter
    def options(self, value: dict[str, Any]) -> None:
        self._config.llm_options = value


def _validate_options(where: str, cls: type, item: Any) -> list[str]:
    """Validate `item.options` against `cls.Options`, replacing them with the
    validated values (defaults filled in)."""
    options_model = getattr(cls, "Options", None)
    if options_model is None:
        if item.options:
            return [f"{where}: {cls.__name__} takes no options (got {sorted(item.options)})"]
        return []
    try:
        item.options = options_model.model_validate(item.options).model_dump()
    except ValidationError as e:
        return [f"{where}: options.{_loc(err['loc'])}: {_msg(err)}" for err in e.errors()]
    return []


def _check_references(where: str, cls: type, dept: DepartmentConfig,
                      config: TenantConfig) -> list[str]:
    """A handler may name the outputs it sends to (`output_refs`)."""
    refs = getattr(cls, "output_refs", None)
    if refs is None:
        return []
    return [f"{where}: output {name!r} is not declared in the tenant's outputs "
            f"(declared: {sorted(config.outputs) or 'none'})"
            for name in refs(dept.options) if name not in config.outputs]


def _format(source: str, raw: dict[str, Any], e: ValidationError) -> str:
    lines = []
    for err in e.errors():
        loc = list(err["loc"])
        where = _loc(loc) or "config"
        # name the department by id rather than by list index
        if len(loc) >= 2 and loc[0] == "departments" and isinstance(loc[1], int):
            depts = raw.get("departments") or []
            dept = depts[loc[1]] if loc[1] < len(depts) else None
            dept_id = dept.get("id") if isinstance(dept, dict) else None
            label = f"department {dept_id!r}" if dept_id else f"departments[{loc[1]}]"
            where = label + (f": {_loc(loc[2:])}" if loc[2:] else "")
        lines.append(f"  - {where}: {_msg(err)}")
    return f"{source}:\n" + "\n".join(lines)


def _loc(loc) -> str:
    return ".".join(str(p) for p in loc)


def _msg(err: dict[str, Any]) -> str:
    if err["type"] == "extra_forbidden":
        return "unknown key"
    msg = err["msg"]
    return msg.removeprefix("Value error, ")
