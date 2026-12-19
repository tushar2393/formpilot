"""The mapping a compile run produces: which profile data goes into which PDF field.

A FormMapping is plain data (JSON on disk). It is versioned, starts as a "draft",
and becomes "approved" only after a person has reviewed it (milestone 4). The
deterministic fill engine consumes approved mappings and never calls a model.

Source of a value (exactly one per binding):
  profile_path  one profile path, e.g. identity.name.first or licenses[0].state
  paths         several profile paths (only for the concat transform)
  literal       a fixed value: text, or true/false for a checkbox
  same_as       copy the value of another field on this form ("same as above")
Repeat groups bind a role (a column) once with [i] in the path; the engine
applies it to every slot.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"
CONFIDENCE = ("high", "medium", "low")
STATUSES = ("draft", "approved")


class MappingFormatError(ValueError):
    """A mapping file is not valid FormMapping JSON."""


@dataclass
class FieldBinding:
    field_name: str
    profile_path: str | None = None
    paths: list[str] | None = None
    literal: str | bool | None = None
    same_as: str | None = None
    transform: str = "as_is"
    params: dict = field(default_factory=dict)
    confidence: str = "medium"
    notes: str = ""


@dataclass
class RoleBinding:
    role: str
    profile_path: str | None = None
    paths: list[str] | None = None
    transform: str = "as_is"
    params: dict = field(default_factory=dict)
    confidence: str = "medium"
    notes: str = ""


@dataclass
class RepeatGroupBinding:
    group_id: str
    array: str  # the profile array every role walks, e.g. "licenses"
    roles: list[RoleBinding] = field(default_factory=list)
    unmapped_roles: list[str] = field(default_factory=list)
    confidence: str = "medium"
    notes: str = ""


@dataclass
class Unmapped:
    field_name: str
    reason: str


@dataclass
class Issue:
    level: str  # "error" | "warning"
    where: str  # "field:5-1", "group:3/C#table1", "chunk:2/B", "mapping"
    message: str


@dataclass
class CompilerInfo:
    provider: str = ""
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    calls: int = 0
    chunks: int = 0


@dataclass
class FormMapping:
    form_fingerprint: str
    form_name: str
    status: str = "draft"
    compiled_at: str = ""
    compiler: CompilerInfo = field(default_factory=CompilerInfo)
    field_bindings: list[FieldBinding] = field(default_factory=list)
    repeat_group_bindings: list[RepeatGroupBinding] = field(default_factory=list)
    unmapped_fields: list[Unmapped] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    # Sections whose pages are copied for extra items, besides those the form marks
    # "copy and complete" (a reviewer can add to this list).
    copy_sections: list[str] = field(default_factory=list)
    approved_by: str = ""
    approved_at: str = ""  # UTC, ISO 8601
    approval_notes: str = ""
    schema_version: str = SCHEMA_VERSION

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "warning"]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["field_bindings"] = [_clean(b) for b in d["field_bindings"]]
        for g in d["repeat_group_bindings"]:
            g["roles"] = [_clean(r) for r in g["roles"]]
        return {"schema_version": d.pop("schema_version"), **d}

    @classmethod
    def from_dict(cls, data: dict) -> FormMapping:
        if not isinstance(data, dict):
            raise MappingFormatError("a mapping file must contain a JSON object")
        if data.get("schema_version") != SCHEMA_VERSION:
            raise MappingFormatError(
                f"unsupported schema_version {data.get('schema_version')!r} (expected {SCHEMA_VERSION})"
            )
        d = dict(data)
        if d.get("status", "draft") not in STATUSES:
            raise MappingFormatError(f"status must be one of {STATUSES}")
        for key in ("form_fingerprint", "form_name"):
            if not isinstance(d.get(key), str) or not d[key]:
                raise MappingFormatError(f"missing {key}")
        d["compiler"] = _build(CompilerInfo, d.get("compiler") or {}, "compiler")
        d["field_bindings"] = [
            _build(FieldBinding, b, "field_bindings") for b in d.get("field_bindings", [])
        ]
        groups = []
        for g in d.get("repeat_group_bindings", []):
            g = dict(g)
            g["roles"] = [_build(RoleBinding, r, "roles") for r in g.get("roles", [])]
            groups.append(_build(RepeatGroupBinding, g, "repeat_group_bindings"))
        d["repeat_group_bindings"] = groups
        d["unmapped_fields"] = [
            _build(Unmapped, u, "unmapped_fields") for u in d.get("unmapped_fields", [])
        ]
        d["issues"] = [_build(Issue, i, "issues") for i in d.get("issues", [])]
        return _build(cls, d, "mapping")


def _clean(d: dict) -> dict:
    """Drop unused source keys so a binding shows only what it uses."""
    return {k: v for k, v in d.items() if v is not None and v != {} and v != "" and v != []}


def _build(cls, data: Any, where: str):
    if not isinstance(data, dict):
        raise MappingFormatError(f"{where}: expected an object, got {type(data).__name__}")
    known = {f.name for f in fields(cls)}
    extra = sorted(set(data) - known)
    if extra:
        raise MappingFormatError(f"{where}: unknown key(s) {', '.join(extra)}")
    try:
        return cls(**data)
    except TypeError as e:
        raise MappingFormatError(f"{where}: {e}") from None


def save_mapping(mapping: FormMapping, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(mapping.to_dict(), indent=2, ensure_ascii=False) + "\n")
    return path


def load_mapping(path: str | Path) -> FormMapping:
    try:
        data = json.loads(Path(path).read_text())
    except ValueError as e:
        raise MappingFormatError(f"{path}: not valid JSON ({e})") from None
    return FormMapping.from_dict(data)
