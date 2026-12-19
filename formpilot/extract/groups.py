"""Find structure that a field-by-field view misses.

Two kinds:

* Exclusive sets. CMS-855I has no radio buttons; a Yes/No question is two
  independent checkboxes side by side, and "Change / Add / Remove" works the
  same way. We pair them by position and printed label so the fill engine can
  tick exactly one.

* Repeat groups. The same fields repeated for item 1, 2, 3...
  - table rows: a grid of text boxes with column headers printed once
    (final adverse actions, cities and counties)
  - blocks: sibling subsections with the same fields
    (4F "a. Primary Practice Location" and "b. Secondary Practice Location")
  Mapping a group once as a template and filling slots 1..N from a profile
  array is how the fill engine handles them.
"""

from __future__ import annotations

import re
from collections import defaultdict
from statistics import median

from formpilot.extract.models import ExclusiveSet, FormField, RepeatGroup, Section

_YES_NO = {"yes": "Yes", "no": "No"}
_ACTIONS = {"add", "remove", "change", "terminate", "delete"}
_ROW_SUFFIX = re.compile(r"[\s_]*row[\s_]*\d+\s*$", re.I)


# --------------------------------------------------------------------------- exclusive sets


def find_exclusive_sets(fields: list[FormField]) -> list[ExclusiveSet]:
    """Pair checkboxes on the same line whose printed labels are Yes/No, or
    Add/Remove/Change/Terminate. Sets ``exclusive_with`` on the members."""
    by_row: dict[tuple[int, int], list[FormField]] = defaultdict(list)
    for f in fields:
        if f.type == "checkbox":
            by_row[(f.page, round(_cy(f) / 6))].append(f)

    sets: list[ExclusiveSet] = []
    for (page, _), boxes in sorted(by_row.items()):
        boxes.sort(key=lambda f: f.rect[0])
        labels = [_word(f.nearby_text) for f in boxes]

        # Yes/No: a "Yes" box immediately followed by a "No" box.
        for a, b, la, lb in zip(boxes, boxes[1:], labels, labels[1:], strict=False):
            if la == "yes" and lb == "no" and b.rect[0] - a.rect[2] < 80:
                question = re.sub(r"\s*\bYes\.?\s*$", "", a.tooltip).strip()
                sets.append(
                    ExclusiveSet(
                        f"yn:{a.name}", "yes_no", page, {"Yes": a.name, "No": b.name}, question
                    )
                )

        # Action choices: two or more of Add/Remove/Change/... on one line.
        actions = [(f, lab) for f, lab in zip(boxes, labels, strict=True) if lab in _ACTIONS]
        if len(actions) >= 2:
            members = {f.nearby_text.strip(): f.name for f, _ in actions}
            sets.append(ExclusiveSet(f"opt:{actions[0][0].name}", "options", page, members))

    names = {f.name: f for f in fields}
    for s in sets:
        for n in s.members.values():
            names[n].exclusive_with = [m for m in s.members.values() if m != n]
    return sets


def _word(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


# --------------------------------------------------------------------------- repeat groups


def find_repeat_groups(fields: list[FormField], sections: list[Section]) -> list[RepeatGroup]:
    groups = _table_groups(fields) + _block_groups(fields, sections)
    names = {f.name: f for f in fields}
    for g in groups:
        for i, slot in enumerate(g.slots, start=1):
            for role, name in zip(g.roles, slot, strict=True):
                f = names[name]
                f.group_id, f.slot_index, f.template_role = g.group_id, i, role
    return groups


def _table_groups(fields: list[FormField]) -> list[RepeatGroup]:
    """Consecutive rows of text boxes with the same column layout, where only
    the first row has printed labels (the column headers)."""
    rows_by_page: dict[int, dict[int, list[FormField]]] = defaultdict(lambda: defaultdict(list))
    for f in fields:
        if f.type == "text" and f.rect[2] - f.rect[0] >= 25:  # skip 1-character mark boxes
            rows_by_page[f.page][round(_cy(f) / 3)].append(f)

    groups: list[RepeatGroup] = []
    for page, rows in sorted(rows_by_page.items()):
        ordered = [sorted(r, key=lambda f: f.rect[0]) for _, r in sorted(rows.items())]
        ordered = [r for r in ordered if len(r) >= 2]
        run: list[list[FormField]] = []
        for row in ordered + [[]]:
            if run and row and _same_columns(run[-1], row) and _unlabelled(row) and _even(run, row):
                run.append(row)
                continue
            if len(run) >= 2:
                section = run[0][0].section_path
                k = 1 + sum(g.section_path == section for g in groups)
                groups.append(_make_table(run, page, k))
            run = [row] if row else []
    return groups


def _same_columns(a: list[FormField], b: list[FormField]) -> bool:
    return len(a) == len(b) and all(
        abs(x.rect[0] - y.rect[0]) < 3 and abs(x.rect[2] - y.rect[2]) < 3
        for x, y in zip(a, b, strict=True)
    )


def _unlabelled(row: list[FormField]) -> bool:
    """Later rows of a table have no printed labels of their own."""
    return sum(1 for f in row if not f.nearby_text) >= len(row) / 2


def _even(run: list[list[FormField]], row: list[FormField]) -> bool:
    if len(run) < 2:
        return _cy(row[0]) - _cy(run[-1][0]) < 40
    gaps = [_cy(b[0]) - _cy(a[0]) for a, b in zip(run, run[1:], strict=False)]
    return abs((_cy(row[0]) - _cy(run[-1][0])) - median(gaps)) < 4


def _make_table(run: list[list[FormField]], page: int, n: int) -> RepeatGroup:
    first = run[0]
    roles = [_role(f, i) for i, f in enumerate(first)]
    section = first[0].section_path
    return RepeatGroup(
        group_id=f"{section}#table{n}",
        kind="table_row",
        section_path=section,
        page=page,
        roles=roles,
        slots=[[f.name for f in row] for row in run],
    )


def _role(f: FormField, i: int) -> str:
    base = f.nearby_text or _ROW_SUFFIX.sub("", f.tooltip) or f"col{i + 1}"
    return _slug(_ROW_SUFFIX.sub("", base)) or f"col{i + 1}"


def _block_groups(fields: list[FormField], sections: list[Section]) -> list[RepeatGroup]:
    """Sibling subsections whose fields have the same types and printed labels."""
    by_section: dict[str, list[FormField]] = defaultdict(list)
    for f in fields:
        by_section[f.section_path].append(f)

    siblings: dict[str, list[Section]] = defaultdict(list)
    for s in sections:
        if s.parent_path:
            siblings[s.parent_path].append(s)

    groups: list[RepeatGroup] = []
    for parent, children in siblings.items():
        by_sig: dict[tuple, list[Section]] = defaultdict(list)
        for child in children:
            members = by_section.get(child.path, [])
            if len(members) >= 3:
                by_sig[tuple((f.type, _slug(f.nearby_text)) for f in members)].append(child)
        for sig, same in by_sig.items():
            if len(same) < 2:
                continue
            roles = _unique([lab or ftype for ftype, lab in sig])
            groups.append(
                RepeatGroup(
                    group_id=f"{parent}#blocks({','.join(s.path.rsplit('/', 1)[1] for s in same)})",
                    kind="block",
                    section_path=parent,
                    page=same[0].page_start,
                    roles=roles,
                    slots=[[f.name for f in by_section[s.path]] for s in same],
                )
            )
    return groups


def _unique(roles: list[str]) -> list[str]:
    seen: dict[str, int] = defaultdict(int)
    out = []
    for r in roles:
        seen[r] += 1
        out.append(r if seen[r] == 1 else f"{r}_{seen[r]}")
    return out


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40]


def _cy(f: FormField) -> float:
    return (f.rect[1] + f.rect[3]) / 2
