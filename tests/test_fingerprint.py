"""The fingerprint tracks field structure, not file bytes."""

import pymupdf

from formpilot.extract import inspect_pdf
from formpilot.extract.fingerprint import field_hash
from tests.conftest import CMS_855I


def test_stable_across_resave(cms, tmp_path):
    out = tmp_path / "resaved.pdf"
    with pymupdf.open(CMS_855I) as doc:
        doc.set_metadata({**doc.metadata, "title": "Something else"})
        doc.save(out, garbage=4, deflate=True)
    assert out.read_bytes() != CMS_855I.read_bytes()
    assert inspect_pdf(out).fingerprint == cms.fingerprint


def test_changes_when_a_field_is_renamed(cms, tmp_path):
    out = tmp_path / "renamed.pdf"
    with pymupdf.open(CMS_855I) as doc:
        page = doc[5]  # keep the page alive while editing its widget
        w = next(w for w in page.widgets() if w.field_name == "5-1")
        w.field_name = "5-1-renamed"
        w.update()
        doc.save(out)
    changed = inspect_pdf(out)
    assert changed.fingerprint != cms.fingerprint
    assert {f.name for f in changed.fields} ^ {f.name for f in cms.fields} == {"5-1", "5-1-renamed"}


def test_changes_when_a_tooltip_is_corrected(cms, tmp_path):
    out = tmp_path / "relabelled.pdf"
    with pymupdf.open(CMS_855I) as doc:
        page = doc[9]
        w = next(w for w in page.widgets() if w.field_name == "9-4")
        w.field_label = "City/Town"
        w.update()
        doc.save(out)
    changed = inspect_pdf(out)
    assert changed.fingerprint != cms.fingerprint
    assert field_hash(changed.field("9-4")) != field_hash(cms.field("9-4"))
    assert field_hash(changed.field("9-5")) == field_hash(cms.field("9-5"))


def test_bytes_input_matches_path_input(cms):
    assert inspect_pdf(CMS_855I.read_bytes()).fingerprint == cms.fingerprint
