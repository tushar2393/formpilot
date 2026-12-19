"""Strict validation of a mapping against the form, the profile schema and the transforms.

Nothing a model proposes is trusted: a binding is only kept if its field exists on
the form, its profile paths exist in provider_profile.v1.json, its transform exists
with valid parameters, the transform's output fits the field type, and a dry run
on the sample profiles doesn't fail.
"""

from __future__ import annotations

import re
from functools import cache

from formpilot.compile.models import (
    CONFIDENCE,
    FieldBinding,
    FormMapping,
    Issue,
    RepeatGroupBinding,
)
from formpilot.extract.models import FormField, FormStructure
from formpilot.schema import paths as profile_paths
from formpilot.schema import provider_schema, sample_profiles
from formpilot.transforms import CATALOG, Blank, TransformError, apply_transform, validate_params

_NUMERIC_INDEX = re.compile(r"\[\d+\]")


@cache
def _schema_paths() -> frozenset[str]:
    return frozenset(profile_paths.schema_paths(provider_schema()))


@cache
def _profiles() -> tuple[tuple[str, dict], ...]:
    return tuple(sample_profiles().items())


def err(where: str, message: str) -> Issue:
    return Issue("error", where, message)


def warn(where: str, message: str) -> Issue:
    return Issue("warning", where, message)


def check_path(path: str, *, repeating: bool | None, where: str) -> list[Issue]:
    """repeating=True requires [i]; False forbids it; None allows either."""
    try:
        profile_paths.parse(path)
    except profile_paths.PathError as e:
        return [err(where, f"bad profile path {path!r}: {e}")]
    normalised = _NUMERIC_INDEX.sub("[i]", path)
    if normalised not in _schema_paths():
        return [err(where, f"profile path {path!r} is not in the provider profile schema")]
    has_i = profile_paths.is_repeating(path)
    if repeating is False and has_i:
        return [err(where, f"{path!r} uses [i], which only repeat-group bindings may do")]
    if repeating is True and not has_i:
        return [err(where, f"{path!r} must contain [i] inside a repeat group")]
    return []


def check_transform(name: str, params: dict, where: str) -> list[Issue]:
    if name not in CATALOG:
        return [err(where, f"unknown transform {name!r}; valid: {', '.join(sorted(CATALOG))}")]
    try:
        validate_params(name, params)
    except TransformError as e:
        return [err(where, str(e))]
    return []


def _sample_value(path: str, profile: dict, slot: int):
    return profile_paths.get(profile, path, slot=slot)


def check_source_and_transform(
    *,
    where: str,
    f: FormField | None,
    profile_path: str | None,
    paths: list[str] | None,
    literal: str | bool | None,
    same_as: str | None,
    transform: str,
    params: dict,
    confidence: str,
    repeating: bool | None,
    form: FormStructure | None = None,
) -> list[Issue]:
    issues: list[Issue] = []
    if confidence not in CONFIDENCE:
        issues.append(err(where, f"confidence must be one of {CONFIDENCE}, got {confidence!r}"))
    given = [x for x in (profile_path, paths, literal, same_as) if x is not None]
    if len(given) != 1:
        return issues + [err(where, "give exactly one of profile_path, paths, literal, same_as")]

    issues += check_transform(transform, params, where)
    known = transform in CATALOG
    if paths is not None:
        if transform != "concat":
            issues.append(err(where, "paths (a list) is only for the concat transform"))
        if not paths:
            issues.append(err(where, "paths is empty"))
        for p in paths:
            issues += check_path(p, repeating=repeating, where=where)
    elif transform == "concat":
        issues.append(err(where, "concat needs paths, a list of profile paths"))
    if profile_path is not None:
        issues += check_path(profile_path, repeating=repeating, where=where)
    if literal is not None or same_as is not None:
        if transform != "as_is":
            issues.append(err(where, "literal and same_as values take no transform"))
    if same_as is not None and form is not None:
        names = {x.name for x in form.fields}
        if same_as not in names:
            issues.append(err(where, f"same_as refers to unknown field {same_as!r}"))
        elif f is not None and same_as == f.name:
            issues.append(err(where, "a field cannot be same_as itself"))

    if f is not None and known:
        out = CATALOG[transform].output if literal is None and same_as is None else None
        if f.type in ("signature", "button"):
            issues.append(err(where, f"{f.type} fields are never filled from a profile"))
        elif f.type == "checkbox":
            if literal is not None and not isinstance(literal, bool):
                issues.append(err(where, "a checkbox literal must be true or false"))
            elif out == "text":
                issues.append(
                    err(where, f"checkbox needs a checkbox_* transform, not {transform!r}")
                )
        else:
            if isinstance(literal, bool):
                issues.append(err(where, f"a {f.type} field needs a text literal, not a boolean"))
            elif out == "checkbox":
                issues.append(
                    err(
                        where,
                        f"{transform!r} yields a checkbox value, but this is a {f.type} field",
                    )
                )
            if (
                isinstance(literal, str)
                and f.options
                and f.type in ("radio", "combobox", "listbox")
                and literal not in f.options
            ):
                issues.append(warn(where, f"literal {literal!r} is not one of {f.options}"))
    if any(i.level == "error" for i in issues):
        return issues
    return issues + _dry_run(where, f, profile_path, paths, transform, params, repeating)


def _dry_run(where, f, profile_path, paths, transform, params, repeating) -> list[Issue]:
    """Run the transform on the sample profiles; failures are errors, oddities warnings."""
    if profile_path is None and paths is None:
        return []
    notes: list[str] = []
    for pid, profile in _profiles():
        if paths is not None:
            value = [_sample_value(p, profile, 0) for p in paths]
        else:
            value = _sample_value(profile_path, profile, 0)
        try:
            res = apply_transform(transform, value, params)
        except TransformError as e:
            return [err(where, f"dry run on profile {pid!r} failed: {e}")]
        except Exception as e:  # a transform choking on real data means a wrong binding
            return [err(where, f"dry run on profile {pid!r} raised {type(e).__name__}: {e}")]
        for w in res.warnings:
            notes.append(f"{pid}: {w}")
        v = res.value
        if f is None or v is Blank or isinstance(v, bool):
            continue
        if f.max_len and len(v) > f.max_len:
            notes.append(f"{pid}: value is {len(v)} characters but the field holds {f.max_len}")
        if f.type in ("radio", "combobox", "listbox") and f.options and v not in f.options:
            notes.append(f"{pid}: {v!r} is not an option ({f.options})")
    return [warn(where, n) for n in dict.fromkeys(notes)][:3]


# --------------------------------------------------------------------------- bindings


def check_field_binding(b: FieldBinding, form: FormStructure) -> list[Issue]:
    where = f"field:{b.field_name}"
    by_name = {f.name: f for f in form.fields}
    f = by_name.get(b.field_name)
    if f is None:
        return [err(where, "no such field on the form")]
    if f.group_id:
        return [err(where, f"belongs to repeat group {f.group_id}; bind the group instead")]
    return check_source_and_transform(
        where=where,
        f=f,
        profile_path=b.profile_path,
        paths=b.paths,
        literal=b.literal,
        same_as=b.same_as,
        transform=b.transform,
        params=b.params,
        confidence=b.confidence,
        repeating=False,
        form=form,
    )


def check_group_binding(g: RepeatGroupBinding, form: FormStructure) -> list[Issue]:
    where = f"group:{g.group_id}"
    group = next((x for x in form.repeat_groups if x.group_id == g.group_id), None)
    if group is None:
        return [err(where, "no such repeat group on the form")]
    issues: list[Issue] = []
    if g.confidence not in CONFIDENCE:
        issues.append(err(where, f"confidence must be one of {CONFIDENCE}"))
    issues += check_path(g.array, repeating=False, where=where)
    by_name = {f.name: f for f in form.fields}
    seen: set[str] = set()
    for r in g.roles:
        rwhere = f"{where}/{r.role}"
        if r.role not in group.roles:
            issues.append(err(rwhere, f"unknown role; the group's roles are {group.roles}"))
            continue
        if r.role in seen:
            issues.append(err(rwhere, "role bound twice"))
        seen.add(r.role)
        sources = [p for p in ([r.profile_path] if r.profile_path else []) + (r.paths or [])]
        for p in sources:
            if profile_paths.is_repeating(p) and profile_paths.array_prefix(p) != g.array:
                issues.append(err(rwhere, f"{p!r} walks a different array than {g.array!r}"))
        sample = by_name[group.slots[0][group.roles.index(r.role)]]
        issues += check_source_and_transform(
            where=rwhere,
            f=sample,
            profile_path=r.profile_path,
            paths=r.paths,
            literal=None,
            same_as=None,
            transform=r.transform,
            params=r.params,
            confidence=r.confidence,
            repeating=True,
        )
    for role in g.unmapped_roles:
        if role not in group.roles:
            issues.append(err(where, f"unmapped_roles lists unknown role {role!r}"))
    return issues


def has_errors(issues: list[Issue]) -> bool:
    return any(i.level == "error" for i in issues)


# --------------------------------------------------------------------------- whole mapping


def validate_mapping(mapping: FormMapping, form: FormStructure) -> list[Issue]:
    """Every problem in a mapping, as issues. An empty list means it is consistent."""
    issues: list[Issue] = []
    if mapping.form_fingerprint != form.fingerprint:
        issues.append(err("mapping", "form_fingerprint does not match this PDF's structure"))

    names = {f.name for f in form.fields}
    bound: dict[str, str] = {}
    for b in mapping.field_bindings:
        if b.field_name in bound:
            issues.append(err(f"field:{b.field_name}", "bound more than once"))
        bound[b.field_name] = "field_bindings"
        issues += check_field_binding(b, form)

    group_ids: set[str] = set()
    for g in mapping.repeat_group_bindings:
        if g.group_id in group_ids:
            issues.append(err(f"group:{g.group_id}", "bound more than once"))
        group_ids.add(g.group_id)
        issues += check_group_binding(g, form)

    grouped = {
        n
        for grp in form.repeat_groups
        if grp.group_id in group_ids
        for slot in grp.slots
        for n in slot
    }
    for u in mapping.unmapped_fields:
        if u.field_name not in names:
            issues.append(err(f"field:{u.field_name}", "unmapped_fields lists an unknown field"))
        elif u.field_name in bound or u.field_name in grouped:
            issues.append(err(f"field:{u.field_name}", "is both bound and listed as unmapped"))

    accounted = set(bound) | grouped | {u.field_name for u in mapping.unmapped_fields}
    missing = [f.name for f in form.fields if f.name not in accounted]
    if missing:
        issues.append(
            warn(
                "mapping",
                f"{len(missing)} field(s) neither bound nor unmapped: {', '.join(missing[:8])}",
            )
        )
    return issues
