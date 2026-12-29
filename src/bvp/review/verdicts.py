"""What the human decides on the review page, and how each decision is written to ``requirements.toml``."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from bvp.requirements import Scope, read_requirements, requirements_lock, write_requirements

CHANGED = "it changed since this page was made; reload"


class Refused(Exception):
    """A verdict the reviewer may not give yet; the message says what to do first."""


class RequirementVerdict(BaseModel):
    id: str
    fingerprint: str
    """Of the Requirement as the reviewer saw it: its ID alone does not tell, as deleting one gives
    its number to the next."""
    accepted: bool | None = None
    scope: Scope | None = None


class QuestionVerdict(BaseModel):
    question: str
    answer: str = ""
    accepted: bool = False
    other: bool = False
    """Take the alternative shown on the card, in place of ``answer``."""


def judge_requirement(path: Path, verdict: RequirementVerdict) -> None:
    """Accept a Requirement or take that back, and set its scope. It is not accepted before the
    questions it rests on."""
    with requirements_lock(path):
        file = read_requirements(path)
        found = next((r for r in file.requirement if (r.id, r.fingerprint) == (verdict.id, verdict.fingerprint)), None)
        if found is None:  # an agent may have edited it just now
            raise Refused(CHANGED)
        if verdict.accepted and (waits := file.waits_for(found.id)):
            raise Refused(
                f"{found.id} rests on questions you have not accepted yet: "
                f"{', '.join(f'Q{n}' for n in waits)}. Accept them first."
            )
        if verdict.accepted is not None:
            found.status, found.rejection_reason = "accepted" if verdict.accepted else "needs_review", ""
        if verdict.scope is not None:
            found.scope = verdict.scope
            if verdict.scope == "in_scope":
                found.scope_reason = ""
        write_requirements(path, file)


def judge_question(path: Path, verdict: QuestionVerdict) -> None:
    """Accept the answer to a question or take that back, clear it, or take the other one. It is not
    accepted before the agent checked every Requirement it may affect."""
    with requirements_lock(path):
        file = read_requirements(path)
        kept = next((q for q in file.question if q.question == verdict.question), None)
        answer = verdict.answer.strip()
        # The page only shows an answer: another one is what the agent recorded since.
        if kept is None or (answer and kept.answer not in ("", answer)):
            raise Refused(CHANGED)
        if verdict.other:
            if kept.answer != answer or not kept.alternative:
                raise Refused(CHANGED)
            answer = kept.alternative
        accepting = verdict.accepted and bool(answer) and not verdict.other
        newly = accepting and not kept.accepted
        kept.accepted = accepting
        kept.give(answer)
        left = kept.unchecked(file.requirement)
        searched = bool(kept.searched) or kept.as_decided
        if newly and left:
            raise Refused(f"The agent has not checked these Requirements against the answer yet: {', '.join(left)}.")
        if newly and not searched:
            raise Refused("The agent has not searched the other Requirements for this answer's topic yet.")
        if accepting and searched and not left:
            kept.checked = True
        write_requirements(path, file)
