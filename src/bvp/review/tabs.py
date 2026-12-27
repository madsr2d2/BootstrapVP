"""The tabs of the review page: what each one reviews, and where its verdicts are kept.

The page, the server and ``--import`` handle every tab the same way through
``ReviewTab``; only the cards (``page``) and how the page draws them differ.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, model_validator

from bvp.conversion import figure_review, formula_review, table_review, text_review
from bvp.conversion.figure_registry import RegisteredFigure
from bvp.conversion.formula_review import RegisteredFormula
from bvp.conversion.specification_profile import figure_order
from bvp.conversion.table_registry import RegisteredTable
from bvp.conversion.traceability import Miss
from bvp.mining.requirements import (
    DECIDED_OTHERWISE,
    Requirement,
    RequirementsFile,
    Scope,
    Status,
    read_requirements,
    requirements_lock,
    write_requirements,
)


class RefusedVerdict(Exception):
    """A verdict the reviewer may not give yet; the message says what to do first."""


@dataclass(frozen=True)
class ReviewTab[V: BaseModel]:
    id: str
    """Names the tab in the page and its verdicts in the server's API."""
    parse: Callable[[bytes | str], V]
    """Reads one verdict as JSON; raises pydantic's ``ValidationError``."""
    is_current: Callable[[V], bool]
    """Whether the verdict was made on the item as it stands now."""
    load: Callable[[], list[V]]
    record: Callable[[V], None]
    import_saved: Callable[[list[dict]], tuple[list, list]]
    """Stores verdicts saved by the page; returns the items imported and skipped."""
    own_field: str
    """A field only this tab's verdicts have: tells which tab a saved file came from."""


def figure_tab(path: Path, registry: list[RegisteredFigure]) -> ReviewTab[figure_review.Verdict]:
    figures = {f.number: f for f in registry}
    return ReviewTab(
        id="figures",
        parse=figure_review.Verdict.model_validate_json,
        is_current=lambda v: v.number in figures
        and figure_review.is_current(v, figures[v.number]),
        load=lambda: sorted(
            figure_review.load_verdicts(path).values(), key=lambda v: figure_order(v.number)
        ),
        record=lambda v: figure_review.record_verdict(path, v),
        import_saved=lambda entries: figure_review.import_verdicts(path, entries, registry),
        own_field="number",
    )


def table_tab(path: Path, registry: list[RegisteredTable]) -> ReviewTab[table_review.TableVerdict]:
    tables = {t.key: t for t in registry}
    return ReviewTab(
        id="tables",
        parse=table_review.TableVerdict.model_validate_json,
        is_current=lambda v: v.key in tables and table_review.is_current(v, tables[v.key]),
        load=lambda: [v for _, v in sorted(table_review.load_table_verdicts(path).items())],
        record=lambda v: table_review.record_table_verdict(path, v),
        import_saved=lambda entries: table_review.import_table_verdicts(path, entries, registry),
        own_field="cells",
    )


def formula_tab(
    path: Path, registry: list[RegisteredFormula]
) -> ReviewTab[formula_review.FormulaVerdict]:
    formulas = {f.key: f for f in registry}
    return ReviewTab(
        id="formulas",
        parse=formula_review.FormulaVerdict.model_validate_json,
        is_current=lambda v: v.key in formulas
        and formula_review.is_current(v, formulas[v.key]),
        load=lambda: list(formula_review.load_formula_verdicts(path).values()),
        record=lambda v: formula_review.record_formula_verdict(path, v),
        import_saved=lambda entries: formula_review.import_formula_verdicts(path, entries, registry),
        own_field="latex",
    )


def miss_tab(path: Path, misses: list[Miss]) -> ReviewTab[text_review.MissVerdict]:
    current = {m.fingerprint for m in misses}
    return ReviewTab(
        id="texts",
        parse=text_review.MissVerdict.model_validate_json,
        is_current=lambda v: v.fingerprint in current,
        load=lambda: list(text_review.load_miss_verdicts(path).values()),
        record=lambda v: text_review.record_miss_verdict(path, v),
        import_saved=lambda entries: text_review.import_miss_verdicts(path, entries, misses),
        own_field="must_fix",
    )


class RequirementVerdict(BaseModel):
    """A human review decision or scope toggle on one Requirement, saved into ``requirements.toml``."""

    model_config = ConfigDict(extra="ignore")

    id: str
    fingerprint: str | None = None
    """Of the Requirement as the reviewer saw it; None where no page showed it."""
    status: Status | None = None
    rejection_reason: str = ""
    review_note: str = ""
    scope: Scope | None = None
    scope_reason: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> RequirementVerdict:
        if self.status is None and self.scope is None:
            raise ValueError("a Requirement verdict must set status or scope")
        if self.status is not None:
            if (self.status == "rejected") != bool(self.rejection_reason.strip()):
                raise ValueError("a rejected Requirement, and no other, needs a rejection_reason")
            if (self.status == "needs_revision") != bool(self.review_note.strip()):
                raise ValueError("a needs_revision Requirement, and no other, needs a review_note")
        return self


class QuestionVerdict(BaseModel):
    """A human answer to an open question, saved directly into ``requirements.toml``."""

    model_config = ConfigDict(extra="ignore")

    question: str
    answer: str = ""
    accepted: bool = False


class AssumptionVerdict(BaseModel):
    """A human's decision on an Assumption, saved directly into ``requirements.toml``."""

    model_config = ConfigDict(extra="ignore")

    assumption: str
    overturned: str = ""
    """The reading to take instead; empty restores the Assumption."""


CHANGED = "it changed since this page was made; reload"


def _judges(verdict: RequirementVerdict, requirement: Requirement, file: RequirementsFile) -> bool:
    """Whether ``verdict`` was given on this Requirement, and what it assumes, as they stand now.
    Its ID alone does not tell: deleting one gives its number to the next."""
    return verdict.id == requirement.id and verdict.fingerprint in (None, file.fingerprint(requirement))


def requirement_tab(
    path: Path,
    current_fingerprints: Mapping[str, str]
    | Callable[[], Mapping[str, str] | None]
    | None = None,
    unverified_sources: Callable[[list[str]], list[str]] | None = None,
) -> ReviewTab[RequirementVerdict]:
    """Review Requirements directly against ``requirements.toml`` (single source of truth).

    ``unverified_sources`` names those of a Requirement's citations whose Figure, Table or
    formula is not trusted yet (neither verified nor agreed on): until there are none, it
    cannot be accepted (ADR 0017).
    """

    def current() -> Mapping[str, str] | None:
        if callable(current_fingerprints):
            return current_fingerprints()
        return current_fingerprints

    def load() -> list[RequirementVerdict]:
        return [
            RequirementVerdict(
                id=r.id,
                status=r.status,
                rejection_reason=r.rejection_reason,
                review_note=r.review_note,
                scope=r.scope,
                scope_reason=r.scope_reason,
            )
            for r in read_requirements(path).requirement
            if r.status != "needs_review" or r.scope != "in_scope"
        ]

    def is_current(verdict: RequirementVerdict) -> bool:
        file = read_requirements(path)
        return any(_judges(verdict, r, file) for r in file.requirement)

    def record(verdict: RequirementVerdict) -> None:
        with requirements_lock(path):
            file = read_requirements(path)
            for index, requirement in enumerate(file.requirement):
                if _judges(verdict, requirement, file):  # an agent may have edited it just now
                    updates: dict[str, object] = {}
                    accepting = verdict.status == "accepted" and requirement.status != "accepted"
                    if accepting and DECIDED_OTHERWISE in requirement.review_note:
                        raise RefusedVerdict(
                            f"{requirement.id} does not follow your decision on its assumption yet: "
                            "have the agent revise it first."
                        )
                    cites = [*requirement.cites, *(c for a in file.assumed(requirement.id) for c in a.cites)]
                    if accepting and unverified_sources and (left := unverified_sources(list(dict.fromkeys(cites)))):
                        raise RefusedVerdict(
                            f"{requirement.id} cites sources not verified yet: {', '.join(left)}. "
                            "Verify them on its card first."
                        )
                    if verdict.status is not None:
                        updates |= {
                            "status": verdict.status,
                            "rejection_reason": verdict.rejection_reason.strip(),
                            "review_note": verdict.review_note.strip(),
                        }
                        # A scope toggle resends the current status; only a new final decision
                        # (accept or reject) clears the stale-source warning.
                        if verdict.status in ("accepted", "rejected") and verdict.status != requirement.status:
                            current_map = current()
                            if current_map is not None:
                                updates["source_fingerprints"] = {
                                    cited: current_map.get(cited, "") for cited in requirement.cites
                                }
                                if verdict.status == "rejected":
                                    updates["stale_sources"] = []
                                else:
                                    missing = [
                                        cited for cited in requirement.cites if cited not in current_map
                                    ]
                                    updates["stale_sources"] = missing
                            elif verdict.status == "rejected":
                                updates["stale_sources"] = []
                    if verdict.scope is not None:
                        updates["scope"] = verdict.scope
                        if verdict.scope_reason is not None:
                            updates["scope_reason"] = verdict.scope_reason.strip()
                        elif verdict.scope == "in_scope":
                            updates["scope_reason"] = ""
                    file.requirement[index] = requirement.model_copy(update=updates)
                    break
            else:
                raise RefusedVerdict(CHANGED)
            write_requirements(path, file)

    def import_saved(entries: list[dict]) -> tuple[list[str], list[str]]:
        imported, skipped = [], []
        for entry in entries:
            verdict = RequirementVerdict.model_validate(entry)
            try:
                record(verdict)
                imported.append(verdict.id)
            except RefusedVerdict:
                skipped.append(verdict.id)
        return imported, skipped

    return ReviewTab(
        id="requirements",
        parse=RequirementVerdict.model_validate_json,
        is_current=is_current,
        load=load,
        record=record,
        import_saved=import_saved,
        own_field="review_note",
    )


def assumption_tab(path: Path) -> ReviewTab[AssumptionVerdict]:
    """Overturn or restore Assumptions, on the cards of the Requirements that rest on them. Those
    then wait to be revised."""

    def is_current(verdict: AssumptionVerdict) -> bool:
        return any(a.assumption == verdict.assumption for a in read_requirements(path).assumption)

    def record(verdict: AssumptionVerdict) -> None:
        with requirements_lock(path):
            file = read_requirements(path)
            found = next((a for a in file.assumption if a.assumption == verdict.assumption), None)
            if found is None:
                raise RefusedVerdict(CHANGED)
            file.overturn(found, verdict.overturned)
            write_requirements(path, file)

    def import_saved(entries: list[dict]) -> tuple[list[str], list[str]]:
        imported, skipped = [], []
        for entry in entries:
            verdict = AssumptionVerdict.model_validate(entry)
            try:
                record(verdict)
                imported.append(verdict.assumption[:40])
            except RefusedVerdict:
                skipped.append(verdict.assumption[:40])
        return imported, skipped

    return ReviewTab(
        id="assumptions",
        parse=AssumptionVerdict.model_validate_json,
        is_current=is_current,
        load=lambda: [
            AssumptionVerdict(assumption=a.assumption, overturned=a.overturned)
            for a in read_requirements(path).assumption
            if a.overturned
        ],
        record=record,
        import_saved=import_saved,
        own_field="overturned",
    )


def question_tab(
    path: Path, unverified_sources: Callable[[list[str]], list[str]] | None = None
) -> ReviewTab[QuestionVerdict]:
    """Answer open questions directly in ``requirements.toml``.

    An answer is not accepted while the question cites a source not trusted yet, as for a
    Requirement (``requirement_tab``).
    """

    def load() -> list[QuestionVerdict]:
        return [
            QuestionVerdict(question=q.question, answer=q.answer, accepted=q.accepted)
            for q in read_requirements(path).question
            if q.answer.strip() or q.accepted
        ]

    def is_current(verdict: QuestionVerdict) -> bool:
        return any(q.question == verdict.question for q in read_requirements(path).question)

    def record(verdict: QuestionVerdict) -> None:
        with requirements_lock(path):
            file = read_requirements(path)
            for index, question in enumerate(file.question):
                if question.question == verdict.question:
                    ans = verdict.answer.strip()
                    # The page only shows an answer: another one is what the agent recorded since.
                    if ans and question.answer not in ("", ans):
                        raise RefusedVerdict(CHANGED)
                    accepting = bool(verdict.accepted and ans) and not question.accepted
                    if accepting and unverified_sources and (left := unverified_sources(question.cites)):
                        raise RefusedVerdict(
                            f"This question cites sources not verified yet: {', '.join(left)}. "
                            "Verify them on its card first."
                        )
                    kept = question.model_copy(update={"accepted": bool(verdict.accepted and ans)})
                    kept.give(ans)
                    left = kept.unchecked(file.requirement)
                    if accepting and left:
                        raise RefusedVerdict(
                            f"The agent has not checked these Requirements against the answer yet: "
                            f"{', '.join(left)}."
                        )
                    if accepting and not kept.searched:
                        raise RefusedVerdict(
                            "The agent has not searched the other Requirements for this answer's topic yet."
                        )
                    if kept.accepted and kept.searched and not left:
                        kept.checked = True
                    file.question[index] = kept
                    break
            write_requirements(path, file)

    def import_saved(entries: list[dict]) -> tuple[list[str], list[str]]:
        imported, skipped = [], []
        for entry in entries:
            verdict = QuestionVerdict.model_validate(entry)
            if not is_current(verdict):
                skipped.append(verdict.question[:40])
                continue
            try:
                record(verdict)
                imported.append(verdict.question[:40])
            except RefusedVerdict:
                skipped.append(verdict.question[:40])
        return imported, skipped

    return ReviewTab(
        id="questions",
        parse=QuestionVerdict.model_validate_json,
        is_current=is_current,
        load=load,
        record=record,
        import_saved=import_saved,
        own_field="answer",
    )
