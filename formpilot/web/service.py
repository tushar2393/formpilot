"""The work behind the web demo: fill one uploaded form, render pages, run the evals.

Pure functions over files in a per-request folder; the HTTP layer lives in
server.py. Nothing here calls a model, and nothing imports formpilot.compile:
an uploaded mapping is run by formpilot.fill exactly as the CLI does.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from formpilot.evals import runner
from formpilot.extract import NotAFillableForm, inspect_pdf
from formpilot.fill import (
    MappingError,
    MappingNotApproved,
    NoKeyForForm,
    base_values,
    continuation_sheets,
    evaluate,
    fill_pdf,
    golden_from_profile,
    load_approved_mapping,
)
from formpilot.schema import InvalidProfile, load_profile

DPI = 130
MAX_SESSIONS = 40
SAMPLE_FORM_LABELS = {"cms-855i": "CMS-855I", "edge-case": "Edge-Case Test Form"}


class UserError(ValueError):
    """Something wrong with the request (bad PDF, bad profile, ...): reported as HTTP 400."""


@dataclass
class Session:
    id: str
    dir: Path
    form_title: str = ""
    blank_pages: int = 0
    filled_pages: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def blank(self) -> Path:
        return self.dir / "blank.pdf"

    @property
    def filled(self) -> Path:
        return self.dir / "filled.pdf"


class Sessions:
    """The last few fills, kept in temp folders so pages can be rendered and downloaded."""

    def __init__(self, limit: int = MAX_SESSIONS):
        self._items: OrderedDict[str, Session] = OrderedDict()
        self._limit = limit
        self._lock = threading.Lock()
        self._root = Path(tempfile.mkdtemp(prefix="formpilot-web-"))

    def new(self) -> Session:
        sid = uuid.uuid4().hex[:16]
        sess = Session(sid, self._root / sid)
        sess.dir.mkdir(parents=True)
        with self._lock:
            self._items[sid] = sess
            while len(self._items) > self._limit:
                _, old = self._items.popitem(last=False)
                shutil.rmtree(old.dir, ignore_errors=True)
        return sess

    def get(self, sid: str) -> Session | None:
        with self._lock:
            return self._items.get(sid) if re.fullmatch(r"[0-9a-f]{16}", sid) else None

    def close(self) -> None:
        shutil.rmtree(self._root, ignore_errors=True)


def samples() -> dict:
    forms = [
        {"id": f, "label": SAMPLE_FORM_LABELS.get(f, f), "file": runner.form_path(f).name}
        for f in runner.form_ids()
    ]
    profiles = []
    for pid in runner.profile_ids():
        text = (runner.PROFILES_DIR / f"{pid}.json").read_text()
        profiles.append(
            {"id": pid, "description": json.loads(text).get("description", ""), "json": text}
        )
    return {"forms": forms, "profiles": profiles}


def fill_document(
    sess: Session,
    *,
    pdf: bytes | None,
    form_id: str | None,
    profile_text: str,
    mapping_text: str | None = None,
) -> dict:
    """Fill a PDF with a profile (and optional approved mapping); return the summary."""
    if pdf is None:
        if form_id not in runner.form_ids():
            raise UserError("Pick a sample form or upload a PDF.")
        pdf = runner.form_path(form_id).read_bytes()
    sess.blank.write_bytes(pdf)
    try:
        form = inspect_pdf(sess.blank)
    except NotAFillableForm as e:
        raise UserError(str(e)) from e
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, RuntimeError) as e:
        raise UserError("That file is not a readable PDF.") from e

    profile_path = sess.dir / "profile.json"
    try:
        json.loads(profile_text)
    except ValueError as e:
        raise UserError(f"The profile is not valid JSON: {e}") from e
    profile_path.write_text(profile_text)
    try:
        profile = load_profile(profile_path)
    except InvalidProfile as e:
        raise UserError(f"The profile does not match the schema: {e}") from e

    golden = None
    try:
        golden = golden_from_profile(profile_path, form, None)
    except NoKeyForForm:
        if not mapping_text:
            raise UserError(
                "No built-in field key matches this PDF. Upload an approved mapping for it."
            ) from None

    warnings: list[str] = []
    if mapping_text:
        mapping_path = sess.dir / "mapping.json"
        mapping_path.write_text(mapping_text)
        try:
            mapping = load_approved_mapping(mapping_path, form)
        except MappingNotApproved:
            raise UserError(
                "That mapping is still a draft. Review it and run 'formpilot approve' first."
            ) from None
        except MappingError as e:
            raise UserError(str(e).replace(str(mapping_path), "the mapping")) from e
        plan = evaluate(mapping, form, profile)
        values, copies, sheets, warnings = (
            plan.values,
            plan.copies,
            plan.continuation,
            plan.warnings,
        )
        source = f"approved mapping ({mapping.get('approved_by') or 'unknown approver'})"
        accuracy_kind = "cross-check vs hand-written key"
    else:
        assert golden is not None
        values, copies, sheets = (
            base_values(golden),
            golden.copies,
            continuation_sheets(golden, form),
        )
        source = "built-in deterministic field key"
        accuracy_kind = "read-back vs expected values"

    t0 = time.perf_counter()
    report = fill_pdf(
        sess.blank, values, sess.filled, copies=copies, continuation=sheets, form=form
    )
    ms = round((time.perf_counter() - t0) * 1000)

    accuracy = None
    if golden is not None:
        res = runner.score(golden, runner.read_back(sess.filled, golden), form)
        accuracy = {
            "correct": sum(r.match for r in res.scored),
            "scored": len(res.scored),
            "kind": accuracy_kind,
        }
        accuracy["pct"] = round(100 * accuracy["correct"] / max(accuracy["scored"], 1), 1)

    with pymupdf.open(sess.blank) as b, pymupdf.open(sess.filled) as f:
        sess.blank_pages, sess.filled_pages = b.page_count, f.page_count
        pages = []
        for i in range(f.page_count):
            head = f[i].get_text()[:80].strip().splitlines()
            added = i >= b.page_count
            pages.append({"index": i, "added": added, "label": head[0] if added and head else ""})
    sess.form_title = form.title

    per_page: dict[int, int] = {}
    by_name = {fld.name: fld.page for fld in form.fields}
    for name, v in report.written.items():
        if name in by_name and v not in ("", False):
            per_page[by_name[name] - 1] = per_page.get(by_name[name] - 1, 0) + 1
    best = max(per_page, key=lambda k: per_page[k]) if per_page else 0

    overflow = []
    for s in dict.fromkeys(c.section for c in report.copies):
        overflow.append(
            f"{sum(1 for c in report.copies if c.section == s)} extra copies of Section {s}"
        )
    if report.continuation_rows:
        overflow.append(f"{report.continuation_rows} table rows on continuation sheets")
    return {
        "id": sess.id,
        "form": form.title,
        "source": source,
        "fields_filled": report.count,
        "unknown_fields": report.unknown,
        "accuracy": accuracy,
        "pages_blank": sess.blank_pages,
        "pages_filled": sess.filled_pages,
        "pages_added": report.pages_added,
        "overflow": overflow,
        "runtime_ms": ms,
        "model_calls": 0,
        "best_page": best,
        "pages": pages,
        "warnings": (warnings + report.warnings)[:10],
    }


def render_page(sess: Session, which: str, index: int) -> bytes:
    path = {"blank": sess.blank, "filled": sess.filled}.get(which)
    if path is None or not path.exists():
        raise UserError("unknown document")
    with pymupdf.open(path) as doc:
        if not 0 <= index < doc.page_count:
            raise UserError("no such page")
        return doc[index].get_pixmap(dpi=DPI).tobytes("png")


def run_evals() -> dict:
    return runner.run_eval().to_dict()
