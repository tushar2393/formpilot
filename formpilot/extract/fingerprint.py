"""Fingerprint a form by its field structure, not its bytes.

Two PDFs with identical fields get the same fingerprint even if one was
re-saved, compressed or had its metadata changed. A renamed, moved, retyped or
relabelled field changes it. Per-field signatures are kept separately so a
new form version can be diffed field by field (milestone 8).
"""

from __future__ import annotations

import hashlib
import json

from formpilot.extract.models import FormField

FINGERPRINT_VERSION = 1  # bump if the signature recipe changes


def field_signature(f: FormField) -> dict:
    """The parts of a field that a mapping depends on.

    Positions are rounded to whole points so a re-save that nudges floats
    doesn't count as a new version.
    """
    return {
        "name": f.name,
        "type": f.type,
        "page": f.page,
        "rect": [round(v) for v in f.rect],
        "tooltip": f.tooltip,
        "on_state": f.on_state,
        "options": list(f.options),
        "max_len": f.max_len,
        "is_comb": f.is_comb,
    }


def field_hash(f: FormField) -> str:
    return _sha(field_signature(f))[:16]


def structure_fingerprint(fields: list[FormField]) -> str:
    sigs = sorted((field_signature(f) for f in fields), key=lambda s: s["name"])
    return f"v{FINGERPRINT_VERSION}:{_sha(sigs)}"


def _sha(obj) -> str:
    data = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()
