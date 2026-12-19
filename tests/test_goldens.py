"""Golden data: generated from the hand-written keys and kept in sync."""

import subprocess
import sys

import pytest

from formpilot.evals.golden import load_goldens
from formpilot.evals.keys import cms_855i
from formpilot.schema import sample_profiles


@pytest.fixture(scope="module")
def goldens():
    return load_goldens("cms-855i")


def test_committed_goldens_are_up_to_date():
    r = subprocess.run(
        [sys.executable, "scripts/build_goldens.py", "--check"], capture_output=True, text=True
    )
    assert r.returncode == 0, r.stdout


def test_one_golden_per_profile_per_form():
    for form in ("cms-855i", "edge-case"):
        assert sorted(load_goldens(form)) == sorted(sample_profiles())


def test_every_field_is_covered_except_signatures(goldens, cms):
    names = {f.name for f in cms.fields} - cms_855i.SIGNATURE_FIELDS
    for g in goldens.values():
        assert set(g.fields) == names
        assert g.form_fingerprint == cms.fingerprint


def test_yes_no_pairs_never_both_ticked(goldens, cms):
    for g in goldens.values():
        for pair in cms.exclusive_sets:
            ticked = [n for n in pair.members.values() if g.fields.get(n) is True]
            assert len(ticked) <= 1, (g.profile_id, pair.members)


def test_simple(goldens):
    f = goldens["simple"].fields
    assert f["CheckBox1"] is True  # new enrollee
    assert (f["5-1"], f["5-2"], f["5-3"], f["5-4"]) == ("Avery", "Q", "Placeholder", "M.D.")
    assert f["5-11"] == "04/12/1980"
    assert f["7-17"] == "P"  # Family Medicine
    assert f["CheckBox6-2"] is True  # medical records go to the correspondence address
    assert f["CheckBox12-1"] is True  # sole proprietor paid under SSN
    assert f["CheckBox10-2"] is True  # no adverse actions
    assert f["CheckBox18-1"] is True  # self-managed
    assert f["CheckBox19-1"] is True  # no billing agency
    assert goldens["simple"].copies == {} and goldens["simple"].continuation == {}


def test_many_locations_overflow_to_section_copies(goldens):
    g = goldens["many-locations"]
    assert g.fields["12-6"] == "Testburg"
    assert [c["12-6"] for c in g.copies["4/B"]] == ["Mockton", "Fakeport", "Demoville", "Stubford"]
    assert g.copies["4/B"][3]["CheckBox13-8"] is True  # "other" facility
    assert g.copies["4/B"][3]["13-1"] == "Mobile clinic van"
    assert g.flat()["copy:4/B:5:12-6"] == "Stubford"


def test_multi_state(goldens):
    g = goldens["multi-state"]
    assert g.fields["5-18"] == "NV"
    assert [c["5-18"] for c in g.copies["2/B"]] == ["AZ", "UT", "CO"]
    assert g.fields["CheckBox11-1"] is True  # reassigns all benefits
    assert g.fields["12-3"] == ""  # so 4B is blank...
    assert g.fields["17-3"] == "Example Imaging Group - Main"  # ...and locations go in 4F
    assert g.fields["17-12"] == "Example Imaging Group - North"


def test_adverse_action(goldens):
    g = goldens["adverse-action"]
    assert g.fields["CheckBox10-1"] is True
    assert g.fields["10-7"] == "Synthetic example: payer exclusion"
    assert g.continuation["3/C#table1"] == [
        {
            "final_adverse_legal_action": "Synthetic example: reinstatement",
            "date": "07/04/2018",
            "action_taken_by": "Example Federal Agency",
        }
    ]
    assert g.fields["CheckBox18-7"] is True  # managing employee: yes
    assert g.fields["CheckBox20-2"] is True  # adverse action paperwork attached


def test_sparse_leaves_missing_data_blank(goldens):
    f = goldens["sparse"].fields
    assert f["CheckBox4"] is True  # revalidation
    assert f["CheckBox34"] is True  # nurse practitioner
    assert f["5-2"] == f["5-4"] == f["6-9"] == f["6-10"] == ""
    assert f["CheckBox5-8-2"] is True  # DEA not applicable
    assert not any(v == "P" for k, v in f.items() if k.startswith("7-"))
    assert f["CheckBox5-11"] is False and f["CheckBox5-12"] is False  # no answer, neither box


def test_edge_case_goldens():
    g = load_goldens("edge-case")
    assert g["simple"].fields["ssn"] == "900110001"
    assert (g["simple"].fields["dob_mm"], g["simple"].fields["dob_yyyy"]) == ("04", "1980")
    assert g["simple"].fields["practice_state"] == ""  # OR isn't one of the dropdown options
    assert g["many-locations"].fields["practice_state"] == "WA"
    assert len(g["many-locations"].fields["practice_name"]) <= 20
    assert g["many-locations"].fields["enrollment_type"] == "Group"
    assert g["multi-state"].copies["2"] == [{"lic_number_1": "SYN-CO-30004", "lic_state_1": "CO"}]


def test_corrections_win(goldens):
    g = goldens["simple"]
    g.corrections = {"5-1": "Avery-Corrected"}
    try:
        assert g.flat()["5-1"] == "Avery-Corrected"
    finally:
        g.corrections = {}
