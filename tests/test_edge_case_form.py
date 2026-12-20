"""The synthetic form covers field kinds CMS-855I doesn't have."""

import subprocess
import sys

import pymupdf

from formpilot.extract import inspect_pdf
from tests.conftest import EDGE_CASE


def test_field_kinds(edge):
    assert edge.field("ssn").is_comb and edge.field("ssn").max_len == 9
    assert edge.field("dob_mm").is_comb and edge.field("dob_mm").max_len == 2
    assert edge.field("practice_name").max_len == 20
    assert edge.field("practice_state").type == "combobox"
    assert edge.field("practice_state").options == ["CA", "NY", "TX", "WA"]
    radio = edge.field("enrollment_type")
    assert radio.type == "radio" and radio.options == ["Individual", "Group"]
    assert radio.nearby_text == "Enrollment Type"


def test_section_continues_onto_next_page(edge):
    s = edge.section("2")
    assert (s.page_start, s.page_end) == (1, 2)
    assert s.copyable
    assert edge.field("lic_number_1").is_continuation


def test_groups_and_pairs(edge):
    assert {g.group_id: g.slot_count for g in edge.repeat_groups} == {"2#table1": 3, "3#table1": 2}
    assert [e.members for e in edge.exclusive_sets] == [{"Yes": "adverse_yes", "No": "adverse_no"}]


def test_no_label_conflicts(edge):
    assert not [f.name for f in edge.fields if f.label_conflict]


# Newer PyMuPDF stamps every widget with a random, variable-length /NM name and
# records its own version as Producer, so raw bytes differ between runs (the
# length change even shifts xref offsets) and between library versions.
# Determinism is therefore checked on content: everything a reader can see
# (page text, drawing streams, widgets, extracted structure) must be identical.


def _generate(path):
    subprocess.run([sys.executable, "scripts/make_edge_case_form.py", str(path)], check=True)
    return path


def _content(path):
    with pymupdf.open(path) as doc:
        pages = [
            (
                p.get_text(),
                p.read_contents(),
                [
                    (w.field_name, w.field_type, tuple(w.rect), w.field_flags, w.text_maxlen)
                    for w in p.widgets()
                ],
            )
            for p in doc
        ]
        return pages, doc.metadata["title"]


def test_generator_is_deterministic(tmp_path):
    a = _generate(tmp_path / "a.pdf")
    b = _generate(tmp_path / "b.pdf")
    assert _content(a) == _content(b)
    assert inspect_pdf(a).to_dict() == inspect_pdf(b).to_dict()


def test_generator_matches_committed_form(tmp_path):
    regen = _generate(tmp_path / "regen.pdf")
    assert _content(regen) == _content(EDGE_CASE)
    assert inspect_pdf(regen).fingerprint == inspect_pdf(EDGE_CASE).fingerprint
    assert inspect_pdf(regen).to_dict() == inspect_pdf(EDGE_CASE).to_dict()
