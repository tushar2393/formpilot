"""Transform implementations and their catalogue.

Conventions:
  * Input ``value`` is whatever the profile path resolved to (string, number,
    bool, list, dict or None). Transforms that combine several sources get a list.
  * Output is a string for text, choice and radio fields, or a bool for checkboxes.
  * Missing input produces a blank ("" or False), never an error: sparse
    profiles are normal. Bad *parameters* are errors, because they mean the
    mapping itself is wrong.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import jsonschema

Value = str | bool


class TransformError(ValueError):
    """The mapping asked for an unknown transform or gave invalid parameters."""


class _BlankType:
    """Marker for "no value": renders as "" in text fields and False in checkboxes."""

    def __repr__(self) -> str:
        return "Blank"

    def __bool__(self) -> bool:
        return False


Blank = _BlankType()


@dataclass
class TransformResult:
    value: Value | _BlankType
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TransformSpec:
    name: str
    description: str
    params: dict  # JSON Schema for the params object
    fn: Callable[[Any, dict], TransformResult]
    output: str  # "text" or "checkbox"
    example: str


CATALOG: dict[str, TransformSpec] = {}


def transform(name: str, description: str, output: str, example: str, **params_schema):
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": params_schema.get("properties", {}),
        "required": params_schema.get("required", []),
    }

    def register(fn):
        CATALOG[name] = TransformSpec(name, description, schema, fn, output, example)
        return fn

    return register


def validate_params(name: str, params: dict | None) -> dict:
    if name not in CATALOG:
        raise TransformError(f"unknown transform {name!r}")
    params = params or {}
    try:
        jsonschema.validate(params, CATALOG[name].params)
    except jsonschema.ValidationError as e:
        raise TransformError(f"{name}: invalid params: {e.message}") from None
    return params


def apply_transform(name: str | None, value: Any, params: dict | None = None) -> TransformResult:
    """Apply transform ``name`` (``None`` means ``as_is``)."""
    name = name or "as_is"
    params = validate_params(name, params)
    return CATALOG[name].fn(value, params)


def catalog_for_prompt() -> list[dict]:
    """What Claude sees: names, descriptions, parameter schemas and an example."""
    return [
        {
            "name": s.name,
            "description": s.description,
            "output": s.output,
            "params": s.params,
            "example": s.example,
        }
        for s in CATALOG.values()
    ]


# --------------------------------------------------------------------------- helpers


def _missing(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _ok(value: Value | _BlankType, *warnings: str) -> TransformResult:
    return TransformResult(value, list(warnings))


def _parse_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


# --------------------------------------------------------------------------- text


@transform(
    "as_is",
    "Use the value unchanged, as text. Booleans become Yes/No. The default when no transform is given.",
    "text",
    '"Avery" -> "Avery"',
)
def as_is(value, params):
    return _ok(Blank if _missing(value) else _text(value))


@transform(
    "upper",
    "Upper-case the text.",
    "text",
    '"sampleville" -> "SAMPLEVILLE"',
)
def upper(value, params):
    return _ok(Blank if _missing(value) else _text(value).upper())


@transform(
    "initial",
    "First letter of the value, upper-cased, for 'Middle Initial' boxes.",
    "text",
    '"Quinn" -> "Q"',
)
def initial(value, params):
    if _missing(value):
        return _ok(Blank)
    return _ok(_text(value)[:1].upper())


_DATE_TOKENS = {"YYYY": "%Y", "YY": "%y", "MM": "%m", "DD": "%d"}


@transform(
    "date_format",
    "Format an ISO date (YYYY-MM-DD) with tokens YYYY, YY, MM, DD and any separators. "
    "Use one token per box when a date is split across boxes.",
    "text",
    '"1980-04-12", {"format": "MM/DD/YYYY"} -> "04/12/1980"; {"format": "YYYY"} -> "1980"',
    properties={"format": {"type": "string", "pattern": "(YYYY|YY|MM|DD)"}},
    required=["format"],
)
def date_format(value, params):
    if _missing(value):
        return _ok(Blank)
    if isinstance(value, int) and params["format"] == "YYYY":
        return _ok(f"{value:04d}")
    d = _parse_date(value)
    if d is None:
        return _ok(Blank, f"not an ISO date: {value!r}")
    out = re.sub(r"YYYY|YY|MM|DD", lambda m: d.strftime(_DATE_TOKENS[m.group(0)]), params["format"])
    return _ok(out)


@transform(
    "digits",
    "Keep only the digits, e.g. for comb boxes that take one digit each.",
    "text",
    '"900-11-0001" -> "900110001"',
)
def digits(value, params):
    if _missing(value):
        return _ok(Blank)
    return _ok(re.sub(r"\D", "", _text(value)) or Blank)


@transform(
    "split",
    "Take one part of a value. Either split on a separator and pick part N (0-based), "
    "or cut the digits into fixed widths and pick part N.",
    "text",
    '"555-010-0001", {"separator": "-", "part": 0} -> "555"; '
    '"900110001", {"widths": [3, 2, 4], "part": 2} -> "0001"',
    properties={
        "separator": {"type": "string", "minLength": 1},
        "widths": {"type": "array", "items": {"type": "integer", "minimum": 1}, "minItems": 1},
        "part": {"type": "integer", "minimum": 0},
    },
    required=["part"],
)
def split(value, params):
    if _missing(value):
        return _ok(Blank)
    if ("separator" in params) == ("widths" in params):
        raise TransformError("split: give exactly one of 'separator' or 'widths'")
    text, part = _text(value), params["part"]
    if "separator" in params:
        pieces = text.split(params["separator"])
    else:
        raw = re.sub(r"[\s\-./()]", "", text)
        pieces, pos = [], 0
        for w in params["widths"]:
            pieces.append(raw[pos : pos + w])
            pos += w
        if pos != len(raw):
            return _ok(Blank, f"{text!r} has {len(raw)} characters, widths add up to {pos}")
    if part >= len(pieces):
        return _ok(Blank, f"{text!r} has no part {part}")
    return _ok(pieces[part].strip() or Blank)


@transform(
    "concat",
    "Join several source values with a separator, skipping blanks. The entry's source must be a list of paths.",
    "text",
    '["Suite 1", "Floor 2"], {"separator": ", "} -> "Suite 1, Floor 2"',
    properties={"separator": {"type": "string"}},
)
def concat(value, params):
    items = value if isinstance(value, list) else [value]
    parts = [_text(v) for v in items if not _missing(v)]
    return _ok(params.get("separator", " ").join(parts) or Blank)


@transform(
    "map_value",
    "Look the value up in a table. Keys are compared as text (true/false for booleans). "
    "Values not in the table give 'default' (blank if omitted).",
    "text",
    '"w2", {"map": {"w2": "W-2", "contracted": "Contracted"}} -> "W-2"',
    properties={
        "map": {"type": "object", "additionalProperties": {"type": "string"}},
        "default": {"type": "string"},
    },
    required=["map"],
)
def map_value(value, params):
    if _missing(value):
        return _ok(params.get("default") or Blank)
    key = str(value).lower() if isinstance(value, bool) else _text(value)
    if key in params["map"]:
        return _ok(params["map"][key] or Blank)
    return _ok(params.get("default") or Blank)


_STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL",
    "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA",
    "washington": "WA", "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "puerto rico": "PR", "guam": "GU", "us virgin islands": "VI", "american samoa": "AS",
    "northern mariana islands": "MP",
}  # fmt: skip
_CODES = set(_STATES.values())


@transform(
    "state_code",
    "Two-letter state or territory code. Accepts a code or a full name; warns on anything else.",
    "text",
    '"Oregon" -> "OR"; "or" -> "OR"',
)
def state_code(value, params):
    if _missing(value):
        return _ok(Blank)
    text = _text(value)
    if text.upper() in _CODES:
        return _ok(text.upper())
    code = _STATES.get(text.lower())
    if code:
        return _ok(code)
    return _ok(text, f"{text!r} is not a US state or territory")


@transform(
    "phone_format",
    "Format a 10-digit US phone number: 'dashed' 555-010-0001, 'parens' (555) 010-0001, or 'digits'.",
    "text",
    '"5550100001", {"style": "parens"} -> "(555) 010-0001"',
    properties={"style": {"enum": ["dashed", "parens", "digits"]}},
)
def phone_format(value, params):
    if _missing(value):
        return _ok(Blank)
    d = re.sub(r"\D", "", _text(value))
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    if len(d) != 10:
        return _ok(_text(value), f"{value!r} is not a 10-digit phone number")
    style = params.get("style", "dashed")
    if style == "digits":
        return _ok(d)
    if style == "parens":
        return _ok(f"({d[:3]}) {d[3:6]}-{d[6:]}")
    return _ok(f"{d[:3]}-{d[3:6]}-{d[6:]}")


@transform(
    "zip_plus4",
    "Format a ZIP code as 12345 or 12345-6789.",
    "text",
    '"970000001" -> "97000-0001"',
)
def zip_plus4(value, params):
    if _missing(value):
        return _ok(Blank)
    d = re.sub(r"\D", "", _text(value))
    if len(d) == 5:
        return _ok(d)
    if len(d) == 9:
        return _ok(f"{d[:5]}-{d[5:]}")
    return _ok(_text(value), f"{value!r} is not a 5 or 9 digit ZIP code")


@transform(
    "truncate",
    "Cut text to at most max_len characters, with a warning when anything is cut. "
    "The fill engine also enforces a field's own character limit.",
    "text",
    '"Placeholder Family Practice", {"max_len": 11} -> "Placeholder" (+ warning)',
    properties={"max_len": {"type": "integer", "minimum": 1}},
    required=["max_len"],
)
def truncate(value, params):
    if _missing(value):
        return _ok(Blank)
    text, n = _text(value), params["max_len"]
    if len(text) <= n:
        return _ok(text)
    return _ok(text[:n].rstrip(), f"truncated {len(text)} characters to {n}")


@transform(
    "specialty_marker",
    "For a specialty grid where you write P (primary) or S (secondary) next to a specialty. "
    "The source is an object {primary, secondary[]}; gives 'P', 'S' or blank for the named specialty.",
    "text",
    '{"primary": "Family Medicine", "secondary": []}, {"specialty": "Family Medicine"} -> "P"',
    properties={"specialty": {"type": "string", "minLength": 1}},
    required=["specialty"],
)
def specialty_marker(value, params):
    if not isinstance(value, dict):
        return _ok(Blank)
    want = _norm(params["specialty"])
    if _norm(value.get("primary") or "") == want:
        return _ok("P")
    if want in {_norm(s) for s in value.get("secondary") or []}:
        return _ok("S")
    return _ok(Blank)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


# --------------------------------------------------------------------------- checkboxes


@transform(
    "checkbox_equals",
    "Tick the box when the value equals 'equals' (compared as text, case-insensitive; "
    "booleans as true/false). Use for each box of a Yes/No pair: Yes box equals true, No box equals false.",
    "checkbox",
    '"new_enrollee", {"equals": "new_enrollee"} -> checked; false, {"equals": false} -> checked',
    properties={"equals": {"type": ["string", "boolean", "number"]}},
    required=["equals"],
)
def checkbox_equals(value, params):
    if value is None:
        return _ok(False)
    return _ok(_key(value) == _key(params["equals"]))


@transform(
    "checkbox_in",
    "Tick the box when the value is one of 'values'.",
    "checkbox",
    '"proprietary", {"values": ["proprietary", "non_profit"]} -> checked',
    properties={
        "values": {
            "type": "array",
            "items": {"type": ["string", "boolean", "number"]},
            "minItems": 1,
        }
    },
    required=["values"],
)
def checkbox_in(value, params):
    if value is None:
        return _ok(False)
    return _ok(_key(value) in {_key(v) for v in params["values"]})


@transform(
    "checkbox_present",
    "Tick the box when the value exists and is not empty (non-empty text or list, true).",
    "checkbox",
    '[{"number": "SY1000001"}] -> checked; [] -> unchecked',
)
def checkbox_present(value, params):
    return _ok(not _missing(value) and value is not False)


@transform(
    "checkbox_absent",
    "Tick the box when the value is missing or empty, e.g. a 'Not applicable' box or "
    "'same as correspondence address' when no separate address is given.",
    "checkbox",
    "[] -> checked; null -> checked",
)
def checkbox_absent(value, params):
    return _ok(_missing(value) or value is False)


def _key(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return _text(v).lower()
