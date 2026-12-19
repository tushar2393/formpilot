from pathlib import Path

import pytest

from formpilot.extract import FormStructure, inspect_pdf

FORMS = Path(__file__).resolve().parent.parent / "forms"
CMS_855I = FORMS / "cms-855i.pdf"
EDGE_CASE = FORMS / "edge-case-test-form.pdf"


@pytest.fixture(scope="session")
def cms() -> FormStructure:
    return inspect_pdf(CMS_855I)


@pytest.fixture(scope="session")
def edge() -> FormStructure:
    return inspect_pdf(EDGE_CASE)
