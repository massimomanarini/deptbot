"""Output connectors (ADR 0009): where collected data is sent.

An output is declared once in the tenant's `outputs:` section and referenced
by name, e.g. by a `form` department's `submit_to`.
"""

from __future__ import annotations

from deptbot.config import TenantConfig
from deptbot.outputs.webhook import WebhookOutput  # noqa: F401  (registers webhook)
from deptbot.registry import get


def build_output(config: TenantConfig, name: str):
    """Instantiate the tenant's output `name` from its validated options."""
    output = config.outputs[name]
    cls = get("output", output.type)
    options_model = getattr(cls, "Options", None)
    options = options_model.model_validate(output.options) if options_model else None
    return cls(options)
