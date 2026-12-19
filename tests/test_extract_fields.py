"""Field extraction on the real CMS-855I. Numbers here were checked by hand
against the PDF; if CMS ships a new version these tests should fail loudly."""

from collections import Counter

from formpilot.extract.models import strip_headings


def test_counts(cms):
    assert cms.page_count == 26
    assert len(cms.fields) == 513
    assert len({f.name for f in cms.fields}) == 513
    assert Counter(f.type for f in cms.fields) == {"text": 344, "checkbox": 167, "signature": 2}


def test_pages_with_fields(cms):
    pages = {f.page for f in cms.fields}
    assert pages == set(range(5, 23)) | {25}


def test_every_field_has_a_tooltip(cms):
    assert all(f.tooltip for f in cms.fields)


def test_printed_labels(cms):
    assert cms.field("5-1").nearby_text == "First Name"
    assert cms.field("5-10").nearby_text == "Social Security Number (SSN)"
    assert cms.field("6-1").nearby_text == "Effective Date (mm/dd/yyyy)"  # label on the left
    assert cms.field("7-25").nearby_text == "Hematology"  # 1-character P/S box, label on the right
    assert cms.field("CheckBox7-1").nearby_text == "Yes"
    assert cms.field("CheckBox7-2").nearby_text == "No"


def test_checkbox_export_values(cms):
    assert cms.field("CheckBox7-1").on_state == "Yes"
    # PDF names escape spaces as #20; we decode them.
    assert cms.field("CheckBox5-1").on_state == "Former or Maiden Name"


def test_known_tooltip_errors_are_flagged(cms):
    flagged = {f.name for f in cms.fields if f.label_conflict}
    # 9-4 is printed "City/Town" but its tooltip says "Tax Identification Number of SNF";
    # 6-25 is printed "ZIP Code + 4" but its tooltip says "State".
    assert {"9-4", "6-25"} <= flagged
    assert len(flagged) <= 5  # a hint for reviewers, not noise


def test_strip_headings():
    tip = "SECTION 2: PERSONAL IDENTIFYING INFORMATION. A. INDIVIDUAL INFORMATION. First Name"
    assert strip_headings(tip) == "First Name"
    assert strip_headings("Date of Birth. 2 digit month") == "Date of Birth. 2 digit month"
