"""Generate forms/edge-case-test-form.pdf, a small synthetic form.

CMS-855I has no radio buttons, dropdowns, comb fields or split dates, so this
form exists to exercise those paths. It also has a section whose table
continues onto the next page, a Yes/No pair and a conditional table.

Run:  python scripts/make_edge_case_form.py
The output is committed; the generator is deterministic.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pymupdf

OUT = Path(__file__).resolve().parent.parent / "forms" / "edge-case-test-form.pdf"
W, H = 612, 792  # US Letter
BOLD, REG = "hebo", "helv"


def main(out: Path = OUT) -> Path:
    doc = pymupdf.open()
    doc.set_metadata(
        {
            "title": "FormPilot Edge-Case Test Form (synthetic, not a real form)",
            "creationDate": "D:20260101000000Z",
            "modDate": "D:20260101000000Z",
        }
    )

    # ---------------------------------------------------------------- page 1
    p = doc.new_page(width=W, height=H)
    text(p, 40, 40, "FormPilot Edge-Case Test Form", 15, BOLD)
    text(p, 40, 58, "Synthetic test form for software testing. Not a government form.", 9)

    text(p, 40, 90, "SECTION 1: PROVIDER IDENTITY", 13, BOLD)
    text(p, 40, 112, "A. NAME AND DATE OF BIRTH", 11, BOLD)
    label(p, 40, 130, "First Name")
    field_text(p, "id_first", (40, 133, 250, 151), "Section 1A. First Name")
    label(p, 270, 130, "Last Name")
    field_text(p, "id_last", (270, 133, 480, 151), "Section 1A. Last Name")

    text(p, 40, 160, "Date of Birth", 8)
    label(p, 40, 170, "Month")
    label(p, 80, 170, "Day")
    label(p, 120, 170, "Year")
    field_text(
        p, "dob_mm", (40, 173, 70, 191), "Date of Birth month, 2 digits", max_len=2, comb=True
    )
    field_text(
        p, "dob_dd", (80, 173, 110, 191), "Date of Birth day, 2 digits", max_len=2, comb=True
    )
    field_text(
        p, "dob_yyyy", (120, 173, 180, 191), "Date of Birth year, 4 digits", max_len=4, comb=True
    )

    label(p, 270, 170, "Social Security Number (one digit per box)")
    field_text(
        p, "ssn", (270, 173, 450, 191), "Social Security Number, 9 digits", max_len=9, comb=True
    )

    text(p, 40, 214, "B. CONTACT AND PRACTICE", 11, BOLD)
    label(p, 40, 232, "Telephone Number")
    field_text(p, "phone_area", (40, 235, 80, 253), "Telephone area code", max_len=3)
    field_text(p, "phone_prefix", (90, 235, 130, 253), "Telephone prefix", max_len=3)
    field_text(p, "phone_line", (140, 235, 190, 253), "Telephone line number", max_len=4)

    label(p, 270, 232, "Practice State")
    field_combo(
        p, "practice_state", (270, 235, 360, 253), "Practice State", ["CA", "NY", "TX", "WA"]
    )

    label(p, 40, 272, "Practice Name (max 20 characters)")
    field_text(
        p, "practice_name", (40, 275, 250, 293), "Practice Name, maximum 20 characters", max_len=20
    )

    label(p, 270, 272, "Enrollment Type")
    field_radio(p, "enrollment_type", [("Individual", (270, 278)), ("Group", (360, 278))])

    label(p, 40, 312, "Billing address same as practice address?")
    field_check(
        p, "billing_same", (260, 303, 272, 315), "Billing address same as practice address", "Yes"
    )
    text(p, 276, 313, "Same as above", 9)

    text(p, 40, 700, "SECTION 2: LICENSES", 13, BOLD)
    text(
        p,
        40,
        718,
        "List every active license. If you hold more than three, copy and complete this section.",
        9,
    )

    # ---------------------------------------------------------------- page 2
    p = doc.new_page(width=W, height=H)
    text(p, 40, 40, "SECTION 2: LICENSES (Continued)", 13, BOLD)
    for x, head in ((40, "LICENSE NUMBER"), (220, "STATE"), (320, "EXPIRATION DATE")):
        label(p, x, 70, head)
    for i in range(3):
        y = 73 + i * 20
        field_text(p, f"lic_number_{i + 1}", (40, y, 210, y + 18), f"LICENSE NUMBER_Row_{i + 1}")
        field_text(p, f"lic_state_{i + 1}", (220, y, 310, y + 18), f"STATE_Row_{i + 1}")
        field_text(p, f"lic_exp_{i + 1}", (320, y, 460, y + 18), f"EXPIRATION DATE_Row_{i + 1}")

    text(p, 40, 180, "SECTION 3: FINAL ADVERSE ACTIONS", 13, BOLD)
    text(p, 40, 202, "Have you ever had a final adverse legal action?", 10)
    field_check(
        p,
        "adverse_yes",
        (380, 193, 392, 205),
        "Have you ever had a final adverse legal action? Yes",
        "Yes",
    )
    text(p, 395, 203, "Yes", 10)
    field_check(p, "adverse_no", (430, 193, 442, 205), "No", "Yes")
    text(p, 445, 203, "No", 10)
    text(p, 40, 224, "If yes, report each action below.", 10)
    for x, head in ((40, "ACTION"), (300, "DATE")):
        label(p, x, 242, head)
    for i in range(2):
        y = 245 + i * 20
        field_text(p, f"adv_action_{i + 1}", (40, y, 290, y + 18), f"ACTION_Row_{i + 1}")
        field_text(p, f"adv_date_{i + 1}", (300, y, 420, y + 18), f"DATE_Row_{i + 1}")

    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out, garbage=4, deflate=True, no_new_id=True)
    return out


def text(page, x, y, s, size=9, font=REG):
    page.insert_text((x, y), s, fontsize=size, fontname=font)


def label(page, x, y, s):
    text(page, x, y, s, 8)


def _widget(name, rect, tooltip, ftype):
    w = pymupdf.Widget()
    w.field_name, w.field_label, w.field_type = name, tooltip, ftype
    w.rect = pymupdf.Rect(rect)
    w.border_width, w.border_color = 0.5, (0, 0, 0)
    w.text_fontsize = 0
    return w


def field_text(page, name, rect, tooltip, max_len=0, comb=False):
    w = _widget(name, rect, tooltip, pymupdf.PDF_WIDGET_TYPE_TEXT)
    if max_len:
        w.text_maxlen = max_len
    if comb:
        w.field_flags |= pymupdf.PDF_TX_FIELD_IS_COMB
    page.add_widget(w)


def field_combo(page, name, rect, tooltip, options):
    w = _widget(name, rect, tooltip, pymupdf.PDF_WIDGET_TYPE_COMBOBOX)
    w.choice_values = options
    page.add_widget(w)


def field_check(page, name, rect, tooltip, on_state):
    w = _widget(name, rect, tooltip, pymupdf.PDF_WIDGET_TYPE_CHECKBOX)
    w.field_value = False
    page.add_widget(w)


def field_radio(page, name, options):
    """A real radio group. PyMuPDF names every button's "on" appearance after
    its initial value, so rename each one to its option (Individual, Group)
    and start the group unselected."""
    doc = page.parent
    for caption, (x, y) in options:
        w = _widget(
            name, (x, y, x + 12, y + 12), "Enrollment Type", pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON
        )
        w.field_value = False
        annot = page.add_widget(w)
        normal = doc.xref_get_key(annot.xref, "AP/N")[1]  # "<</Off 54 0 R/False 55 0 R>>"
        refs = dict((k, v) for k, v in _pairs(normal.strip("<>").replace("/", " /").split()))
        doc.xref_set_key(annot.xref, "AP/N", f"<</Off {refs['/Off']} /{caption} {refs['/False']}>>")
        doc.xref_set_key(annot.xref, "AS", "/Off")
        text(page, x + 16, y + 10, caption, 9)


def _pairs(tokens):
    """["/Off", "54", "0", "R", "/False", "55", "0", "R"] -> ("/Off", "54 0 R"), ..."""
    for i in range(0, len(tokens), 4):
        yield tokens[i], " ".join(tokens[i + 1 : i + 4])


if __name__ == "__main__":
    path = main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
    print(f"Wrote {path}")
