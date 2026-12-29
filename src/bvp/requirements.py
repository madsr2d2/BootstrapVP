"""Requirements: their schema, their stable IDs, and ``requirements.toml``.

``requirements.toml`` is reviewed and edited by a human, so it is written in one fixed order. Beside
the Requirements it keeps the bare Permissions, the questions, open or answered, and why a line is
cited by none.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import threading
import tomllib
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, ClassVar, Literal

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

Strength = Literal["SHALL", "SHOULD", "MAY"]
Status = Literal["needs_review", "accepted", "rejected"]
Scope = Literal["in_scope", "out_of_scope"]
NonBlank = Annotated[str, StringConstraints(pattern=r"\S")]

_HEADER = """\
# Requirements, written by bvp. Review them with `bvp review`; comments are not kept.
# Until frozen is true, the IDs are numbered anew in printed order when one is added or removed.
"""

CITE_MARK = re.compile(r"\[(p\d+-[^\[\]]*)\]")
"""A citation in a text, beside the claim it carries: ``[p12-7:9]``."""


def cites_in(text: str) -> list[str]:
    """What ``text`` cites, each once, in the order it is read."""
    found = [i.strip() for mark in CITE_MARK.findall(text) for i in re.split("[,;]", mark)]
    return list(dict.fromkeys(filter(None, found)))


def mark_each(text: str) -> str:
    """``text`` with a mark of its own for each citation: ``[p1-2, p1-4]`` is two."""
    return CITE_MARK.sub(lambda mark: " ".join(f"[{i}]" for i in cites_in(mark[0])), text)


DECIDED_MARK = re.compile(r"\s*\[decided ([AQ]\d+)\]")
"""After a claim the text leaves open: the question that decides it, ``[decided Q5]``. While a
model works on the set it names the assumption, ``[decided A2]``."""


def decided_in(text: str) -> list[str]:
    return list(dict.fromkeys(DECIDED_MARK.findall(text)))


def rename_decided(text: str, names: dict[str, str]) -> str:
    """``text`` with each mark by its new name in ``names``, and without those not in it."""
    return DECIDED_MARK.sub(lambda m: f" [decided {names[m[1]]}]" if m[1] in names else "", text)


class _Cites(BaseModel):
    cites: list[str] = Field(
        validation_alias=AliasChoices("from", "cites"), serialization_alias="from"
    )
    """Lines of the PDF, as ``p12-7:9``."""
    citing: ClassVar[str] = ""
    """The field whose text may cite, beside each claim."""

    @model_validator(mode="before")
    @classmethod
    def _cited_in_text(cls, data: object) -> object:
        """Where its text cites, that is all it cites: a second list could disagree."""
        text = data.get(cls.citing) if isinstance(data, dict) else None
        if not isinstance(data, dict) or not isinstance(text, str) or not (cites := cites_in(text)):
            return data
        return {k: v for k, v in data.items() if k != "cites"} | {cls.citing: mark_each(text), "from": cites}


class DerivedRequirement(_Cites):
    """A Requirement as a model hands it in: one behaviour that one checker can judge."""

    citing = "rule"

    name: NonBlank
    rule: NonBlank
    """The whole rule, with everything that is fixed."""
    strength: Strength
    monitor: list[NonBlank] = Field(min_length=1)
    """External interfaces, signals, or transactions the testbench monitor observes."""
    white_box_signals: list[NonBlank]
    """Those of the watched things that no interface of the design shows."""
    trigger: NonBlank
    """The positive check condition on the monitored signals (event -> pass outcome)."""
    coverage: list[NonBlank]
    """What a test varies, each with its values: the checker's coverage list. Full coverage is
    every combination the rule allows. Suggestions, not the Specification's words."""

    @field_validator("monitor", mode="before")
    @classmethod
    def _coerce_monitor_list(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value


class DerivedPermission(_Cites):
    """What the Specification allows and no design can fail, so that no checker flags it."""

    permission: NonBlank
    applies_to: NonBlank
    requirements: list[str]
    """The Requirements whose checkers must allow it."""


class DerivedAssumption(_Cites):
    """An open point of the Specification that the deriving model decided: the reading chosen, and
    why. ``requirements.toml`` keeps it as a question that is answered (``KeptQuestion.decide``)."""

    citing = "why"

    question: str = ""
    """What was decided, as a question; made from the reading if it is not given."""
    assumption: NonBlank
    """The reading the Requirements are written by."""
    alternative: NonBlank
    """The best reading not chosen."""
    why: NonBlank
    requirements: list[str]
    """The Requirements that rest on it."""


class OpenQuestion(_Cites):
    """A point the Specification does not answer, so that a human has to."""

    citing = "context"

    question: NonBlank
    context: str = ""
    """What is missing; or, once a model answered it, why it answered so."""


class Uncited(BaseModel):
    """Why nothing cites these lines."""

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
    scope: Scope = "in_scope"
    scope_reason: str = ""

    @model_validator(mode="before")
    @classmethod
    def _without_old_fields(cls, data: object) -> object:
        """Files written before 2027 hold fields that no longer mean anything."""
        old = ("review_note", "source_fingerprints", "stale_sources")
        return {k: v for k, v in data.items() if k not in old} if isinstance(data, dict) else data

    @model_validator(mode="after")
    def _consistent(self) -> Requirement:
        if not re.fullmatch(r"R[1-9]\d*", self.id):
            raise ValueError(f"{self.id} is no Requirement ID")
        if (self.status == "rejected") != bool(self.rejection_reason.strip()):
            raise ValueError(f"{self.id}: a rejected Requirement, and no other, needs a reason")
        return self

    @property
    def number(self) -> int:
        return int(self.id.removeprefix("R"))

    @property
    def fingerprint(self) -> str:
        """Of all that was derived: what a human judged, so that no verdict lands on other text."""
        said = json.dumps(self.derived, ensure_ascii=False)
        return hashlib.sha256(said.encode()).hexdigest()[:16]

    @property
    def derived(self) -> dict[str, object]:
        """What was derived of it, without its review."""
        return {name: getattr(self, name) for name in DerivedRequirement.model_fields}

    def first_line(self) -> tuple[int, int]:
        """Where it stands in the PDF: the page it cites most lines of, and the first there."""
        runs = [re.findall(r"\d+", i) for i in self.cites]  # p12-7:9 is page 12, lines 7 to 9
        lines = [(int(page), n) for page, *ends in runs for n in range(int(ends[0]), int(ends[-1]) + 1)]
        page = Counter(page for page, _ in lines).most_common(1)[0][0]
        return min(line for line in lines if line[0] == page)


class Permission(DerivedPermission):
    model_config = ConfigDict(extra="forbid")


class KeptQuestion(OpenQuestion):
    """A question as ``requirements.toml`` keeps it: open, answered, or accepted by a human."""

    model_config = ConfigDict(extra="forbid")

    answer: str = ""
    decided: str = ""
    """The answer the deriving model gave. The Requirements in ``updated`` are written by it."""
    alternative: str = ""
    """The best answer not chosen."""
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

    @classmethod
    def decide(cls, made: DerivedAssumption, requirements: list[str]) -> KeptQuestion:
        """The question that ``made`` answers. ``requirements`` are already written by the answer."""
        return cls(
            question=made.question.strip() or f"Is this the right reading? {made.assumption}",
            context=made.why, cites=made.cites, answer=made.assumption, decided=made.assumption,
            alternative=made.alternative, updated=requirements,
        )  # fmt: skip

    @property
    def as_decided(self) -> bool:
        """Whether the model's own answer holds. It knew then which Requirements rest on it, so no
        others are to be searched for."""
        return bool(self.answer) and self.answer == self.decided

    def candidates(self, requirements: list[Requirement]) -> list[str]:
        """The Requirements the answer may affect, in the order of the file."""
        named = {*self.to_check, *self.updated, *self.not_affected}
        cites = set() if self.checked or self.as_decided else set(self.cites)
        return [r.id for r in requirements if r.id in named or cites & set(r.cites)]

    def unchecked(self, requirements: list[Requirement]) -> list[str]:
        """The candidates neither updated nor found not to be affected."""
        return [
            i for i in self.candidates(requirements) if i not in self.updated and i not in self.not_affected
        ]

    def outcome(self, requirement_id: str) -> str:
        """What checking a candidate against the answer found: updated, not_affected, or open."""
        if requirement_id in self.updated:
            return "updated"
        return "not_affected" if requirement_id in self.not_affected else "open"

    def give(self, answer: str) -> None:
        """Take ``answer``; if it is a new one, every candidate is to be checked again. The one
        before stays at hand as the alternative to an answer a model gave."""
        if answer.strip() != self.answer:
            if self.decided and self.answer:
                self.alternative = self.answer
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
        """Have ``ids`` checked again, as their text is not what it was when they were checked. The
        model's own answer needs none: they were written together."""
        if self.as_decided:
            return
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


class Source(BaseModel):
    """The PDF whose lines the Requirements cite, as ``p12-7:9``."""

    model_config = ConfigDict(extra="forbid")

    pdf: str
    sha256: str
    pages: list[int]
    """The pages read, from 1."""


class RequirementsFile(BaseModel):
    """What ``requirements.toml`` holds."""

    model_config = ConfigDict(extra="forbid")

    frozen: bool = False
    """Whether the IDs are final, so that testbenches can name them."""
    last_number: int = 0
    """The highest number given out, so that one deleted is never reused."""
    source: Source | None = None
    """None only while there is no file."""
    requirement: list[Requirement] = []
    permission: list[Permission] = []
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
        for question in self.question:
            if unknown := [
                i for i in [*question.to_check, *question.updated, *question.not_affected] if i not in seen
            ]:
                raise ValueError(f"a question names the unknown Requirement {unknown[0]}")
        return self

    def waits_for(self, requirement_id: str) -> list[int]:
        """The numbers of the questions a Requirement rests on, or may, that no human accepted yet."""
        return [
            place
            for place, question in enumerate(self.question, start=1)
            if not question.accepted and requirement_id in question.candidates(self.requirement)
        ]

    def rename_in_questions(self, names: dict[str, str]) -> None:
        """Have each question name its Requirements as ``names`` does. One that a model answered,
        and that no human changed or accepted, goes with the last Requirement that rests on it."""
        kept = []
        for question in self.question:
            question.rename(names)
            if question.updated or question.to_check or question.accepted or not question.as_decided:
                kept.append(question)
        self.keep_questions(kept)

    def keep_questions(self, kept: list[KeptQuestion]) -> None:
        """Keep only these questions, and have the rules call each by its new number."""
        places = {id(q): place for place, q in enumerate(kept, start=1)}
        names = {f"Q{n}": f"Q{places[id(q)]}" for n, q in enumerate(self.question, start=1) if id(q) in places}
        for requirement in self.requirement:
            requirement.rule = rename_decided(requirement.rule, names)
        self.question = kept

    def linked(self, index: int) -> set[str]:
        """The Requirements whose rule marks a claim as decided by question ``index``."""
        return {r.id for r in self.requirement if f"Q{index}" in decided_in(r.rule)}

    def number_in_order(self) -> dict[str, str]:
        """Number all from R1 in printed order; returns the new ID of each old one."""
        self.requirement.sort(key=lambda r: (r.first_line(), r.number))
        renamed = {r.id: f"R{n}" for n, r in enumerate(self.requirement, start=1)}
        for requirement in self.requirement:
            requirement.id = renamed[requirement.id]
        for permission in self.permission:
            permission.requirements = [renamed[i] for i in permission.requirements]
        self.rename_in_questions(renamed)
        self.last_number = len(self.requirement)
        return renamed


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
    """Write them in the order of their numbers, one field per line. None stays accepted while a
    question it rests on is not."""
    for requirement in requirements.requirement:
        if requirement.status == "accepted" and requirements.waits_for(requirement.id):
            requirement.status = "needs_review"
    parts = [
        _HEADER
        + f"frozen = {_value(requirements.frozen)}\n"
        + f"last_number = {requirements.last_number}  # the highest ever given out: never lower it\n"
    ]
    if requirements.source:
        parts.append(_table("[source]", requirements.source.model_dump()))
    for requirement in sorted(requirements.requirement, key=lambda r: r.number):
        values = requirement.model_dump(by_alias=True)
        first = {name: values.pop(name) for name in ("id", "name", "strength", "rule")}
        last = {
            name: values.pop(name)
            for name in (
                "from",
                "pages",
                "status",
                "rejection_reason",
                "scope",
                "scope_reason",
            )
        }
        parts.append(_table("[[requirement]]", first | values | last))
    for heading, items in (
        ("[[permission]]", requirements.permission),
        ("[[question]]", requirements.question),
        ("[[uncited]]", requirements.uncited),
    ):
        for item in items:
            values = item.model_dump(by_alias=True)
            for name in ("decided", "alternative", "to_check", "updated", "not_affected", "searched", "checked"):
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
