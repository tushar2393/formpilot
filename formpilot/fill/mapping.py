"""Run an approved mapping against a profile: the deterministic heart of a fill.

Self-contained on purpose: it reads the mapping as plain JSON and uses only the
path language and the transform library. It never imports formpilot.compile, a
model client or anything that touches the network (tests/test_runtime_guard.py).

A mapping is only usable if it is approved and was compiled for exactly this PDF.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from formpilot.extract.models import FormStructure
from formpilot.fill.overflow import MAX_COPIES, ContinuationSheet
from formpilot.schema import paths as pp
from formpilot.transforms import Blank, TransformError, apply_transform

SCHEMA_VERSION = "1.0"
Value = str | bool


class MappingError(ValueError):
    """The mapping can't be used (bad file, wrong version, wrong form)."""


class MappingNotApproved(MappingError):
    """The mapping is still a draft."""


class MappingMismatch(MappingError):
    """The mapping was compiled for a different form."""


@dataclass
class MappingPlan:
    values: dict[str, Value] = field(default_factory=dict)
    copies: dict[str, list[dict[str, Value]]] = field(default_factory=dict)
    continuation: list[ContinuationSheet] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def load_approved_mapping(path: str | Path, form: FormStructure) -> dict:
    try:
        data = json.loads(Path(path).read_text())
    except OSError as e:
        raise MappingError(f"cannot read mapping {path}: {e.strerror or e}") from None
    except ValueError as e:
        raise MappingError(f"{path} is not valid JSON ({e})") from None
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise MappingError(f"{path} is not a FormPilot mapping (schema_version {SCHEMA_VERSION})")
    if data.get("status") != "approved":
        raise MappingNotApproved(
            f"{path} is a {data.get('status', 'draft')} mapping. Review it and run "
            f"'formpilot approve {path} --pdf <form.pdf>' first."
        )
    if data.get("form_fingerprint") != form.fingerprint:
        raise MappingMismatch(
            f"{path} was compiled for a different form "
            f"({data.get('form_name', 'unknown')}); this PDF's structure does not match."
        )
    return data


# --------------------------------------------------------------------------- evaluation

_LEAD_INDEX = re.compile(r"^([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\[(\d+)\]")


def _shift(path: str, shift: dict[str, int]) -> str:
    """Move a leading numeric index: practice_locations[0].x with {practice_locations: 2} -> [2]."""
    m = _LEAD_INDEX.match(path)
    if m and shift.get(m.group(1)):
        return f"{m.group(1)}[{int(m.group(2)) + shift[m.group(1)]}]" + path[m.end() :]
    return path


def _source_paths(b: dict) -> list[str]:
    return ([b["profile_path"]] if b.get("profile_path") else []) + list(b.get("paths") or [])


def _run(
    b: dict, profile: dict, ftype: str, slot: int | None, shift: dict[str, int], warn
) -> Value:
    """One binding -> one value ("" / False when there is no data)."""
    blank: Value = False if ftype == "checkbox" else ""
    if b.get("literal") is not None:
        return b["literal"]
    if b.get("paths"):
        raw = [pp.get(profile, _shift(p, shift), slot) for p in b["paths"]]
    elif b.get("profile_path"):
        raw = pp.get(profile, _shift(b["profile_path"], shift), slot)
    else:
        return blank
    try:
        res = apply_transform(b.get("transform") or "as_is", raw, b.get("params") or {})
    except TransformError as e:
        raise MappingError(f"{b.get('field_name') or b.get('role')}: {e}") from None
    for w in res.warnings:
        warn(f"{b.get('field_name') or b.get('role')}: {w}")
    return blank if res.value is Blank else res.value


def _items(profile: dict, array: str, shift: dict[str, int]) -> int:
    v = pp.get(profile, _shift(array, shift))
    return len(v) if isinstance(v, list) else 0


def _in(section: str, path: str) -> bool:
    return path == section or path.startswith(section + "/")


def evaluate(mapping: dict, form: FormStructure, profile: dict) -> MappingPlan:
    plan = MappingPlan()
    fields = {f.name: f for f in form.fields}
    groups = {g.group_id: g for g in form.repeat_groups}
    fbs = [b for b in mapping.get("field_bindings", []) if b["field_name"] in fields]
    gbs = [g for g in mapping.get("repeat_group_bindings", []) if g["group_id"] in groups]
    warn = plan.warnings.append

    def field_values(bs: list[dict], shift: dict[str, int]) -> dict[str, Value]:
        out: dict[str, Value] = {}
        for b in bs:
            f = fields[b["field_name"]]
            if b.get("same_as"):
                continue
            v = _run(b, profile, f.type, None, shift, warn)
            if v not in ("", False):
                out[f.name] = v
        for b in bs:  # "same as above" boxes copy a value resolved above
            if b.get("same_as"):
                v = out.get(b["same_as"])
                if v is not None:
                    out[b["field_name"]] = v
        return out

    def group_values(g: dict, shift: dict[str, int], slot_offset: int) -> dict[str, Value]:
        grp = groups[g["group_id"]]
        out: dict[str, Value] = {}
        for k, slot in enumerate(grp.slots):
            for r in g.get("roles", []):
                if r["role"] not in grp.roles:
                    continue
                name = slot[grp.roles.index(r["role"])]
                v = _run(r, profile, fields[name].type, k + slot_offset, shift, warn)
                if v not in ("", False):
                    out[name] = v
        return out

    def table_overflow(g: dict, shift: dict[str, int], label: str) -> None:
        grp = groups[g["group_id"]]
        n = _items(profile, g["array"], shift)
        if n <= grp.slot_count:
            return
        rows = []
        for idx in range(grp.slot_count, n):
            row = {}
            for r in g.get("roles", []):
                if r["role"] in grp.roles:
                    v = _run(r, profile, "text", idx, shift, warn)
                    row[r["role"]] = "" if v is False else ("Yes" if v is True else v)
            rows.append(row)
        title = next((s.title for s in form.sections if s.path == grp.section_path), grp.group_id)
        plan.continuation.append(
            ContinuationSheet(
                grp.group_id,
                f"{grp.section_path} {title}",
                label,
                [r["role"] for r in g.get("roles", [])],
                rows,
            )
        )

    # The form as printed.
    plan.values = field_values(fbs, {})
    for g in gbs:
        plan.values.update(group_values(g, {}, 0))

    # Sections that get copied pages for extra items.
    eligible = [
        s for s in form.sections if s.copyable or s.path in mapping.get("copy_sections", [])
    ]
    in_copy: set[str] = set()  # table groups whose overflow is handled by copies
    for s in eligible:
        sec_f = [b for b in fbs if _in(s.path, fields[b["field_name"]].section_path)]
        sec_g = [g for g in gbs if _in(s.path, groups[g["group_id"]].section_path)]
        stride: dict[str, int] = {}
        for b in sec_f:
            for p in _source_paths(b):
                m = _LEAD_INDEX.match(p)
                if m:
                    stride[m.group(1)] = max(stride.get(m.group(1), 1), int(m.group(2)) + 1)
        nested = [g for g in sec_g if re.search(r"\[\d+\]", g["array"])]
        plain = [g for g in sec_g if g not in nested]
        for g in nested:
            m = _LEAD_INDEX.match(g["array"])
            if m:
                stride[m.group(1)] = max(stride.get(m.group(1), 1), int(m.group(2)) + 1)
        need = 1
        for arr, st in stride.items():
            need = max(need, math.ceil(_items(profile, arr, {}) / st))
        for g in plain:
            need = max(
                need, math.ceil(_items(profile, g["array"], {}) / groups[g["group_id"]].slot_count)
            )
            in_copy.add(g["group_id"])
        if need > MAX_COPIES + 1:
            warn(f"section {s.path}: {need} copies needed; only {MAX_COPIES + 1} are made")
            need = MAX_COPIES + 1
        for c in range(1, need):
            shift = {arr: c * st for arr, st in stride.items()}
            vals = field_values(sec_f, shift)
            for g in plain:
                vals.update(group_values(g, shift, c * groups[g["group_id"]].slot_count))
            for g in nested:
                vals.update(group_values(g, shift, 0))
                table_overflow(g, shift, f"Section {s.path} copy {c + 1}")
            plan.copies.setdefault(s.path, []).append(vals)

    # Tables outside copyable sections: extra rows go on a continuation sheet.
    for g in gbs:
        if g["group_id"] not in in_copy:
            table_overflow(g, {}, "")
    return plan
