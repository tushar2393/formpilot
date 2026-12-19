"""Golden filled forms: the expected value of every field for one profile.

A golden file is the answer key the evals score against. Expected values
come from a hand-written *field key* per form (``formpilot/evals/keys``), not
from a mapping or the fill engine, so a wrong mapping can't make its own test
pass. A person then spot-checks the generated files and corrects them;
corrections are kept on regeneration (see ``scripts/build_goldens.py``).

Value conventions (shared by every key):
  * text fields: the exact text expected, "" for blank
  * checkboxes and radio/choice fields: True/False, or the option text
  * dates MM/DD/YYYY, phones ###-###-####, ZIP as given, states as 2-letter codes
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

GOLDEN_DIR = Path(__file__).resolve().parent.parent.parent / "evals" / "golden"

Expected = str | bool


@dataclass
class Golden:
    form: str
    profile_id: str
    form_fingerprint: str
    fields: dict[str, Expected]
    # Extra copies of a section's pages for items beyond the form's slots,
    # keyed by section path; each copy maps original field names to values.
    copies: dict[str, list[dict[str, Expected]]] = field(default_factory=dict)
    # Table rows beyond the table's slots, listed on a continuation page,
    # keyed by repeat-group id; each row maps template role to value.
    continuation: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    key_version: str = ""
    spot_checked: bool = False
    review_note: str = ""  # written by the person who spot-checked; kept on regeneration
    corrections: dict[str, Expected] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def flat(self) -> dict[str, Expected]:
        """Every expected value under one key, corrections applied.

        Base fields keep their names; copies become ``copy:4/B:2:12-3`` (copy 2
        is the first extra copy, since the form itself holds item 1) and
        continuation rows become ``cont:3/C#table1:4:date``.
        """
        out: dict[str, Expected] = dict(self.fields)
        for section, copies in self.copies.items():
            for n, values in enumerate(copies, start=2):
                out.update({f"copy:{section}:{n}:{k}": v for k, v in values.items()})
        for gid, rows in self.continuation.items():
            for n, row in enumerate(rows, start=1):
                out.update({f"cont:{gid}:{n}:{k}": v for k, v in row.items()})
        out.update(self.corrections)
        return out

    def path(self, root: Path = GOLDEN_DIR) -> Path:
        return root / self.form / f"{self.profile_id}.json"

    def to_json(self) -> str:
        data = {
            "form": self.form,
            "profile_id": self.profile_id,
            "form_fingerprint": self.form_fingerprint,
            "key_version": self.key_version,
            "spot_checked": self.spot_checked,
            "review_note": self.review_note,
            "notes": self.notes,
            "corrections": self.corrections,
            "fields": self.fields,
            "copies": self.copies,
            "continuation": self.continuation,
        }
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    @classmethod
    def load(cls, path: Path) -> Golden:
        d = json.loads(path.read_text())
        return cls(**d)


def load_goldens(form: str, root: Path = GOLDEN_DIR) -> dict[str, Golden]:
    return {p.stem: Golden.load(p) for p in sorted((root / form).glob("*.json"))}
