"""Compile a form: chunk it, ask a model for bindings, validate every one, keep the good ones.

Nothing a model returns is accepted silently. Each binding goes through
formpilot.compile.validate; a binding with any error is dropped, its field is
listed as unmapped with the reason, and the problem is recorded as an issue in the
mapping so the reviewer (milestone 4) sees it.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime

from formpilot.compile.client import ModelClient, ModelError
from formpilot.compile.models import (
    FieldBinding,
    FormMapping,
    Issue,
    RepeatGroupBinding,
    RoleBinding,
    Unmapped,
)
from formpilot.compile.prompt import (
    Chunk,
    build_system_prompt,
    estimate_tokens,
    plan_chunks,
)
from formpilot.compile.validate import (
    check_field_binding,
    check_group_binding,
    err,
    has_errors,
    warn,
)
from formpilot.extract.models import FormStructure


@dataclass
class ChunkReport:
    chunk_id: str
    fields: int
    groups: int
    prompt_chars: int
    est_input_tokens: int  # system + user prompt
    ok: bool = True


@dataclass
class DryRun:
    system_chars: int
    system_tokens: int
    chunks: list[ChunkReport]

    @property
    def total_input_tokens(self) -> int:
        return sum(c.est_input_tokens for c in self.chunks)

    @property
    def est_output_tokens(self) -> int:
        # about 45 output tokens per field binding
        return 45 * sum(c.fields for c in self.chunks)


def dry_run(
    form: FormStructure, sections: list[str] | None = None, max_fields: int | None = None
) -> DryRun:
    """Plan the chunks and size the prompts. No network, no model."""
    system = build_system_prompt()
    chunks = plan_chunks(form, sections, **({"max_fields": max_fields} if max_fields else {}))
    st = estimate_tokens(system)
    return DryRun(
        len(system),
        st,
        [
            ChunkReport(
                c.chunk_id,
                len(c.fields),
                len(c.groups),
                len(c.user_prompt),
                st + estimate_tokens(c.user_prompt),
            )
            for c in chunks
        ],
    )


@dataclass
class CompileResult:
    mapping: FormMapping
    failed_chunks: list[str] = field(default_factory=list)


_FIELD_KEYS = {
    "field_name",
    "profile_path",
    "paths",
    "literal",
    "same_as",
    "transform",
    "params",
    "confidence",
    "notes",
}
_ROLE_KEYS = {"role", "profile_path", "paths", "transform", "params", "confidence", "notes"}
_GROUP_KEYS = {"group_id", "array", "roles", "unmapped_roles", "confidence", "notes"}


def _pick(d: dict, keys: set[str], where: str, issues: list[Issue]) -> dict:
    extra = sorted(set(d) - keys)
    if extra:
        issues.append(warn(where, f"ignored unknown key(s): {', '.join(extra)}"))
    out = {k: v for k, v in d.items() if k in keys}
    if out.get("params") is None:
        out.pop("params", None)
    if out.get("transform") is None:
        out.pop("transform", None)
    if "confidence" not in out:
        out["confidence"] = "low"
    return out


def _parse_chunk_reply(data, chunk: Chunk, form: FormStructure):
    """-> (field bindings, group bindings, unmapped, issues) for one chunk's reply."""
    issues: list[Issue] = []
    fbs: list[FieldBinding] = []
    gbs: list[RepeatGroupBinding] = []
    unmapped: list[Unmapped] = []
    cid = f"chunk:{chunk.chunk_id}"
    if not isinstance(data, dict):
        return fbs, gbs, unmapped, [err(cid, "reply was not a JSON object")]
    names = chunk.field_names
    group_ids = {g.group_id for g in chunk.groups}
    groups = {g.group_id: g for g in form.repeat_groups}

    for raw in data.get("field_bindings") or []:
        if not isinstance(raw, dict) or not isinstance(raw.get("field_name"), str):
            issues.append(err(cid, "a field binding has no field_name"))
            continue
        where = f"field:{raw['field_name']}"
        if raw["field_name"] not in names:
            issues.append(err(where, "not a field of this chunk"))
            continue
        try:
            fbs.append(FieldBinding(**_pick(raw, _FIELD_KEYS, where, issues)))
        except TypeError as e:
            issues.append(err(where, f"malformed binding: {e}"))

    for raw in data.get("repeat_group_bindings") or []:
        if not isinstance(raw, dict) or raw.get("group_id") not in group_ids:
            issues.append(
                err(
                    cid,
                    f"repeat group binding for a group not in this chunk: {raw.get('group_id') if isinstance(raw, dict) else raw!r}",
                )
            )
            continue
        where = f"group:{raw['group_id']}"
        try:
            roles = [
                RoleBinding(**_pick(r, _ROLE_KEYS, where, issues)) for r in raw.get("roles") or []
            ]
            g = {
                **_pick({k: v for k, v in raw.items() if k != "roles"}, _GROUP_KEYS, where, issues)
            }
            gbs.append(RepeatGroupBinding(roles=roles, **g))
        except (TypeError, AttributeError) as e:
            issues.append(err(where, f"malformed group binding: {e}"))

    for raw in data.get("unmapped") or []:
        if not isinstance(raw, dict):
            continue
        reason = str(raw.get("reason") or "no reason given")
        if isinstance(raw.get("field_name"), str) and raw["field_name"] in names:
            unmapped.append(Unmapped(raw["field_name"], reason))
        elif raw.get("group_id") in groups and raw["group_id"] in group_ids:
            unmapped += [
                Unmapped(n, f"group {raw['group_id']}: {reason}")
                for slot in groups[raw["group_id"]].slots
                for n in slot
            ]
        else:
            issues.append(warn(cid, f"unmapped entry for an unknown field/group: {raw}"))
    return fbs, gbs, unmapped, issues


def compile_form(
    form: FormStructure,
    client: ModelClient,
    *,
    sections: list[str] | None = None,
    max_fields: int | None = None,
    progress: Callable[[str], None] | None = None,
    now: datetime | None = None,
    jobs: int = 1,
) -> CompileResult:
    system = build_system_prompt()
    chunks = plan_chunks(form, sections, **({"max_fields": max_fields} if max_fields else {}))
    mapping = FormMapping(
        form_fingerprint=form.fingerprint,
        form_name=form.title,
        compiled_at=(now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    info = mapping.compiler
    info.provider, info.model, info.chunks = client.provider, client.model, len(chunks)
    result = CompileResult(mapping)
    bound: set[str] = set()
    bound_groups: set[str] = set()
    unmapped: dict[str, str] = {}

    def _apply_reply(chunk, cid, reply):
        info.calls += 1
        info.input_tokens += reply.input_tokens
        info.output_tokens += reply.output_tokens
        info.latency_ms += reply.latency_ms
        info.model = reply.model or info.model

        fbs, gbs, um, issues = _parse_chunk_reply(reply.parsed, chunk, form)
        mapping.issues += issues
        for b in fbs:
            problems = check_field_binding(b, form)
            mapping.issues += problems
            if b.field_name in bound:
                mapping.issues.append(
                    err(f"field:{b.field_name}", "bound more than once; kept the first")
                )
            elif not has_errors(problems):
                mapping.field_bindings.append(b)
                bound.add(b.field_name)
            else:
                unmapped.setdefault(
                    b.field_name,
                    "dropped: " + "; ".join(i.message for i in problems if i.level == "error"),
                )
        for g in gbs:
            problems = check_group_binding(g, form)
            mapping.issues += problems
            if g.group_id in bound_groups:
                mapping.issues.append(
                    err(f"group:{g.group_id}", "bound more than once; kept the first")
                )
            elif not has_errors(problems):
                mapping.repeat_group_bindings.append(g)
                bound_groups.add(g.group_id)
            else:
                grp = next(x for x in form.repeat_groups if x.group_id == g.group_id)
                why = (
                    "dropped: " + "; ".join(i.message for i in problems if i.level == "error")[:300]
                )
                for slot in grp.slots:
                    for fname in slot:
                        unmapped.setdefault(fname, f"group {g.group_id} {why}")
        for u in um:
            unmapped.setdefault(u.field_name, u.reason)

    def call(n: int, chunk):
        if progress:
            progress(f"[{n}/{len(chunks)}] {chunk.chunk_id}: {len(chunk.fields)} fields")
        try:
            return client.complete_json(system, chunk.user_prompt)
        except ModelError as e:
            return e

    # Model calls may run in parallel (jobs > 1); replies are applied in chunk order,
    # so the mapping is the same whatever the order they finish in.
    pool = ThreadPoolExecutor(max_workers=max(1, jobs))
    futures = [pool.submit(call, n, c) for n, c in enumerate(chunks, start=1)]
    try:
        for chunk, future in zip(chunks, futures, strict=True):
            cid = f"chunk:{chunk.chunk_id}"
            reply = future.result()
            if isinstance(reply, ModelError):
                e = reply
                mapping.issues.append(err(cid, f"model call failed: {e}"))
                result.failed_chunks.append(chunk.chunk_id)
                for f in chunk.fields:
                    unmapped.setdefault(f.name, "compile failed for this section")
                if "HTTP 401" in str(e) or "HTTP 403" in str(e):
                    break  # a bad key will fail every chunk; stop early
                continue
            _apply_reply(chunk, cid, reply)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)

    covered = set(bound) | {
        n
        for g in form.repeat_groups
        if g.group_id in bound_groups
        for slot in g.slots
        for n in slot
    }
    silent = 0
    for chunk in chunks:
        for f in chunk.fields:
            if f.name not in covered and f.name not in unmapped:
                unmapped[f.name] = "the model did not address this field"
                silent += 1
    if silent:
        mapping.issues.append(
            warn("mapping", f"the model skipped {silent} field(s); they are listed as unmapped")
        )
    mapping.unmapped_fields = [Unmapped(n, r) for n, r in unmapped.items() if n not in covered]
    return result
