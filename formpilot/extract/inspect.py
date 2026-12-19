"""One entry point: PDF in, FormStructure out."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from formpilot.extract.fields import extract_fields
from formpilot.extract.fingerprint import structure_fingerprint
from formpilot.extract.groups import find_exclusive_sets, find_repeat_groups
from formpilot.extract.models import FormStructure
from formpilot.extract.outline import build_outline


class NotAFillableForm(ValueError):
    """The PDF has no AcroForm fields (scanned or flattened). FormPilot needs
    fillable fields; adding them is out of scope for now."""


def inspect_pdf(source: str | Path | bytes, name: str | None = None) -> FormStructure:
    """Extract a form's structure.

    Order matters: the outline assigns each field a section, and repeat-group
    detection uses those sections to find sibling blocks.
    """
    if isinstance(source, bytes):
        doc = pymupdf.open(stream=source, filetype="pdf")
    else:
        doc = pymupdf.open(source)
        name = name or Path(source).stem

    with doc:
        if not doc.is_form_pdf:
            raise NotAFillableForm("This PDF has no fillable form fields.")
        fields = extract_fields(doc)
        sections = build_outline(doc, fields)
        exclusive = find_exclusive_sets(fields)
        groups = find_repeat_groups(fields, sections)
        title = (doc.metadata or {}).get("title", "").strip() or name or "Uploaded form"
        return FormStructure(
            title=title,
            page_count=doc.page_count,
            fingerprint=structure_fingerprint(fields),
            fields=fields,
            sections=sections,
            repeat_groups=groups,
            exclusive_sets=exclusive,
        )
