"""Build a document outline (sections and subsections with page ranges).

Long forms put a heading on one page and keep using it for several pages,
sometimes repeating it as "SECTION 2: ... (Continued)". Mapping a field from
its page alone loses that context, so every field is assigned to the heading
that governs it in reading order, across pages.

Heading rules, all requiring bold text:
  level 1  "SECTION 4: BUSINESS INFORMATION"
  level 2  "B. PRACTICE LOCATION INFORMATION"   (capital letter, mostly upper-case title)
  level 3  "a. Primary Practice Location"        (lower-case letter, on its own line)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pymupdf

from formpilot.extract.models import FormField, Section

_BOLD = 1 << 4  # PyMuPDF span flag
_CONTINUED = re.compile(r"\s*\((continued|cont\.?)\)?\s*$", re.I)
_L1 = re.compile(r"^SECTION\s+(\d+[A-Z]?)\s*[:.\-–]\s*(.+)$", re.I)
_L2 = re.compile(r"^([A-Z])\.\s+(.+)$")
_L3 = re.compile(r"^([a-z])\.\s+(.+)$")
_COPY = re.compile(
    r"[^.]*\bcopy\b[^.]*\b(complete|completed)\b[^.]*\b(section|page)\b[^.]*\.", re.I
)


@dataclass
class _Heading:
    page: int
    y: float
    level: int
    key: str
    title: str
    continued: bool


@dataclass
class _Line:
    page: int
    y: float
    text: str


def build_outline(doc: pymupdf.Document, fields: list[FormField]) -> list[Section]:
    """Detect headings, assign each field a ``section_path``, and return sections.

    Mutates ``fields`` in place (``section_path`` and ``is_continuation``).
    """
    headings, lines = _scan(doc)

    # Walk headings and text lines in reading order, tracking the active path.
    sections: dict[str, Section] = {}
    first_seen_page: dict[str, int] = {}
    active: list[str] = []  # active[i] = key at level i+1
    events: list[tuple[int, float, int, object]] = [(h.page, h.y, 0, h) for h in headings]
    events += [(ln.page, ln.y, 1, ln) for ln in lines]
    events += [(f.page, f.rect[1], 2, f) for f in fields]
    events.sort(key=lambda e: (e[0], e[1], e[2]))

    for page, _y, kind, obj in events:
        if kind == 0:
            h: _Heading = obj  # type: ignore[assignment]
            active = _apply_heading(active, h)
            path = "/".join(active)
            if path not in sections:
                sections[path] = Section(path, h.title, h.level, page, page)
                first_seen_page[path] = page
            # A repeated "SECTION 2 (Continued)" banner extends Section 2, but
            # not whichever subsection happened to be active on the last page.
            _extend(sections, active[: h.level], page)
        elif not active:
            continue  # cover pages and instructions before Section 1
        elif kind == 1:
            ln: _Line = obj  # type: ignore[assignment]
            _extend(sections, active, page)
            match = _COPY.search(ln.text)
            if match:
                sec = sections["/".join(active)]
                if not sec.copy_instruction:
                    sec.copy_instruction = " ".join(match.group(0).split())
        else:
            f: FormField = obj  # type: ignore[assignment]
            path = "/".join(active)
            f.section_path = path
            f.is_continuation = first_seen_page[path] < f.page
            _extend(sections, active, page)

    return sorted(sections.values(), key=lambda s: (s.page_start, _sort_key(s.path)))


def _scan(doc: pymupdf.Document) -> tuple[list[_Heading], list[_Line]]:
    headings: list[_Heading] = []
    lines: list[_Line] = []
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                spans = [s for s in line["spans"] if s["text"].strip()]
                if not spans:
                    continue
                text = " ".join("".join(s["text"] for s in line["spans"]).split())
                y = line["bbox"][1]
                bold = all(s["flags"] & _BOLD for s in spans)
                heading = _as_heading(text, bold, page.number + 1, y)
                if heading:
                    headings.append(heading)
                else:
                    lines.append(_Line(page.number + 1, y, text))
    # Paragraphs wrap across lines; join each page's text so a copy
    # instruction split over two lines is still found.
    return headings, _merge_lines(lines)


def _as_heading(text: str, bold: bool, page: int, y: float) -> _Heading | None:
    if not bold:
        return None
    continued = bool(_CONTINUED.search(text))
    clean = _CONTINUED.sub("", text).strip()
    if m := _L1.match(clean):
        return _Heading(page, y, 1, m.group(1), m.group(2).strip(), continued)
    if (m := _L2.match(clean)) and _mostly_upper(m.group(2)):
        return _Heading(page, y, 2, m.group(1), m.group(2).strip(), continued)
    if (m := _L3.match(clean)) and len(clean) < 80:
        return _Heading(page, y, 3, m.group(1), m.group(2).strip(), continued)
    return None


def _mostly_upper(s: str) -> bool:
    letters = [c for c in s if c.isalpha()]
    return len(letters) >= 3 and sum(c.isupper() for c in letters) / len(letters) > 0.8


def _apply_heading(active: list[str], h: _Heading) -> list[str]:
    """Return the new active path after seeing heading ``h``.

    A "(Continued)" level-1 heading for the section already active keeps the
    subsection active, because the subsection usually continues too.
    """
    if h.level == 1:
        if h.continued and active and active[0] == h.key:
            return active
        return [h.key]
    if not active:
        return []  # a lettered heading before any SECTION: ignore
    parent = active[: h.level - 1]
    if len(parent) < h.level - 1:
        return active  # level-3 heading with no level-2 parent: ignore
    return parent + [h.key]


def _extend(sections: dict[str, Section], active: list[str], page: int) -> None:
    for i in range(1, len(active) + 1):
        sec = sections.get("/".join(active[:i]))
        if sec and page > sec.page_end:
            sec.page_end = page


def _merge_lines(lines: list[_Line]) -> list[_Line]:
    """Join consecutive lines on a page into paragraph-ish chunks (kept at the
    first line's position), so sentence-level regexes work across wraps."""
    merged: list[_Line] = []
    for ln in sorted(lines, key=lambda x: (x.page, x.y)):
        prev = merged[-1] if merged else None
        if prev and prev.page == ln.page and not prev.text.rstrip().endswith((".", ":", "?")):
            prev.text = f"{prev.text} {ln.text}"
        else:
            merged.append(_Line(ln.page, ln.y, ln.text))
    return merged


def _sort_key(path: str) -> list:
    return [int(p) if p.isdigit() else p for p in path.split("/")]
