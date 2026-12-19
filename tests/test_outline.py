"""Sections that span pages: a heading on one page governs fields on later pages."""


def test_top_level_sections(cms):
    level1 = [s.path for s in cms.sections if s.level == 1]
    assert level1 == [str(n) for n in range(1, 16)]


def test_page_ranges(cms):
    assert (cms.section("2").page_start, cms.section("2").page_end) == (6, 10)
    assert (cms.section("4").page_start, cms.section("4").page_end) == (12, 18)
    assert (cms.section("4/B").page_start, cms.section("4/B").page_end) == (13, 14)
    # A repeated "SECTION 2 (Continued)" banner must not stretch 2C onto page 7.
    assert cms.section("2/C").page_end == 6


def test_fields_get_section_context_across_pages(cms):
    # Page 14 has no "B." heading at the top, only "B. ... (Continued)".
    # The facility-type checkboxes there still belong to 4B.
    assert cms.field("CheckBox13-1").section_path == "4/B"
    assert cms.field("CheckBox13-1").is_continuation
    # The Yes/No at the top of page 8 belongs to 2F (Resident Information), not 2G.
    assert cms.field("CheckBox7-1").section_path == "2/F"
    assert cms.field("CheckBox7-1").is_continuation
    assert cms.field("7-1").section_path == "2/G"
    assert not cms.field("7-1").is_continuation


def test_level_three_headings(cms):
    assert cms.section("4/F/a").title == "Primary Practice Location"
    assert cms.field("17-3").section_path == "4/F/a"
    assert cms.field("17-12").section_path == "4/F/b"


def test_every_field_has_a_section(cms):
    assert all(f.section_path for f in cms.fields)


def test_copyable_sections(cms):
    assert {s.path for s in cms.sections if s.copyable} == {"4/B", "4/F", "6"}
    assert "copy and complete this section" in cms.section("4/B").copy_instruction
