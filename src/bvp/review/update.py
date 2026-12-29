"""``bvp review update``: how the agent changes ``requirements.toml``, which it never edits by hand.

Each change is checked as a whole before it is written: the fields and the citations are right,
what names a Requirement names one there is, and the IDs follow the printed order until they are
frozen. An added, edited or merged Requirement is to be reviewed again: only the human accepts.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from bvp.lines import Lines
from bvp.paths import resolve_workspace
from bvp.requirements import (
    KeptQuestion,
    Requirement,
    RequirementsFile,
    Scope,
    cites_in,
    decided_in,
    describe,
    read_requirements,
    requirements_lock,
    write_requirements,
)

_FIELDS = frozenset({"name", "rule", "strength", "signals", "check", "coverage", "from"})
_TOLD = "name, rule (with its citations), strength, signals, check, coverage"
_PROTECTED = frozenset({"id", "pages", "status", "rejection_reason", "scope", "scope_reason"})


def _lines(file: RequirementsFile) -> Lines:
    if not file.source:
        raise ValueError("These Requirements do not come from bvp draft.")
    return Lines(file.source)


def _allowed(patch: dict[str, object]) -> dict[str, object]:
    """``patch``; ``ValueError`` if it sets what it may not."""
    if protected := sorted(_PROTECTED & set(patch)):
        raise ValueError(
            f"Cannot set protected field(s) directly: {', '.join(protected)}. "
            "Use the scope command or --reject; only the human accepts."
        )
    if unknown := sorted(set(patch) - _FIELDS):
        raise ValueError(f"Unknown Requirement field(s): {', '.join(unknown)}")
    return patch


def _commit(path: Path, file: RequirementsFile, *, renumber: bool = False) -> dict[str, str]:
    """Check the whole file and write it. Returns the new ID of each Requirement, if they were numbered anew."""
    renamed = file.number_in_order() if renumber and not file.frozen else {}
    try:
        checked = RequirementsFile.model_validate(file.model_dump(by_alias=True))
    except ValidationError as error:
        raise ValueError(describe(error)) from error
    write_requirements(path, checked)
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
    if not rejected and before.derived == after.derived and all(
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
        text = " ".join(" ".join([r.name, r.rule, r.check, *r.signals, *r.coverage]).split())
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
        if not name.startswith("Q"):  # A2 is what a model calls it while it drafts
            raise ValueError(f"[decided {name}] names no question: mark the claim as [decided Q<number>].")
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
            updated = existing.model_copy(update={"status": "rejected", "rejection_reason": reason})
            _must_change(for_question, existing, updated)
            req_file.requirement[idx] = updated
            _follows(req_file, for_question, [req_id])
            _commit(req_path, req_file)
            return updated, []

        assert patch is not None
        clean_patch = _allowed(patch)
        if not clean_patch:
            raise ValueError("Patch must contain at least one field to update.")
        base = existing.model_dump(by_alias=True, exclude=set(_PROTECTED))
        _keep_marks([existing], base | clean_patch, clean_patch)
        derived, pages = _lines(req_file).ground(req_id, base | clean_patch)

        updated = Requirement(
            id=existing.id,
            pages=pages,
            scope=existing.scope,
            scope_reason=existing.scope_reason,
            **derived.model_dump(),
        )
        _must_change(for_question, existing, updated)
        req_file.requirement[idx] = updated
        warnings = _link(req_file, set(decided_in(existing.rule)), updated)
        _follows(req_file, for_question, [req_id])
        _commit(req_path, req_file)
        return updated, warnings


def add_requirement(
    req_path: Path,
    *,
    data: dict[str, object],
    for_question: int | None = None,
) -> Requirement:
    """Add one newly authored Requirement, grounded and numbered per ``frozen``."""
    with requirements_lock(req_path):
        req_file = _read_existing(req_path)
        clean = _allowed(data)
        temp_id = f"R{req_file.last_number + 1}"
        derived, pages = _lines(req_file).ground(temp_id, clean)

        req_file.last_number += 1
        added = Requirement(id=temp_id, pages=pages, **derived.model_dump())
        req_file.requirement.append(added)
        _link(req_file, set(), added)
        _follows(req_file, for_question, [temp_id])
        renamed = _commit(req_path, req_file, renumber=True)
        final_id = renamed.get(temp_id, temp_id)
        return next(r for r in req_file.requirement if r.id == final_id)


def merge_requirements(
    req_path: Path,
    keep_id: str,
    drop_ids: list[str],
    *,
    patch: dict[str, object],
    for_question: int | None = None,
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

        clean_patch = _allowed(patch)
        kept = by_id[keep_id]
        base = kept.model_dump(by_alias=True, exclude=set(_PROTECTED))
        if "from" not in clean_patch:
            merged_cites = list(dict.fromkeys([*kept.cites, *(c for d in unique_drops for c in by_id[d].cites)]))
            base["from"] = merged_cites

        _keep_marks([by_id[i] for i in (keep_id, *unique_drops)], base | clean_patch, clean_patch)
        derived, pages = _lines(req_file).ground(keep_id, base | clean_patch)

        merged = Requirement(
            id=keep_id,
            pages=pages,
            scope=kept.scope,
            scope_reason=kept.scope_reason,
            **derived.model_dump(),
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
        warnings = _link(req_file, {n for i in (keep_id, *unique_drops) for n in decided_in(by_id[i].rule)}, merged)
        for question in req_file.question:
            question.reopen({keep_id})
        _follows(req_file, for_question, [keep_id])
        renamed = _commit(req_path, req_file, renumber=True)
        final_id = renamed.get(keep_id, keep_id)
        final = next(r for r in req_file.requirement if r.id == final_id)
        return final, warnings


def delete_requirement(
    req_path: Path,
    req_id: str,
    *,
    for_question: int | None = None,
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
        _follows(req_file, for_question, [])  # first, as a question may go with the Requirement
        req_file.rename_in_questions({r.id: r.id for r in req_file.requirement})
        return _commit(req_path, req_file, renumber=True)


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
        _commit(req_path, req_file)
        return updated


def update_question(
    req_path: Path,
    *,
    answer: str | None = None,
    reason: str | None = None,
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
    the recorded one stays. ``reason`` is why the human gave it, in their words. A new answer has every candidate checked again, and so has ``recheck``.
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
        if reason is not None:
            if not kept.answer or kept.as_decided:
                raise ValueError("--reason is for an answer the user gave: the reason for the model's own stands in the context.")
            kept.reason = " ".join(reason.split())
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
        _commit(req_path, req_file)
        return kept


def set_question(
    req_path: Path,
    *,
    index: int | None = None,
    data: dict[str, object] | None = None,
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
            _commit(req_path, req_file)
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
        lines = _lines(req_file)
        if bad := [f"{i}: {why}" for i in new.cites if (why := lines.why_not(i))]:
            raise ValueError(f"Cannot be cited: {'; '.join(bad)}")
        if not new.cites:
            raise ValueError("Cite the text the question is about in 'from'.")
        if any(q.question == new.question for q in req_file.question if q is not old):
            raise ValueError("This question is asked already.")
        if old:
            req_file.question = [new if q is old else q for q in req_file.question]
        else:
            req_file.question.append(new)
        _commit(req_path, req_file)
        return new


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
    if args.json or args.remove:
        if args.json and args.remove:
            raise ValueError("Give either --json or --remove.")
        data = _json_object(args.json) if args.json else None
        done = set_question(args.requirements, index=args.index, data=data)
        print(f"{'Removed' if data is None else 'Saved'} question: {done.question[:80]}")
        print(f"Requirements concerned: {', '.join(done.updated) or 'none'}")
        return
    kept = update_question(
        args.requirements, answer=args.answer, reason=args.reason, index=args.index, question=args.question,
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
            print(f"  {r.id} {r.name} [{r.strength}]\n    rule: {r.rule}\n    check: {r.check}")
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


def _json_object(raw: str) -> dict[str, object]:
    data = _load_json_arg(raw)
    if not isinstance(data, dict):
        raise ValueError("--json must decode to a JSON object.")  # noqa: TRY004 - refused like any other wrong input
    return data


def freeze(path: Path) -> int:
    """Make the IDs final, so that testbenches can name them. Returns how many Requirements there are."""
    with requirements_lock(path):
        file = _read_existing(path)
        file.frozen = True
        _commit(path, file)
        return len(file.requirement)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="bvp review update", description="Change the Requirements under review, checked.")
    given = argparse.ArgumentParser(add_help=False)
    given.add_argument("--requirements", type=Path, default=resolve_workspace().requirements, help="the file under review (default: %(default)s)")
    edit = argparse.ArgumentParser(add_help=False, parents=[given])
    edit.add_argument("--for-question", type=int, metavar="N", help="number of the answered question this edit follows from")
    sub = parser.add_subparsers(dest="kind", required=True)

    p_req = sub.add_parser("requirement", parents=[edit], help="change or reject one Requirement")
    p_req.add_argument("id", help="Requirement ID, as R14")
    p_req.add_argument("--json", help=f"JSON object of the fields to change, or '-' for stdin; fields: {_TOLD}")
    p_req.add_argument("--reject", action="store_true", help="reject this Requirement for good")
    p_req.add_argument("--reason", default="", help="required with --reject")

    p_add = sub.add_parser("add", parents=[edit], help="add a Requirement")
    p_add.add_argument("--json", required=True, help=f"JSON object, or '-' for stdin, of its fields: {_TOLD}")

    p_merge = sub.add_parser("merge", parents=[edit], help="merge Requirements into one of them")
    p_merge.add_argument("keep_id", help="the one to keep")
    p_merge.add_argument("drop_ids", nargs="+", help="those that go into it")
    p_merge.add_argument("--json", default="{}", help=f"JSON object of the merged fields, or '-' for stdin; fields: {_TOLD}")

    p_del = sub.add_parser("delete", parents=[edit], help="delete a Requirement")
    p_del.add_argument("id", help="Requirement ID")

    p_scope = sub.add_parser("scope", parents=[edit], help="put Requirements in scope or out of it")
    p_scope.add_argument("ids", nargs="+", help="Requirement IDs")
    where = p_scope.add_mutually_exclusive_group(required=True)
    where.add_argument("--in-scope", dest="scope", action="store_const", const="in_scope")
    where.add_argument("--out-of-scope", dest="scope", action="store_const", const="out_of_scope")
    p_scope.add_argument("--reason", default="", help="why, as a deferred feature")

    p_q = sub.add_parser("question", parents=[given], help="record an answer, or what checking it found; add, change or remove a question")
    p_q.add_argument("--index", type=int, help="its number, as 3 for Q3")
    p_q.add_argument("--question", help="its exact text, in place of --index")
    p_q.add_argument("--answer", help="the agreed answer; empty clears it")
    p_q.add_argument("--reason", help="why the user gave this answer, in their words; the card shows it")
    p_q.add_argument(
        "--to-check", nargs="+", metavar="ID", default=[],
        help="more Requirements the answer may affect, besides those citing the same passages",
    )
    p_q.add_argument(
        "--not-affected", nargs="+", metavar="ID=REASON", default=[],
        help="Requirements checked and left as they are, each with the reason",
    )
    p_q.add_argument("--recheck", action="store_true", help="have every Requirement checked against the answer again")
    p_q.add_argument(
        "--search", nargs="+", metavar="TERM", default=[],
        help="search all Requirements for these terms, and record that it was done",
    )
    p_q.add_argument(
        "--json",
        help="add a question you answered yourself, or with --index change one: JSON object with question, "
        "answer, alternative, context (why), requirements (written by the answer) and from, or '-'",
    )
    p_q.add_argument("--remove", action="store_true", help="remove it, where the text settles it or another question asks it")

    sub.add_parser("freeze", parents=[given], help="make the IDs final, once all is reviewed")

    args = parser.parse_args(argv)
    path, warnings = args.requirements, []
    try:
        if args.kind == "question":
            _change_question(args)
        elif args.kind == "freeze":
            print(f"The IDs of {freeze(path)} Requirements are final.")
        elif args.kind == "requirement" and args.reject:
            done, _ = update_requirement(path, args.id, reject_reason=args.reason, for_question=args.for_question)
            print(f"Rejected {done.id}: {done.rejection_reason}")
        elif args.kind == "requirement":
            if not args.json:
                raise ValueError("Give --json '{...}', or --reject --reason '...'.")
            done, warnings = update_requirement(path, args.id, patch=_json_object(args.json), for_question=args.for_question)
            print(f"Updated {done.id}, to review again. It cites pages {done.pages}.")
        elif args.kind == "add":
            done = add_requirement(path, data=_json_object(args.json), for_question=args.for_question)
            print(f"Added {done.id}, to review. It cites pages {done.pages}.")
        elif args.kind == "merge":
            done, warnings = merge_requirements(
                path, args.keep_id, args.drop_ids, patch=_json_object(args.json), for_question=args.for_question
            )
            print(f"Merged into {done.id}, to review again. It cites pages {done.pages}.")
        elif args.kind == "delete":
            renamed = delete_requirement(path, args.id, for_question=args.for_question)
            print(f"Deleted {args.id}." + (f" The {len(renamed)} left are numbered anew." if renamed else ""))
        else:
            changed = set_requirement_scope(path, args.ids, scope=args.scope, reason=args.reason, for_question=args.for_question)
            print(f"Set {args.scope} on {', '.join(r.id for r in changed)}.")
    except ValueError as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 2
    for warning in warnings:
        print(f"Warning: {warning}", file=sys.stderr)
    return 0
