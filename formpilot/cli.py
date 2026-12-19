"""Command line: ``formpilot inspect forms/cms-855i.pdf``."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from formpilot.extract import FormStructure, NotAFillableForm, inspect_pdf


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="formpilot")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="Print a form's outline, repeat groups and field summary.")
    p.add_argument("pdf", type=Path)
    p.add_argument("--fields", action="store_true", help="List every field under its section.")
    p.add_argument(
        "--json", type=Path, metavar="OUT", help="Also write the full structure as JSON."
    )

    args = parser.parse_args(argv)
    if args.command == "inspect":
        try:
            form = inspect_pdf(args.pdf)
        except NotAFillableForm as e:
            print(f"{args.pdf}: {e}", file=sys.stderr)
            return 2
        print(render_outline(form, show_fields=args.fields))
        if args.json:
            args.json.write_text(json.dumps(form.to_dict(), indent=2, ensure_ascii=False))
            print(f"\nWrote {args.json}")
    return 0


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
