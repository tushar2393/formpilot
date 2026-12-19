"""Plain data types produced by extraction.

These are the in-memory shape of a form's structure. They are deliberately
free of any database or API concerns so the fill engine and tests can use them
directly. Everything serialises to JSON through ``to_dict``.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Literal

FieldType = Literal["text", "checkbox", "radio", "combobox", "listbox", "signature", "button"]
Rect = tuple[float, float, float, float]


@dataclass
class FormField:
    """One fillable widget on the form."""

    name: str
    type: FieldType
    page: int  # 1-based, as a person would count pages
    rect: Rect  # x0, y0, x1, y1 in PDF points, origin top-left (PyMuPDF convention)
    tooltip: str = ""  # the /TU entry: what a screen reader would say
    nearby_text: str = ""  # printed text next to or above the widget
    on_state: str | None = None  # export value for checkboxes and radio buttons
    options: list[str] = field(default_factory=list)  # choice fields and radio groups
    max_len: int = 0
    is_comb: bool = False
    section_path: str = ""  # e.g. "2/G", "4/F/a"
    is_continuation: bool = False  # governed by a heading on an earlier page
    group_id: str | None = None
    slot_index: int | None = None  # 1-based slot within a repeat group
    template_role: str | None = None  # the column or position this field plays in its group
    exclusive_with: list[str] = field(default_factory=list)  # e.g. the "No" box of a Yes/No pair
    label_conflict: bool = False  # tooltip and printed text disagree; review this one

    @property
    def label(self) -> str:
        """Label for display: the tooltip without its repeated headings, else nearby text."""
        if self.tooltip:
            return strip_headings(self.tooltip)
        return self.nearby_text

    def to_dict(self) -> dict:
        d = asdict(self)
        d["label"] = self.label
        return d


@dataclass
class Section:
    """A heading in the document outline and the pages it governs."""

    path: str  # "2", "2/G", "4/F/a"
    title: str
    level: int  # 1 = SECTION n, 2 = lettered subsection, 3 = lower-case item
    page_start: int
    page_end: int
    copy_instruction: str = ""  # e.g. "copy and complete this section for each location"

    @property
    def parent_path(self) -> str | None:
        return self.path.rsplit("/", 1)[0] if "/" in self.path else None

    @property
    def copyable(self) -> bool:
        return bool(self.copy_instruction)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["parent_path"] = self.parent_path
        d["copyable"] = self.copyable
        return d


@dataclass
class RepeatGroup:
    """The same block of fields repeated N times (table rows or duplicated blocks)."""

    group_id: str
    kind: Literal["table_row", "block"]
    section_path: str
    page: int
    roles: list[str]  # template roles, in order (column labels for tables)
    slots: list[list[str]]  # slots[i] = field names for slot i+1, aligned with roles

    @property
    def slot_count(self) -> int:
        return len(self.slots)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["slot_count"] = self.slot_count
        return d


@dataclass
class ExclusiveSet:
    """Checkboxes that act like one radio group, e.g. a Yes/No pair."""

    set_id: str
    kind: Literal["yes_no", "options"]
    page: int
    members: dict[str, str]  # visible option text -> field name, e.g. {"Yes": "CheckBox7-1"}
    question: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FormStructure:
    """Everything extraction learns about a form."""

    title: str
    page_count: int
    fingerprint: str
    fields: list[FormField]
    sections: list[Section]
    repeat_groups: list[RepeatGroup]
    exclusive_sets: list[ExclusiveSet]

    def field(self, name: str) -> FormField:
        for f in self.fields:
            if f.name == name:
                return f
        raise KeyError(name)

    def section(self, path: str) -> Section:
        for s in self.sections:
            if s.path == path:
                return s
        raise KeyError(path)

    def fields_in(self, section_path: str) -> list[FormField]:
        prefix = section_path + "/"
        return [
            f
            for f in self.fields
            if f.section_path == section_path or f.section_path.startswith(prefix)
        ]

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "page_count": self.page_count,
            "fingerprint": self.fingerprint,
            "fields": [f.to_dict() for f in self.fields],
            "sections": [s.to_dict() for s in self.sections],
            "repeat_groups": [g.to_dict() for g in self.repeat_groups],
            "exclusive_sets": [e.to_dict() for e in self.exclusive_sets],
        }


def strip_headings(tooltip: str) -> str:
    """CMS tooltips often repeat the section headings before the label:

    "SECTION 2: PERSONAL IDENTIFYING INFORMATION. A. INDIVIDUAL INFORMATION. ... First Name"

    Drop leading sentences that are headings (all capitals or "SECTION n") and
    keep the rest, which still carries the label and any format hint.
    """
    text = " ".join(tooltip.split())
    parts = text.split(". ")
    while len(parts) > 1 and _is_heading(parts[0]):
        parts.pop(0)
    return ". ".join(parts)


def _is_heading(sentence: str) -> bool:
    s = sentence.strip()
    if re.match(r"(?i)^section \d+", s) or re.fullmatch(r"[A-Z]", s):
        return True  # "SECTION 2: ..." or the "A" of "A. INDIVIDUAL INFORMATION"
    letters = [c for c in s if c.isalpha()]
    return len(letters) >= 4 and sum(c.isupper() for c in letters) / len(letters) > 0.9
