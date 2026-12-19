"""A small, closed library of deterministic value transforms.

Claude chooses a transform *by name* and supplies JSON parameters; it never
writes code that runs. Every transform is a pure function of (value, params),
validated against a parameter schema before use and covered by unit tests.

Two things that look like transforms are handled by the mapping instead:
  * repeat slots: a source path like ``licenses[i].state`` is evaluated once
    per slot of a repeat group, so no transform is needed;
  * "same as above": a mapping entry can take its value from another field
    (``source: {"same_as": "6-3"}``), resolved by the fill engine.
"""

from formpilot.transforms.library import (
    CATALOG,
    Blank,
    TransformError,
    TransformResult,
    apply_transform,
    catalog_for_prompt,
    validate_params,
)

__all__ = [
    "CATALOG",
    "Blank",
    "TransformError",
    "TransformResult",
    "apply_transform",
    "catalog_for_prompt",
    "validate_params",
]
