"""Component registry: how concrete implementations become selectable by name.

Usage in your own package:

    from deptbot.registry import register

    @register("vector_store", "pinecone")
    class PineconeStore:
        ...
"""

from __future__ import annotations

from typing import Callable, Type

_REGISTRY: dict[str, dict[str, Type]] = {}


def register(port: str, name: str) -> Callable[[Type], Type]:
    """Class decorator: register an implementation for a port under a name."""

    def wrap(cls: Type) -> Type:
        _REGISTRY.setdefault(port, {})[name] = cls
        return cls

    return wrap


def get(port: str, name: str) -> Type:
    try:
        return _REGISTRY[port][name]
    except KeyError:
        known = ", ".join(sorted(_REGISTRY.get(port, {})))
        raise KeyError(
            f"No '{name}' registered for port '{port}'. Known: {known or 'none'}"
        ) from None


def known(port: str) -> list[str]:
    return sorted(_REGISTRY.get(port, {}))


def build(port: str, name: str, *args, **kwargs):
    """Instantiate a registered implementation."""
    return get(port, name)(*args, **kwargs)
