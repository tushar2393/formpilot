"""Hand-written field keys, one module per form. Each exposes FORM and build(profile, form)."""

from formpilot.evals.keys import cms_855i, edge_case

KEYS = {cms_855i.FORM: cms_855i, edge_case.FORM: edge_case}
FORM_FILES = {cms_855i.FORM: "forms/cms-855i.pdf", edge_case.FORM: "forms/edge-case-test-form.pdf"}
