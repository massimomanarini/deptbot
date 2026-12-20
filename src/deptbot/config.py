"""Tenant configuration loading (YAML) and department model.

PyYAML is the only parser: hand-rolled YAML parsing is a bug factory.
It is imported lazily inside load_tenant() so the rest of the package
works without it installed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class DepartmentConfig:
    id: str
    handler: str                      # registry name of a Handler implementation
    description: str = ""              # used by the triage classifier
    examples: list[str] = field(default_factory=list)  # few-shot examples
    sticky: bool = False               # session stays here until explicit exit
    extract: list[str] = field(default_factory=list)   # core data fields
    exit_phrases: list[str] = field(default_factory=list)
    options: dict[str, Any] = field(default_factory=dict)  # handler-specific

    def __post_init__(self) -> None:
        if not self.id or not self.handler:
            raise ValueError(
                f"Department needs non-empty 'id' and 'handler' (got "
                f"id={self.id!r}, handler={self.handler!r})"
            )


@dataclass
class TenantConfig:
    tenant: str
    welcome: str
    low_confidence_reply: str = "Non sono sicuro di aver capito, puoi riformulare?"
    # reply when a department says "not mine" and no other department takes it
    out_of_scope_reply: str = "Mi dispiace, su questo non posso aiutarti."
    components: dict[str, str] = field(default_factory=dict)  # port -> impl name
    departments: list[DepartmentConfig] = field(default_factory=list)

    def department(self, dept_id: str) -> Optional[DepartmentConfig]:
        return next((d for d in self.departments if d.id == dept_id), None)


def load_tenant(path: str) -> TenantConfig:
    import yaml  # lazy: only config loading needs PyYAML

    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    if not isinstance(raw, dict) or not raw.get("tenant"):
        raise ValueError(f"Tenant config {path!r} must define a 'tenant' key")
    try:
        depts = [
            DepartmentConfig(
                id=d["id"],
                handler=d["handler"],
                description=d.get("description", ""),
                examples=d.get("examples", []),
                sticky=d.get("sticky", False),
                extract=d.get("extract", []),
                exit_phrases=d.get("exit_phrases", []),
                options={k: v for k, v in d.items()
                         if k not in {"id", "handler", "description", "examples",
                                      "sticky", "extract", "exit_phrases"}},
            )
            for d in raw.get("departments", [])
        ]
    except KeyError as e:
        raise ValueError(
            f"Tenant config {path!r}: department missing required key {e}"
        ) from None
    return TenantConfig(
        tenant=raw["tenant"],
        welcome=raw.get("welcome", "Ciao! Come posso aiutarti?"),
        low_confidence_reply=raw.get("low_confidence_reply",
                                     "Non sono sicuro di aver capito, puoi riformulare?"),
        out_of_scope_reply=raw.get("out_of_scope_reply",
                                   "Mi dispiace, su questo non posso aiutarti."),
        components=raw.get("components", {}),
        departments=depts,
    )
