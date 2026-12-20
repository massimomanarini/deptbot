from deptbot.orchestrator import Orchestrator, build_orchestrator  # noqa: F401
from deptbot.session import Session  # noqa: F401
from deptbot.config import load_tenant, TenantConfig  # noqa: F401

__version__ = "0.1.0"


def bootstrap(config: TenantConfig) -> Orchestrator:
    """Build an orchestrator, making built-in defaults available."""
    import deptbot.defaults  # noqa: F401  (registers in_memory + default llm)
    import deptbot.handlers  # noqa: F401  (faq, rag, custom, form)
    import deptbot.outputs  # noqa: F401  (webhook)
    return Orchestrator(config, _llm(config))


def _llm(config: TenantConfig):
    from deptbot.registry import build
    return build("llm", config.components.get("llm", "default"), config)
