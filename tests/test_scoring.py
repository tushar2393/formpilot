import pytest

from formpilot.evals.golden import load_goldens
from formpilot.evals.scoring import GATE, score, values_match


@pytest.fixture(scope="module")
def golden():
    return load_goldens("cms-855i")["many-locations"]


def test_perfect_fill_scores_100(golden, cms):
    r = score(golden, golden.flat(), cms)
    assert r.accuracy == 1.0 and r.passes_gate() and r.mismatches() == []


def test_empty_fill_scores_zero_not_eighty(golden, cms):
    r = score(golden, {}, cms)
    assert r.accuracy == 0.0
    assert r.accuracy_all_fields > 0.7  # why blanks aren't counted in the headline number
    assert not r.passes_gate()


def test_mismatches_and_breakdowns(golden, cms):
    actual = golden.flat()
    actual["5-10"] = "900-22-0099"  # wrong SSN
    actual["copy:4/B:3:12-6"] = "Nowhere"  # wrong city on a copied page
    actual["12-6"] = "  testburg. "  # same text after normalising
    actual["9-1"] = "Stray value"  # filled but expected blank
    r = score(golden, actual, cms)
    assert {m.key for m in r.mismatches()} == {"5-10", "copy:4/B:3:12-6", "9-1"}
    assert r.breakdown("repeat")["repeat group"][0:2] == (44, 45)
    sections = r.breakdown("section")
    assert sections["2"][1] - sections["2"][0] == 2  # SSN and the stray SNF field
    assert set(r.breakdown("type")) == {"checkbox", "text"}
    assert "cross-page" in r.breakdown("cross_page")


def test_gate_threshold(golden, cms):
    actual = golden.flat()
    scored = [k for k, v in actual.items() if v not in ("", False)]
    for k in scored[: int(len(scored) * 0.06) + 1]:  # break just over 5%
        actual[k] = "wrong" if isinstance(actual[k], str) else False
    r = score(golden, actual, cms)
    assert r.accuracy < GATE and not r.passes_gate()


@pytest.mark.parametrize(
    ("expected", "actual", "kind", "match"),
    [
        ("04/12/1980", "04/12/1980", "exact", True),
        ("04/12/1980", "4/12/1980", "exact", False),
        ("900-11-0001", "900110001", "id", True),
        ("SYN-MD-10001", "syn md 10001", "id", True),
        ("Example State University", "example state  university.", "text", True),
        ("Testburg", "Testberg", "text", False),
        (True, True, "exact", True),
        (False, None, "exact", True),
        ("", None, "text", True),
        ("", "x", "text", False),
    ],
)
def test_values_match(expected, actual, kind, match):
    assert values_match(expected, actual, kind) is match


def test_continuation_rows_are_scored(cms):
    g = load_goldens("cms-855i")["adverse-action"]
    actual = g.flat()
    actual["cont:3/C#table1:1:date"] = "07/05/2018"
    r = score(g, actual, cms)
    [m] = r.mismatches()
    assert m.kind == "exact" and m.is_repeat
