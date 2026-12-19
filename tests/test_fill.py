"""End to end: fill real PDFs and read them back with PyMuPDF."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest

from formpilot.cli import main
from formpilot.evals.golden import Golden, load_goldens
from formpilot.extract import inspect_pdf
from formpilot.fill import fill_pdf, golden_from_profile, read_values
from tests.conftest import CMS_855I, EDGE_CASE

ROOT = Path(__file__).resolve().parent.parent
PROFILES = sorted((ROOT / "profiles").glob("*.json"))


def _widgets(pdf: Path) -> dict[str, tuple[int, object]]:
    """Field name -> (type, value) of its first widget, read straight from the saved file."""
    out = {}
    with pymupdf.open(pdf) as doc:
        for page in doc:
            for w in page.widgets():
                out.setdefault(w.field_name, (w.field_type, w.field_value))
    return out


def test_edge_case_fill_populates_every_kind_of_field(tmp_path):
    out = tmp_path / "edge.pdf"
    assert (
        main(["fill", str(EDGE_CASE), "--profile", "profiles/simple.json", "--out", str(out)]) == 0
    )
    w = _widgets(out)
    assert w["id_first"][1] == "Avery" and w["id_last"][1] == "Placeholder"
    assert (w["dob_mm"][1], w["dob_dd"][1], w["dob_yyyy"][1]) == ("04", "12", "1980")  # comb boxes
    assert w["ssn"][1] == "900110001"
    assert w["practice_name"][1] == "Placeholder Family P"  # cut to its 20-character limit
    assert w["billing_same"][1] == "Yes"  # checkbox on
    assert w["enrollment_type"][1] == "Individual"  # radio group
    assert w["practice_state"][1] in ("", None)  # OR is not an option in the dropdown: left blank
    assert read_values(out)["enrollment_type"] == "Individual"


def test_dropdown_is_filled_when_value_is_an_option(tmp_path):
    out = tmp_path / "edge.pdf"
    report = fill_pdf(EDGE_CASE, {"practice_state": "TX"}, out)
    assert report.written == {"practice_state": "TX"}
    assert _widgets(out)["practice_state"][1] == "TX"


def test_bad_dropdown_value_is_reported_not_written(tmp_path):
    report = fill_pdf(EDGE_CASE, {"practice_state": "ZZ"}, tmp_path / "e.pdf")
    assert not report.written and "ZZ" in report.warnings[0]


def test_unknown_field_is_reported(tmp_path):
    assert fill_pdf(EDGE_CASE, {"nope": "x"}, tmp_path / "e.pdf").unknown == ["nope"]


def test_cms_855i_fill_populates_text_and_checkboxes(tmp_path):
    out = tmp_path / "cms.pdf"
    assert (
        main(["fill", str(CMS_855I), "--profile", "profiles/simple.json", "--out", str(out)]) == 0
    )
    w = _widgets(out)
    assert w["5-1"][1] == "Avery" and w["5-3"][1] == "Placeholder"
    assert w["5-10"][1] == "900-11-0001" and w["5-11"][1] == "04/12/1980"
    assert w["CheckBox1"][1] == "On"
    # An on-state with an escaped space ("Active License") must switch on too.
    assert w["CheckBox5-4"][1] == "Active License"
    assert w["CheckBox2"][1] in ("Off", "", None)


def test_fill_does_not_modify_the_blank_form(tmp_path):
    before = EDGE_CASE.read_bytes()
    fill_pdf(EDGE_CASE, {"id_first": "X"}, tmp_path / "e.pdf")
    assert EDGE_CASE.read_bytes() == before


def test_fill_is_deterministic_in_content(tmp_path):
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    golden = golden_from_profile(PROFILES[0], inspect_pdf(EDGE_CASE), None)
    fill_pdf(EDGE_CASE, golden.fields, a)
    fill_pdf(EDGE_CASE, golden.fields, b)
    assert read_values(a) == read_values(b)


@pytest.mark.parametrize("profile", PROFILES, ids=lambda p: p.stem)
@pytest.mark.parametrize("form,pdf", [("edge-case", EDGE_CASE), ("cms-855i", CMS_855I)])
def test_every_profile_fills_and_reads_back_to_its_golden(tmp_path, form, pdf, profile):
    out = tmp_path / "filled.pdf"
    golden: Golden = load_goldens(form)[profile.stem]
    report = fill_pdf(pdf, dict(golden.fields), out)
    assert not report.unknown and not report.warnings
    back = read_values(out)
    for name, expected in golden.fields.items():
        if expected in ("", False):
            assert back[name] in ("", False), name
        else:
            assert back[name] == expected, name


def test_values_file_can_drive_a_fill(tmp_path):
    values = tmp_path / "v.json"
    values.write_text(json.dumps({"id_first": "Zed", "billing_same": True}))
    out = tmp_path / "o.pdf"
    assert main(["fill", str(EDGE_CASE), "--values", str(values), "--out", str(out)]) == 0
    assert read_values(out)["id_first"] == "Zed" and read_values(out)["billing_same"] is True


def test_fill_rejects_unknown_form_without_values(tmp_path, capsys):
    blank = tmp_path / "other.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    w = pymupdf.Widget()
    w.field_name, w.field_type, w.rect = (
        "x",
        pymupdf.PDF_WIDGET_TYPE_TEXT,
        pymupdf.Rect(10, 10, 90, 30),
    )
    page.add_widget(w)
    doc.save(blank)
    rc = main(
        ["fill", str(blank), "--profile", "profiles/simple.json", "--out", str(tmp_path / "o.pdf")]
    )
    assert rc == 2 and "no field key matches" in capsys.readouterr().err


@pytest.mark.parametrize(
    "target,message",
    [
        ("missing.pdf", "no such file"),
        ("profiles/simple.json", "not a readable PDF"),
        ("profiles", "directory"),
    ],
)
def test_inspect_fails_gracefully(capsys, target, message):
    assert main(["inspect", str(ROOT / target)]) == 2
    err = capsys.readouterr().err
    assert message in err and "Traceback" not in err


def test_fill_fails_gracefully_on_missing_profile(tmp_path, capsys):
    rc = main(
        [
            "fill",
            str(EDGE_CASE),
            "--profile",
            str(tmp_path / "no.json"),
            "--out",
            str(tmp_path / "o.pdf"),
        ]
    )
    assert rc == 2 and "cannot read" in capsys.readouterr().err
