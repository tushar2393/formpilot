"""Read values out of a profile with a small path language.

    identity.name.first
    licenses[0].state
    practice_locations[i].address.city     ("i" is the repeat-group slot, 0-based)

Missing keys, nulls and out-of-range indexes all resolve to ``None`` rather
than raising: a sparse profile is normal, and "leave blank" is the right
outcome when the data isn't there.
"""

from __future__ import annotations

import re
from typing import Any

_TOKEN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)|\[(\d+|i)\]")


class PathError(ValueError):
    """The path itself is malformed (as opposed to pointing at missing data)."""


def parse(path: str) -> list[str | int]:
    """``"a.b[2].c"`` -> ``["a", "b", 2, "c"]``. ``[i]`` stays as the string "i"."""
    parts: list[str | int] = []
    for segment in path.split("."):
        if not segment:
            raise PathError(f"empty segment in {path!r}")
        consumed = 0
        for m in _TOKEN.finditer(segment):
            if m.start() != consumed:
                raise PathError(f"bad path {path!r}")
            key, index = m.groups()
            parts.append(key if key else (index if index == "i" else int(index)))
            consumed = m.end()
        if consumed != len(segment):
            raise PathError(f"bad path {path!r}")
    return parts


def get(data: Any, path: str, slot: int | None = None) -> Any:
    """Resolve ``path`` in ``data``. ``slot`` fills in ``[i]``."""
    parts = parse(path)
    if "i" in parts and slot is None:
        raise PathError(f"{path!r} needs a slot index")
    cur = data
    for part in parts:
        if part == "i":
            part = slot
        if isinstance(part, int):
            if not isinstance(cur, list) or part >= len(cur):
                return None
            cur = cur[part]
        else:
            if not isinstance(cur, dict):
                return None
            cur = cur.get(part)
        if cur is None:
            return None
    return cur


def is_repeating(path: str) -> bool:
    return "[i]" in path


def array_prefix(path: str) -> str:
    """``"licenses[i].state"`` -> ``"licenses"``: the array a repeating path walks."""
    if not is_repeating(path):
        raise PathError(f"{path!r} has no [i]")
    return path.split("[i]", 1)[0]


def schema_paths(schema: dict) -> set[str]:
    """Every leaf path the schema allows, with arrays written as ``[i]``.

    Used to validate paths Claude proposes: a mapping may only point at data
    the schema defines.
    """
    defs = schema.get("$defs", {})
    out: set[str] = set()

    def walk(node: dict, prefix: str) -> None:
        if "$ref" in node:
            walk(defs[node["$ref"].rsplit("/", 1)[1]], prefix)
            return
        if "anyOf" in node:
            for option in node["anyOf"]:
                if option.get("type") != "null":
                    walk(option, prefix)
            return
        if node.get("type") == "object":
            if prefix:
                out.add(prefix)
            for key, child in node.get("properties", {}).items():
                walk(child, f"{prefix}.{key}" if prefix else key)
        elif node.get("type") == "array":
            out.add(prefix)
            walk(node["items"], f"{prefix}[i]")
        else:
            out.add(prefix)

    walk(schema, "")
    return out
