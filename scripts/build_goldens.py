"""Generate golden filled forms into evals/golden/<form>/<profile>.json.

    python scripts/build_goldens.py          # write / refresh
    python scripts/build_goldens.py --check  # exit 1 if any file would change

Human edits survive regeneration:
  * "corrections" ({field: value}) is kept and wins over generated values;
  * "review_note" is kept;
  * "spot_checked" is kept only if the generated values didn't change, so a
    key change forces another look.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from formpilot.evals.golden import GOLDEN_DIR, Golden  # noqa: E402
from formpilot.evals.keys import FORM_FILES, KEYS  # noqa: E402
from formpilot.extract import inspect_pdf  # noqa: E402
from formpilot.schema import sample_profiles  # noqa: E402


def build_all(root: Path = GOLDEN_DIR) -> dict[Path, str]:
    """Return {path: file content} for every golden file."""
    out: dict[Path, str] = {}
    profiles = sample_profiles()
    for form_id, key in KEYS.items():
        form = inspect_pdf(ROOT / FORM_FILES[form_id])
        for profile in profiles.values():
            golden = key.build(profile, form)
            path = golden.path(root)
            if path.exists():
                old = Golden.load(path)
                golden.corrections = old.corrections
                golden.review_note = old.review_note
                same = (old.fields, old.copies, old.continuation) == (
                    golden.fields,
                    golden.copies,
                    golden.continuation,
                )
                golden.spot_checked = old.spot_checked and same
            out[path] = golden.to_json()
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    files = build_all()
    stale = [p for p, text in files.items() if not p.exists() or p.read_text() != text]
    if args.check:
        for p in stale:
            print(f"out of date: {p.relative_to(ROOT)}")
        return 1 if stale else 0
    for p, text in files.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    print(f"Wrote {len(files)} golden files ({len(stale)} changed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
