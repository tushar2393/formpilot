"""Read every fillable widget from a PDF, with the printed text around it."""

from __future__ import annotations

import re

import pymupdf

from formpilot.extract.models import FieldType, FormField

COMB_FLAG = 1 << 24  # PDF text field flag: split into max_len equal boxes

_TYPE_MAP: dict[int, FieldType] = {
    pymupdf.PDF_WIDGET_TYPE_TEXT: "text",
    pymupdf.PDF_WIDGET_TYPE_CHECKBOX: "checkbox",
    pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: "radio",
    pymupdf.PDF_WIDGET_TYPE_COMBOBOX: "combobox",
    pymupdf.PDF_WIDGET_TYPE_LISTBOX: "listbox",
    pymupdf.PDF_WIDGET_TYPE_SIGNATURE: "signature",
    pymupdf.PDF_WIDGET_TYPE_BUTTON: "button",
}

# How far to look for printed labels, in PDF points.
_LEFT_REACH = 220
_ABOVE_REACH = 14
_RIGHT_REACH = 200
_LEADER_DOTS = re.compile(r"\.{3,}")


def extract_fields(doc: pymupdf.Document) -> list[FormField]:
    """Return one FormField per widget, in page then reading order.

    Radio buttons share one field name across several widgets; they are merged
    into a single FormField whose ``options`` are the export values.
    """
    fields: list[FormField] = []
    radios: dict[str, FormField] = {}

    for page in doc:
        widgets = list(page.widgets())
        words = _printed_words(page, [pymupdf.Rect(w.rect) for w in widgets])

        for w in widgets:
            ftype = _TYPE_MAP.get(w.field_type, "text")
            rect = pymupdf.Rect(w.rect)
            if ftype == "radio" and w.field_name in radios:
                radios[w.field_name].options.append(_on_state(w))
                continue

            f = FormField(
                name=w.field_name,
                type=ftype,
                page=page.number + 1,
                rect=tuple(round(v, 1) for v in rect),
                tooltip=" ".join((w.field_label or "").split()),
                nearby_text=_nearby_text(rect, ftype, words),
                max_len=w.text_maxlen or 0,
                is_comb=bool(ftype == "text" and (w.field_flags or 0) & COMB_FLAG),
            )
            if ftype in ("checkbox", "radio"):
                f.on_state = _on_state(w)
            if ftype == "radio":
                f.options = [f.on_state] if f.on_state else []
                f.on_state = None
                radios[f.name] = f
            if ftype in ("combobox", "listbox"):
                f.options = [_choice_label(c) for c in (w.choice_values or [])]
            fields.append(f)

    for f in fields:
        f.label_conflict = _labels_disagree(f)
    return sorted(fields, key=lambda f: (f.page, round(f.rect[1] / 4), f.rect[0]))


def _on_state(w: pymupdf.Widget) -> str | None:
    state = w.on_state()
    if not state or state is True:
        return "Yes" if state is True else None
    # PDF names escape spaces as #20.
    return re.sub(r"#([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), str(state))


def _choice_label(choice) -> str:
    # PyMuPDF gives either "value" or ("export", "display").
    return choice[1] if isinstance(choice, (list, tuple)) else str(choice)


def _printed_words(page: pymupdf.Page, widget_rects: list[pymupdf.Rect]) -> list[tuple]:
    """Words printed on the page, minus any text inside a widget's box.

    Labels often touch the top edge of their box, so a word only counts as
    "inside" if it overlaps the widget's interior.
    """
    interiors = [pymupdf.Rect(r.x0 + 3, r.y0 + 3, r.x1 - 3, r.y1 - 3) for r in widget_rects]
    return [
        w
        for w in page.get_text("words")
        if not any(pymupdf.Rect(w[:4]).intersects(r) for r in interiors)
    ]


def _nearby_text(rect: pymupdf.Rect, ftype: FieldType, words: list[tuple]) -> str:
    """Printed text a person would read as this widget's label.

    Checkboxes are labelled on the right ("[ ] Yes"); text boxes are labelled
    above ("First Name" over the box) or on the left ("State: [    ]").
    """
    cy = (rect.y0 + rect.y1) / 2
    same_line = [w for w in words if abs((w[1] + w[3]) / 2 - cy) <= max(4, rect.height / 2)]
    right = sorted(
        (w for w in same_line if rect.x1 - 4 <= w[0] <= rect.x1 + _RIGHT_REACH), key=lambda w: w[0]
    )
    left = sorted(
        (w for w in same_line if rect.x0 - _LEFT_REACH <= w[2] <= rect.x0 + 4), key=lambda w: w[0]
    )
    above = _label_above(rect, words)
    left_label = _contiguous(left, from_end=True)

    # Checkboxes and 1-character boxes are labelled on their right. A radio
    # button's right-hand text is its option, so the group label is looked for
    # above or to the left instead.
    tick_box = ftype == "checkbox" or (ftype == "text" and rect.width < 25)
    if tick_box:
        candidates = [_contiguous(right), left_label]
    else:
        candidates = [above, left_label, _contiguous(right)]
        if left_label.rstrip().endswith(":"):  # "Effective Date (mm/dd/yyyy): [      ]"
            candidates = [left_label, above, _contiguous(right)]
    for text in candidates:
        text = _LEADER_DOTS.sub(" ", text).strip(" .:")
        if text:
            return " ".join(text.split())
    return ""


def _label_above(rect: pymupdf.Rect, words: list[tuple]) -> str:
    """The label printed over a box: lines that start inside the box's left
    edge, stacked directly above it. Prose paragraphs usually start further
    left, so they are not picked up."""
    cands = [
        w
        for w in words
        if rect.y0 - 2 * _ABOVE_REACH <= w[3] <= rect.y0 + 4 and rect.x0 - 3 <= w[0] < rect.x1
    ]
    lines: dict[int, list[tuple]] = {}
    for w in cands:
        lines.setdefault(round(w[3]), []).append(w)
    if not lines:
        return ""
    ordered = [sorted(lines[y], key=lambda w: w[0]) for y in sorted(lines, reverse=True)]
    nearest = ordered[0]
    if rect.y0 + 4 - nearest[0][3] > _ABOVE_REACH:
        return ""
    # A label can run past the box's right edge ("Enrollment Type" over a small
    # radio button), so extend the line with the words that continue it.
    same_line = sorted(
        (w for w in words if abs(w[3] - nearest[0][3]) < 2 and w[0] >= nearest[0][0]),
        key=lambda w: w[0],
    )
    nearest = _run(same_line)
    picked = [nearest]
    # A label that wraps, like "Date you saw or will see your\n(mm/dd/yyyy)", has
    # a format hint as its last line. Only then is the line above part of it;
    # otherwise the line above is usually prose or another label.
    if _join(nearest).startswith("(") and len(ordered) > 1:
        if nearest[0][1] - ordered[1][0][3] < 3:
            picked.insert(0, ordered[1])
    return " ".join(_join(line) for line in picked)


def _join(words: list[tuple]) -> str:
    return " ".join(w[4] for w in words)


def _run(words: list[tuple], max_gap: float = 12) -> list[tuple]:
    """Leading words of a left-to-right sequence, up to the first wide gap."""
    run = words[:1]
    for w in words[1:]:
        if w[0] - run[-1][2] > max_gap:
            break
        run.append(w)
    return run


def _contiguous(words: list[tuple], from_end: bool = False, max_gap: float = 12) -> str:
    """Words that form one run, stopping at the first wide gap.

    ``from_end`` walks backwards so a left-side label is the run that ends
    nearest the widget, not some text far across the page.
    """
    if not words:
        return ""
    seq = list(reversed(words)) if from_end else list(words)
    run = [seq[0]]
    for w in seq[1:]:
        prev = run[-1]
        gap = (prev[0] - w[2]) if from_end else (w[0] - prev[2])
        if gap > max_gap:
            break
        run.append(w)
    if from_end:
        run.reverse()
    return _join(run)


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) > 1 or t.isdigit()}


def _labels_disagree(f: FormField) -> bool:
    """Flag fields where the tooltip and the printed label share no words.

    This catches copy-paste tooltip errors (two different boxes both called
    "Tax Identification Number of SNF"). It is a hint for the reviewer, not a
    verdict, so it only fires when both sides have something to compare.
    """
    if f.type not in ("text", "combobox", "listbox") or not f.tooltip or not f.nearby_text:
        return False
    printed = _tokens(f.nearby_text)
    if len(printed) < 1:
        return False
    tip = _tokens(f.tooltip)
    return not (printed & tip)
