import copy

import pytest

from formpilot.schema import InvalidProfile, provider_schema, sample_profiles, validate_profile
from formpilot.schema.paths import PathError, array_prefix, get, parse, schema_paths


@pytest.fixture(scope="module")
def profiles():
    return sample_profiles()


def test_five_sample_profiles(profiles):
    assert sorted(profiles) == [
        "adverse-action",
        "many-locations",
        "multi-state",
        "simple",
        "sparse",
    ]


def test_profiles_are_marked_and_obviously_synthetic(profiles):
    for p in profiles.values():
        assert p["synthetic"] is True
        assert p["identity"]["ssn"].startswith("9")  # SSA never issues 9xx
        assert p["identity"]["npi"].startswith("99")


def test_profiles_cover_the_edge_cases(profiles):
    assert len(profiles["many-locations"]["practice_locations"]) == 5
    assert len({lic["state"] for lic in profiles["multi-state"]["licenses"]}) == 4
    assert profiles["adverse-action"]["adverse_history"]["has_any"] is True
    assert len(profiles["adverse-action"]["adverse_history"]["items"]) > 3  # more than the 3 rows
    assert "middle" not in profiles["sparse"]["identity"]["name"]


def test_schema_rejects_bad_profiles(profiles):
    bad = copy.deepcopy(profiles["simple"])
    bad["identity"]["ssn"] = "123456789"
    bad["synthetic"] = False
    with pytest.raises(InvalidProfile) as e:
        validate_profile(bad)
    assert "identity.ssn" in str(e.value) and "synthetic" in str(e.value)


def test_adverse_history_must_be_consistent(profiles):
    bad = copy.deepcopy(profiles["simple"])
    bad["adverse_history"] = {"has_any": True, "items": []}
    with pytest.raises(InvalidProfile, match="has_any"):
        validate_profile(bad)


def test_paths(profiles):
    p = profiles["many-locations"]
    assert get(p, "identity.name.first") == "Morgan"
    assert get(p, "practice_locations[2].address.city") == "Fakeport"
    assert get(p, "practice_locations[i].name", slot=4) == "Testcase Health Stubford"
    assert get(p, "practice_locations[9].name") is None
    assert get(p, "identity.name.middle.nope") is None
    assert get(profiles["sparse"], "identity.name.middle") is None


def test_path_parsing():
    assert parse("a.b[2].c[i]") == ["a", "b", 2, "c", "i"]
    assert array_prefix("licenses[i].state") == "licenses"
    for bad in ("a..b", "a[x]", "a.b]", "1a"):
        with pytest.raises(PathError):
            parse(bad)
    with pytest.raises(PathError, match="needs a slot"):
        get({}, "a[i]")


def test_schema_paths_cover_profiles():
    paths = schema_paths(provider_schema())
    assert "identity.name.first" in paths
    assert "practice_locations[i].address.city" in paths
    assert "managing_employees[i].adverse_history.items[i].date" in paths
