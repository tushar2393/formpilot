"""Offline "compiler": solve a mapping from the hand-written answer keys. No model, no network.

The answer keys (formpilot/evals/keys) say what every field should hold for each sample
profile. This module searches for the profile path and transform that reproduce those
answers on every sample profile and writes them down as an ordinary draft FormMapping.
It exists so the review -> approve -> fill --mapping flow can be run end to end before an
API key is available, and as a cross-check on what a model proposes.

It can only find what the five sample profiles reveal. Fields that are blank in every
sample, or that need logic the transforms can't express, come out unmapped; a binding that
several different paths would satisfy is marked low confidence so a reviewer looks at it.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime

from formpilot.compile.models import (
    FieldBinding,
    FormMapping,
    RepeatGroupBinding,
    RoleBinding,
    Unmapped,
)
from formpilot.compile.prompt import profile_path_lines
from formpilot.compile.validate import validate_mapping
from formpilot.evals.golden import GOLDEN_DIR, load_goldens
from formpilot.extract.models import FormField, FormStructure
from formpilot.schema import paths as pp
from formpilot.schema import sample_profiles
from formpilot.transforms import CATALOG, Blank

_MAX_ALTERNATIVES = 3


def detect_form_id(form: FormStructure) -> str | None:
    import json

    for d in sorted(p for p in GOLDEN_DIR.iterdir() if p.is_dir()):
        for f in sorted(d.glob("*.json")):
            if json.loads(f.read_text()).get("form_fingerprint") == form.fingerprint:
                return d.name
            break
    return None


def _ordered_paths() -> list[str]:
    return [line.split()[0] for line in profile_path_lines()]


def _text_candidates(f: FormField) -> list[tuple[str, dict]]:
    c: list[tuple[str, dict]] = [("as_is", {}), ("upper", {}), ("initial", {}), ("digits", {})]
    c += [("state_code", {}), ("zip_plus4", {})]
    c += [("phone_format", {"style": s}) for s in ("dashed", "parens", "digits")]
    c += [
        ("date_format", {"format": x})
        for x in ("MM/DD/YYYY", "MM", "DD", "YYYY", "YY", "MM/YYYY", "MM-DD-YYYY", "YYYY-MM-DD")
    ]
    c += [("split", {"separator": "-", "part": i}) for i in range(4)]
    for widths in ([3, 3, 4], [3, 2, 4], [5, 4]):
        c += [("split", {"widths": widths, "part": i}) for i in range(len(widths))]
    if f.max_len:
        c.append(("truncate", {"max_len": f.max_len}))
    return c


def _scalar_key(v) -> str:
    return str(v).lower() if isinstance(v, bool) else str(v)


def _norm(v):
    return "" if v is Blank or v is None else v


def _overlap(path: str, f: FormField) -> int:
    words = set(re.findall(r"[a-z]{3,}", (f.label + " " + f.nearby_text).lower()))
    toks = set(re.findall(r"[a-z]{3,}", path.lower().replace("_", " ")))
    return len(words & toks)


class _Solver:
    def __init__(self, form: FormStructure, form_id: str):
        self.form = form
        goldens = load_goldens(form_id)
        profiles = sample_profiles()
        self.pids = [p for p in goldens if p in profiles]
        self.golden = {p: {**goldens[p].fields, **goldens[p].corrections} for p in self.pids}
        self.copy_sections = sorted({s for g in goldens.values() for s in g.copies})
        self.profiles = {p: profiles[p] for p in self.pids}
        # Bookkeeping fields describe the sample file itself, never a form answer.
        self.paths = [
            p for p in _ordered_paths() if p not in ("synthetic", "profile_id", "description")
        ]
        self.base_paths = list(dict.fromkeys(p.replace("[i]", "[0]") for p in self.paths))
        self._raw: dict = {}

    def raw(self, path: str, pid: str, slot: int | None):
        key = (path, pid, slot)
        if key not in self._raw:
            self._raw[key] = pp.get(self.profiles[pid], path, slot if "[i]" in path else None)
        return self._raw[key]

    def solve(self, obs, f: FormField, paths: list[str], relaxed: bool = False):
        """obs: [(pid, slot, expected)] -> list of (path, transform, params) that fit all of it.

        relaxed: only the non-blank answers must match (the key may blank a field by a rule
        the transforms can't express, e.g. "only when the profile says X")."""
        nonblank = [o for o in obs if o[2] not in ("", False, None)]
        if not nonblank:
            return []
        check = nonblank if relaxed else obs
        out = []
        for p in paths:
            if any(self.raw(p, pid, slot) is None for pid, slot, _ in nonblank):
                continue
            for name, params in self._candidates(f, p, obs):
                if all(
                    self._fits(name, params, self.raw(p, pid, slot), exp)
                    for pid, slot, exp in check
                ):
                    out.append((p, name, params))
                    break  # simplest transform for this path
        return out

    def _candidates(self, f: FormField, path: str, obs):
        raws = [self.raw(path, pid, slot) for pid, slot, _ in obs]
        if f.type == "checkbox":
            c = [("checkbox_present", {}), ("checkbox_absent", {})]
            seen = []
            for r in raws:
                if isinstance(r, (str, bool, int, float)) and _scalar_key(r) not in seen:
                    seen.append(_scalar_key(r))
                    c.append(("checkbox_equals", {"equals": r}))
            return c
        c = _text_candidates(f)
        if f.type in ("radio", "combobox", "listbox"):
            table, ok = {}, True
            for r, (_, _, exp) in zip(raws, obs, strict=True):
                if r is None or isinstance(r, (dict, list)):
                    continue
                k = _scalar_key(r)
                if table.setdefault(k, str(exp)) != str(exp):
                    ok = False
            if ok and table:
                c.append(("map_value", {"map": table}))
        return c

    @staticmethod
    def _fits(name: str, params: dict, raw, expected) -> bool:
        try:
            v = _norm(CATALOG[name].fn(raw, params).value)
        except Exception:
            return False
        if isinstance(expected, bool) or isinstance(v, bool):
            return bool(v) == bool(expected)
        return str(v).strip() == str(expected or "").strip()

    def pick(self, matches, f: FormField):
        """Best (path, transform, params), its confidence and a note."""
        by_path: dict[str, tuple] = {}
        for m in matches:
            by_path.setdefault(m[0], m)
        ranked = sorted(by_path.values(), key=lambda m: -_overlap(m[0], f))
        best = ranked[0]
        support = None
        if len(ranked) == 1:
            return best, "high", ""
        alts = ", ".join(m[0] for m in ranked[1 : 1 + _MAX_ALTERNATIVES])
        _ = support
        return best, "low", f"ambiguous: the sample profiles also fit {alts}"


def solve_from_keys(form: FormStructure, now: datetime | None = None) -> FormMapping:
    form_id = detect_form_id(form)
    if form_id is None:
        raise ValueError("no answer key matches this form; --from-keys only works on bundled forms")
    s = _Solver(form, form_id)
    in_group = {n for g in form.repeat_groups for slot in g.slots for n in slot}
    mapping = FormMapping(
        form_fingerprint=form.fingerprint,
        form_name=form.title,
        compiled_at=(now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        copy_sections=s.copy_sections,
    )
    mapping.compiler.provider = "keys-solver"
    mapping.compiler.model = f"{form_id} answer key + sample profiles"
    unmapped: list[Unmapped] = []

    for f in form.fields:
        if f.name in in_group:
            continue
        if f.type in ("signature", "button"):
            unmapped.append(Unmapped(f.name, "signed by hand; never filled from a profile"))
            continue
        obs = [(pid, None, s.golden[pid].get(f.name, "")) for pid in s.pids]
        matches = s.solve(obs, f, s.base_paths)
        relaxed = False
        support0 = sum(1 for o in obs if o[2] not in ("", False, None))
        if not matches and support0 >= 2:
            matches = s.solve(obs, f, s.base_paths, relaxed=True)
            relaxed = bool(matches)
        if not matches:
            nonblank = any(o[2] not in ("", False, None) for o in obs)
            unmapped.append(
                Unmapped(
                    f.name,
                    "no single path and transform reproduces the answer key"
                    if nonblank
                    else "blank in every sample profile; no data to learn a binding from",
                )
            )
            continue
        (path, name, params), conf, note = s.pick(matches, f)
        support = sum(1 for o in obs if o[2] not in ("", False, None))
        if conf == "high" and support < 2:
            conf, note = "medium", "only one sample profile exercises this field"
        if relaxed:
            conf, note = (
                "low",
                "matches every filled answer in the key but fills some fields the key leaves blank",
            )
        mapping.field_bindings.append(
            FieldBinding(
                f.name,
                profile_path=path,
                transform=name,
                params=params,
                confidence=conf,
                notes=note,
            )
        )

    for g in form.repeat_groups:
        found: dict[str, list] = {}
        for role in g.roles:
            col = g.roles.index(role)
            fobj = next(x for x in form.fields if x.name == g.slots[0][col])
            obs = [
                (pid, k, s.golden[pid].get(slot[col], ""))
                for pid in s.pids
                for k, slot in enumerate(g.slots)
            ]
            paths = []
            for p in s.paths:
                if "[i]" not in p:
                    continue
                head, tail = p.rsplit("[i]", 1)
                paths.append(head.replace("[i]", "[0]") + "[i]" + tail)
            found[role] = (s.solve(obs, fobj, list(dict.fromkeys(paths))), fobj)
        votes = Counter(m[0].rsplit("[i]", 1)[0] for ms, _ in found.values() for m in ms[:1])
        if not votes:
            for slot in g.slots:
                unmapped += [Unmapped(n, "table is blank in every sample profile") for n in slot]
            continue
        array = votes.most_common(1)[0][0]
        gb = RepeatGroupBinding(g.group_id, array=array, confidence="high")
        for role, (ms, fobj) in found.items():
            ms = [m for m in ms if m[0].rsplit("[i]", 1)[0] == array]
            if not ms:
                gb.unmapped_roles.append(role)
                continue
            (path, name, params), conf, note = s.pick(ms, fobj)
            gb.roles.append(
                RoleBinding(
                    role,
                    profile_path=path,
                    transform=name,
                    params=params,
                    confidence=conf,
                    notes=note,
                )
            )
        if any(r.confidence == "low" for r in gb.roles):
            gb.confidence = "low"
        mapping.repeat_group_bindings.append(gb)

    mapping.unmapped_fields = unmapped
    mapping.issues = validate_mapping(mapping, form)
    return mapping
