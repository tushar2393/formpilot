"""Write field values into a fillable PDF. No model, no network: values in, PDF out.

``fill_pdf`` takes a flat ``{field name: value}`` dict, the same convention the
golden files use (text: str, checkbox: bool, radio/dropdown: the option text),
and returns a :class:`FillReport`. ``read_values`` reads a filled PDF back in the
same convention so a fill can be verified or scored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from formpilot.extract import inspect_pdf
from formpilot.extract.models import FormStructure
from formpilot.fill.overflow import (
    ContinuationSheet,
    CopyInfo,
    add_continuation_sheets,
    add_section_copies,
    copy_name,
)

Value = str | bool


@dataclass
class FillReport:
    out: Path
    written: dict[str, Value] = field(default_factory=dict)  # fields actually set
    unknown: list[str] = field(default_factory=list)  # values with no matching field
    warnings: list[str] = field(default_factory=list)
    copies: list[CopyInfo] = field(default_factory=list)  # appended section copies
    continuation_pages: int = 0
    continuation_rows: int = 0

    @property
    def pages_added(self) -> int:
        return sum(c.pages for c in self.copies) + self.continuation_pages

    @property
    def count(self) -> int:
        return len(self.written)


def fill_pdf(
    source: str | Path,
    values: dict[str, Value],
    out: str | Path,
    *,
    copies: dict[str, list[dict[str, Value]]] | None = None,
    continuation: list[ContinuationSheet] | None = None,
    form: FormStructure | None = None,
) -> FillReport:
    """Fill ``source`` with ``values`` and save to ``out``. Blank values (``""``,
    ``False``) leave the field untouched. Anything that can't be written
    exactly (over-length text, a dropdown value that isn't an option) is
    reported in ``warnings``, never silently changed, except truncation to the
    field's character limit, which is also reported.

    Overflow: ``copies`` ({section path: [values per extra copy]}) appends copies of
    that section's pages and fills them; ``continuation`` appends text sheets for table
    rows that did not fit. Both need the form's structure (read from the PDF if not given)."""
    out = Path(out)
    report = FillReport(out=out)
    seen: set[str] = set()
    with pymupdf.open(source) as doc:
        if not doc.is_form_pdf:
            raise ValueError("This PDF has no fillable form fields.")
        values = dict(values)
        if copies:
            form = form or inspect_pdf(source)
            report.copies = add_section_copies(
                doc, form, {s: len(c) for s, c in copies.items() if c}
            )
            for section, items in copies.items():
                for n, item in enumerate(items, start=2):
                    values.update({copy_name(section, n, k): v for k, v in item.items()})
        for page in doc:
            for w in list(page.widgets()):
                name = w.field_name
                seen.add(name)
                if name not in values:
                    continue
                _set_widget(doc, w, values[name], report)
        report.unknown = sorted(k for k in values if k not in seen)
        if continuation:
            report.continuation_pages, report.continuation_rows = add_continuation_sheets(
                doc, continuation
            )
        out.parent.mkdir(parents=True, exist_ok=True)
        doc.save(out, garbage=3, deflate=True)
    return report


def _set_widget(doc: pymupdf.Document, w: pymupdf.Widget, value: Value, report: FillReport) -> None:
    name, kind = w.field_name, w.field_type
    if kind == pymupdf.PDF_WIDGET_TYPE_TEXT:
        text = str(value)
        if not text.strip():
            return
        limit = w.text_maxlen or 0
        if limit and len(text) > limit:
            report.warnings.append(f"{name}: truncated {len(text)} -> {limit} characters")
            text = text[:limit]
        w.field_value = text
        w.update()
        report.written[name] = text
    elif kind == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
        if value is True:
            _select(doc, w, parent=False)
            report.written[name] = True
    elif kind == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
        text = str(value)
        if not text:
            return
        if _plain(w.on_state()) == text:
            _select(doc, w, parent=True)
            report.written[name] = text
    elif kind in (pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX):
        text = str(value)
        if not text:
            return
        options = [_choice(c) for c in (w.choice_values or [])]
        if options and text not in options:
            report.warnings.append(f"{name}: {text!r} is not one of {options}; left blank")
            return
        w.field_value = text
        w.update()
        report.written[name] = text
    else:
        report.warnings.append(f"{name}: unsupported field type, left blank")


def _select(doc: pymupdf.Document, w: pymupdf.Widget, *, parent: bool) -> None:
    """Switch a checkbox or radio button on by writing its raw PDF state name.

    PyMuPDF's ``field_value`` setter mishandles on-states that contain escaped
    spaces (CMS-855I has ``Active#20License``), so /AS (appearance) and /V (value)
    are set directly. For a radio button /V lives on the group's parent field.
    """
    raw = w.on_state()
    if raw is True:
        raw = "Yes"
    state = "/" + str(raw)
    doc.xref_set_key(w.xref, "AS", state)
    target = w.xref
    if parent:
        kind, ref = doc.xref_get_key(w.xref, "Parent")
        if kind == "xref":
            target = int(ref.split()[0])
    doc.xref_set_key(target, "V", state)


def read_values(pdf: str | Path) -> dict[str, Value]:
    """Current value of every field, as text / bool / chosen radio option."""
    out: dict[str, Value] = {}
    with pymupdf.open(pdf) as doc:
        for page in doc:
            for w in page.widgets():
                kind, name = w.field_type, w.field_name
                if kind == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
                    out[name] = bool(w.field_value) and w.field_value != "Off"
                elif kind == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
                    chosen = out.get(name, "")
                    if not chosen and w.field_value not in (None, "", "Off", False):
                        if _plain(w.field_value) == _plain(w.on_state()):
                            chosen = _plain(w.on_state())
                    out[name] = chosen
                elif kind in (pymupdf.PDF_WIDGET_TYPE_SIGNATURE, pymupdf.PDF_WIDGET_TYPE_BUTTON):
                    continue
                else:
                    out[name] = w.field_value or ""
    return out


def _plain(state) -> str:
    """PDF names escape spaces as #20."""
    if not state or state is True:
        return "Yes" if state is True else ""
    return re.sub(r"#([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), str(state))


def _choice(c) -> str:
    return c[1] if isinstance(c, (list, tuple)) else str(c)
