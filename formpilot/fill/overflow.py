"""Overflow: more items than the form has room for.

Two cases, both handled deterministically:

  * copies: a section the form says to "copy and complete" (or that a mapping lists
    in copy_sections) gets its pages duplicated at the end of the PDF, one copy per
    extra item. Every widget on a copy is renamed copy:<section>:<n>:<original name>
    (n = 2 for the first extra copy, as in the golden files) so each page fills
    independently and nothing overwrites the original.
  * continuation sheets: a table with more rows than slots gets the extra rows on
    generated "continuation sheet" pages that are plain text.
"""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf

from formpilot.extract.models import FormStructure

MAX_COPIES = 25
_INK = (0.05, 0.2, 0.55)


@dataclass
class ContinuationSheet:
    group_id: str
    title: str
    label: str  # e.g. "Section 6 copy 2"; blank for the form itself
    roles: list[str]
    rows: list[dict[str, str]]


@dataclass
class CopyInfo:
    section: str
    n: int
    pages: int


def copy_name(section: str, n: int, name: str) -> str:
    return f"copy:{section}:{n}:{name}"


def add_section_copies(
    doc: pymupdf.Document, form: FormStructure, wanted: dict[str, int]
) -> list[CopyInfo]:
    """Append copies of each section's pages. wanted: {section path: number of extra copies}."""
    made: list[CopyInfo] = []
    new_widgets: list[int] = []
    order = [s for s in form.sections if s.path in wanted]
    for s in order:
        for n in range(2, min(wanted[s.path], MAX_COPIES) + 2):
            first = doc.page_count
            for pno in range(s.page_start - 1, s.page_end):
                doc.fullcopy_page(pno, -1)
            for pno in range(first, doc.page_count):
                page = doc[pno]
                page.insert_text(
                    (36, 18),
                    f"Copy {n} of Section {s.path.split('/')[0]}"
                    + (f" ({s.path})" if "/" in s.path else "")
                    + f": {s.title[:60]}",
                    fontsize=8,
                    color=_INK,
                )
                for w in list(page.widgets()):
                    if w.field_type == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
                        # A radio group is one field spread over several widgets; the copy
                        # keeps sharing the original's group. Nothing is written to it.
                        continue
                    new = copy_name(s.path, n, w.field_name)
                    _make_standalone(doc, w.xref)
                    doc.xref_set_key(w.xref, "T", pymupdf.get_pdf_str(new))
                    new_widgets.append(w.xref)
            made.append(CopyInfo(s.path, n, doc.page_count - first))
    _register_fields(doc, new_widgets)
    return made


def _make_standalone(doc: pymupdf.Document, xref: int) -> None:
    """Detach a copied widget from its parent field, keeping what it inherited."""
    kind, ref = doc.xref_get_key(xref, "Parent")
    if kind != "xref":
        return
    parent = int(ref.split()[0])
    for key in ("FT", "Ff", "DA", "MaxLen", "Opt", "Q"):
        if doc.xref_get_key(xref, key)[0] == "null":
            k, v = doc.xref_get_key(parent, key)
            if k != "null":
                doc.xref_set_key(xref, key, pymupdf.get_pdf_str(v) if k == "string" else v)
    doc.xref_set_key(xref, "Parent", "null")


def _register_fields(doc: pymupdf.Document, xrefs: list[int]) -> None:
    """List the copied widgets in the AcroForm field array so viewers treat them as fields."""
    if not xrefs:
        return
    kind, ref = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
    if kind != "xref":
        return
    acro = int(ref.split()[0])
    kind, arr = doc.xref_get_key(acro, "Fields")
    if kind == "array":
        doc.xref_set_key(
            acro, "Fields", arr.rstrip().rstrip("]") + "".join(f" {x} 0 R" for x in xrefs) + "]"
        )


def add_continuation_sheets(
    doc: pymupdf.Document, sheets: list[ContinuationSheet]
) -> tuple[int, int]:
    """Append text pages listing table rows that did not fit. -> (pages, rows)."""
    pages = rows_written = 0
    for sheet in sheets:
        if not sheet.rows:
            continue
        cols = sheet.roles
        width = (612 - 72) / max(len(cols), 1)
        chars = max(int(width / 4.4) - 1, 6)
        i = 0
        while i < len(sheet.rows):
            page = doc.new_page(width=612, height=792)
            pages += 1
            head = "Continuation sheet" + (f" ({sheet.label})" if sheet.label else "")
            page.insert_text((36, 48), head, fontsize=13, fontname="hebo")
            page.insert_text((36, 66), sheet.title[:95], fontsize=9, color=_INK)
            y = 100
            for c, role in enumerate(cols):
                page.insert_text(
                    (36 + c * width, y), role.replace("_", " ")[:chars], fontsize=8, fontname="hebo"
                )
            page.draw_line((36, y + 4), (576, y + 4), width=0.6)
            y += 20
            while i < len(sheet.rows) and y < 740:
                row = sheet.rows[i]
                for c, role in enumerate(cols):
                    page.insert_text(
                        (36 + c * width, y), str(row.get(role, ""))[:chars], fontsize=9
                    )
                y += 16
                i += 1
                rows_written += 1
    return pages, rows_written


def continuation_text(pdf_path: str) -> str:
    """All text on continuation sheets, for read-back checks."""
    out = []
    with pymupdf.open(pdf_path) as doc:
        for page in doc:
            t = page.get_text()
            if t.startswith("Continuation sheet"):
                out.append(t)
    return "\n".join(out)
