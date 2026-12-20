"""Tenant configuration: strict Pydantic models and the YAML loader (ADR 0006).

- Every model forbids unknown keys: a typo such as `stiky: true` is a load
  error that names the key and the department, not a silently ignored option.
- Handler settings live under the department's `options:` key and are
  validated against the handler class's `Options` model (a HandlerOptions
  subclass). A handler without an `Options` model takes no options.
- `load_tenant` imports the tenant's `plugins`, then checks that every
  handler and component name is registered. Models built in Python get the
  structural checks only (unique ids, exit phrases for sticky departments).

PyYAML is the only parser: hand-rolled YAML parsing is a bug factory.
"""

from __future__ import annotations

import importlib
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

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
    components: dict[str, str] = Field(default_factory=dict)  # port -> impl name
    departments: list[DepartmentConfig] = Field(default_factory=list)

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

def load_tenant(path: str) -> TenantConfig:
    """Load, validate and cross-check a tenant YAML file. Raises ConfigError."""
    import yaml

    try:
        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"{path}: {e}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: a tenant config must be a mapping of keys")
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


def _check_registry(config: TenantConfig) -> list[str]:
    """Names must be registered; department options must fit the handler."""
    errors = []
    for port, name in config.components.items():
        try:
            get(port, name)
        except KeyError as e:
            errors.append(f"components.{port}: {e.args[0]}")
    for dept in config.departments:
        where = f"department {dept.id!r}"
        try:
            cls = get("handler", dept.handler)
        except KeyError as e:
            errors.append(f"{where}: handler: {e.args[0]}")
            continue
        options_model = getattr(cls, "Options", None)
        if options_model is None:
            if dept.options:
                errors.append(f"{where}: handler {dept.handler!r} takes no options "
                              f"(got {sorted(dept.options)})")
            continue
        try:
            dept.options = options_model.model_validate(dept.options).model_dump()
        except ValidationError as e:
            errors += [f"{where}: options.{_loc(err['loc'])}: {_msg(err)}"
                       for err in e.errors()]
    return errors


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
