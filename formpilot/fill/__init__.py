"""Deterministic fill engine.

This package must never import the Anthropic SDK or ``formpilot.compile``.
``tests/test_runtime_guard.py`` enforces that by walking the import graph.

Milestone 5, first cut: write values into a PDF's own fields (text, comb,
checkbox, radio, dropdown). Not yet handled: copying pages for overflow items
and continuation rows; those are reported, not guessed.
"""

from formpilot.fill.engine import FillReport, fill_pdf, read_values
from formpilot.fill.sources import (
    NoKeyForForm,
    base_values,
    detect_form_id,
    golden_from_profile,
    golden_from_values,
    overflow_count,
    without_overflow,
)

__all__ = [
    "FillReport",
    "NoKeyForForm",
    "base_values",
    "detect_form_id",
    "fill_pdf",
    "golden_from_profile",
    "golden_from_values",
    "overflow_count",
    "read_values",
    "without_overflow",
]
