"""Requirements: their schema, their stable IDs, and ``requirements.toml`` (ADR 0012).

``requirements.toml`` is reviewed and edited by a human, so it is written in one fixed order,
and what a human decided on a Requirement holds for as long as its text does. Beside the
Requirements it keeps the bare Permissions, the Assumptions, the open questions, and why a sentence
is cited by none.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import threading
import tomllib
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from difflib import SequenceMatcher
from itertools import product
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from bvp.conversion.clause_numbering import clause_number
from bvp.conversion.specification_profile import NormativeLevel

Status = Literal["needs_review", "accepted", "needs_revision", "rejected"]
Scope = Literal["in_scope", "out_of_scope"]
NonBlank = Annotated[str, StringConstraints(pattern=r"\S")]

ClauseOf = Callable[[str], str | None]
"""The Clause a cited Table or Figure is printed in; None for what is no evidence."""
_SENTENCE = re.compile(r".+-\d+")

DECIDED_OTHERWISE = "The reviewer decided an assumption otherwise."
"""Opens a review note that sends a Requirement to be revised after its Assumption was overturned."""

SAME_REQUIREMENT = 0.5
"""Least likeness, of shared citations and wording alike, at which a Requirement derived again
keeps its ID."""

_HEADER = """\
# Requirements, written by bvp ground. Review each one by setting its status to
# "accepted", or to "rejected" with a rejection_reason. Comments are not kept.
# Until frozen is true, the IDs are numbered anew in printed order with every run.
"""


class _Cites(BaseModel):
    cites: list[str] = Field(
        validation_alias=AliasChoices("from", "cites"), serialization_alias="from"
    )
    """IDs of sentences, Tables and Figures, or ``Clause <ID>`` for a Clause given as context."""


class DerivedRequirement(_Cites):
    """A Requirement as a model hands it in: one behaviour that one checker can judge."""

    name: NonBlank
    rule: NonBlank
    """The whole rule, with everything that is fixed."""
    strength: NormativeLevel
    monitor: list[NonBlank] = Field(min_length=1)
    """External interfaces, signals, or transactions the testbench monitor observes."""
    white_box_signals: list[NonBlank] = Field(
        validation_alias=AliasChoices("white_box_signals", "internal")
    )
    """Those of the watched things that no interface of the design shows."""
    trigger: NonBlank = Field(validation_alias=AliasChoices("trigger", "when"))
    """The positive check condition on the monitored signals (event -> pass outcome)."""
    coverage: list[NonBlank] = Field(validation_alias=AliasChoices("coverage", "parameters"))
    """What a test varies, each with its values: the checker's coverage list. Full coverage is
    every combination the rule allows. Suggestions, not the Specification's words."""

    @field_validator("monitor", mode="before")
    @classmethod
    def _coerce_monitor_list(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @property
    def black_box(self) -> bool:
        return not self.white_box_signals


class DerivedPermission(_Cites):
    """What the Specification allows and no design can fail, so that no checker flags it."""

    permission: NonBlank
    applies_to: NonBlank
    requirements: list[str]
    """The Requirements whose checkers must allow it."""


class DerivedAssumption(_Cites):
    """An unclear point of the Specification that was decided: the reading chosen, and why."""

    assumption: NonBlank
    """The reading the Requirements are written by."""
    alternative: NonBlank
    """The best reading not chosen."""
    why: NonBlank
    requirements: list[str]
    """The Requirements that rest on it."""


class OpenQuestion(_Cites):
    """A point the Specification does not answer, so that a human has to."""

    question: NonBlank
    context: str = ""


class Uncited(BaseModel):
    """Why nothing cites a sentence."""

    sentence: NonBlank
    why: NonBlank


class Requirement(DerivedRequirement):
    """A grounded Requirement, as ``requirements.toml`` keeps it."""

    model_config = ConfigDict(extra="forbid")

    id: str
    """``R<n>``, in printed order; once the file is frozen, never changed or reused."""
    pages: list[int]
    """1-based PDF pages of what it cites."""
    status: Status = "needs_review"
    rejection_reason: str = ""
    review_note: str = ""
    scope: Scope = "in_scope"
    scope_reason: str = ""
    source_fingerprints: dict[str, str] | None = None
    """Fingerprint of each cited source when grounded or reviewed; None before tracking."""
    stale_sources: list[str] = []
    """Cited source IDs that changed after this Requirement was derived."""

    @model_validator(mode="after")
    def _consistent(self) -> Requirement:
        if not re.fullmatch(r"R[1-9]\d*", self.id):
            raise ValueError(f"{self.id} is no Requirement ID")
        if (self.status == "rejected") != bool(self.rejection_reason.strip()):
            raise ValueError(f"{self.id}: a rejected Requirement, and no other, needs a reason")
        if (self.status == "needs_revision") != bool(self.review_note.strip()):
            raise ValueError(f"{self.id}: a needs_revision Requirement, and no other, needs a review_note")
        return self

    @property
    def number(self) -> int:
        return int(self.id.removeprefix("R"))

    @property
    def fingerprint(self) -> str:
        """Of all that was derived: what a human judged, so that no verdict lands on other text."""
        said = json.dumps(_derived(self), ensure_ascii=False)
        return hashlib.sha256(said.encode()).hexdigest()[:16]

    def clause(self, clause_of: ClauseOf) -> str:
        """The Clause most of the sentences it cites stand in, the first of equals; of the Tables
        and Figures if it cites no sentence."""
        sentences = [i.rpartition("-")[0] for i in self.cites if _SENTENCE.fullmatch(i)]
        clauses = sentences or [clause for i in self.cites if (clause := clause_of(i))]
        if not clauses:
            raise ValueError(f"{self.id} cites nothing that stands in a Clause")
        return Counter(clauses).most_common(1)[0][0]

    def place(self, clause_of: ClauseOf) -> tuple[tuple[int, ...], float]:
        """Where it stands in the Specification: its Clause, then the first sentence cited there."""
        clause = self.clause(clause_of)
        numbers = [int(i.rpartition("-")[2]) for i in self.cites if _SENTENCE.fullmatch(i) and i.startswith(f"{clause}-")]
        return clause_number(clause), min(numbers, default=math.inf)


class Permission(DerivedPermission):
    model_config = ConfigDict(extra="forbid")


class Assumption(DerivedAssumption):
    """An Assumption as ``requirements.toml`` keeps it. Accepting a Requirement accepts it too."""

    model_config = ConfigDict(extra="forbid")

    overturned: str = ""
    """The reading a human chose instead. It is then their decision, and no Assumption any more."""

    @property
    def reading(self) -> str:
        """The reading that holds now."""
        return self.overturned or self.assumption


class KeptQuestion(OpenQuestion):
    model_config = ConfigDict(extra="forbid")

    answer: str = ""
    accepted: bool = False
    to_check: list[str] = []
    """Requirements the answer may affect, besides those that share a citation with the question."""
    updated: list[str] = []
    """The Requirements the answer affected: the agent edited them to follow it."""
    not_affected: dict[str, str] = {}
    """Those the agent checked and left as they are, each with the reason."""
    searched: list[str] = []
    """What all Requirements were searched for, to find affected ones that share no citation."""
    checked: bool = False
    """Whether the answer was accepted with every candidate checked; no more are suggested then."""

    @model_validator(mode="after")
    def _consistent(self) -> KeptQuestion:
        if both := [i for i in self.updated if i in self.not_affected]:
            raise ValueError(f"{both[0]} is both updated and not affected")
        return self

    def candidates(self, requirements: list[Requirement]) -> list[str]:
        """The Requirements the answer may affect, in the order of the file."""
        named = {*self.to_check, *self.updated, *self.not_affected}
        cites = set() if self.checked else set(self.cites)
        return [r.id for r in requirements if r.id in named or cites & set(r.cites)]

    def unchecked(self, requirements: list[Requirement]) -> list[str]:
        """The candidates neither updated nor found not to be affected."""
        return [
            i for i in self.candidates(requirements) if i not in self.updated and i not in self.not_affected
        ]

    def give(self, answer: str) -> None:
        """Take ``answer``; if it is a new one, every candidate is to be checked again."""
        if answer.strip() != self.answer:
            self.answer = answer.strip()
            self.searched = []
            self.check_again({*self.updated, *self.not_affected})

    def follow(self, ids: list[str]) -> None:
        """Note that ``ids`` were edited to follow the answer."""
        self.updated = list(dict.fromkeys([*self.updated, *ids]))
        self.not_affected = {i: why for i, why in self.not_affected.items() if i not in ids}
        self.to_check = [i for i in self.to_check if i not in ids]

    def leave(self, reasons: dict[str, str]) -> None:
        """Note that the answer does not affect the Requirements in ``reasons``, and why."""
        self.not_affected = {**self.not_affected, **reasons}
        self.updated = [i for i in self.updated if i not in reasons]
        self.to_check = [i for i in self.to_check if i not in reasons]

    def rename(self, names: dict[str, str]) -> None:
        """Call each Requirement by its new name in ``names``, and forget those not in it."""
        self.to_check = list(dict.fromkeys(names[i] for i in self.to_check if i in names))
        self.updated = list(dict.fromkeys(names[i] for i in self.updated if i in names))
        self.not_affected = {
            names[i]: why
            for i, why in self.not_affected.items()
            if i in names and names[i] not in self.updated
        }

    def reopen(self, ids: set[str]) -> None:
        """Have ``ids`` checked again, as their text is not what it was when they were checked."""
        if again := ids & {*self.to_check, *self.updated, *self.not_affected}:
            self.check_again(again)
            self.accepted = False

    def check_again(self, ids: set[str]) -> None:
        """Make ``ids`` unchecked candidates."""
        self.to_check = list(dict.fromkeys([*self.to_check, *sorted(ids)]))
        self.updated = [i for i in self.updated if i not in ids]
        self.not_affected = {i: why for i, why in self.not_affected.items() if i not in ids}
        self.checked = False


class KeptUncited(Uncited):
    model_config = ConfigDict(extra="forbid")


class GroundedRequirement(BaseModel):
    """A Requirement that passed Grounding, before it has an ID of its own."""

    key: str
    """What the answer it came in calls it."""
    pages: list[int]
    requirement: DerivedRequirement
    source_fingerprints: dict[str, str] = {}


class GroundedSet(BaseModel):
    """What one answer holds, as far as it is grounded."""

    requirements: list[GroundedRequirement] = []
    permissions: list[DerivedPermission] = []
    """Naming Requirements by their key."""
    assumptions: list[DerivedAssumption] = []
    """Naming Requirements by their key too, each at least one."""
    questions: list[OpenQuestion] = []
    uncited: list[Uncited] = []


class RequirementsFile(BaseModel):
    """What ``requirements.toml`` holds."""

    model_config = ConfigDict(extra="forbid")

    frozen: bool = False
    """Whether the IDs are final, so that testbenches can name them."""
    last_number: int = 0
    """The highest number given out, so that one deleted is never reused."""
    requirement: list[Requirement] = []
    permission: list[Permission] = []
    assumption: list[Assumption] = []
    question: list[KeptQuestion] = []
    uncited: list[KeptUncited] = []

    @model_validator(mode="after")
    def _ids_are_unique(self) -> RequirementsFile:
        seen: set[str] = set()
        for requirement in self.requirement:
            if requirement.id in seen:
                raise ValueError(f"the ID {requirement.id} is used twice")
            seen.add(requirement.id)
            self.last_number = max(self.last_number, requirement.number)
        for permission in self.permission:
            if unknown := [i for i in permission.requirements if i not in seen]:
                raise ValueError(f"a permission names the unknown Requirement {unknown[0]}")
        for assumption in self.assumption:
            if unknown := [i for i in assumption.requirements if i not in seen]:
                raise ValueError(f"an assumption names the unknown Requirement {unknown[0]}")
            if not assumption.requirements:
                raise ValueError(f"no Requirement rests on the assumption: {assumption.assumption}")
        for question in self.question:
            if unknown := [
                i for i in [*question.to_check, *question.updated, *question.not_affected] if i not in seen
            ]:
                raise ValueError(f"a question names the unknown Requirement {unknown[0]}")
        return self

    def assumed(self, requirement_id: str) -> list[Assumption]:
        """The Assumptions a Requirement rests on."""
        return [a for a in self.assumption if requirement_id in a.requirements]

    def fingerprint(self, requirement: Requirement) -> str:
        """Of all a human judges on its card: the Requirement and what it assumes."""
        if not (assumed := self._assumed_text(requirement.id)):
            return requirement.fingerprint
        said = json.dumps([requirement.fingerprint, assumed], ensure_ascii=False)
        return hashlib.sha256(said.encode()).hexdigest()[:16]

    def _assumed_text(self, requirement_id: str) -> list[list[object]]:
        return sorted([a.reading, a.alternative, a.why, a.cites] for a in self.assumed(requirement_id))

    def rename_assumed(self, names: dict[str, str]) -> None:
        """Have each Assumption name its Requirements as ``names`` does, and forget those not in
        it. An Assumption no Requirement rests on any more goes."""
        for assumption in self.assumption:
            assumption.requirements = list(
                dict.fromkeys(names[i] for i in assumption.requirements if i in names)
            )
        self.assumption = [a for a in self.assumption if a.requirements]

    @contextmanager
    def reopening_assumed(self) -> Iterator[list[str]]:
        """Have each accepted Requirement reviewed again whose Assumptions change meanwhile, as they
        were accepted with it. Yields a list that holds their IDs afterwards."""
        before = {r.id: self._assumed_text(r.id) for r in self.requirement if r.status == "accepted"}
        reopened: list[str] = []
        yield reopened
        for requirement in self.requirement:
            if requirement.status != "accepted" or requirement.id not in before:
                continue
            if self._assumed_text(requirement.id) != before[requirement.id]:
                requirement.status = "needs_review"
                reopened.append(requirement.id)

    def overturn(self, assumption: Assumption, reading: str) -> list[str]:
        """Put a human's ``reading`` in place of ``assumption``, and send every Requirement that
        rests on it to be revised. An empty one restores the Assumption. Returns their IDs."""
        reading = reading.strip()
        if reading == assumption.overturned:
            return []

        def note(old: str, new: str) -> str:
            return f"{DECIDED_OTHERWISE} Not: {old} Instead: {new}"

        # Not carried out yet, if it is still there: then nothing has to be undone.
        pending = note(assumption.assumption, assumption.overturned)
        restored = note(assumption.overturned, assumption.assumption)
        assumption.overturned = reading
        sent = []
        for requirement in self.requirement:
            if requirement.id not in assumption.requirements or requirement.status == "rejected":
                continue
            notes = [n for n in requirement.review_note.split("\n") if n]
            carried_out = pending not in notes
            notes = [n for n in notes if n not in (pending, restored)]
            if reading:
                notes.append(note(assumption.assumption, reading))
            elif carried_out:
                notes.append(restored)
            requirement.review_note = "\n".join(notes)
            requirement.status = "needs_revision" if notes else "needs_review"
            sent.append(requirement.id)
        return sent

    def replace(
        self,
        grounded: GroundedSet,
        clause_ids: set[str],
        lies_in: Callable[[str], bool],
        clause_of: ClauseOf,
    ) -> tuple[dict[str, str], list[str]]:
        """Put ``grounded`` in place of all that was derived from the same Clauses before.

        ``lies_in`` tells whether a citation lies in one of ``clause_ids``. A Requirement
        derived again keeps its ID, and its review if its text is the same. One that is not
        derived any more goes, unless a human decided on it. Until the file is frozen, all are
        then numbered in printed order. Returns the ID each key got, and what a reviewer should know.
        """
        before = [r for r in self.requirement if r.clause(clause_of) in clause_ids]
        others = [r for r in self.requirement if r not in before]
        again = _pair(before, grounded.requirements)
        ids: dict[str, str] = {}
        notes: list[tuple[str, str]] = []
        gone: list[str] = []
        now: list[Requirement] = []
        for new in grounded.requirements:
            old = again.get(new.key)
            requirement = self._number(new) if old is None else _update(old, new, notes)
            ids[new.key] = requirement.id
            now.append(requirement)
        for old in before:
            if old.id in ids.values():
                continue
            if old.status == "needs_review":
                gone.append(f"{old.id}: not derived any more, removed: {old.name}")
            else:
                now.append(old)
                notes.append((old.id, f"not derived any more, kept because it is {old.status}"))
        self.requirement = others + now

        kept = {r.id for r in self.requirement}
        self.permission = [
            p.model_copy(update={"requirements": [i for i in p.requirements if i in kept]})
            for p in self.permission
            if not any(map(lies_in, p.cites))
        ] + [
            Permission(
                permission=p.permission, applies_to=p.applies_to, cites=p.cites,
                requirements=[ids[key] for key in p.requirements],
            )
            for p in grounded.permissions
        ]  # fmt: skip
        with self.reopening_assumed() as reopened:
            self._replace_assumed(grounded.assumptions, ids, kept, lies_in)
        notes += [(i, "what it assumes changed, to review again") for i in reopened]
        asked = {q.question: q for q in self.question}
        self.question = [q for q in self.question if not any(map(lies_in, q.cites))] + [
            asked[q.question].model_copy(update={"cites": q.cites, "context": q.context})
            if q.question in asked
            else KeptQuestion(**q.model_dump())
            for q in grounded.questions
        ]
        was = {r.id: _derived(r) for r in before}
        anew = {r.id for r in now if r.id in was and _derived(r) != was[r.id]}
        for question in self.question:
            question.rename({i: i for i in kept})
            question.reopen(anew)
        self.uncited = [u for u in self.uncited if not lies_in(u.sentence)] + [
            KeptUncited(sentence=u.sentence, why=u.why) for u in grounded.uncited
        ]
        renamed = {} if self.frozen else self._number_in_order(clause_of)
        ids = {key: renamed.get(name, name) for key, name in ids.items()}
        return ids, gone + [f"{renamed.get(name, name)}: {note}" for name, note in notes]

    def _replace_assumed(
        self,
        assumptions: list[DerivedAssumption],
        ids: dict[str, str],
        kept: set[str],
        lies_in: Callable[[str], bool],
    ) -> None:
        """As ``replace`` does with the Requirements. What a human overturned stays overturned."""
        overturned = {a.assumption: a for a in self.assumption if a.overturned}
        now = [
            Assumption(
                **a.model_dump(exclude={"requirements"}),
                requirements=list(dict.fromkeys(ids[key] for key in a.requirements)),
                overturned=overturned[a.assumption].overturned if a.assumption in overturned else "",
            )
            for a in assumptions
        ]
        again = {a.assumption for a in now}
        self.assumption = [
            a
            for a in self.assumption
            if not any(map(lies_in, a.cites)) or (a.overturned and a.assumption not in again)
        ] + now
        self.rename_assumed({i: i for i in kept})

    def _number_in_order(self, clause_of: ClauseOf) -> dict[str, str]:
        """Number all from R1 in printed order; returns the new ID of each old one."""
        self.requirement.sort(key=lambda r: (r.place(clause_of), r.number))
        renamed = {r.id: f"R{n}" for n, r in enumerate(self.requirement, start=1)}
        for requirement in self.requirement:
            requirement.id = renamed[requirement.id]
        for permission in self.permission:
            permission.requirements = [renamed[i] for i in permission.requirements]
        self.rename_assumed(renamed)
        for question in self.question:
            question.rename(renamed)
        self.last_number = len(self.requirement)
        return renamed

    def _number(self, new: GroundedRequirement) -> Requirement:
        self.last_number += 1
        return Requirement(
            id=f"R{self.last_number}",
            pages=new.pages,
            source_fingerprints=new.source_fingerprints,
            **new.requirement.model_dump(),
        )


def _pair(
    before: list[Requirement], now: list[GroundedRequirement]
) -> dict[str, Requirement]:
    """Which Requirement each new one is, by its key: the most alike first, each used once."""
    likeness = [(_alike(old, new.requirement), old, new) for old, new in product(before, now)]
    likeness.sort(key=lambda item: -item[0])
    paired: dict[str, Requirement] = {}
    taken: set[str] = set()
    for score, old, new in likeness:
        if score >= SAME_REQUIREMENT and new.key not in paired and old.id not in taken:
            paired[new.key] = old
            taken.add(old.id)
    return paired


def _alike(one: DerivedRequirement, other: DerivedRequirement) -> float:
    """From 0 to 1. Both may cite one sentence and say different halves of it, and both may
    say nearly the same of different things, so citations and wording count alike."""
    cited, also = set(one.cites), set(other.cites)
    if not cited & also:
        return 0.0
    shared = len(cited & also) / len(cited | also)
    wording = SequenceMatcher(None, _wording(one), _wording(other), autojunk=False).ratio()
    return (shared + wording) / 2


def _wording(requirement: DerivedRequirement) -> list[str]:
    return re.findall(r"\w+", f"{requirement.name} {requirement.rule}".lower())


def _derived(requirement: Requirement) -> dict[str, object]:
    """What was derived of it, without its review."""
    return {name: getattr(requirement, name) for name in DerivedRequirement.model_fields}


def _update(old: Requirement, new: GroundedRequirement, notes: list[tuple[str, str]]) -> Requirement:
    text = new.requirement.model_dump()
    changed_sources = (
        [
            cited
            for cited in old.cites
            if old.source_fingerprints.get(cited) != new.source_fingerprints.get(cited)
        ]
        if old.source_fingerprints is not None
        else []
    )
    if text == {name: getattr(old, name) for name in text}:
        updates: dict[str, object] = {
            "pages": new.pages,
            "source_fingerprints": new.source_fingerprints,
        }
        if changed_sources:
            marked = set(old.stale_sources) | set(changed_sources)
            updates["stale_sources"] = [cited for cited in old.cites if cited in marked]
            if old.status == "accepted":
                updates |= {"status": "needs_review", "rejection_reason": "", "review_note": ""}
                notes.append((old.id, "its source changed, to review again"))
        return old.model_copy(update=updates)
    if old.status != "needs_review":
        because = f" ({old.rejection_reason})" if old.rejection_reason else ""
        notes.append((old.id, f"its text changed, to review again; it was {old.status}{because}"))
    return Requirement(
        id=old.id,
        pages=new.pages,
        scope=old.scope,
        scope_reason=old.scope_reason,
        source_fingerprints=new.source_fingerprints,
        **text,
    )


@contextmanager
def requirements_lock(path: Path) -> Iterator[None]:
    """Serialize read-modify-write access to ``path`` across processes and threads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def read_requirements(path: Path) -> RequirementsFile:
    """The file's Requirements, none if there is no file; ``ValueError`` if an edit broke it."""
    if not path.exists():
        return RequirementsFile()
    try:
        return RequirementsFile.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except ValidationError as error:
        raise ValueError(f"{path}: {describe(error)}") from error
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error


def write_requirements(path: Path, requirements: RequirementsFile) -> None:
    """Write them in the order of their numbers, one field per line."""
    parts = [
        _HEADER
        + f"frozen = {_value(requirements.frozen)}\n"
        + f"last_number = {requirements.last_number}  # the highest ever given out: never lower it\n"
    ]
    for requirement in sorted(requirements.requirement, key=lambda r: r.number):
        values = requirement.model_dump(by_alias=True, exclude_none=True)
        first = {name: values.pop(name) for name in ("id", "name", "strength", "rule")}
        last = {
            name: values.pop(name)
            for name in (
                "from",
                "pages",
                "status",
                "rejection_reason",
                "review_note",
                "scope",
                "scope_reason",
                "source_fingerprints",
                "stale_sources",
            )
            if name in values
        }
        parts.append(_table("[[requirement]]", first | values | last))
    for heading, items in (
        ("[[permission]]", requirements.permission),
        ("[[assumption]]", requirements.assumption),
        ("[[question]]", requirements.question),
        ("[[uncited]]", requirements.uncited),
    ):
        for item in items:
            values = item.model_dump(by_alias=True)
            for name in ("to_check", "updated", "not_affected", "searched", "checked", "overturned"):
                if not values.get(name):
                    values.pop(name, None)  # said only once there is something to say
            parts.append(_table(heading, values))
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        bak_tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.bak.tmp")
        bak_tmp.write_bytes(path.read_bytes())
        bak_tmp.replace(path.with_suffix(path.suffix + ".bak"))
    whole = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    whole.write_text("\n".join(parts), encoding="utf-8")
    whole.replace(path)


def _table(heading: str, values: dict[str, object]) -> str:
    return "\n".join([heading, *(f"{key} = {_value(v)}" for key, v in values.items())]) + "\n"


def _value(value: object) -> str:
    """JSON values are TOML values too, but for a bare DEL, which TOML wants escaped. A rule of
    several lines is written as such."""
    if isinstance(value, dict):
        return "{ " + ", ".join(
            f"{json.dumps(str(key))} = {_value(item)}" for key, item in value.items()
        ) + " }"
    if isinstance(value, str) and "\n" in value:
        lines = (json.dumps(line, ensure_ascii=False)[1:-1] for line in value.split("\n"))
        written = '"""\n' + "\n".join(lines) + '"""'
    else:
        written = json.dumps(value, ensure_ascii=False)
    return written.replace("\x7f", "\\u007f")


def describe(error: ValidationError) -> str:
    """Pydantic's findings on one line, each with the field it is about."""
    return "; ".join(
        ": ".join(filter(None, (".".join(map(str, e["loc"])), e["msg"]))) for e in error.errors()
    )
