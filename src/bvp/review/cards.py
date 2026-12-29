"""The cards of the review page: each Requirement and each question, with the lines it cites."""

from __future__ import annotations

from bvp.lines import Lines
from bvp.requirements import RequirementsFile


def review_cards(file: RequirementsFile, lines: Lines) -> dict[str, list[dict]]:
    cited = lines.cards(file)
    return {"questions": _questions(file, cited), "requirements": _requirements(file, cited)}


def _requirements(file: RequirementsFile, cited: dict[str, dict]) -> list[dict]:
    asked: dict[str, list[dict]] = {}
    for index, question in enumerate(file.question, start=1):
        for i in question.candidates(file.requirement):
            if question.outcome(i) != "not_affected":
                about = {"index": index, "question": question.question, "answer": question.answer}
                asked.setdefault(i, []).append(about | {"accepted": question.accepted})
    allowed: dict[str, list[dict]] = {}
    for permission in file.permission:
        shown = {
            "permission": permission.permission, "applies_to": permission.applies_to,
            "citations": [cited[i] for i in permission.cites],
        }  # fmt: skip
        for i in permission.requirements:
            allowed.setdefault(i, []).append(shown)
    return [
        r.model_dump(exclude={"cites"}) | {
            "fingerprint": r.fingerprint,
            "citations": [cited[i] for i in r.cites],
            "permissions": allowed.get(r.id, []),
            "questions": asked.get(r.id, []),
        }
        for r in file.requirement
    ]  # fmt: skip


def _questions(file: RequirementsFile, cited: dict[str, dict]) -> list[dict]:
    """The open ones first, then by how many Requirements rest on the answer."""
    names = {r.id: r.name for r in file.requirement}
    placed = [(index, q, q.candidates(file.requirement)) for index, q in enumerate(file.question, start=1)]
    placed.sort(key=lambda item: (bool(item[1].answer), -len(item[2])))
    return [
        {
            "index": index,
            "question": q.question,
            "context": q.context,
            "answer": q.answer,
            "alternative": q.alternative,
            "reason": q.reason,
            "as_decided": q.as_decided,
            "overruled": bool(q.answer and q.decided) and not q.as_decided,
            "accepted": q.accepted,
            "searched": q.searched,
            "affected": [
                {"id": i, "name": names[i], "outcome": q.outcome(i), "reason": q.not_affected.get(i, "")}
                for i in affected
            ],
            "citations": [cited[i] for i in q.cites],
        }
        for index, q, affected in placed
    ]
