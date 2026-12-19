"""Every transform: normal input, blank input, and its edge cases."""

import pytest

from formpilot.transforms import CATALOG, Blank, TransformError, apply_transform, catalog_for_prompt


def t(name, value, **params):
    return apply_transform(name, value, params or None)


def v(name, value, **params):
    return t(name, value, **params).value


# ----------------------------------------------------------------- registry


def test_catalog_is_closed_and_documented():
    assert set(CATALOG) == {
        "as_is", "upper", "initial", "date_format", "digits", "split", "concat", "map_value",
        "state_code", "phone_format", "zip_plus4", "truncate", "specialty_marker",
        "checkbox_equals", "checkbox_in", "checkbox_present", "checkbox_absent",
    }  # fmt: skip
    for entry in catalog_for_prompt():
        assert entry["description"] and entry["example"]
        assert entry["output"] in ("text", "checkbox")


def test_unknown_transform_is_an_error():
    with pytest.raises(TransformError, match="unknown transform 'eval'"):
        apply_transform("eval", "x", {})


def test_bad_params_are_an_error():
    with pytest.raises(TransformError, match="invalid params"):
        apply_transform("date_format", "2020-01-01", {"fmt": "MM"})
    with pytest.raises(TransformError, match="invalid params"):
        apply_transform("truncate", "abc", {"max_len": 0})


def test_none_transform_means_as_is():
    assert apply_transform(None, "Avery").value == "Avery"


@pytest.mark.parametrize("name", [n for n, s in CATALOG.items() if s.output == "text"])
def test_text_transforms_leave_missing_values_blank(name):
    params = {
        "date_format": {"format": "MM"},
        "split": {"separator": "-", "part": 0},
        "map_value": {"map": {"a": "b"}},
        "truncate": {"max_len": 3},
        "specialty_marker": {"specialty": "X"},
    }.get(name)
    for missing in (None, "", []):
        assert apply_transform(name, missing, params).value is Blank


@pytest.mark.parametrize("name", [n for n, s in CATALOG.items() if s.output == "checkbox"])
def test_checkbox_transforms_return_bools(name):
    params = {"checkbox_equals": {"equals": "x"}, "checkbox_in": {"values": ["x"]}}.get(name)
    for value in (None, "x", "y", [], [1], True, False):
        assert isinstance(apply_transform(name, value, params).value, bool)


# ----------------------------------------------------------------- text


def test_as_is():
    assert v("as_is", "  Avery ") == "Avery"
    assert v("as_is", 2006) == "2006"
    assert v("as_is", True) == "Yes"


def test_upper_and_initial():
    assert v("upper", "Sampleville") == "SAMPLEVILLE"
    assert v("initial", "quinn") == "Q"


@pytest.mark.parametrize(
    ("fmt", "expected"),
    [
        ("MM/DD/YYYY", "04/12/1980"),
        ("MM", "04"),
        ("DD", "12"),
        ("YYYY", "1980"),
        ("MMDDYY", "041280"),
    ],
)
def test_date_format(fmt, expected):
    assert v("date_format", "1980-04-12", format=fmt) == expected


def test_date_format_year_from_integer():
    assert v("date_format", 2006, format="YYYY") == "2006"


def test_date_format_warns_on_bad_date():
    r = t("date_format", "April 1980", format="MM/DD/YYYY")
    assert r.value is Blank and "not an ISO date" in r.warnings[0]


def test_digits():
    assert v("digits", "900-11-0001") == "900110001"
    assert v("digits", "no digits") is Blank


def test_split_on_separator():
    assert v("split", "555-010-0001", separator="-", part=1) == "010"
    assert t("split", "555-010", separator="-", part=2).warnings == ["'555-010' has no part 2"]


def test_split_by_widths():
    for part, expected in enumerate(["900", "11", "0001"]):
        assert v("split", "900-11-0001", widths=[3, 2, 4], part=part) == expected
    r = t("split", "12345", widths=[3, 3], part=0)
    assert r.value is Blank and "widths add up to 6" in r.warnings[0]


def test_split_needs_exactly_one_mode():
    with pytest.raises(TransformError):
        t("split", "a-b", part=0)
    with pytest.raises(TransformError):
        t("split", "a-b", separator="-", widths=[1], part=0)


def test_concat():
    assert v("concat", ["Suite 1", None, "", "Floor 2"], separator=", ") == "Suite 1, Floor 2"
    assert v("concat", ["Avery", "Placeholder"]) == "Avery Placeholder"
    assert v("concat", [None, ""]) is Blank


def test_map_value():
    m = {"w2": "W-2", "true": "Y", "false": "N"}
    assert v("map_value", "w2", map=m) == "W-2"
    assert v("map_value", True, map=m) == "Y"
    assert v("map_value", False, map=m) == "N"
    assert v("map_value", "other", map=m) is Blank
    assert v("map_value", "other", map=m, default="?") == "?"


def test_state_code():
    assert v("state_code", "or") == "OR"
    assert v("state_code", "New Mexico") == "NM"
    assert v("state_code", "Puerto Rico") == "PR"
    r = t("state_code", "Atlantis")
    assert r.value == "Atlantis" and "not a US state" in r.warnings[0]


def test_phone_format():
    assert v("phone_format", "555-010-0001") == "555-010-0001"
    assert v("phone_format", "15550100001", style="parens") == "(555) 010-0001"
    assert v("phone_format", "(555) 010-0001", style="digits") == "5550100001"
    assert t("phone_format", "555-0100").warnings


def test_zip_plus4():
    assert v("zip_plus4", "970000001") == "97000-0001"
    assert v("zip_plus4", "97000-0001") == "97000-0001"
    assert v("zip_plus4", "05000") == "05000"
    assert t("zip_plus4", "1234").warnings


def test_truncate():
    assert t("truncate", "short", max_len=10).warnings == []
    r = t("truncate", "Placeholder Family Practice", max_len=12)
    assert r.value == "Placeholder" and r.warnings == ["truncated 27 characters to 12"]


def test_specialty_marker():
    s = {"primary": "Cardiovascular Disease (Cardiology)", "secondary": ["Internal Medicine"]}
    assert v("specialty_marker", s, specialty="Cardiovascular Disease (Cardiology)") == "P"
    assert v("specialty_marker", s, specialty="internal medicine") == "S"
    assert v("specialty_marker", s, specialty="Urology") is Blank


# ----------------------------------------------------------------- checkboxes


def test_checkbox_equals_for_yes_no_pairs():
    assert v("checkbox_equals", True, equals=True) is True
    assert v("checkbox_equals", True, equals=False) is False
    assert v("checkbox_equals", False, equals=False) is True
    # Unknown answers tick neither box.
    assert v("checkbox_equals", None, equals=False) is False
    assert v("checkbox_equals", "New_Enrollee", equals="new_enrollee") is True


def test_checkbox_in():
    assert v("checkbox_in", "proprietary", values=["proprietary", "non_profit"]) is True
    assert v("checkbox_in", "sole_proprietor_ssn", values=["proprietary"]) is False


def test_checkbox_present_and_absent():
    for value, present in [
        ([], False),
        ([{}], True),
        (None, False),
        ("", False),
        ("x", True),
        (True, True),
        (False, False),
    ]:
        assert v("checkbox_present", value) is present
        assert v("checkbox_absent", value) is (not present)


def test_transforms_are_pure():
    original = {"primary": "A", "secondary": ["B"]}
    copy = {"primary": "A", "secondary": ["B"]}
    apply_transform("specialty_marker", original, {"specialty": "B"})
    assert original == copy
