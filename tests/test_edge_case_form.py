"""The synthetic form covers field kinds CMS-855I doesn't have."""

import subprocess
import sys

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


def test_generator_is_deterministic(tmp_path):
    out = tmp_path / "regen.pdf"
    subprocess.run([sys.executable, "scripts/make_edge_case_form.py", str(out)], check=True)
    assert out.read_bytes() == EDGE_CASE.read_bytes()
