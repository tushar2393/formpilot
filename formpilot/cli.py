"""Command line: ``formpilot inspect forms/cms-855i.pdf``, ``formpilot fill ...``."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import pymupdf

from formpilot.extract import FormStructure, NotAFillableForm, inspect_pdf
from formpilot.schema import InvalidProfile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="formpilot")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="Print a form's outline, repeat groups and field summary.")
    p.add_argument("pdf", type=Path)
    p.add_argument("--fields", action="store_true", help="List every field under its section.")
    p.add_argument(
        "--json", type=Path, metavar="OUT", help="Also write the full structure as JSON."
    )

    f = sub.add_parser(
        "fill", help="Fill a form's fields from a provider profile, deterministically (no model)."
    )
    f.add_argument("pdf", type=Path, help="the blank fillable PDF")
    src = f.add_mutually_exclusive_group(required=True)
    src.add_argument("--profile", type=Path, help="provider profile JSON (see profiles/)")
    src.add_argument("--values", type=Path, help="JSON of field values (golden file or flat map)")
    f.add_argument("--out", type=Path, required=True, help="where to write the filled PDF")
    f.add_argument("--form", help="field key to use (default: detected from the PDF)")

    args = parser.parse_args(argv)
    if args.command == "inspect":
        return _inspect(args)
    return _fill(args)


def _load_form(pdf: Path) -> FormStructure | None:
    """Open and inspect a PDF; print a one-line reason and return None if we can't."""
    if not pdf.exists():
        print(f"error: no such file: {pdf}", file=sys.stderr)
    elif pdf.is_dir():
        print(f"error: {pdf} is a directory, not a PDF", file=sys.stderr)
    else:
        try:
            return inspect_pdf(pdf)
        except NotAFillableForm as e:
            print(f"error: {pdf}: {e}", file=sys.stderr)
        except (pymupdf.FileDataError, pymupdf.EmptyFileError, RuntimeError):
            print(f"error: {pdf} is not a readable PDF", file=sys.stderr)
    return None


def _inspect(args) -> int:
    form = _load_form(args.pdf)
    if form is None:
        return 2
    print(render_outline(form, show_fields=args.fields))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(form.to_dict(), indent=2, ensure_ascii=False))
        print(f"\nWrote {args.json}")
    return 0


def _fill(args) -> int:
    from formpilot.evals.scoring import score
    from formpilot.fill import (
        NoKeyForForm,
        base_values,
        fill_pdf,
        golden_from_profile,
        golden_from_values,
        overflow_count,
        read_values,
        without_overflow,
    )

    form = _load_form(args.pdf)
    if form is None:
        return 2
    try:
        if args.profile:
            golden = golden_from_profile(args.profile, form, args.form)
        else:
            golden = golden_from_values(args.values, form)
    except (NoKeyForForm, InvalidProfile) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:  # missing file, bad JSON
        print(f"error: cannot read {args.profile or args.values}: {e}", file=sys.stderr)
        return 2

    report = fill_pdf(args.pdf, base_values(golden), args.out)
    result = score(without_overflow(golden), read_values(args.out), form)
    scored = result.scored
    ok = sum(r.match for r in scored)

    print(f"Form      {form.title}")
    print(f"Source    {golden.form} field key, profile '{golden.profile_id}'")
    print(f"Filled    {report.count} fields -> {args.out}")
    print(f"Read-back {ok}/{len(scored)} filled values match ({result.accuracy:.0%})")
    for w in report.warnings:
        print(f"warning: {w}", file=sys.stderr)
    if report.unknown:
        print(f"warning: no such field on the form: {', '.join(report.unknown)}", file=sys.stderr)
    if n := overflow_count(golden):
        print(
            f"note: {n} overflow item(s) need copied pages or continuation rows; "
            "not filled in this version",
            file=sys.stderr,
        )
    return 0 if result.accuracy == 1.0 and not report.unknown else 1


def render_outline(form: FormStructure, show_fields: bool = False) -> str:
    types = Counter(f.type for f in form.fields)
    per_section = Counter(f.section_path for f in form.fields)
    continued = Counter(f.section_path for f in form.fields if f.is_continuation)
    out = [
        form.title,
        f"{form.page_count} pages, {len(form.fields)} fields ("
        + ", ".join(f"{n} {t}" for t, n in types.most_common())
        + ")",
        f"Fingerprint {form.fingerprint}",
        "",
        "OUTLINE  (pages, fields; '+N cont.' = fields on a later page than the heading)",
    ]
    for s in form.sections:
        indent = "  " * (s.level - 1)
        label = s.path.rsplit("/", 1)[-1]
        label = f"Section {label}" if s.level == 1 else f"{label}."
        pages = (
            f"p{s.page_start}" if s.page_start == s.page_end else f"p{s.page_start}-{s.page_end}"
        )
        n, c = per_section.get(s.path, 0), continued.get(s.path, 0)
        extra = f", +{c} cont." if c else ""
        line = f"{indent}{label} {s.title}  [{pages}, {n} fields{extra}]"
        if s.copyable:
            line += "  <copyable>"
        out.append(line)
        if show_fields:
            for f in form.fields:
                if f.section_path == s.path:
                    out.append(f"{indent}    - {_describe(f)}")

    out += ["", f"REPEAT GROUPS ({len(form.repeat_groups)})"]
    for g in form.repeat_groups:
        out.append(
            f"  {g.group_id}: {g.kind}, {g.slot_count} slots x {len(g.roles)} fields, p{g.page}"
        )
        out.append(f"      roles: {', '.join(g.roles)}")

    copyable = [s for s in form.sections if s.copyable]
    out += ["", f"COPYABLE SECTIONS ({len(copyable)}): overflow copies these pages"]
    for s in copyable:
        out.append(f'  {s.path} {s.title}: "{s.copy_instruction}"')

    yn = [e for e in form.exclusive_sets if e.kind == "yes_no"]
    opts = [e for e in form.exclusive_sets if e.kind == "options"]
    out += ["", f"EXCLUSIVE CHECKBOX SETS: {len(yn)} Yes/No pairs, {len(opts)} option sets"]

    conflicts = [f for f in form.fields if f.label_conflict]
    out += ["", f"LABEL CONFLICTS ({len(conflicts)}): tooltip and printed label disagree"]
    for f in conflicts:
        tip, printed = _short(f.label), _short(f.nearby_text)
        out.append(f'  p{f.page} {f.name}: tooltip "{tip}" vs printed "{printed}"')
    return "\n".join(out)


def _describe(f) -> str:
    bits = [f"{f.name} ({f.type})", _short(f.label, 60)]
    if f.group_id:
        bits.append(f"[{f.group_id} slot {f.slot_index}: {f.template_role}]")
    if f.exclusive_with:
        bits.append(f"[excl. with {', '.join(f.exclusive_with)}]")
    if f.is_continuation:
        bits.append("[cont.]")
    return " ".join(bits)


def _short(text: str, n: int = 50) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


if __name__ == "__main__":
    raise SystemExit(main())
