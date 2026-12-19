"""The canonical provider profile: JSON Schema, loading and validation."""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

import jsonschema

SCHEMA_PATH = Path(__file__).with_name("provider_profile.v1.json")
PROFILES_DIR = Path(__file__).resolve().parent.parent.parent / "profiles"


@cache
def provider_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text())


class InvalidProfile(ValueError):
    pass


def validate_profile(profile: dict) -> dict:
    """Raise InvalidProfile listing every schema violation; return the profile."""
    validator = jsonschema.Draft202012Validator(
        provider_schema(), format_checker=jsonschema.FormatChecker()
    )
    errors = sorted(validator.iter_errors(profile), key=lambda e: list(e.absolute_path))
    if errors:
        lines = [f"{'.'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}" for e in errors]
        raise InvalidProfile("Profile does not match the schema:\n" + "\n".join(lines))
    _check_consistency(profile)
    return profile


def _check_consistency(profile: dict) -> None:
    """Rules JSON Schema can't express neatly."""
    histories = [("adverse_history", profile.get("adverse_history"))]
    histories += [("practice.adverse_history", profile.get("practice", {}).get("adverse_history"))]
    histories += [
        (f"managing_employees[{i}].adverse_history", m.get("adverse_history"))
        for i, m in enumerate(profile.get("managing_employees", []))
    ]
    for where, h in histories:
        if h and h["has_any"] != bool(h["items"]):
            raise InvalidProfile(f"{where}: has_any must be true exactly when items is non-empty")


def load_profile(path: str | Path) -> dict:
    return validate_profile(json.loads(Path(path).read_text()))


def sample_profiles() -> dict[str, dict]:
    """The synthetic sample profiles shipped in ./profiles, keyed by profile_id."""
    out = {}
    for p in sorted(PROFILES_DIR.glob("*.json")):
        profile = load_profile(p)
        out[profile["profile_id"]] = profile
    return out
