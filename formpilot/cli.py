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
    f.add_argument(
        "--mapping",
        type=Path,
        help="an APPROVED mapping (see 'formpilot approve'); used with --profile instead of the field key",
    )
    f.add_argument("--out", type=Path, required=True, help="where to write the filled PDF")
    f.add_argument("--form", help="field key to use (default: detected from the PDF)")

    c = sub.add_parser(
        "compile",
        help="Ask a model to map a form's fields to profile data (once); writes a draft mapping.",
    )
    c.add_argument("pdf", type=Path)
    c.add_argument(
        "--out", type=Path, help="where to write the mapping JSON (not needed for --dry-run)"
    )
    c.add_argument(
        "--provider",
        default="auto",
        choices=["auto", "anthropic", "openai", "xai", "openrouter", "custom"],
        help="default: whichever of ANTHROPIC/OPENAI/XAI/OPENROUTER_API_KEY is set",
    )
    c.add_argument(
        "--model", help="model name (default depends on the provider; or FORMPILOT_MODEL)"
    )
    c.add_argument("--base-url", help="API base URL for any OpenAI-compatible server")
    c.add_argument(
        "--dry-run", action="store_true", help="show the chunks and prompt sizes; no API call"
    )
    c.add_argument("--sections", help="comma-separated section paths to compile, e.g. 2,4/B")
    c.add_argument("--max-fields", type=int, help="split sections larger than this (default 120)")
    c.add_argument(
        "--jobs",
        type=int,
        default=1,
        help="model calls to run in parallel (default 1; same mapping)",
    )

    c.add_argument(
        "--from-keys",
        action="store_true",
        help="offline: solve the mapping from the bundled answer keys instead of calling a model",
    )

    r = sub.add_parser("review", help="Summarise a draft mapping for a human reviewer.")
    r.add_argument("mapping", type=Path)
    r.add_argument("--pdf", type=Path, help="the form; checks the fingerprint and re-validates")
    r.add_argument("--out", type=Path, help="also write the review as Markdown")

    ap = sub.add_parser("approve", help="Re-validate a mapping and mark it approved.")
    ap.add_argument("mapping", type=Path)
    ap.add_argument("--pdf", type=Path, required=True, help="the form it was compiled for")
    ap.add_argument("--by", help="who approved it (default: the current user)")
    ap.add_argument("--notes", help="approval notes recorded in the mapping")
    ap.add_argument("--out", type=Path, help="write the approved mapping here (default: in place)")
    ap.add_argument(
        "--force", action="store_true", help="accept validation warnings (never errors)"
    )

    ev = sub.add_parser(
        "eval",
        help="Fill every form x profile end to end, re-read the saved PDFs and score them.",
    )
    ev.add_argument(
        "--form", action="append", help="limit to a form id (repeatable): cms-855i, edge-case"
    )
    ev.add_argument("--profile", action="append", help="limit to a sample profile id (repeatable)")
    ev.add_argument(
        "--mode", choices=["key", "mapping"], help="default: key, or mapping with --mapping"
    )
    ev.add_argument("--mapping", type=Path, help="score a compiled mapping (draft or approved)")
    ev.add_argument(
        "--from-keys",
        action="store_true",
        help="solve a mapping offline from the keys and score it (no model, no API key)",
    )
    ev.add_argument("--json", type=Path, dest="json_out", help="also write the report as JSON")
    ev.add_argument("--md", type=Path, help="also write the report as Markdown")
    ev.add_argument(
        "--min-accuracy",
        type=float,
        help="gate: exit 1 if overall accuracy is below this (0-1, or a percentage like 95)",
    )
    ev.add_argument("--price-in", type=float, help="USD per million input tokens (cost estimate)")
    ev.add_argument("--price-out", type=float, help="USD per million output tokens (cost estimate)")

    sv = sub.add_parser("serve", help="Run the local upload-and-fill web demo.")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8765)

    args = parser.parse_args(argv)
    if args.command == "eval":
        return _eval(args)
    if args.command == "serve":
        return _serve(args)
    if args.command == "review":
        return _review(args)
    if args.command == "approve":
        return _approve(args)
    if args.command == "inspect":
        return _inspect(args)
    if args.command == "compile":
        return _compile(args)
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


def _compile(args) -> int:
    # Imported here so that nothing else in FormPilot loads the compile package.
    from formpilot.compile import (
        ModelError,
        compile_form,
        dry_run,
        make_client,
        save_mapping,
        validate_mapping,
    )

    form = _load_form(args.pdf)
    if form is None:
        return 2
    sections = [s for s in (args.sections or "").split(",") if s.strip()] or None
    if args.from_keys:
        from formpilot.compile.bootstrap import solve_from_keys

        if not args.out:
            print("error: --out is required with --from-keys", file=sys.stderr)
            return 2
        try:
            m = solve_from_keys(form)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        save_mapping(m, args.out)
        print(f"Form      {m.form_name}")
        print(f"Solver    {m.compiler.model} (offline, no model)")
        print(
            f"Mapping   {len(m.field_bindings)} field bindings, {len(m.repeat_group_bindings)} repeat groups, "
            f"{len(m.unmapped_fields)} unmapped, extra copy sections: {', '.join(m.copy_sections) or 'none'}"
        )
        print(
            f"Wrote {args.out}  (status: draft; next: formpilot review {args.out} --pdf {args.pdf})"
        )
        return 0
    try:
        if args.dry_run:
            report = dry_run(form, sections, args.max_fields)
        else:
            if not args.out:
                print("error: --out is required unless --dry-run", file=sys.stderr)
                return 2
            client = make_client(args.provider, args.model, args.base_url)
    except (ModelError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if args.dry_run:
        print(
            f"{form.title}\n{len(form.fields)} fields -> {len(report.chunks)} chunks (dry run: no API call)\n"
        )
        print(
            f"System prompt (same for every chunk): {report.system_chars:,} chars, ~{report.system_tokens:,} tokens"
        )
        print(
            f"\n{'#':>2}  {'chunk':<26} {'fields':>6} {'groups':>6} {'chars':>7} {'~input tok':>10}"
        )
        for i, c in enumerate(report.chunks, start=1):
            print(
                f"{i:>2}  {c.chunk_id[:26]:<26} {c.fields:>6} {c.groups:>6} {c.prompt_chars:>7,} {c.est_input_tokens:>10,}"
            )
        print(
            f"\nTotal: ~{report.total_input_tokens:,} input tokens, ~{report.est_output_tokens:,} output tokens "
            f"over {len(report.chunks)} call(s). Estimates are chars/4."
        )
        return 0

    print(f"Compiling with {client.provider}/{client.model} ...", file=sys.stderr)
    try:
        result = compile_form(
            form,
            client,
            sections=sections,
            max_fields=args.max_fields,
            jobs=args.jobs,
            progress=lambda m: print(m, file=sys.stderr),
        )
    except ValueError as e:  # e.g. unknown --sections path
        print(f"error: {e}", file=sys.stderr)
        return 2
    m = result.mapping
    m.issues += [i for i in validate_mapping(m, form) if i.level == "error"]
    save_mapping(m, args.out)
    info = m.compiler
    print(f"Form      {m.form_name}")
    print(
        f"Model     {info.provider}/{info.model}: {info.calls} call(s), {info.input_tokens:,} in / {info.output_tokens:,} out tokens, {info.latency_ms / 1000:.1f}s"
    )
    print(
        f"Mapping   {len(m.field_bindings)} field bindings, {len(m.repeat_group_bindings)} repeat groups, {len(m.unmapped_fields)} unmapped"
    )
    print(f"Issues    {len(m.errors)} error(s), {len(m.warnings)} warning(s)  (status: {m.status})")
    for i in m.errors[:10]:
        print(f"  error {i.where}: {i.message}", file=sys.stderr)
    print(f"Wrote {args.out}")
    if result.failed_chunks:
        print(
            f"error: {len(result.failed_chunks)} chunk(s) failed: {', '.join(result.failed_chunks)}",
            file=sys.stderr,
        )
        return 1
    return 0


def _fill(args) -> int:
    from dataclasses import replace

    from formpilot.evals.scoring import score
    from formpilot.fill import (
        MappingError,
        NoKeyForForm,
        base_values,
        continuation_sheets,
        continuation_text,
        evaluate,
        fill_pdf,
        golden_from_profile,
        golden_from_values,
        load_approved_mapping,
        read_values,
    )
    from formpilot.schema import load_profile

    form = _load_form(args.pdf)
    if form is None:
        return 2
    if args.mapping and not args.profile:
        print("error: --mapping needs --profile (the data to fill with)", file=sys.stderr)
        return 2
    golden = None
    warnings: list[str] = []
    try:
        if args.mapping:
            mapping = load_approved_mapping(args.mapping, form)
            plan = evaluate(mapping, form, load_profile(args.profile))
            values, copies, sheets, warnings = (
                plan.values,
                plan.copies,
                plan.continuation,
                plan.warnings,
            )
            source = (
                f"approved mapping {args.mapping.name} "
                f"(approved by {mapping.get('approved_by') or '?'} at {mapping.get('approved_at') or '?'})"
            )
            try:  # informational cross-check against the hand-written key, when there is one
                golden = golden_from_profile(args.profile, form, args.form)
            except NoKeyForForm:
                golden = None
        else:
            golden = (
                golden_from_profile(args.profile, form, args.form)
                if args.profile
                else golden_from_values(args.values, form)
            )
            values, copies, sheets = (
                base_values(golden),
                golden.copies,
                continuation_sheets(golden, form),
            )
            source = f"{golden.form} field key, profile '{golden.profile_id}'"
    except (MappingError, NoKeyForForm, InvalidProfile) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:  # missing file, bad JSON
        print(f"error: cannot read {args.profile or args.values}: {e}", file=sys.stderr)
        return 2

    report = fill_pdf(args.pdf, values, args.out, copies=copies, continuation=sheets, form=form)
    back = read_values(args.out)
    print(f"Form      {form.title}")
    print(f"Source    {source}")
    print(f"Filled    {report.count} fields -> {args.out}")
    if report.pages_added:
        parts = [
            f"{sum(1 for c in report.copies if c.section == s)} extra copy/copies of Section {s}"
            for s in dict.fromkeys(c.section for c in report.copies)
        ]
        if report.continuation_rows:
            parts.append(
                f"{report.continuation_rows} table row(s) on {report.continuation_pages} continuation page(s)"
            )
        print(f"Overflow  +{report.pages_added} page(s): " + "; ".join(parts))
    ok = True
    if report.continuation_rows:
        text = continuation_text(str(args.out))
        want = [str(v)[:8] for s in sheets for r in s.rows for v in r.values() if str(v).strip()]
        found = sum(1 for w in want if w in text)
        print(f"Continuation read-back {found}/{len(want)} values found on the added pages")
        ok = found == len(want)
    if golden is not None:
        result = score(replace(golden, continuation={}), back, form)
        n, scored = sum(r.match for r in result.scored), len(result.scored)
        label = (
            "Read-back" if not args.mapping else "Cross-check vs hand-written key (informational)"
        )
        print(f"{label} {n}/{scored} values match ({result.accuracy:.0%})")
        if not args.mapping:
            ok = ok and result.accuracy == 1.0
    for w in warnings[:8]:
        print(f"warning: {w}", file=sys.stderr)
    if len(warnings) > 8:
        print(f"warning: ... and {len(warnings) - 8} more", file=sys.stderr)
    for w in report.warnings:
        print(f"warning: {w}", file=sys.stderr)
    if report.unknown:
        print(f"warning: no such field on the form: {', '.join(report.unknown)}", file=sys.stderr)
    return 0 if ok and not report.unknown else 1


def _eval(args) -> int:
    from formpilot.evals import runner

    forms = args.form or runner.form_ids()
    profiles = args.profile or runner.profile_ids()
    bad = [f for f in forms if f not in runner.form_ids()] + [
        p for p in profiles if p not in runner.profile_ids()
    ]
    if bad:
        print(
            f"error: unknown form/profile {', '.join(bad)} "
            f"(forms: {', '.join(runner.form_ids())}; profiles: {', '.join(runner.profile_ids())})",
            file=sys.stderr,
        )
        return 2
    gate = args.min_accuracy
    if gate is not None and gate > 1:
        gate /= 100
    if args.mode == "mapping" and not (args.mapping or args.from_keys):
        print("error: --mode mapping needs --mapping FILE or --from-keys", file=sys.stderr)
        return 2
    if args.mapping and args.from_keys:
        print("error: use either --mapping or --from-keys, not both", file=sys.stderr)
        return 2
    if args.mode == "key" and (args.mapping or args.from_keys):
        print("error: --mode key cannot be combined with --mapping/--from-keys", file=sys.stderr)
        return 2

    try:
        if args.mapping:
            try:
                mapping = json.loads(args.mapping.read_text())
            except (OSError, ValueError) as e:
                print(f"error: cannot read {args.mapping}: {e}", file=sys.stderr)
                return 2
            form_id = runner.detect_mapping_form(mapping)
            if form_id is None:
                print(
                    f"error: {args.mapping} was not compiled for a bundled form (fingerprint mismatch)",
                    file=sys.stderr,
                )
                return 2
            if args.form and form_id not in forms:
                print(
                    f"error: {args.mapping} is for {form_id}, not {', '.join(forms)}",
                    file=sys.stderr,
                )
                return 2
            rep = runner.run_eval(
                [form_id],
                profiles,
                mapping=mapping,
                price_in=args.price_in,
                price_out=args.price_out,
            )
        elif args.from_keys:
            reps = [
                runner.run_eval(
                    [f],
                    profiles,
                    mapping=runner.solve_mapping_from_keys(f),
                    price_in=args.price_in,
                    price_out=args.price_out,
                )
                for f in forms
            ]
            rep = reps[0]
            rep.runs = [r for x in reps for r in x.runs]
            rep.mapping = {
                "form_name": "bundled forms, offline solver",
                "status": "draft",
                **{
                    k: sum(x.mapping[k] for x in reps)
                    for k in (
                        "field_bindings",
                        "repeat_group_bindings",
                        "low_confidence",
                        "unmapped_fields",
                    )
                },
            }
        else:
            rep = runner.run_eval(forms, profiles)
    except (KeyError, ValueError) as e:  # a golden or profile missing, or a bad mapping
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2

    print(runner.render_text(rep, gate))
    if args.json_out:
        args.json_out.write_text(json.dumps(rep.to_dict(), indent=2) + "\n")
        print(f"\nwrote {args.json_out}")
    if args.md:
        args.md.write_text(runner.render_markdown(rep, gate))
        print(f"wrote {args.md}")
    return 0 if gate is None or rep.passes(gate) else 1


def _serve(args) -> int:
    from formpilot.web import serve

    return serve(args.host, args.port)


def _read_mapping(path: Path):
    from formpilot.compile import MappingFormatError, load_mapping

    try:
        return load_mapping(path)
    except OSError as e:
        print(f"error: cannot read {path}: {e.strerror or e}", file=sys.stderr)
    except MappingFormatError as e:
        print(f"error: {e}", file=sys.stderr)
    return None


def _review(args) -> int:
    from formpilot.compile.review import render_review
    from formpilot.compile.validate import validate_mapping

    m = _read_mapping(args.mapping)
    if m is None:
        return 2
    form = None
    if args.pdf:
        form = _load_form(args.pdf)
        if form is None:
            return 2
    text = render_review(m, form)
    print(text, end="")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
        print(f"Wrote {args.out}")
    if form and (
        m.form_fingerprint != form.fingerprint
        or any(i.level == "error" for i in validate_mapping(m, form))
    ):
        return 1
    return 0


def _approve(args) -> int:
    from formpilot.compile import save_mapping
    from formpilot.compile.review import ApprovalBlocked, approve

    m = _read_mapping(args.mapping)
    form = _load_form(args.pdf)
    if m is None or form is None:
        return 2
    try:
        approved = approve(m, form, by=args.by, notes=args.notes or "", force=args.force)
    except ApprovalBlocked as e:
        print(f"not approved: {e}", file=sys.stderr)
        return 1
    out = args.out or args.mapping
    save_mapping(approved, out)
    print(f"Approved  {approved.form_name}")
    print(f"By        {approved.approved_by} at {approved.approved_at}")
    print(
        f"Wrote     {out}  (fill with: formpilot fill {args.pdf} --profile PROFILE --mapping {out} --out OUT.pdf)"
    )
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
