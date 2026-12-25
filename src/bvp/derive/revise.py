"""Revise Requirements marked ``needs_revision`` in ``requirements.toml`` using human review notes.

    uv run python skills/bvp-derive/revise.py --cap 120000 --harness agy

Reads ``specs/local/requirements.toml``, collects every Requirement with
``status = "needs_revision"`` and its ``review_note``, runs the ``repair`` -> ``compare``
loop on only those Requirements, and writes the updated Requirements back directly into
``requirements.toml`` with ``status = "needs_review"`` for the next review pass.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from bvp.derive.steps import HARNESS, Model, RequirementSet, Stopped, default_model, parse_step_models

from bvp.conversion.specification_profile import recorded_specification_profile
from bvp.mining.chunks import Chunk
from bvp.mining.grounding import Citable, ground
from bvp.mining.references import clause_label
from bvp.mining.requirements import (
    KeptQuestion,
    Permission,
    Requirement,
    _derived,
    read_requirements,
    write_requirements,
)
from bvp.mining.sources import sync_sources
from bvp.paths import resolve_workspace


@dataclass(kw_only=True)
class Revision(RequirementSet):
    """Revises only Requirements flagged with human ``review_note``s, then compares what changed."""

    def near(self, wrong: dict[str, dict], others: dict[str, dict]) -> tuple[dict[str, dict], list[dict]]:
        clauses = {c for r in wrong.values() for c in self._clauses(r)}
        permissions = [p for p in self.answer["permissions"] if set(p["requirements"]) & set(wrong)]
        return {i: r for i, r in others.items() if clauses & self._clauses(r)}, permissions

    def judged_elsewhere(self, label: str) -> bool:
        return label in {clause_label(i) for i in self.citable.clause_ids}

    def _clauses(self, requirement: dict) -> set[str]:
        cited = (self.citable.evidence.get(i) for i in requirement.get("from", []))
        return {e.clause_id for e in cited if e}

    def run(self, notes: list[tuple[str, str]]) -> None:
        grounded, _ = ground(self.answer, self.citable)
        findings = [
            {"finding": idx, "id": rid, "kind": "human_review", "fix": note}
            for idx, (rid, note) in enumerate(notes, start=1)
        ]
        self.repair(grounded, findings)
        self.settle()


def main(argv: list[str] | None = None) -> int:
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(
        prog="bvp revise",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--cap", type=int, required=True, help="tokens this revision pass may take")
    parser.add_argument(
        "--harness", default=HARNESS,
        help="agent harness: claude, agy, gemini, or a custom shell command (default: %(default)s)",
    )
    parser.add_argument("--model", default=None, help="model ID (defaults to the harness's default)")
    parser.add_argument(
        "--step-model", action="append", metavar="STEP=MODEL",
        help="override the model for one step, e.g. repair=gemini-4-neon-medium (repeatable)",
    )
    parser.add_argument("--requirements", type=Path, default=ws.requirements)
    parser.add_argument("--chunks", type=Path, default=ws.chunks)
    parser.add_argument("--conversion", type=Path, default=ws.conversion)
    parser.add_argument("--out", type=Path, default=ws.revise)
    args = parser.parse_args(argv)

    if not args.requirements.exists():
        print(f"No requirements file at {args.requirements}", file=sys.stderr)
        return 2
    profile = recorded_specification_profile(args.conversion)
    if profile is None:
        print(f"No Specification profile in {args.conversion}: run bvp-convert first", file=sys.stderr)
        return 2

    req_file = read_requirements(args.requirements)
    to_revise = [(r.id, r.review_note) for r in req_file.requirement if r.status == "needs_revision"]
    if not to_revise:
        print(f"No Requirements marked needs_revision in {args.requirements}.")
        return 0

    chunks = [Chunk.model_validate_json(p.read_text()) for p in sorted(args.chunks.glob("*.json"))]
    citable = Citable(chunks, profile.normative_vocabulary)
    stale = sync_sources(req_file, citable.fingerprints)
    answer = {
        "requirements": [
            {"id": r.id} | r.model_dump(
                by_alias=True,
                exclude={
                    "id", "pages", "status", "rejection_reason", "review_note", "scope",
                    "scope_reason", "source_fingerprints", "stale_sources",
                },
            )
            for r in req_file.requirement
        ],
        "permissions": [p.model_dump(by_alias=True) for p in req_file.permission],
        "questions": [q.model_dump(by_alias=True, include={"question", "context", "cites"}) for q in req_file.question],
        "uncited": [u.model_dump() for u in req_file.uncited],
    }

    ws.ensure_gitignore_for(args.out, args.requirements)
    args.out.mkdir(parents=True, exist_ok=True)
    revision = Revision(
        chunks=chunks,
        crops=args.chunks,
        citable=citable,
        model=Model(
            args.out, args.cap, args.model or default_model(args.harness),
            harness=args.harness, step_models=parse_step_models(args.step_model),
        ),
        answer=answer,
    )
    try:
        revision.run(to_revise)
    except Stopped as stopped:
        print(f"Stopped: {stopped}", file=sys.stderr)
        revision.unfinished = True
        revision.report("Human revision", args.out)
        return 3

    # Ground revised answer and merge changes back into requirements.toml, preserving untouched reviews.
    grounded, _ = ground(revision.answer, citable)
    by_key = {gr.key: gr for gr in grounded.requirements}
    old_by_id = {r.id: r for r in req_file.requirement}
    revised_ids = {rid for rid, _ in to_revise}
    updated_reqs: list[Requirement] = []
    seen_ids: set[str] = set()
    id_map: dict[str, str] = {}

    for old in req_file.requirement:
        if old.id not in by_key:
            continue  # removed by repair
        gr = by_key[old.id]
        seen_ids.add(old.id)
        id_map[old.id] = old.id
        new_fields = gr.requirement.model_dump()
        old_fields = {k: getattr(old, k) for k in new_fields}
        if old.id in revised_ids or new_fields != old_fields:
            updated_reqs.append(
                Requirement(
                    id=old.id,
                    pages=gr.pages,
                    status="needs_review",
                    rejection_reason="",
                    review_note="",
                    scope=old.scope,
                    scope_reason=old.scope_reason,
                    source_fingerprints=gr.source_fingerprints,
                    **new_fields,
                )
            )
        else:
            updated_reqs.append(old)

    # Append any new Requirements created by repair (e.g. from splitting a Requirement).
    for gr in grounded.requirements:
        if gr.key in seen_ids or gr.key in old_by_id:
            continue
        req_file.last_number += 1
        new_id = f"R{req_file.last_number}"
        id_map[gr.key] = new_id
        updated_reqs.append(
            Requirement(
                id=new_id,
                pages=gr.pages,
                status="needs_review",
                rejection_reason="",
                review_note="",
                source_fingerprints=gr.source_fingerprints,
                **gr.requirement.model_dump(),
            )
        )

    req_file.requirement = updated_reqs
    req_file.permission = [
        Permission(
            permission=p.permission,
            applies_to=p.applies_to,
            cites=p.cites,
            requirements=[id_map[i] for i in p.requirements if i in id_map],
        )
        for p in grounded.permissions
    ]
    for question in req_file.question:
        question.rename({r.id: r.id for r in req_file.requirement})
        question.reopen(
            {r.id for r in req_file.requirement if r.id in old_by_id and _derived(r) != _derived(old_by_id[r.id])}
        )
    existing_questions = {q.question for q in req_file.question}
    for q in grounded.questions:
        if q.question not in existing_questions:
            req_file.question.append(KeptQuestion(question=q.question, context=q.context, cites=q.cites))
            existing_questions.add(q.question)
    write_requirements(args.requirements, req_file)
    revision.report(
        "Human revision",
        args.out,
        [
            ("Human review notes processed", [f"{rid}: {note}" for rid, note in to_revise]),
            (
                "Reopened by source change",
                [f"{rid}: source changed ({', '.join(cites)}), to review again" for rid, cites in stale.items()],
            ),
        ],
    )
    for req_id, cites in stale.items():
        print(f"  {req_id}: source changed ({', '.join(cites)}), to review again")
    print(f"Updated {args.requirements} ({len(to_revise)} revision note(s) processed).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
