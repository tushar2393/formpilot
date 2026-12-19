"""Score a filled form against its golden file, field by field.

Match rules:
  * exact       checkboxes, radio and choice fields, and dates
  * id          identifiers (SSN, NPI, TIN, PTAN, license numbers, phone, ZIP):
                same letters and digits, ignoring spaces and punctuation
  * text        everything else: case, whitespace and punctuation ignored

Accuracy is reported over *scored* fields: those where the golden value or
the filled value is non-blank. A form like CMS-855I is mostly blank for any
one profile, so counting "blank == blank" would let an empty mapping score
over 80%. The all-fields number is reported too, for reference.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from formpilot.evals.golden import Expected, Golden
from formpilot.extract.models import FormField, FormStructure

GATE = 0.95

_ID_WORDS = re.compile(
    r"\b(number|ssn|s\.?s\.?n|npi|n p i|tin|ein|e\.i\.n|ptan|p\.tan|zip|telephone|phone|fax|identification|identifier|dea)\b",
    re.I,
)
_DATE_WORDS = re.compile(r"\b(date|mm/dd/yyyy|2 digit month)\b", re.I)


@dataclass
class FieldResult:
    key: str
    field_name: str
    expected: Expected
    actual: Expected | None
    kind: str
    match: bool
    field_type: str
    section: str
    is_repeat: bool
    is_cross_page: bool

    @property
    def scored(self) -> bool:
        return not (_blank(self.expected) and _blank(self.actual))


@dataclass
class EvalResult:
    form: str
    profile_id: str
    results: list[FieldResult]
    extra_keys: list[str] = field(default_factory=list)  # filled but not in the golden set

    @property
    def scored(self) -> list[FieldResult]:
        return [r for r in self.results if r.scored]

    @property
    def accuracy(self) -> float:
        return _acc(self.scored)

    @property
    def accuracy_all_fields(self) -> float:
        return _acc(self.results)

    def breakdown(self, by: str) -> dict[str, tuple[int, int, float]]:
        """{group: (correct, scored, accuracy)} for by in type, section, repeat, cross_page."""
        groups: dict[str, list[FieldResult]] = defaultdict(list)
        for r in self.scored:
            if by == "type":
                groups[r.field_type].append(r)
            elif by == "section":
                groups[r.section.split("/")[0] or "?"].append(r)
            elif by == "repeat":
                groups["repeat group" if r.is_repeat else "single"].append(r)
            elif by == "cross_page":
                groups["cross-page" if r.is_cross_page else "same page"].append(r)
            else:
                raise ValueError(by)
        return {k: (sum(r.match for r in v), len(v), _acc(v)) for k, v in sorted(groups.items())}

    def mismatches(self) -> list[FieldResult]:
        return [r for r in self.scored if not r.match]

    def passes_gate(self, threshold: float = GATE) -> bool:
        return self.accuracy >= threshold


def score(golden: Golden, actual: dict[str, Expected], form: FormStructure) -> EvalResult:
    """Compare ``actual`` (flat keys, as in ``Golden.flat``) with the golden file."""
    fields = {f.name: f for f in form.fields}
    groups = {g.group_id: g for g in form.repeat_groups}
    expected = golden.flat()
    results = []
    for key, exp in expected.items():
        name, role, is_copy = _parse_key(key)
        f = fields.get(name)
        if f is None and role is not None:
            # A continuation row: describe it by the group's template field for that role.
            g = groups.get(name)
            if g and role in g.roles:
                f = fields[g.slots[0][g.roles.index(role)]]
        kind = match_kind(f, role)
        act = actual.get(key)
        results.append(
            FieldResult(
                key=key,
                field_name=f.name if f else name,
                expected=exp,
                actual=act,
                kind=kind,
                match=values_match(exp, act, kind),
                field_type=f.type if f else "text",
                section=f.section_path if f else "",
                is_repeat=bool(is_copy or role is not None or (f and f.group_id)),
                is_cross_page=bool(f and f.is_continuation),
            )
        )
    extra = sorted(k for k, v in actual.items() if k not in expected and not _blank(v))
    return EvalResult(golden.form, golden.profile_id, results, extra)


def match_kind(f: FormField | None, role: str | None = None) -> str:
    if f is not None and f.type in ("checkbox", "radio", "combobox", "listbox"):
        return "exact"
    label = role or (f"{f.tooltip} {f.nearby_text}" if f else "")
    if _DATE_WORDS.search(label.replace("_", " ")):
        return "exact"
    if _ID_WORDS.search(label.replace("_", " ")):
        return "id"
    return "text"


def values_match(expected: Expected | None, actual: Expected | None, kind: str) -> bool:
    if _blank(expected) and _blank(actual):
        return True
    if isinstance(expected, bool) or isinstance(actual, bool):
        return bool(expected) == bool(actual)
    e, a = str(expected or ""), str(actual or "")
    if kind == "exact":
        return e.strip() == a.strip()
    if kind == "id":
        return _id(e) == _id(a)
    return _text(e) == _text(a)


def _parse_key(key: str) -> tuple[str, str | None, bool]:
    """-> (field or group name, continuation role or None, is a copy)."""
    if key.startswith("copy:"):
        _, _section, _n, name = key.split(":", 3)
        return name, None, True
    if key.startswith("cont:"):
        _, gid, _n, role = key.split(":", 3)
        return gid, role, False
    return key, None, False


def _blank(v) -> bool:
    return v is None or v is False or (isinstance(v, str) and not v.strip())


def _id(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def _text(s: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", s.casefold()).split())


def _acc(rs: list[FieldResult]) -> float:
    return sum(r.match for r in rs) / len(rs) if rs else 1.0
