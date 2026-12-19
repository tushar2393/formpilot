"""Run fills end to end and score the real PDFs against the golden files.

For every (form, profile) pair this fills the blank PDF into a temp directory,
reads the saved PDF back with PyMuPDF and scores the read-back values against
evals/golden/ (formpilot.evals.scoring), so what is measured is the actual PDF
round trip and not an in-memory dict.

Two sources of fill values:

  * key      the hand-written field key (the deterministic oracle)
  * mapping  a compiled mapping file, draft or approved (evaluated as is, so
             the compiler can be scored before a human signs it off)

Nothing here calls a model. Reading a mapping's compiler metadata is plain JSON.
The offline mapping solver (--from-keys) is imported lazily inside
solve_mapping_from_keys and is the only code in this module that touches
formpilot.compile.
"""

from __future__ import annotations

import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from formpilot.evals.golden import GOLDEN_DIR, Golden, load_goldens
from formpilot.evals.keys import FORM_FILES, KEYS
from formpilot.evals.scoring import GATE, EvalResult, score
from formpilot.extract import FormStructure, inspect_pdf
from formpilot.fill import (
    base_values,
    continuation_sheets,
    continuation_text,
    evaluate,
    fill_pdf,
    golden_from_profile,
    read_values,
)
from formpilot.schema import load_profile

ROOT = Path(__file__).resolve().parent.parent.parent
PROFILES_DIR = ROOT / "profiles"

# Approximate list prices in USD per million tokens (input, output). Estimates
# only: pass --price-in/--price-out for exact numbers.
_PRICES = {
    "claude-opus": (15.0, 75.0),
    "claude-sonnet": (3.0, 15.0),
    "claude-haiku": (0.8, 4.0),
}


def form_ids() -> list[str]:
    return sorted(KEYS)


def form_path(form_id: str) -> Path:
    return ROOT / FORM_FILES[form_id]


def profile_ids() -> list[str]:
    return sorted(p.stem for p in PROFILES_DIR.glob("*.json"))


@cache
def load_form(form_id: str) -> FormStructure:
    return inspect_pdf(form_path(form_id))


@cache
def _goldens(form_id: str) -> dict[str, Golden]:
    return load_goldens(form_id, GOLDEN_DIR)


@dataclass
class RunResult:
    form: str
    profile: str
    result: EvalResult
    fill_ms: int
    filled: int
    unknown: list[str] = field(default_factory=list)
    pages_added: int = 0
    copies: int = 0
    continuation_rows: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def correct(self) -> int:
        return sum(r.match for r in self.result.scored)

    @property
    def scored(self) -> int:
        return len(self.result.scored)

    @property
    def accuracy(self) -> float:
        return self.result.accuracy


@dataclass
class EvalReport:
    mode: str
    runs: list[RunResult]
    mapping: dict | None = None  # summary of the mapping evaluated (mapping mode)
    compiler: dict | None = None

    @property
    def correct(self) -> int:
        return sum(r.correct for r in self.runs)

    @property
    def scored(self) -> int:
        return sum(r.scored for r in self.runs)

    @property
    def accuracy(self) -> float:
        return self.correct / self.scored if self.scored else 1.0

    def breakdown(self, by: str) -> dict[str, tuple[int, int, float]]:
        """Counts pooled over every run: {group: (correct, scored, accuracy)}."""
        pooled: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for run in self.runs:
            for group, (c, n, _) in run.result.breakdown(by).items():
                pooled[group][0] += c
                pooled[group][1] += n
        return {k: (c, n, c / n if n else 1.0) for k, (c, n) in sorted(pooled.items())}

    def by_form(self) -> dict[str, tuple[int, int, float]]:
        pooled: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for run in self.runs:
            pooled[run.form][0] += run.correct
            pooled[run.form][1] += run.scored
        return {k: (c, n, c / n if n else 1.0) for k, (c, n) in sorted(pooled.items())}

    def passes(self, threshold: float) -> bool:
        return self.accuracy >= threshold

    def to_dict(self) -> dict:
        def bd(by: str) -> dict:
            return {
                k: {"correct": c, "scored": n, "accuracy": round(a, 4)}
                for k, (c, n, a) in self.breakdown(by).items()
            }

        return {
            "mode": self.mode,
            "accuracy": round(self.accuracy, 4),
            "correct": self.correct,
            "scored": self.scored,
            "forms": {
                k: {"correct": c, "scored": n, "accuracy": round(a, 4)}
                for k, (c, n, a) in self.by_form().items()
            },
            "runs": [
                {
                    "form": r.form,
                    "profile": r.profile,
                    "correct": r.correct,
                    "scored": r.scored,
                    "accuracy": round(r.accuracy, 4),
                    "filled": r.filled,
                    "pages_added": r.pages_added,
                    "copies": r.copies,
                    "continuation_rows": r.continuation_rows,
                    "fill_ms": r.fill_ms,
                    "unknown_fields": r.unknown,
                    "mismatches": [
                        {"key": m.key, "expected": m.expected, "actual": m.actual}
                        for m in r.result.mismatches()[:25]
                    ],
                }
                for r in self.runs
            ],
            "by_type": bd("type"),
            "by_section": bd("section"),
            "by_repeat": bd("repeat"),
            "by_cross_page": bd("cross_page"),
            "mapping": self.mapping,
            "compiler": self.compiler,
        }


def read_back(pdf: Path, golden: Golden) -> dict:
    """Values read from a saved PDF in the golden's key convention (see Golden.flat).

    Widgets come from PyMuPDF. Continuation sheets are plain text pages, not
    widgets: a row cell counts as read back when its text is on the appended pages.
    """
    actual = dict(read_values(pdf))
    if golden.continuation:
        text = " ".join(continuation_text(str(pdf)).split())
        for key, exp in golden.flat().items():
            if key.startswith("cont:") and str(exp).strip() and " ".join(str(exp).split()) in text:
                actual[key] = exp
    return actual


def run_one(form_id: str, profile_id: str, *, mapping: dict | None = None) -> RunResult:
    """Fill one form with one profile, read the saved PDF back and score it."""
    form = load_form(form_id)
    golden = _goldens(form_id)[profile_id]
    profile_path = PROFILES_DIR / f"{profile_id}.json"
    warnings: list[str] = []
    if mapping is None:
        g = golden_from_profile(profile_path, form, form_id)
        values, copies, sheets = base_values(g), g.copies, continuation_sheets(g, form)
    else:
        plan = evaluate(mapping, form, load_profile(profile_path))
        values, copies, sheets, warnings = (
            plan.values,
            plan.copies,
            plan.continuation,
            plan.warnings,
        )

    with tempfile.TemporaryDirectory(prefix="formpilot-eval-") as tmp:
        out = Path(tmp) / f"{form_id}-{profile_id}.pdf"
        t0 = time.perf_counter()
        report = fill_pdf(
            form_path(form_id), values, out, copies=copies, continuation=sheets, form=form
        )
        ms = round((time.perf_counter() - t0) * 1000)
        actual = read_back(out, golden)
    return RunResult(
        form=form_id,
        profile=profile_id,
        result=score(golden, actual, form),
        fill_ms=ms,
        filled=report.count,
        unknown=report.unknown,
        pages_added=report.pages_added,
        copies=len(report.copies),
        continuation_rows=report.continuation_rows,
        warnings=warnings + report.warnings,
    )


def run_eval(
    forms: list[str] | None = None,
    profiles: list[str] | None = None,
    *,
    mapping: dict | None = None,
    price_in: float | None = None,
    price_out: float | None = None,
) -> EvalReport:
    """Evaluate the key (default) or a mapping across forms x profiles."""
    forms = forms or form_ids()
    profiles = profiles or profile_ids()
    runs = [run_one(f, p, mapping=mapping) for f in forms for p in profiles]
    report = EvalReport("mapping" if mapping is not None else "key", runs)
    if mapping is not None:
        report.mapping = mapping_summary(mapping)
        report.compiler = compiler_summary(mapping, price_in, price_out)
    return report


def detect_mapping_form(mapping: dict) -> str | None:
    """Which bundled form a mapping was compiled for, by structure fingerprint."""
    for form_id in form_ids():
        if load_form(form_id).fingerprint == mapping.get("form_fingerprint"):
            return form_id
    return None


def mapping_summary(mapping: dict) -> dict:
    low = [b for b in mapping.get("field_bindings", []) if b.get("confidence") == "low"]
    return {
        "form_name": mapping.get("form_name"),
        "status": mapping.get("status"),
        "field_bindings": len(mapping.get("field_bindings", [])),
        "repeat_group_bindings": len(mapping.get("repeat_group_bindings", [])),
        "low_confidence": len(low),
        "unmapped_fields": len(mapping.get("unmapped_fields", [])),
        "copy_sections": mapping.get("copy_sections", []),
    }


def compiler_summary(
    mapping: dict, price_in: float | None = None, price_out: float | None = None
) -> dict:
    c = mapping.get("compiler") or {}
    inp, out = int(c.get("input_tokens") or 0), int(c.get("output_tokens") or 0)
    model = c.get("model") or ""
    if price_in is None or price_out is None:
        if model.endswith(":free"):  # OpenRouter free-tier models cost nothing
            price_in = price_out = 0.0
        table = next((p for k, p in _PRICES.items() if model.startswith(k)), None)
        if table is not None and price_in is None:
            price_in, price_out = table
    cost = None
    if price_in is not None and price_out is not None:
        cost = (inp * price_in + out * price_out) / 1e6
    return {
        "provider": c.get("provider") or "",
        "model": model,
        "calls": int(c.get("calls") or 0),
        "input_tokens": inp,
        "output_tokens": out,
        "latency_ms": int(c.get("latency_ms") or 0),
        "estimated_cost_usd": None if cost is None else round(cost, 4),
        "model_driven": bool(inp or out),
    }


def solve_mapping_from_keys(form_id: str) -> dict:
    """Offline stand-in for a compile run: solve a mapping from the keys and sample profiles."""
    from formpilot.compile.bootstrap import solve_from_keys

    return solve_from_keys(load_form(form_id)).to_dict()


def pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def render_text(rep: EvalReport, gate: float | None = None) -> str:
    lines = [
        f"FormPilot eval  mode={rep.mode}  ({len(rep.runs)} fills, each a saved and re-read PDF)",
        "",
    ]
    profiles = list(dict.fromkeys(r.profile for r in rep.runs))
    colw = 20
    lines.append("  " + "form".ljust(12) + "".join(p.ljust(colw) for p in profiles) + "overall")
    for form in dict.fromkeys(r.form for r in rep.runs):
        row = "  " + form.ljust(12)
        for p in profiles:
            r = next((x for x in rep.runs if x.form == form and x.profile == p), None)
            row += ("-" if r is None else f"{r.correct}/{r.scored} {pct(r.accuracy)}").ljust(colw)
        c, n, a = rep.by_form()[form]
        lines.append(row + f"{c}/{n} {pct(a)}")
    lines += ["", f"OVERALL  {rep.correct}/{rep.scored} fields = {pct(rep.accuracy)}"]
    if gate is not None:
        lines.append(
            f"GATE     {'PASS' if rep.passes(gate) else 'FAIL'} (min accuracy {pct(gate)})"
        )
    lines += ["", "Overflow and speed"]
    for r in rep.runs:
        if r.pages_added:
            bits = []
            if r.copies:
                bits.append(f"{r.copies} section copies")
            if r.continuation_rows:
                bits.append(f"{r.continuation_rows} continuation rows")
            lines.append(f"  {r.form}/{r.profile}: +{r.pages_added} pages ({', '.join(bits)})")
    ms = sorted(r.fill_ms for r in rep.runs)
    lines.append(
        f"  fill time per PDF: median {ms[len(ms) // 2]} ms, max {ms[-1]} ms, 0 model calls"
    )
    for title, by in (
        ("field type", "type"),
        ("section", "section"),
        ("repeat group", "repeat"),
        ("cross-page", "cross_page"),
    ):
        lines += ["", f"By {title}"]
        for k, (c, n, a) in rep.breakdown(by).items():
            lines.append(f"  {k:<16}{c:>5}/{n:<5}{pct(a):>8}")
    if rep.mapping:
        m = rep.mapping
        lines += [
            "",
            f"Mapping  {m['form_name']}  status={m['status']}  {m['field_bindings']} field "
            f"bindings, {m['repeat_group_bindings']} repeat groups, {m['low_confidence']} low "
            f"confidence, {m['unmapped_fields']} unmapped fields",
        ]
    if rep.compiler:
        c = rep.compiler
        who = f"{c['provider']}/{c['model']}".strip("/") or "unknown"
        lines += ["", "Compiler"]
        if c["model_driven"]:
            cost = c["estimated_cost_usd"]
            cost_s = "n/a (pass --price-in/--price-out)" if cost is None else "~$" + f"{cost:.2f}"
            lines.append(
                f"  {who}: {c['calls']} calls, {c['input_tokens']:,} in / "
                f"{c['output_tokens']:,} out tokens, {c['latency_ms'] / 1000:.1f}s, est. cost {cost_s}"
            )
        else:
            lines.append(f"  {who}: no model calls recorded (offline solver), cost $0")
    bad = [(r, m) for r in rep.runs for m in r.result.mismatches()[:3]]
    if bad:
        lines += ["", "First mismatches"]
        for r, m in bad[:12]:
            lines.append(
                f"  {r.form}/{r.profile} {m.key}: expected {m.expected!r}, got {m.actual!r}"
            )
    return "\n".join(lines)


def render_markdown(rep: EvalReport, gate: float | None = None) -> str:
    out = [f"# FormPilot eval ({rep.mode} mode)", ""]
    out.append(f"**Overall: {rep.correct}/{rep.scored} fields = {pct(rep.accuracy)}**")
    if gate is not None:
        out.append(f"  Gate {pct(gate)}: **{'PASS' if rep.passes(gate) else 'FAIL'}**")
    out += [
        "",
        "| form | profile | accuracy | fields | pages added | fill ms |",
        "|---|---|---|---|---|---|",
    ]
    for r in rep.runs:
        out.append(
            f"| {r.form} | {r.profile} | {pct(r.accuracy)} | {r.correct}/{r.scored} "
            f"| +{r.pages_added} | {r.fill_ms} |"
        )
    for title, by in (("Field type", "type"), ("Section", "section"), ("Repeat group", "repeat")):
        out += ["", f"## By {title.lower()}", "", f"| {title} | correct | scored | accuracy |"]
        out.append("|---|---|---|---|")
        for k, (c, n, a) in rep.breakdown(by).items():
            out.append(f"| {k} | {c} | {n} | {pct(a)} |")
    if rep.compiler:
        c = rep.compiler
        cost = c["estimated_cost_usd"]
        cost_s = "n/a" if cost is None else "$" + f"{cost:.2f}"
        out += ["", "## Compiler", ""]
        out.append(
            f"- {c['provider']}/{c['model']}: {c['calls']} calls, {c['input_tokens']:,} in / "
            f"{c['output_tokens']:,} out tokens, {c['latency_ms'] / 1000:.1f}s, est. cost {cost_s}"
        )
    return "\n".join(out) + "\n"


__all__ = [
    "GATE",
    "EvalReport",
    "RunResult",
    "compiler_summary",
    "detect_mapping_form",
    "form_ids",
    "load_form",
    "profile_ids",
    "render_markdown",
    "render_text",
    "run_eval",
    "read_back",
    "run_one",
    "solve_mapping_from_keys",
]
