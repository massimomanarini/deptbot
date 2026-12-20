"""Fallback YAML parser (subset) used when PyYAML is not installed.

Supports what deptbot tenant configs need: nested mappings, lists of
mappings/scalars, inline lists, quoted strings, booleans, ints.
If PyYAML is available it is always preferred.
"""

from __future__ import annotations

import re
from typing import Any


def _scalar(token: str) -> Any:
    token = token.strip()
    if token.startswith("[") and token.endswith("]"):
        inner = token[1:-1].strip()
        if not inner:
            return []
        return [_scalar(t) for t in _split_top(inner)]
    if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'":
        return token[1:-1]
    if token in ("true", "True"):
        return True
    if token in ("false", "False"):
        return False
    if re.fullmatch(r"-?\d+", token):
        return int(token)
    if token in ("null", "~", ""):
        return None
    return token


def _split_top(s: str) -> list[str]:
    out, buf, quote = [], "", None
    for ch in s:
        if quote:
            buf += ch
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            buf += ch
        elif ch == ",":
            out.append(buf)
            buf = ""
        else:
            buf += ch
    if buf.strip():
        out.append(buf)
    return out


def _clean(lines: list[str]) -> list[tuple[int, str]]:
    out = []
    for raw in lines:
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("#"):
            continue
        out.append((len(line) - len(line.lstrip()), line.strip()))
    return out


def _parse_block(items: list[tuple[int, str]], start: int, indent: int) -> tuple[Any, int]:
    # decide mapping vs list by the first item at this indent
    if start < len(items) and items[start][1].startswith("- "):
        return _parse_list(items, start, indent)
    return _parse_map(items, start, indent)


def _parse_map(items: list[tuple[int, str]], start: int, indent: int) -> tuple[dict, int]:
    result: dict[str, Any] = {}
    i = start
    while i < len(items) and items[i][0] == indent and not items[i][1].startswith("- "):
        line = items[i][1]
        key, _, rest = line.partition(":")
        key = key.strip()
        rest = rest.strip()
        if rest:
            result[key] = _scalar(rest)
            i += 1
        else:
            # nested block: find its indent
            if i + 1 < len(items) and items[i + 1][0] > indent:
                sub_indent = items[i + 1][0]
                value, i = _parse_block(items, i + 1, sub_indent)
                result[key] = value
            elif i + 1 < len(items) and items[i + 1][0] == indent and items[i + 1][1].startswith("- "):
                value, i = _parse_list(items, i + 1, indent)
                result[key] = value
            else:
                result[key] = None
                i += 1
    return result, i


def _parse_list(items: list[tuple[int, str]], start: int, indent: int) -> tuple[list, int]:
    result: list[Any] = []
    i = start
    while i < len(items) and items[i][0] == indent and items[i][1].startswith("- "):
        content = items[i][1][2:].strip()
        if not content:
            i += 1
            if i < len(items) and items[i][0] > indent:
                value, i = _parse_block(items, i, items[i][0])
                result.append(value)
            else:
                result.append(None)
            continue
        if not content.startswith("[") and (": " in content or content.endswith(":")):
            # mapping item: rewrite as a virtual mapping line at indent+2
            virtual = items[:i] + [(indent + 2, content)] + items[i + 1:]
            value, consumed = _parse_map(virtual, i, indent + 2)
            result.append(value)
            i = consumed  # virtual list has the same length as items
        else:
            result.append(_scalar(content))
            i += 1
    return result, i


def loads(text: str) -> Any:
    items = _clean(text.splitlines())
    if not items:
        return {}
    value, _ = _parse_block(items, 0, items[0][0])
    return value
