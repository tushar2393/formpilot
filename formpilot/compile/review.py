"""Milestone 4: a person reviews a draft mapping, then approves it.

review   a readable summary of what to inspect: low-confidence bindings, unmapped
         fields and every validation issue
approve  re-validates against the PDF and flips status to "approved"; only approved
         mappings are accepted by 'formpilot fill --mapping'
"""

from __future__ import annotations

import getpass
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime

from formpilot.compile.models import FormMapping
from formpilot.compile.validate import validate_mapping
from formpilot.extract.models import FormStructure


class ApprovalBlocked(ValueError):
    """Approval refused; the message says why."""


def _confidences(m: FormMapping) -> Counter:
    c = Counter(b.confidence for b in m.field_bindings)
    c.update(r.confidence for g in m.repeat_group_bindings for r in g.roles)
    return c


def _label(form: FormStructure | None, name: str) -> str:
    if form is None:
        return name
    for f in form.fields:
        if f.name == name:
            lab = " ".join((f.label or f.nearby_text or "").split())[:60]
            return f"{name} ({lab})" if lab else name
    return name


def _src(b) -> str:
    if getattr(b, "literal", None) is not None:
        return f"literal {b.literal!r}"
    if getattr(b, "same_as", None):
        return f"same as {b.same_as}"
    src = b.profile_path or " + ".join(b.paths or [])
    t = b.transform + (f" {b.params}" if b.params else "")
    return f"{src} -> {t}"


def render_review(m: FormMapping, form: FormStructure | None = None, limit: int = 40) -> str:
    out = [f"# Review: {m.form_name}", ""]
    if m.status == "approved":
        out.append(f"Status: APPROVED by {m.approved_by or '?'} at {m.approved_at}")
        if m.approval_notes:
            out.append(f"Notes: {m.approval_notes}")
    else:
        out.append("Status: DRAFT (not usable for filling until approved)")
    if form is None:
        out.append("Fingerprint: not checked (pass --pdf to check it against the form)")
    elif form.fingerprint == m.form_fingerprint:
        out.append("Fingerprint: matches this PDF")
    else:
        out.append("Fingerprint: MISMATCH. This mapping was compiled for a different form.")
    c = m.compiler
    out.append(
        f"Compiled: {m.compiled_at} by {c.provider}/{c.model} "
        f"({c.calls} call(s), {c.input_tokens:,} in / {c.output_tokens:,} out tokens)"
    )

    conf = _confidences(m)
    roles = sum(len(g.roles) for g in m.repeat_group_bindings)
    out += [
        "",
        "## Summary",
        f"- Field bindings: {len(m.field_bindings)}; repeat groups: {len(m.repeat_group_bindings)} ({roles} role bindings)",
        f"- Confidence: high {conf['high']}, medium {conf['medium']}, low {conf['low']}",
        f"- Unmapped fields: {len(m.unmapped_fields)}",
        f"- Recorded issues: {len(m.errors)} error(s), {len(m.warnings)} warning(s)",
    ]
    if m.copy_sections:
        out.append(f"- Extra copy-and-complete sections: {', '.join(m.copy_sections)}")

    low = [(b.field_name, b) for b in m.field_bindings if b.confidence == "low"]
    low += [
        (f"{g.group_id}/{r.role}", r)
        for g in m.repeat_group_bindings
        for r in g.roles
        if r.confidence == "low"
    ]
    out += ["", f"## Low-confidence bindings ({len(low)}): check these first"]
    for name, b in low[:limit]:
        note = f"  [{b.notes}]" if b.notes else ""
        out.append(f"- {_label(form, name) if '/' not in name else name}: {_src(b)}{note}")
    if len(low) > limit:
        out.append(f"- ... and {len(low) - limit} more")

    out += ["", f"## Repeat groups ({len(m.repeat_group_bindings)})"]
    for g in m.repeat_group_bindings:
        out.append(
            f"- {g.group_id}: rows come from {g.array}[i]; {len(g.roles)} role(s) bound, unmapped roles: {', '.join(g.unmapped_roles) or 'none'}"
        )

    why = Counter(u.reason.split(":")[0][:90] for u in m.unmapped_fields)
    out += ["", f"## Unmapped fields ({len(m.unmapped_fields)})"]
    for reason, n in why.most_common():
        out.append(f"- {n} x {reason}")
    shown = [
        u
        for u in m.unmapped_fields
        if not u.reason.startswith(("blank in every", "table is blank"))
    ]
    for u in shown[:limit]:
        out.append(f"  - {_label(form, u.field_name)}: {u.reason[:140]}")

    out += ["", f"## Issues recorded at compile time ({len(m.issues)})"]
    for i in m.issues[:limit]:
        out.append(f"- {i.level.upper()} {i.where}: {i.message[:200]}")
    if len(m.issues) > limit:
        out.append(f"- ... and {len(m.issues) - limit} more")

    if form is not None:
        fresh = validate_mapping(m, form)
        errs = [i for i in fresh if i.level == "error"]
        out += [
            "",
            f"## Re-validation against the PDF: {len(errs)} error(s), {len(fresh) - len(errs)} warning(s)",
        ]
        for i in fresh[:limit]:
            out.append(f"- {i.level.upper()} {i.where}: {i.message[:200]}")
        out += ["", "## Next step"]
        if errs:
            out.append(
                "Fix the errors above (edit the JSON), then review again. Approval is blocked while errors remain."
            )
        elif m.status == "approved":
            out.append(
                "Already approved: fill with 'formpilot fill PDF --profile P --mapping THIS.json --out OUT.pdf'."
            )
        else:
            out.append(
                "If this looks right: formpilot approve MAPPING.json --pdf FORM.pdf --by YOU [--force to accept warnings]"
            )
    return "\n".join(out) + "\n"


def approve(
    m: FormMapping,
    form: FormStructure,
    *,
    by: str | None = None,
    notes: str = "",
    force: bool = False,
    now: datetime | None = None,
) -> FormMapping:
    """Return an approved copy, or raise ApprovalBlocked."""
    if m.form_fingerprint != form.fingerprint:
        raise ApprovalBlocked(
            "the mapping's form fingerprint does not match this PDF; it was compiled for a different form"
        )
    issues = validate_mapping(m, form)
    errors = [i for i in issues if i.level == "error"]
    if errors:
        lines = "\n".join(f"  {i.where}: {i.message[:160]}" for i in errors[:10])
        raise ApprovalBlocked(
            f"{len(errors)} validation error(s) block approval (--force does not override errors):\n{lines}"
        )
    warnings = [i for i in issues if i.level == "warning"]
    if warnings and not force:
        lines = "\n".join(f"  {i.where}: {i.message[:160]}" for i in warnings[:10])
        raise ApprovalBlocked(
            f"{len(warnings)} validation warning(s). Review them, then re-run with --force to accept:\n{lines}"
        )
    stamp = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return replace(
        m,
        status="approved",
        approved_by=by or getpass.getuser(),
        approved_at=stamp,
        approval_notes=notes,
    )
