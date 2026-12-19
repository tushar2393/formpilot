"""Repeat groups and exclusive checkbox sets on CMS-855I."""


def _group(form, gid):
    return next(g for g in form.repeat_groups if g.group_id == gid)


def test_table_groups(cms):
    ids = {g.group_id: (g.kind, g.slot_count, len(g.roles)) for g in cms.repeat_groups}
    assert ids == {
        "3/C#table1": ("table_row", 3, 3),
        "4/A#table1": ("table_row", 3, 3),
        "4/E#table1": ("table_row", 12, 4),
        "4/E#table2": ("table_row", 4, 4),
        "6/B#table1": ("table_row", 3, 3),
        "4/F#blocks(a,b)": ("block", 2, 12),
    }


def test_table_roles_and_slots(cms):
    g = _group(cms, "3/C#table1")
    assert g.roles == ["final_adverse_legal_action", "date", "action_taken_by"]
    assert g.slots[0] == ["10-1", "10-2", "10-3"]
    f = cms.field("10-5")
    assert (f.group_id, f.slot_index, f.template_role) == ("3/C#table1", 2, "date")


def test_block_group_slots_line_up(cms):
    g = _group(cms, "4/F#blocks(a,b)")
    primary, secondary = g.slots
    for a, b in zip(primary, secondary, strict=True):
        assert cms.field(a).template_role == cms.field(b).template_role


def test_specialty_grid_is_not_a_table(cms):
    # 70+ one-character P/S boxes in a grid look like table rows but aren't.
    assert all(not g.section_path.startswith("2/G") for g in cms.repeat_groups)


def test_name_and_other_name_are_not_a_table(cms):
    # Rows 5-1..5-4 and 5-5..5-8 have the same layout but both have printed labels.
    assert cms.field("5-5").group_id is None


def test_yes_no_pairs(cms):
    pairs = [e for e in cms.exclusive_sets if e.kind == "yes_no"]
    assert len(pairs) == 23
    first = next(e for e in pairs if e.members["Yes"] == "CheckBox7-1")
    assert first.members["No"] == "CheckBox7-2"
    assert "practice locations" in first.question
    assert cms.field("CheckBox7-2").exclusive_with == ["CheckBox7-1"]


def test_action_option_sets(cms):
    opts = [e for e in cms.exclusive_sets if e.kind == "options"]
    assert len(opts) == 9
    assert any(set(e.members) == {"Change", "Add", "Remove"} for e in opts)
