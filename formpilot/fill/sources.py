"""Where fill values come from: a profile run through a form's field key, or a values file.

The field key (``formpilot/evals/keys``) is a hand-written, deterministic
profile -> field values function. Until the compile step produces approved
mappings (milestone 3/4), it is the mapping the fill engine uses for the two
bundled forms. Nothing here touches a model.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from formpilot.evals.golden import GOLDEN_DIR, Expected, Golden
from formpilot.evals.keys import KEYS
from formpilot.extract.models import FormStructure
from formpilot.fill.overflow import ContinuationSheet
from formpilot.schema import load_profile


class NoKeyForForm(LookupError):
    """No field key is registered for this PDF."""


def detect_form_id(form: FormStructure) -> str | None:
    """Match a form to a bundled field key by structure fingerprint."""
    for form_id in KEYS:
        for path in sorted((GOLDEN_DIR / form_id).glob("*.json")):
            if json.loads(path.read_text()).get("form_fingerprint") == form.fingerprint:
                return form_id
            break
    return None


def golden_from_profile(
    profile_path: str | Path, form: FormStructure, form_id: str | None
) -> Golden:
    form_id = form_id or detect_form_id(form)
    if form_id is None or form_id not in KEYS:
        raise NoKeyForForm(
            "no field key matches this form (bundled keys: "
            + ", ".join(sorted(KEYS))
            + "). Pass --form, or --values with explicit field values."
        )
    return KEYS[form_id].build(load_profile(profile_path), form)


def golden_from_values(values_path: str | Path, form: FormStructure) -> Golden:
    """A golden-format file (has a "fields" object) or a flat {field: value} object."""
    data = json.loads(Path(values_path).read_text())
    if isinstance(data.get("fields"), dict):
        return Golden(
            form=data.get("form", "custom"),
            profile_id=data.get("profile_id", "values"),
            form_fingerprint=data.get("form_fingerprint", form.fingerprint),
            fields=data["fields"],
            copies=data.get("copies", {}),
            continuation=data.get("continuation", {}),
            corrections=data.get("corrections", {}),
        )
    return Golden(
        form="custom", profile_id="values", form_fingerprint=form.fingerprint, fields=data
    )


def base_values(golden: Golden) -> dict[str, Expected]:
    """Values for fields on the form as printed (corrections applied)."""
    return {k: v for k, v in golden.flat().items() if not k.startswith(("copy:", "cont:"))}


def overflow_count(golden: Golden) -> int:
    """Items that need extra copied pages or continuation rows (not filled yet)."""
    return sum(len(c) for c in golden.copies.values()) + sum(
        len(r) for r in golden.continuation.values()
    )


def continuation_sheets(golden: Golden, form: FormStructure) -> list[ContinuationSheet]:
    """Golden continuation rows (table rows beyond the slots) as sheets to append."""
    sheets = []
    groups = {g.group_id: g for g in form.repeat_groups}
    for gid, rows in golden.continuation.items():
        grp = groups.get(gid)
        if not grp or not rows:
            continue
        title = next((s.title for s in form.sections if s.path == grp.section_path), gid)
        sheets.append(
            ContinuationSheet(gid, f"{grp.section_path} {title}", "", list(grp.roles), rows)
        )
    return sheets


def without_overflow(golden: Golden) -> Golden:
    return replace(golden, copies={}, continuation={})
