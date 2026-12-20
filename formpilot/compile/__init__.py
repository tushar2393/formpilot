"""Milestone 3: compile a form's mapping with a model, once, for a human to review.

Nothing in formpilot.fill may import this package (tests/test_runtime_guard.py).
"""

from formpilot.compile.client import (
    AnthropicClient,
    CompletionResult,
    MissingApiKey,
    MockModelClient,
    ModelClient,
    ModelError,
    OpenAICompatibleClient,
    detect_provider,
    make_client,
)
from formpilot.compile.compiler import CompileResult, DryRun, compile_form, dry_run
from formpilot.compile.models import (
    SCHEMA_VERSION,
    FieldBinding,
    FormMapping,
    MappingFormatError,
    RepeatGroupBinding,
    RoleBinding,
    load_mapping,
    save_mapping,
)
from formpilot.compile.validate import validate_mapping

__all__ = [
    "SCHEMA_VERSION",
    "AnthropicClient",
    "CompileResult",
    "CompletionResult",
    "DryRun",
    "FieldBinding",
    "FormMapping",
    "MappingFormatError",
    "MissingApiKey",
    "MockModelClient",
    "ModelClient",
    "ModelError",
    "OpenAICompatibleClient",
    "RepeatGroupBinding",
    "RoleBinding",
    "compile_form",
    "detect_provider",
    "dry_run",
    "load_mapping",
    "make_client",
    "save_mapping",
    "validate_mapping",
]
