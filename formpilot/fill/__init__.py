"""Deterministic fill engine.

This package must never import the Anthropic SDK or ``formpilot.compile``.
``tests/test_runtime_guard.py`` enforces that by walking the import graph.

Milestone 5, first cut: write values into a PDF's own fields (text, comb,
checkbox, radio, dropdown). Overflow: copied section pages and continuation sheets
(formpilot.fill.overflow); an approved mapping drives it (formpilot.fill.mapping).
"""

from formpilot.fill.engine import FillReport, fill_pdf, read_values
from formpilot.fill.mapping import (
    MappingError,
    MappingMismatch,
    MappingNotApproved,
    MappingPlan,
    evaluate,
    load_approved_mapping,
)
from formpilot.fill.overflow import ContinuationSheet, continuation_text
from formpilot.fill.sources import (
    NoKeyForForm,
    base_values,
    continuation_sheets,
    detect_form_id,
    golden_from_profile,
    golden_from_values,
    overflow_count,
    without_overflow,
)

__all__ = [
    "ContinuationSheet",
    "MappingError",
    "MappingMismatch",
    "MappingNotApproved",
    "MappingPlan",
    "continuation_sheets",
    "continuation_text",
    "evaluate",
    "load_approved_mapping",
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
