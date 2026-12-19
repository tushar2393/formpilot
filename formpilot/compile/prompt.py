"""Prompts for the compile step, built one form section at a time.

CMS-855I has 513 fields; sending them all at once is slow, inaccurate and
expensive. The form is split along its outline into chunks (usually one
section, split into subsections when large, tiny neighbours merged). Each chunk's
prompt lists only that chunk's fields with their printed labels, tooltips,
label-conflict warnings and repeat-group context. The system prompt (rules,
valid profile paths, transform catalogue) is identical for every chunk.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import cache

from formpilot.extract.models import FormField, FormStructure, RepeatGroup, Section
from formpilot.schema import provider_schema
from formpilot.transforms import catalog_for_prompt

MAX_CHUNK_FIELDS = 120  # a section bigger than this is split into its subsections
MERGE_BELOW = 40  # adjacent chunks are merged while together under this many fields


@dataclass
class Chunk:
    chunk_id: str
    sections: list[Section]
    fields: list[FormField]
    groups: list[RepeatGroup] = field(default_factory=list)
    user_prompt: str = ""

    @property
    def field_names(self) -> set[str]:
        return {f.name for f in self.fields}


def estimate_tokens(text: str) -> int:
    """A rough count (4 characters per token); real usage is reported after a live run."""
    return math.ceil(len(text) / 4)


# --------------------------------------------------------------------------- system prompt


@cache
def profile_path_lines() -> tuple[str, ...]:
    """Every valid profile path with its type, allowed values and description."""
    schema = provider_schema()
    defs = schema.get("$defs", {})
    lines: list[str] = []

    def describe(node: dict) -> str:
        bits = []
        if "enum" in node:
            bits.append("one of " + "|".join(str(x) for x in node["enum"]))
        elif node.get("type") and node["type"] not in ("object", "array"):
            bits.append(str(node["type"]))
        if node.get("pattern"):
            bits.append("pattern " + node["pattern"])
        if node.get("description"):
            bits.append(node["description"].strip().replace("\n", " ")[:110])
        return "; ".join(bits)

    def walk(node: dict, prefix: str) -> None:
        if "$ref" in node:
            ref = defs[node["$ref"].rsplit("/", 1)[1]]
            merged = {**ref, **{k: v for k, v in node.items() if k != "$ref"}}
            walk(merged, prefix)
            return
        if "anyOf" in node:
            for option in node["anyOf"]:
                if option.get("type") != "null":
                    walk({**option, **{k: v for k, v in node.items() if k != "anyOf"}}, prefix)
            return
        if node.get("type") == "object":
            if prefix:
                lines.append(f"{prefix}  (object)")
            for key, child in node.get("properties", {}).items():
                walk(child, f"{prefix}.{key}" if prefix else key)
        elif node.get("type") == "array":
            lines.append(f"{prefix}  (list; [i] = one item)")
            walk(node["items"], f"{prefix}[i]")
        else:
            d = describe(node)
            lines.append(f"{prefix}  {d}" if d else prefix)

    walk(schema, "")
    return tuple(lines)


@cache
def build_system_prompt() -> str:
    catalog = json.dumps(catalog_for_prompt(), separators=(",", ":"))
    paths = "\n".join(profile_path_lines())
    return f"""You compile PDF form mappings for FormPilot. You map each fillable field of a form to data in a canonical provider profile (JSON), once; a person reviews your mapping, and every later fill is deterministic code. You never see real data and never write code.

For each chunk of a form you receive its fields. Reply with ONE JSON object and nothing else:
{{
  "field_bindings": [
    {{"field_name": "5-1", "profile_path": "identity.name.first", "transform": "as_is", "params": {{}}, "confidence": "high", "notes": ""}}
  ],
  "repeat_group_bindings": [
    {{"group_id": "2#table1", "array": "licenses", "confidence": "high", "notes": "",
      "roles": [{{"role": "state", "profile_path": "licenses[i].state", "transform": "state_code", "params": {{}}, "confidence": "high", "notes": ""}}],
      "unmapped_roles": []}}
  ],
  "unmapped": [{{"field_name": "5-7", "reason": "the profile has no data for this"}}]
}}

Rules:
1. Bind only fields and groups listed in the chunk, using their exact names. Every listed field must appear exactly once: in field_bindings, covered by a repeat group binding, or in unmapped with a reason. A repeat group you cannot bind goes in unmapped as {{"group_id": "...", "reason": "..."}}.
2. Each binding has exactly ONE source: profile_path (a single path from VALID PROFILE PATHS), paths (a list of paths, only for the concat transform), literal (a fixed text, or true/false for a checkbox), or same_as (another field's name, for "same as above" boxes). Never invent a path. If the profile has no matching data, leave the field unmapped; do not guess.
3. transform must be one of the TRANSFORMS and params must match its schema. The default is as_is. Text fields take text transforms; checkboxes take checkbox_* transforms (or a literal true/false); never the other way round.
4. Checkboxes. A Yes/No pair is two checkboxes: tick Yes with checkbox_equals {{"equals": true}} and No with {{"equals": false}} on the same boolean path. Option sets (Change/Add/Remove, reason for submitting, practitioner type) use checkbox_equals / checkbox_in on the matching enum path. "Not applicable" boxes often use checkbox_absent.
5. Split fields: a date in separate month/day/year boxes uses date_format with one token per box (MM, DD, YYYY); a phone split into area/prefix/line uses split on the digits with widths; comb fields (one character per box) use digits or upper as needed; honour max_len (truncate).
6. Repeat groups (tables, repeated blocks): bind each role ONCE using [i] in the path (e.g. licenses[i].number). Only slot 1 of each group is listed; slots 2..N have the same roles and are filled automatically. Do not also bind a group's fields in field_bindings. array is the path before [i].
7. Where a field's printed label and its tooltip disagree ("label conflict"), trust the PRINTED label, use confidence "low", and say so in notes.
8. confidence: "high" when label, section and path clearly agree; "medium" when you inferred something; "low" when it is a guess a reviewer must check. Keep notes short and only when useful.

TRANSFORMS (name, what it does, params JSON Schema, example):
{catalog}

VALID PROFILE PATHS (path, then type / allowed values / description; [i] means a list item):
{paths}
"""


# --------------------------------------------------------------------------- chunking


def _children(form: FormStructure, path: str) -> list[Section]:
    return [s for s in form.sections if s.parent_path == path]


def _split(form: FormStructure, s: Section, max_fields: int) -> list[Chunk]:
    subtree = form.fields_in(s.path)
    kids = _children(form, s.path)
    if len(subtree) <= max_fields or not kids:
        return [Chunk(s.path, [s], subtree)] if subtree else []
    out: list[Chunk] = []
    own = [f for f in subtree if f.section_path == s.path]
    if own:
        out.append(Chunk(s.path, [s], own))
    for k in kids:
        out += _split(form, k, max_fields)
    return out


def plan_chunks(
    form: FormStructure,
    sections: list[str] | None = None,
    max_fields: int = MAX_CHUNK_FIELDS,
    merge_below: int = MERGE_BELOW,
) -> list[Chunk]:
    """Split a form into prompt-sized chunks along its outline.

    sections: restrict to these section paths (a path includes its subsections).
    """
    raw: list[Chunk] = []
    for s in form.sections:
        if s.level == 1:
            raw += _split(form, s, max_fields)
    loose = [f for f in form.fields if not f.section_path]
    if loose:
        raw.append(Chunk("unsectioned", [], loose))

    merged: list[Chunk] = []
    for c in raw:
        last = merged[-1] if merged else None
        if last and len(last.fields) + len(c.fields) <= merge_below:
            last.sections += c.sections
            last.fields += c.fields
            last.chunk_id += "+" + c.chunk_id
        else:
            merged.append(Chunk(c.chunk_id, list(c.sections), list(c.fields)))

    if sections:
        wanted = [w.strip() for w in sections if w.strip()]
        merged = [
            c
            for c in merged
            if any(
                p == w or p.startswith(w + "/") or w.startswith(p + "/")
                for w in wanted
                for p in (s.path for s in c.sections)
            )
        ]
        unknown = [
            w
            for w in wanted
            if not any(s.path == w or s.path.startswith(w + "/") for s in form.sections)
        ]
        if unknown:
            raise ValueError("no such section: " + ", ".join(unknown))

    for c in merged:
        names = c.field_names
        c.groups = [
            g for g in form.repeat_groups if any(n in names for slot in g.slots for n in slot)
        ]
        c.user_prompt = build_user_prompt(form, c)
    return merged


# --------------------------------------------------------------------------- user prompt


def _q(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def _field_line(f: FormField) -> str:
    bits = [f"FIELD {_q(f.name)}", f.type, f"p{f.page}"]
    label = f.label or f.nearby_text
    bits.append("label: " + (label[:160] or "(none)"))
    if f.nearby_text and f.nearby_text != label:
        bits.append("printed: " + f.nearby_text[:100])
    if f.is_comb:
        bits.append(f"comb, {f.max_len} boxes")
    elif f.max_len:
        bits.append(f"max {f.max_len} chars")
    if f.options:
        bits.append("options: " + json.dumps(f.options, ensure_ascii=False))
    if f.type == "checkbox" and f.on_state and f.on_state != "Yes":
        bits.append(f"on-state {_q(f.on_state)}")
    if f.exclusive_with:
        bits.append("exclusive with " + ", ".join(_q(n) for n in f.exclusive_with))
    if f.is_continuation:
        bits.append("continues from an earlier page's heading")
    if f.label_conflict:
        bits.append(
            f"LABEL CONFLICT: tooltip says {_q(f.label[:80])} but printed text says {_q(f.nearby_text[:80])}"
        )
    return " | ".join(bits)


def build_user_prompt(form: FormStructure, chunk: Chunk) -> str:
    first_slot = {n for g in chunk.groups for n in g.slots[0]}
    later_slot = {n for g in chunk.groups for slot in g.slots[1:] for n in slot}
    out = [
        f"FORM: {form.title} ({form.page_count} pages, {len(form.fields)} fields)",
        f"CHUNK: {chunk.chunk_id}",
        "",
    ]
    by_section: dict[str, list[FormField]] = {}
    for f in chunk.fields:
        by_section.setdefault(f.section_path, []).append(f)
    headings = {s.path: s for s in chunk.sections}
    for path in [s.path for s in chunk.sections] + [p for p in by_section if p not in headings]:
        fields = by_section.get(path, [])
        if not fields:
            continue
        s = headings.get(path)
        head = (
            f"SECTION {path} {s.title} (pages {s.page_start}-{s.page_end})" if s else "UNSECTIONED"
        )
        if s and s.copy_instruction:
            head += f' [form says: "{s.copy_instruction}"]'
        out.append(head)
        for f in fields:
            if f.name in later_slot and f.name not in first_slot:
                continue
            out.append(_field_line(f))
        out.append("")
    for g in chunk.groups:
        names = [n for slot in g.slots for n in slot]
        out.append(
            f"REPEAT GROUP {_q(g.group_id)}: {g.kind}, {g.slot_count} slots, roles {json.dumps(g.roles)}. "
            "Only slot 1 is listed above; bind each role once with [i]."
        )
        out.append(
            f"  slot 1 fields by role: {json.dumps(dict(zip(g.roles, g.slots[0], strict=False)))}"
        )
        _ = names
    exclusive = [e for e in form.exclusive_sets if set(e.members.values()) & chunk.field_names]
    for e in exclusive:
        out.append(f"EXCLUSIVE SET ({e.kind}): {_q(e.question[:100])} -> {json.dumps(e.members)}")
    out += ["", "Reply with the JSON object described in the instructions."]
    return "\n".join(out)
