"""Small text helpers shared by handlers and outputs."""

from __future__ import annotations

import re
import string
from typing import Any


class _Blank(dict):
    """Template mapping: unknown or empty fields become ''."""

    def __missing__(self, key: str) -> str:
        return ""


def render(template: str, values: dict[str, Any]) -> str:
    """Fill "{field}" placeholders; a missing or empty field gives ''."""
    return string.Formatter().vformat(
        template, (), _Blank({k: "" if v is None else v for k, v in values.items()}))


def normalize(text: str) -> str:
    """Lowercase, strip punctuation and collapse spaces."""
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
