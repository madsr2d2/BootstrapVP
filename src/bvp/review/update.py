"""Guarded write path for agent-assisted review updates.

Agents must never hand-edit ``requirements.toml`` or verdict JSONs during review.
All Requirement mutations (``requirement``, ``add``, ``merge``, ``delete``, ``scope``)
pass through one shared deterministic verifier that enforces:
  1. Pydantic schema & referential integrity (``RequirementsFile``, ``Permission`` refs).
  2. Human-only acceptance (added/edited/merged Requirements always return to ``needs_review``).
  3. Full citation grounding & deterministic ``pages`` recomputation.
  4. ``frozen`` numbering discipline (contiguous ``R1..RN`` while unfrozen; stable monotonic IDs once frozen).
  5. Atomic canonical serialization and live browser refresh notification.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

from pydantic import ValidationError

from bvp.conversion.cli import DEFAULT_OUT as DEFAULT_CONVERSION
from bvp.conversion.formula_review import (
    FormulaProposal,
    build_formula_registry,
    fingerprint as formula_fingerprint,
    load_formula_proposals,
)
from bvp.conversion.specification_profile import (
    load_specification_profile,
    recorded_specification_profile,
)
from bvp.conversion.table_registry import build_table_registry
from bvp.conversion.table_review import (
    TableProposal,
    fingerprint as table_fingerprint,
    load_table_proposals,
)
from bvp.conversion.text_layer import load_text_layer
from bvp.lines import Lines
from bvp.mining.chunks import Chunk
from bvp.mining.chunks_cli import DEFAULT_OUT as DEFAULT_CHUNKS
from bvp.mining.grounding import Citable, ground
from bvp.mining.requirements import (
    ClauseOf,
    DerivedRequirement,
    GroundedRequirement,
    KeptQuestion,
    Requirement,
    RequirementsFile,
    Scope,
    describe,
    read_requirements,
    cites_in,
    decided_in,
    requirements_lock,
    write_requirements,
    _derived,
)
from bvp.mining.sources import sync_sources
from bvp.paths import resolve_workspace

_LEGACY_FIELD_MAP: dict[str, str] = {
    "cites": "from",
    "when": "trigger",
    "parameters": "coverage",
    "internal": "white_box_signals",
}
_ALLOWED_REQ_FIELDS = frozenset(
    {"name", "rule", "strength", "monitor", "white_box_signals", "trigger", "coverage", "from"}
    | set(_LEGACY_FIELD_MAP)
)
_PROTECTED_REQ_FIELDS = frozenset(
    {"id", "pages", "status", "rejection_reason", "review_note", "scope", "scope_reason"}
)


def notify_refresh(host: str = "127.0.0.1", port: int = 8765) -> bool:
    """Best-effort nudge to a running review server so browsers refresh immediately."""
    req = urllib.request.Request(f"http://{host}:{port}/api/refresh", data=b"{}", method="POST")
    try:
        with urllib.request.urlopen(req, timeout=1.5):
            return True
    except OSError:
        return False


def _load_citable(file: RequirementsFile, chunks_dir: Path, conversion_dir: Path) -> Citable | Lines:
    if file.source:
        return Lines(file.source)
    profile = recorded_specification_profile(conversion_dir)
    if profile is None:
        raise ValueError(f"No Specification profile in {conversion_dir}: run bvp convert first.")
    chunk_files = sorted(chunks_dir.glob("*.json")) if chunks_dir.exists() else []
    if not chunk_files:
        raise ValueError(f"No Chunk files in {chunks_dir}: run bvp chunks first.")
    chunks = [Chunk.model_validate_json(p.read_text()) for p in chunk_files]
    return Citable(chunks, profile.normative_vocabulary)


def _sync(file: RequirementsFile, citable: Citable | Lines) -> dict[str, list[str]]:
    return {} if isinstance(citable, Lines) else sync_sources(file, citable.fingerprints)


def _clause_of(citable: Citable | Lines) -> ClauseOf:
    return (lambda _: None) if isinstance(citable, Lines) else citable.clause_of


def _stale_warnings(stale: dict[str, list[str]], renamed: dict[str, str] | None = None) -> list[str]:
    """Warnings for other Requirements reopened because their cited source changed."""
    return [
        f"{renamed.get(rid, rid) if renamed else rid}: source changed "
        f"({', '.join(cites)}), to review again"
        for rid, cites in stale.items()
    ]


def _normalize_patch(patch: dict[str, object]) -> dict[str, object]:
    protected = _PROTECTED_REQ_FIELDS & set(patch)
    if protected:
        names = ", ".join(sorted(protected))
        raise ValueError(
            f"Cannot set protected field(s) directly: {names}. "
            "Use the dedicated scope/reject commands; only the human clicking Accept can accept."
        )
    unknown = set(patch) - _ALLOWED_REQ_FIELDS
    if unknown:
        raise ValueError(f"Unknown Requirement field(s): {', '.join(sorted(unknown))}")
    out: dict[str, object] = {}
    for k, v in patch.items():
        canonical = _LEGACY_FIELD_MAP.get(k, k)
        if canonical in out:
            raise ValueError(f"Pass either '{canonical}' or its alias '{k}', not both.")
        out[canonical] = v
    return out


def _ground_one(
    key: str, derived: dict[str, object], citable: Citable | Lines
) -> tuple[GroundedRequirement, list[str]]:
    if isinstance(citable, Lines):
        return citable.ground(key, derived), []
    try:
        DerivedRequirement.model_validate(derived)
    except ValidationError as error:
        raise ValueError(f"Invalid Requirement fields: {describe(error)}") from error

    grounded, findings = ground({"requirements": [{"id": key} | derived]}, citable)
    hard = [f for f in findings if f.about == key and f.kind in ("refused", "citation")]
    if hard or not grounded.requirements:
        details = "; ".join(f.message for f in hard) or "requirement failed grounding"
        raise ValueError(f"Grounding refused {key}: {details}")

    warnings = [
        f"{f.kind}: {f.message}"
        for f in findings
        if f.about == key and f.kind in ("strength", "value")
    ]
    return grounded.requirements[0], warnings


def _commit_requirements(
    req_path: Path,
    req_file: RequirementsFile,
    *,
    clause_of: ClauseOf | None = None,
    renumber: bool = False,
) -> dict[str, str]:
    """Unified deterministic verifier and atomic writer for all ``requirements.toml`` edits."""
    renamed: dict[str, str] = {}
    if renumber and not req_file.frozen:
        if clause_of is None:
            raise ValueError("clause_of is required to renumber an unfrozen requirements file.")
        renamed = req_file._number_in_order(clause_of)
    try:
        validated = RequirementsFile.model_validate(req_file.model_dump(by_alias=True))
    except ValidationError as error:
        raise ValueError(f"RequirementsFile invariant failed: {describe(error)}") from error
    write_requirements(req_path, validated)
    return renamed


def _read_existing(req_path: Path) -> RequirementsFile:
    if not req_path.exists():
        raise ValueError(f"Requirements file not found: {req_path}")
    return read_requirements(req_path)


def _question_at(req_file: RequirementsFile, index: int) -> KeptQuestion:
    if not 1 <= index <= len(req_file.question):
        raise ValueError(f"Question index {index} out of range (1..{len(req_file.question)}).")
    return req_file.question[index - 1]


def _follows(req_file: RequirementsFile, index: int | None, req_ids: list[str]) -> None:
    """Note on question ``index``, if one is given, that ``req_ids`` were edited to follow its answer."""
    if index is None:
        return
    question = _question_at(req_file, index)
    if not question.answer.strip():
        raise ValueError(f"Question {index} has no answer yet: record it before editing what it affects.")
    question.follow(req_ids)


def _must_change(index: int | None, before: Requirement, after: Requirement) -> None:
    """Refuse an edit said to follow from an answer that leaves the Requirement as it was."""
    if index is None:
        return
    reviewed = ("scope", "scope_reason")
    rejected = after.status == "rejected" and before.status != "rejected"
    if not rejected and _derived(before) == _derived(after) and all(
        getattr(before, name) == getattr(after, name) for name in reviewed
    ):
        raise ValueError(
            f"This changes nothing in {before.id}. If the answer does not affect it, say why: "
            f"question --index {index} --not-affected {before.id}=REASON"
        )


def search_requirements(requirements: list[Requirement], terms: list[str]) -> dict[str, str]:
    """The text around the first of ``terms`` found in each Requirement that holds one, by ID."""
    found = {}
    for r in requirements:
        text = " ".join(" ".join([r.name, r.rule, r.trigger, *r.monitor, *r.coverage]).split())
        starts = [(at, term) for term in terms if (at := text.lower().find(term.lower())) >= 0]
        if starts:
            at, term = min(starts)
            found[r.id] = text[max(0, at - 80) : at + len(term) + 80]
    return found


def _keep_marks(before: list[Requirement], after: dict[str, object], patch: dict[str, object]) -> None:
    """Refuse an edit that loses the citations that stand in a rule, or that would have no effect on them."""
    marked = any(cites_in(r.rule) for r in before)
    if marked and not cites_in(str(after["rule"])):
        raise ValueError("The rule has lost its citations: put each, as [p12-7:9], right after the claim it carries.")
    if marked and "from" in patch:
        raise ValueError("What it cites stands in its rule, as [p12-7:9]: change it there, and leave out 'from'.")
    if marked and len(before) > 1 and "rule" not in patch:
        raise ValueError("Give the merged 'rule', with the citations of both in it.")


def _link(req_file: RequirementsFile, before: set[str], requirement: Requirement) -> list[str]:
    """Have the questions follow what the edited rule marks as decided; ``before`` is what it marked."""
    now = set(decided_in(requirement.rule))
    for name in now - before:
        _question_at(req_file, int(name[1:])).follow([requirement.id])
    for name in (lost := sorted(before - now)):
        question = _question_at(req_file, int(name[1:]))
        question.updated = [i for i in question.updated if i != requirement.id]
    return [f"{requirement.id} no longer rests on {name}: its rule has lost [decided {name}]" for name in lost]


def update_requirement(
    req_path: Path,
    req_id: str,
    *,
    patch: dict[str, object] | None = None,
    reject_reason: str | None = None,
    for_question: int | None = None,
    chunks_dir: Path = DEFAULT_CHUNKS,
    conversion_dir: Path = DEFAULT_CONVERSION,
) -> tuple[Requirement, list[str]]:
    """Apply a guarded update or permanent rejection to one Requirement."""
    if (patch is None) == (reject_reason is None):
        raise ValueError("Provide either a field patch or a rejection reason, not both.")
    with requirements_lock(req_path):
        req_file = _read_existing(req_path)
        idx = next((i for i, r in enumerate(req_file.requirement) if r.id == req_id), None)
        if idx is None:
            raise ValueError(f"Requirement {req_id!r} not found in {req_path}")
        existing = req_file.requirement[idx]

        if reject_reason is not None:
            reason = reject_reason.strip()
            if not reason:
                raise ValueError("Rejection reason must not be empty.")
            updated = existing.model_copy(
                update={
                    "status": "rejected",
                    "rejection_reason": reason,
                    "review_note": "",
                    "stale_sources": [],
                }
            )
            stale: dict[str, list[str]] = {}
            try:
                citable = _load_citable(req_file, chunks_dir, conversion_dir)
            except ValueError:
                citable = None
            if isinstance(citable, Citable):
                stale = _sync(req_file, citable)
                stale.pop(existing.id, None)
                updated = updated.model_copy(
                    update={
                        "source_fingerprints": {
                            cited: citable.fingerprints.get(cited, "")
                            for cited in existing.cites
                        }
                    }
                )
            _must_change(for_question, existing, updated)
            req_file.requirement[idx] = updated
            _follows(req_file, for_question, [req_id])
            _commit_requirements(req_path, req_file)
            return updated, _stale_warnings(stale)

        assert patch is not None
        clean_patch = _normalize_patch(patch)
        if not clean_patch:
            raise ValueError("Patch must contain at least one field to update.")
        base = existing.model_dump(
            by_alias=True, exclude=set(_PROTECTED_REQ_FIELDS)
        )
        citable = _load_citable(req_file, chunks_dir, conversion_dir)
        _keep_marks([existing], base | clean_patch, clean_patch)
        gr, warnings = _ground_one(req_id, base | clean_patch, citable)

        stale = _sync(req_file, citable)
        stale.pop(existing.id, None)
        warnings += _stale_warnings(stale)
        updated = Requirement(
            id=existing.id,
            pages=gr.pages,
            status="needs_review",
            rejection_reason="",
            review_note="",
            scope=existing.scope,
            scope_reason=existing.scope_reason,
            source_fingerprints=gr.source_fingerprints,
            **gr.requirement.model_dump(),
        )
        _must_change(for_question, existing, updated)
        req_file.requirement[idx] = updated
        warnings += _link(req_file, set(decided_in(existing.rule)), updated)
        _follows(req_file, for_question, [req_id])
        _commit_requirements(req_path, req_file)
        return updated, warnings


def add_requirement(
    req_path: Path,
    *,
    data: dict[str, object],
    for_question: int | None = None,
    chunks_dir: Path = DEFAULT_CHUNKS,
    conversion_dir: Path = DEFAULT_CONVERSION,
) -> tuple[Requirement, list[str]]:
    """Add one newly authored Requirement, grounded and numbered per ``frozen``."""
    with requirements_lock(req_path):
        req_file = _read_existing(req_path)
        clean = _normalize_patch(data)
        citable = _load_citable(req_file, chunks_dir, conversion_dir)
        temp_id = f"R{req_file.last_number + 1}"
        gr, warnings = _ground_one(temp_id, clean, citable)

        stale = _sync(req_file, citable)
        req_file.last_number += 1
        added = Requirement(
            id=temp_id,
            pages=gr.pages,
            status="needs_review",
            rejection_reason="",
            review_note="",
            source_fingerprints=gr.source_fingerprints,
            **gr.requirement.model_dump(),
        )
        req_file.requirement.append(added)
        _link(req_file, set(), added)
        _follows(req_file, for_question, [temp_id])
        renamed = _commit_requirements(req_path, req_file, clause_of=_clause_of(citable), renumber=True)
        final_id = renamed.get(temp_id, temp_id)
        final = next(r for r in req_file.requirement if r.id == final_id)
        warnings += _stale_warnings(stale, renamed)
        return final, warnings


def merge_requirements(
    req_path: Path,
    keep_id: str,
    drop_ids: list[str],
    *,
    patch: dict[str, object],
    for_question: int | None = None,
    chunks_dir: Path = DEFAULT_CHUNKS,
    conversion_dir: Path = DEFAULT_CONVERSION,
) -> tuple[Requirement, list[str]]:
    """Merge ``drop_ids`` into ``keep_id``, rewiring Permissions and renumbering per ``frozen``."""
    if not drop_ids:
        raise ValueError("Specify at least one Requirement ID to merge into the kept ID.")
    unique_drops = list(dict.fromkeys(drop_ids))
    if keep_id in unique_drops:
        raise ValueError(f"Cannot merge {keep_id} into itself.")

    with requirements_lock(req_path):
        req_file = _read_existing(req_path)
        by_id = {r.id: r for r in req_file.requirement}
        for rid in [keep_id, *unique_drops]:
            if rid not in by_id:
                raise ValueError(f"Requirement {rid!r} not found in {req_path}")

        clean_patch = _normalize_patch(patch)
        kept = by_id[keep_id]
        base = kept.model_dump(by_alias=True, exclude=set(_PROTECTED_REQ_FIELDS))
        if "from" not in clean_patch:
            merged_cites = list(dict.fromkeys([*kept.cites, *(c for d in unique_drops for c in by_id[d].cites)]))
            base["from"] = merged_cites

        citable = _load_citable(req_file, chunks_dir, conversion_dir)
        _keep_marks([by_id[i] for i in (keep_id, *unique_drops)], base | clean_patch, clean_patch)
        gr, warnings = _ground_one(keep_id, base | clean_patch, citable)

        stale = _sync(req_file, citable)
        stale.pop(keep_id, None)
        merged = Requirement(
            id=keep_id,
            pages=gr.pages,
            status="needs_review",
            rejection_reason="",
            review_note="",
            scope=kept.scope,
            scope_reason=kept.scope_reason,
            source_fingerprints=gr.source_fingerprints,
            **gr.requirement.model_dump(),
        )
        drop_set = set(unique_drops)
        req_file.requirement = [
            merged if r.id == keep_id else r
            for r in req_file.requirement
            if r.id not in drop_set
        ]
        req_file.permission = [
            p.model_copy(
                update={"requirements": list(dict.fromkeys(keep_id if i in drop_set else i for i in p.requirements))}
            )
            for p in req_file.permission
        ]
        into = {r.id: r.id for r in req_file.requirement} | dict.fromkeys(unique_drops, keep_id)
        req_file.rename_in_questions(into)
        warnings += _link(req_file, {n for i in (keep_id, *unique_drops) for n in decided_in(by_id[i].rule)}, merged)
        for question in req_file.question:
            question.reopen({keep_id})
        _follows(req_file, for_question, [keep_id])
        renamed = _commit_requirements(req_path, req_file, clause_of=_clause_of(citable), renumber=True)
        final_id = renamed.get(keep_id, keep_id)
        final = next(r for r in req_file.requirement if r.id == final_id)
        warnings += _stale_warnings(stale, renamed)
        return final, warnings


def delete_requirement(
    req_path: Path,
    req_id: str,
    *,
    for_question: int | None = None,
    chunks_dir: Path = DEFAULT_CHUNKS,
    conversion_dir: Path = DEFAULT_CONVERSION,
) -> dict[str, str]:
    """Delete one Requirement, pruning Permission refs and renumbering per ``frozen``."""
    with requirements_lock(req_path):
        req_file = _read_existing(req_path)
        if not any(r.id == req_id for r in req_file.requirement):
            raise ValueError(f"Requirement {req_id!r} not found in {req_path}")

        req_file.requirement = [r for r in req_file.requirement if r.id != req_id]
        req_file.permission = [
            p.model_copy(update={"requirements": [i for i in p.requirements if i != req_id]})
            for p in req_file.permission
        ]
        req_file.rename_in_questions({r.id: r.id for r in req_file.requirement})
        _follows(req_file, for_question, [])
        clause_of: ClauseOf | None = None
        if not req_file.frozen:
            clause_of = _clause_of(_load_citable(req_file, chunks_dir, conversion_dir))
        return _commit_requirements(req_path, req_file, clause_of=clause_of, renumber=True)


def set_requirement_scope(
    req_path: Path,
    req_ids: list[str],
    *,
    scope: Scope,
    reason: str = "",
    for_question: int | None = None,
) -> list[Requirement]:
    """Mark one or more Requirements as ``in_scope`` or ``out_of_scope`` without touching ``status``."""
    if not req_ids:
        raise ValueError("Provide at least one Requirement ID.")
    with requirements_lock(req_path):
        req_file = _read_existing(req_path)
        by_id = {r.id: i for i, r in enumerate(req_file.requirement)}
        for rid in req_ids:
            if rid not in by_id:
                raise ValueError(f"Requirement {rid!r} not found in {req_path}")

        cleaned_reason = reason.strip()
        updated: list[Requirement] = []
        for rid in dict.fromkeys(req_ids):
            idx = by_id[rid]
            req = req_file.requirement[idx].model_copy(
                update={"scope": scope, "scope_reason": cleaned_reason}
            )
            _must_change(for_question, req_file.requirement[idx], req)
            req_file.requirement[idx] = req
            updated.append(req)
        _follows(req_file, for_question, [r.id for r in updated])
        _commit_requirements(req_path, req_file)
        return updated


def update_question(
    req_path: Path,
    *,
    answer: str | None = None,
    index: int | None = None,
    question: str | None = None,
    to_check: list[str] | None = None,
    not_affected: dict[str, str] | None = None,
    recheck: bool = False,
    search: list[str] | None = None,
) -> KeptQuestion:
    """Record a discussed answer for one Open Question, or what checking its candidates found.

    ``to_check`` are candidates besides those that share a citation with the question;
    ``not_affected`` gives the reason for each one the answer leaves as it is. Without ``answer``
    the recorded one stays. A new answer has every candidate checked again, and so has ``recheck``.
    ``search`` are the terms the other Requirements were searched for. Only the human accepts.
    """
    if (index is None) == (question is None):
        raise ValueError("Provide either --index (1-based) or --question.")
    with requirements_lock(req_path):
        req_file = _read_existing(req_path)
        if index is not None:
            kept = _question_at(req_file, index)
        else:
            found = next((q for q in req_file.question if q.question == question), None)
            if found is None:
                raise ValueError(f"Open Question not found: {question!r}")
            kept = found

        known = {r.id for r in req_file.requirement}
        if unknown := [i for i in [*(to_check or []), *(not_affected or {})] if i not in known]:
            raise ValueError(f"Requirement {unknown[0]!r} not found in {req_path}")
        if answer is not None:
            kept.accepted = kept.accepted and kept.answer == answer.strip()
            kept.give(answer)
        if bare := [i for i, why in (not_affected or {}).items() if not why.strip()]:
            raise ValueError(f"Say why the answer does not affect {bare[0]}.")
        if linked := sorted(req_file.linked(req_file.question.index(kept) + 1) & set(not_affected or {})):
            raise ValueError(f"The rule of {linked[0]} marks a claim as decided by this question: edit the rule first.")
        terms = [" ".join(term.split()) for term in search or []]
        if any(len(term) < 3 for term in terms):
            raise ValueError("Search for terms of at least 3 characters.")
        if (to_check or not_affected or terms) and not kept.answer:
            raise ValueError("Record an answer before saying what it affects.")
        if recheck:
            kept.check_again({*kept.updated, *kept.not_affected})
            kept.searched = []
        kept.searched = list(dict.fromkeys([*kept.searched, *terms]))
        if to_check:
            done = {*kept.updated, *kept.not_affected}
            kept.to_check = list(dict.fromkeys([*kept.to_check, *(i for i in to_check if i not in done)]))
        if not_affected:
            kept.leave({i: why.strip() for i, why in not_affected.items()})
        kept.accepted = bool(kept.answer and kept.accepted)
        kept.checked = bool(kept.accepted and (kept.searched or kept.as_decided) and not kept.unchecked(req_file.requirement))
        _commit_requirements(req_path, req_file)
        return kept


def set_question(
    req_path: Path,
    *,
    index: int | None = None,
    data: dict[str, object] | None = None,
    chunks_dir: Path = DEFAULT_CHUNKS,
    conversion_dir: Path = DEFAULT_CONVERSION,
) -> KeptQuestion:
    """Add a question the agent answered itself, change the one at ``index``, or remove it if
    there is no ``data``.

    ``requirements`` are those written by the answer. The human has to accept it, again if it was
    accepted before. An answer the human gave is not changed here, nor is it removed.
    """
    with requirements_lock(req_path):
        req_file = _read_existing(req_path)
        old = _question_at(req_file, index) if index is not None else None
        if old and old.answer and not old.as_decided:
            raise ValueError(f"Question {index} has the user's own answer: change it with --answer.")
        if data is None:
            if old is None:
                raise ValueError("Say which one to remove with --index (1-based).")
            req_file.keep_questions([q for q in req_file.question if q is not old])
            _commit_requirements(req_path, req_file)
            return old
        fields = {"question", "context", "answer", "alternative", "requirements", "from"}
        if unknown := sorted(set(data) - fields):
            raise ValueError(f"Unknown question field(s): {', '.join(unknown)}")
        base = old.model_dump(by_alias=True, include={"question", "context", "answer", "alternative", "cites"}) if old else {}
        said = base | {"requirements": old.updated if old else []} | data
        rest_on_it = said.pop("requirements")
        if old and cites_in(old.context):
            if not cites_in(str(said["context"])):
                raise ValueError("The context has lost its citations: put each, as [p12-7:9], right after what it carries.")
            if "from" in data:
                raise ValueError("What it cites stands in its context, as [p12-7:9]: change it there, and leave out 'from'.")
        try:
            new = KeptQuestion.model_validate(
                said | {"decided": said.get("answer", ""), "updated": rest_on_it if said.get("answer") else []}
            )
        except ValidationError as error:
            raise ValueError(f"Invalid question: {describe(error)}") from error
        if index and (linked := sorted(req_file.linked(index) - set(new.updated))):
            raise ValueError(f"The rule of {linked[0]} marks a claim as decided by this question: edit the rule first.")
        if new.answer and not (new.alternative.strip() and new.context.strip() and new.updated):
            raise ValueError("An answer needs an alternative, the reason in 'context', and the 'requirements' written by it.")
        citable = _load_citable(req_file, chunks_dir, conversion_dir)
        if bad := [f"{i}: {why}" for i in new.cites if (why := citable.why_not(i))]:
            raise ValueError(f"Cannot be cited: {'; '.join(bad)}")
        if not new.cites:
            raise ValueError("Cite the text the question is about in 'from'.")
        if any(q.question == new.question for q in req_file.question if q is not old):
            raise ValueError("This question is asked already.")
        if old:
            req_file.question = [new if q is old else q for q in req_file.question]
        else:
            req_file.question.append(new)
        _commit_requirements(req_path, req_file)
        return new


def propose_table(
    proposals_path: Path,
    key: str,
    cells: list[list[str]],
    note: str,
    *,
    fingerprint: str,
) -> TableProposal:
    """Validate and save a Table proposal (never marks the Table verified)."""
    if not note.strip():
        raise ValueError("Provide a short --note explaining the proposed cells.")
    try:
        proposal = TableProposal(key=key, fingerprint=fingerprint, cells=cells, note=note.strip())
    except ValidationError as error:
        raise ValueError("; ".join(e["msg"] for e in error.errors())) from error
    proposals = load_table_proposals(proposals_path)
    proposals[key] = proposal
    proposals_path.parent.mkdir(parents=True, exist_ok=True)
    proposals_path.write_text(
        json.dumps([p.model_dump() for _, p in sorted(proposals.items())], indent=1, ensure_ascii=False)
        + "\n"
    )
    return proposal


def propose_formula(
    proposals_path: Path,
    key: str,
    latex: str,
    note: str,
    *,
    fingerprint: str,
) -> FormulaProposal:
    """Validate and save a Formula proposal (never marks the Formula verified)."""
    cleaned = latex.strip()
    if not cleaned or "$" in cleaned:
        raise ValueError("Write the formula's LaTeX without $.")
    if not note.strip():
        raise ValueError("Provide a short --note explaining the proposed LaTeX.")
    proposal = FormulaProposal(key=key, fingerprint=fingerprint, latex=cleaned, note=note.strip())
    proposals = load_formula_proposals(proposals_path)
    proposals[key] = proposal
    proposals_path.parent.mkdir(parents=True, exist_ok=True)
    proposals_path.write_text(
        json.dumps([p.model_dump() for _, p in sorted(proposals.items())], indent=1, ensure_ascii=False)
        + "\n"
    )
    return proposal


def _load_records(pdf: Path, spec_profile: Path):
    from bvp.review.cli import cached_records

    if not pdf.exists():
        raise ValueError(f"Specification PDF not found: {pdf}")
    layer = load_text_layer(pdf)
    profile = load_specification_profile(spec_profile)
    return cached_records(layer, profile, pdf), layer, profile


def _table_fingerprint_for(key: str, pdf: Path, spec_profile: Path) -> str:
    records, layer, profile = _load_records(pdf, spec_profile)
    tables = {t.key: t for t in build_table_registry(records, layer, profile)}
    if key not in tables:
        raise ValueError(f"Table {key!r} not found in converted registry.")
    return table_fingerprint(tables[key])


def _formula_fingerprint_for(key: str, pdf: Path, spec_profile: Path) -> str:
    records, layer, _ = _load_records(pdf, spec_profile)
    formulas = {f.key: f for f in build_formula_registry(records, layer)}
    if key not in formulas:
        raise ValueError(f"Formula {key!r} not found in converted registry.")
    return formula_fingerprint(formulas[key])


def _reasons(pairs: list[str]) -> dict[str, str]:
    """``R4=why`` pairs as a dict."""
    reasons = {}
    for pair in pairs:
        req_id, equals, why = pair.partition("=")
        if not equals or not why.strip():
            raise ValueError(f"Give each as ID=REASON, saying why the answer does not affect it: {pair!r}")
        reasons[req_id.strip()] = why.strip()
    return reasons


def _change_question(args: argparse.Namespace) -> None:
    if args.data_json or args.remove:
        if args.data_json and args.remove:
            raise ValueError("Give either --json or --remove.")
        data = _load_json_arg(args.data_json) if args.data_json else None
        if data is not None and not isinstance(data, dict):
            raise ValueError("--json must decode to a JSON object.")
        done = set_question(
            args.requirements, index=args.index, data=data, chunks_dir=args.chunks, conversion_dir=args.conversion
        )
        print(f"{'Removed' if data is None else 'Saved'} question: {done.question[:80]}")
        print(f"Requirements concerned: {', '.join(done.updated) or 'none'}")
        return
    kept = update_question(
        args.requirements, answer=args.answer, index=args.index, question=args.question,
        to_check=args.to_check, not_affected=_reasons(args.not_affected),
        recheck=args.recheck, search=args.search,
    )
    print(f"Updated Open Question: {kept.question[:80]}")
    if not kept.answer:
        return
    requirements = read_requirements(args.requirements).requirement
    left = kept.unchecked(requirements)
    if args.search:
        found = search_requirements(requirements, args.search)
        listed = kept.candidates(requirements)
        names = {r.id: r.name for r in requirements}
        others = {i: text for i, text in found.items() if i not in listed}
        print(f"{len(found)} Requirements hold one of the terms, {len(others)} of them not listed for this question:")
        for i, text in others.items():
            print(f"  {i} {names[i]}: ...{text}...")
        print("Read those that may be affected and edit the ones that are (--for-question). The others need no reason.")
    if args.not_affected or args.search:
        print(f"Still to check: {', '.join(left)}" if left else "Every candidate is checked.")
        if not kept.searched:
            print("Still to do: --search TERM..., for affected Requirements that cite other passages.")
        return
    print(
        "Now carry the answer through, without waiting for the user. These Requirements MAY be affected; "
        "judge each against the answer:"
        if left else "No Requirement cites the same passages."
    )
    for r in requirements:
        if r.id in left:
            print(f"  {r.id} {r.name} [{r.strength}]\n    rule: {r.rule}\n    trigger: {r.trigger}")
            if r.coverage:
                print(f"    coverage: {'; '.join(r.coverage)}")
    print(
        "- Affected: edit it with `bvp review update requirement|merge|delete|scope ... --for-question <N>`.\n"
        "- Not affected: `bvp review update question --index <N> --not-affected R4=\"why\" R7=\"why\"`.\n"
        "- Then search all Requirements by topic: `bvp review update question --index <N> --search \"term\" \"other term\"`, "
        "and edit those affected the same way. The user cannot accept before this is done."
    )


def _load_json_arg(raw: str) -> object:
    text = sys.stdin.read() if raw == "-" else raw
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON: {error}") from error


def _add_req_paths(
    parser: argparse.ArgumentParser,
    default_req: Path,
    default_chunks: Path = DEFAULT_CHUNKS,
    default_conversion: Path = DEFAULT_CONVERSION,
) -> None:
    parser.add_argument("--requirements", type=Path, default=default_req)
    parser.add_argument("--chunks", type=Path, default=default_chunks)
    parser.add_argument("--conversion", type=Path, default=default_conversion)


def main(argv: list[str] | None = None) -> int:
    ws = resolve_workspace()

    parser = argparse.ArgumentParser(
        prog="bvp review update",
        description="Guarded write path for agent-assisted review edits (validates, grounds, and refreshes UI).",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    sub = parser.add_subparsers(dest="kind", required=True)

    p_req = sub.add_parser("requirement", help="Update or permanently reject one Requirement")
    p_req.add_argument("id", help="Requirement ID (e.g. R14)")
    p_req.add_argument("--json", dest="patch_json", help="JSON object of fields to update, or '-' for stdin")
    p_req.add_argument("--reject", action="store_true", help="Permanently reject this Requirement")
    p_req.add_argument("--reason", default="", help="Required with --reject")
    _add_req_paths(p_req, ws.requirements, ws.chunks, ws.conversion)

    p_add = sub.add_parser("add", help="Add one new grounded Requirement")
    p_add.add_argument("--json", dest="data_json", required=True, help="JSON object for the new Requirement, or '-' for stdin")
    _add_req_paths(p_add, ws.requirements, ws.chunks, ws.conversion)

    p_merge = sub.add_parser("merge", help="Merge one or more Requirements into a kept Requirement")
    p_merge.add_argument("keep_id", help="Requirement ID to keep")
    p_merge.add_argument("drop_ids", nargs="+", help="Requirement ID(s) to absorb and remove")
    p_merge.add_argument("--json", dest="patch_json", default="{}", help="JSON object of merged fields, or '-' for stdin")
    _add_req_paths(p_merge, ws.requirements, ws.chunks, ws.conversion)

    p_del = sub.add_parser("delete", help="Delete one Requirement (renumbers R1..RN while unfrozen)")
    p_del.add_argument("id", help="Requirement ID to delete")
    _add_req_paths(p_del, ws.requirements, ws.chunks, ws.conversion)

    p_scope = sub.add_parser("scope", help="Mark Requirement(s) as in_scope or out_of_scope")
    p_scope.add_argument("ids", nargs="+", help="Requirement ID(s)")
    scope_group = p_scope.add_mutually_exclusive_group(required=True)
    scope_group.add_argument("--in-scope", action="store_true")
    scope_group.add_argument("--out-of-scope", action="store_true")
    p_scope.add_argument("--reason", default="", help="Optional reason (e.g. deferred feature)")
    p_scope.add_argument("--requirements", type=Path, default=ws.requirements)

    for edits in (p_req, p_add, p_merge, p_del, p_scope):
        edits.add_argument(
            "--for-question", type=int, metavar="N",
            help="1-based index of the answered question this edit follows from",
        )

    p_q = sub.add_parser("question", help="Record an answer to an Open Question, or list or rule out what it may affect")
    p_q.add_argument("--index", type=int, help="1-based question index")
    p_q.add_argument("--question", help="Exact question text")
    p_q.add_argument("--answer", help="Agreed answer (empty string clears)")
    p_q.add_argument(
        "--to-check", nargs="+", metavar="ID", default=[],
        help="more Requirements the answer may affect, besides those citing the same passages",
    )
    p_q.add_argument(
        "--not-affected", nargs="+", metavar="ID=REASON", default=[],
        help="Requirements checked and left as they are, each with the reason",
    )
    p_q.add_argument("--recheck", action="store_true", help="Have every Requirement checked against the answer again")
    p_q.add_argument(
        "--search", nargs="+", metavar="TERM", default=[],
        help="search all Requirements for these terms, and record that it was done",
    )
    p_q.add_argument(
        "--json", dest="data_json",
        help="add a question you answered yourself, or with --index change one: JSON object with question, "
        "answer, alternative, context (why), requirements (written by the answer) and from, or '-'",
    )
    p_q.add_argument("--remove", action="store_true", help="remove it, where the text settles it or another question asks it")
    _add_req_paths(p_q, ws.requirements, ws.chunks, ws.conversion)

    p_tbl = sub.add_parser("table", help="Write a validated Table proposal for human acceptance")
    p_tbl.add_argument("key", help="Table key (e.g. 'Table 4')")
    p_tbl.add_argument("--cells-json", required=True, help="2D JSON array of cell strings, or '-' for stdin")
    p_tbl.add_argument("--note", required=True, help="Short note explaining the proposed cells")
    p_tbl.add_argument("--fingerprint", help="Override table fingerprint (otherwise computed from registry)")
    p_tbl.add_argument("--proposals", type=Path, default=ws.table_proposals)
    p_tbl.add_argument("--pdf", type=Path, default=ws.active_pdf())
    p_tbl.add_argument("--specification-profile", type=Path, default=ws.active_profile())

    p_frm = sub.add_parser("formula", help="Write a validated Formula proposal for human acceptance")
    p_frm.add_argument("key", help="Formula key (e.g. 'Formula (3)')")
    p_frm.add_argument("--latex", required=True, help="Proposed LaTeX without $")
    p_frm.add_argument("--note", required=True, help="Short note explaining the proposed LaTeX")
    p_frm.add_argument("--fingerprint", help="Override formula fingerprint (otherwise computed from registry)")
    p_frm.add_argument("--proposals", type=Path, default=ws.formula_proposals)
    p_frm.add_argument("--pdf", type=Path, default=ws.active_pdf())
    p_frm.add_argument("--specification-profile", type=Path, default=ws.active_profile())

    args = parser.parse_args(argv)
    try:
        if args.kind == "requirement":
            if args.reject:
                updated, warnings = update_requirement(
                    args.requirements, args.id, reject_reason=args.reason, for_question=args.for_question,
                    chunks_dir=args.chunks, conversion_dir=args.conversion,
                )
                print(f"Rejected {updated.id}: {updated.rejection_reason}")
                for warning in warnings:
                    print(f"Warning: {warning}", file=sys.stderr)
            else:
                if not args.patch_json:
                    raise ValueError("Provide --json '{...}' or --reject --reason '...'.")
                patch = _load_json_arg(args.patch_json)
                if not isinstance(patch, dict):
                    raise ValueError("--json must decode to a JSON object.")
                updated, warnings = update_requirement(
                    args.requirements, args.id, patch=patch, for_question=args.for_question,
                    chunks_dir=args.chunks, conversion_dir=args.conversion,
                )
                print(f"Updated {updated.id} (status=needs_review, pages={updated.pages}).")
                for warning in warnings:
                    print(f"Warning: {warning}", file=sys.stderr)
        elif args.kind == "add":
            data = _load_json_arg(args.data_json)
            if not isinstance(data, dict):
                raise ValueError("--json must decode to a JSON object.")
            added, warnings = add_requirement(
                args.requirements, data=data, for_question=args.for_question,
                chunks_dir=args.chunks, conversion_dir=args.conversion,
            )
            print(f"Added {added.id} (status=needs_review, pages={added.pages}).")
            for warning in warnings:
                print(f"Warning: {warning}", file=sys.stderr)
        elif args.kind == "merge":
            patch = _load_json_arg(args.patch_json)
            if not isinstance(patch, dict):
                raise ValueError("--json must decode to a JSON object.")
            merged, warnings = merge_requirements(
                args.requirements, args.keep_id, args.drop_ids, patch=patch, for_question=args.for_question,
                chunks_dir=args.chunks, conversion_dir=args.conversion,
            )
            print(f"Merged into {merged.id} (status=needs_review, pages={merged.pages}).")
            for warning in warnings:
                print(f"Warning: {warning}", file=sys.stderr)
        elif args.kind == "delete":
            renamed = delete_requirement(
                args.requirements, args.id, for_question=args.for_question,
                chunks_dir=args.chunks, conversion_dir=args.conversion,
            )
            note = f" (renumbered {len(renamed)} remaining)" if renamed else ""
            print(f"Deleted {args.id}{note}.")
        elif args.kind == "scope":
            target_scope: Scope = "out_of_scope" if args.out_of_scope else "in_scope"
            changed = set_requirement_scope(
                args.requirements, args.ids, scope=target_scope, reason=args.reason,
                for_question=args.for_question,
            )
            print(f"Set scope={target_scope} on {', '.join(r.id for r in changed)}.")
        elif args.kind == "question":
            _change_question(args)
        elif args.kind == "table":
            cells = _load_json_arg(args.cells_json)
            if not isinstance(cells, list):
                raise ValueError("--cells-json must decode to a 2D array of strings.")
            if args.fingerprint:
                fp = args.fingerprint
            else:
                if args.pdf is None or args.specification_profile is None:
                    raise ValueError("Pass --pdf and --specification-profile (or run `bvp convert` first).")
                fp = _table_fingerprint_for(
                    args.key, args.pdf, args.specification_profile
                )
            propose_table(args.proposals, args.key, cells, args.note, fingerprint=fp)
            print(f"Saved proposal for {args.key} in {args.proposals} (awaiting human Accept).")
        elif args.kind == "formula":
            if args.fingerprint:
                fp = args.fingerprint
            else:
                if args.pdf is None or args.specification_profile is None:
                    raise ValueError("Pass --pdf and --specification-profile (or run `bvp convert` first).")
                fp = _formula_fingerprint_for(
                    args.key, args.pdf, args.specification_profile
                )
            propose_formula(args.proposals, args.key, args.latex, args.note, fingerprint=fp)
            print(f"Saved proposal for {args.key} in {args.proposals} (awaiting human Accept).")
    except ValueError as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 2

    if notify_refresh(args.host, args.port):
        print("Live review UI refreshed.")
    return 0
