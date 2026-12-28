"""Revise Requirements marked ``needs_revision`` in ``requirements.toml`` using human review notes.

    uv run python skills/bvp-derive/revise.py --cap 120000 --harness agy

Reads ``specs/local/requirements.toml``, collects every Requirement with
``status = "needs_revision"`` and its ``review_note``, runs the ``repair`` -> ``compare``
loop on only those Requirements, and writes the updated Requirements back directly into
``requirements.toml`` with ``status = "needs_review"`` for the next review pass.
"""

from __future__ import annotations

import argparse
import copy
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from bvp.derive.steps import (
    RequirementSet,
    Stopped,
    add_model_arguments,
    add_policies_argument,
    model_from,
    parse_model_arguments,
)

from bvp.conversion.specification_profile import recorded_specification_profile
from bvp.mining.chunks import Chunk
from bvp.mining.grounding import Citable, Finding, ground
from bvp.mining.references import clause_label
from bvp.mining.requirements import (
    GroundedSet,
    KeptQuestion,
    Permission,
    Requirement,
    RequirementsFile,
    _derived,
    read_requirements,
    requirements_lock,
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

    def by_code(self, found: Iterable[Finding]) -> list[dict]:
        """Only on what changed: the rest was settled before."""
        return super().by_code(f for f in found if f.about in self.unchecked or self.is_assumption(f.about))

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


def _notes(file: RequirementsFile) -> list[tuple[str, str]]:
    return [(r.id, r.review_note) for r in file.requirement if r.status == "needs_revision"]


def _handed_in(file: RequirementsFile) -> dict:
    """The file as a model's answer: all but the reviews."""
    review = {
        "id", "pages", "status", "rejection_reason", "review_note", "scope", "scope_reason",
        "source_fingerprints", "stale_sources",
    }  # fmt: skip
    return {
        "requirements": [{"id": r.id} | r.model_dump(by_alias=True, exclude=review) for r in file.requirement],
        "permissions": [p.model_dump(by_alias=True) for p in file.permission],
        "assumptions": [
            {
                "id": f"A{place}", "question": q.question, "assumption": q.answer, "alternative": q.alternative,
                "why": q.context if q.as_decided else "The reviewer decided it.",
                "requirements": [*q.updated, *q.to_check], "from": list(q.cites),
            }
            for place, q in enumerate(file.question, start=1)
            if q.decided and q.answer
        ],
        "questions": [
            q.model_dump(by_alias=True, include={"question", "context", "cites"})
            for q in file.question
            if not (q.decided and q.answer)
        ],
        "uncited": [u.model_dump() for u in file.uncited],
    }


def _merge(req_file: RequirementsFile, revision: Revision) -> None:
    """Put the revised answer into ``req_file``, and leave alone the reviews of what it did not touch."""
    grounded, _ = ground(revision.answer, revision.citable)
    by_key = {gr.key: gr for gr in grounded.requirements}
    # What was refused is still handed in; what a repair removed is not.
    refused = {r["id"] for r in revision.answer["requirements"]} - set(by_key)
    old_by_id = {r.id: r for r in req_file.requirement}
    revised_ids = {rid for rid, _ in _notes(req_file)}
    updated_reqs: list[Requirement] = []
    seen_ids: set[str] = set()
    id_map: dict[str, str] = {}

    for old in req_file.requirement:
        if old.id in refused:
            print(f"Kept {old.id} as it was: its text does not ground")
            id_map[old.id] = old.id
            updated_reqs.append(old)
            continue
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
    handed_in = {p.get("permission") for p in revision.answer["permissions"]}
    req_file.permission = [
        Permission(
            permission=p.permission,
            applies_to=p.applies_to,
            cites=p.cites,
            requirements=[id_map[i] for i in p.requirements if i in id_map],
        )
        for p in grounded.permissions
    ] + [
        p.model_copy(update={"requirements": [i for i in p.requirements if i in id_map]})
        for p in req_file.permission
        if p.permission in handed_in - {g.permission for g in grounded.permissions}
    ]
    _merge_answered(req_file, revision, grounded, id_map)
    req_file.rename_in_questions({r.id: r.id for r in req_file.requirement})
    for question in req_file.question:
        question.reopen(
            {r.id for r in req_file.requirement if r.id in old_by_id and _derived(r) != _derived(old_by_id[r.id])}
        )
    existing_questions = {q.question for q in req_file.question}
    for q in grounded.questions:
        if q.question not in existing_questions:
            req_file.question.append(KeptQuestion(question=q.question, context=q.context, cites=q.cites))
            existing_questions.add(q.question)


def _merge_answered(
    req_file: RequirementsFile, revision: Revision, grounded: GroundedSet, id_map: dict[str, str]
) -> None:
    """Take in the revised answers to questions. One a human gave or accepted stays as they decided
    it, and the text of a question stays."""
    before = {f"A{place}": q for place, q in enumerate(req_file.question, start=1) if q.decided and q.answer}
    ids = {a["assumption"]: a.get("id") for a in revision.answer["assumptions"] if "assumption" in a}
    after: dict[str, KeptQuestion] = {}
    added: list[KeptQuestion] = []
    for made in grounded.assumptions:
        name = ids.get(made.assumption) or ""
        links = list(dict.fromkeys(id_map[i] for i in made.requirements if i in id_map))
        old = before.get(name)
        if old is None:
            added.append(KeptQuestion.decide(made, links))
        elif not old.as_decided or old.accepted:
            after[name] = old
        else:
            new = KeptQuestion.decide(made, links)
            after[name] = new.model_copy(update={"question": old.question})
    kept = []
    for place, question in enumerate(req_file.question, start=1):
        name = f"A{place}"
        if name not in before or not question.as_decided or question.accepted:
            kept.append(question)
        elif name in after:
            kept.append(after[name])
    req_file.question = kept + added


def main(argv: list[str] | None = None) -> int:
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(
        prog="bvp revise",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--cap", type=int, required=True, help="tokens this revision pass may take")
    add_model_arguments(parser)
    add_policies_argument(parser, ws.policies)
    parser.add_argument("--requirements", type=Path, default=ws.requirements)
    parser.add_argument("--chunks", type=Path, default=ws.chunks)
    parser.add_argument("--conversion", type=Path, default=ws.conversion)
    parser.add_argument("--out", type=Path, default=ws.revise)
    args = parse_model_arguments(parser, argv)

    if not args.requirements.exists():
        print(f"No requirements file at {args.requirements}", file=sys.stderr)
        return 2
    profile = recorded_specification_profile(args.conversion)
    if profile is None:
        print(f"No Specification profile in {args.conversion}: run bvp convert first", file=sys.stderr)
        return 2

    req_file = read_requirements(args.requirements)
    if req_file.source:
        print("These Requirements come from bvp draft: edit them with bvp review update.", file=sys.stderr)
        return 2
    to_revise = _notes(req_file)
    if not to_revise:
        print(f"No Requirements marked needs_revision in {args.requirements}.")
        return 0

    chunks = [Chunk.model_validate_json(p.read_text()) for p in sorted(args.chunks.glob("*.json"))]
    citable = Citable(chunks, profile.normative_vocabulary)
    answer = _handed_in(req_file)

    ws.ensure_gitignore_for(args.out, args.requirements)
    args.out.mkdir(parents=True, exist_ok=True)
    revision = Revision(
        chunks=chunks,
        crops=args.chunks,
        citable=citable,
        model=model_from(args, args.out),
        answer=copy.deepcopy(answer),  # repairs change it in place
    )
    try:
        revision.run(to_revise)
    except Stopped as stopped:
        print(f"Stopped: {stopped}", file=sys.stderr)
        revision.unfinished = True
        revision.report("Human revision", args.out)
        return 3

    # The model took minutes, in which a human or an agent may have worked on the file.
    with requirements_lock(args.requirements):
        now = read_requirements(args.requirements)
        stale = sync_sources(now, citable.fingerprints)
        if (_handed_in(now), _notes(now)) != (answer, to_revise):
            print(
                f"Nothing written: {args.requirements} changed meanwhile. "
                "Run again: replies to what is unchanged are kept.",
                file=sys.stderr,
            )
            return 3
        _merge(now, revision)
        write_requirements(args.requirements, now)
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
