"""Requirements: their schema, their stable IDs, and ``requirements.toml`` (ADR 0009).

``requirements.toml`` is reviewed and edited by a human as a git diff, so it is written in
one fixed order, and merging newly mined Requirements never changes what the human decided.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError, model_validator

from canary.conversion.clause_numbering import clause_number
from canary.conversion.specification_profile import NormativeLevel
from canary.conversion.text_layer import normalise

Form = Literal["modal", "declarative"]
Status = Literal["needs_review", "accepted", "rejected"]
NonBlank = Annotated[str, StringConstraints(pattern=r"\S")]

_HEADER = """\
# Requirements, written by canary-ground. Review each one by setting its status to
# "accepted", or to "rejected" with a rejection_reason. Other comments are not kept.
"""


class MinedRequirement(BaseModel):
    """A Requirement as the miner or the Critic pass hands it in."""

    model_config = ConfigDict(extra="forbid")

    clause_id: NonBlank
    normative_level: NormativeLevel
    form: Form
    """``declarative``: read from a statement with no modal verb."""
    verbatim_quote: str
    requirement_text: NonBlank
    out_of_scope: bool = False
    """A digital testbench cannot check it."""
    source: Literal["miner", "critic"] = "miner"
    critic_notes: list[NonBlank] = []

    @model_validator(mode="after")
    def _declarative_is_shall(self) -> MinedRequirement:
        if self.form == "declarative" and self.normative_level != "SHALL":
            raise ValueError("the normative_level of a declarative Requirement is SHALL")
        return self


class CriticFlag(BaseModel):
    """The Critic pass's finding on a kept Requirement, which it names and cannot edit."""

    model_config = ConfigDict(extra="forbid")

    flag: str
    """The Requirement's ID."""
    note: NonBlank


class UnknownRequirement(Exception):
    """A flag names a Requirement that is not kept."""


class Requirement(MinedRequirement):
    """A grounded Requirement, as ``requirements.toml`` keeps it."""

    id: str
    """``<Clause ID>/R<n>``, never changed or reused."""
    page: int
    """1-based PDF page its quote starts on."""
    status: Status = "needs_review"
    rejection_reason: str = ""

    @model_validator(mode="after")
    def _consistent(self) -> Requirement:
        if not re.fullmatch(re.escape(self.clause_id) + r"/R[1-9]\d*", self.id):
            raise ValueError(f"the ID {self.id} does not fit Clause {self.clause_id}")
        if (self.status == "rejected") != bool(self.rejection_reason.strip()):
            raise ValueError(f"{self.id}: a rejected Requirement, and no other, needs a reason")
        return self

    @property
    def number(self) -> int:
        return int(self.id.rpartition("/R")[2])


class RequirementsFile(BaseModel):
    """What ``requirements.toml`` holds."""

    model_config = ConfigDict(extra="forbid")

    requirement: list[Requirement] = []
    last_number: dict[str, int] = {}
    """The highest number each Clause has given out, so that one deleted is never reused."""

    @model_validator(mode="after")
    def _ids_are_unique(self) -> RequirementsFile:
        seen: set[str] = set()
        for requirement in self.requirement:
            if requirement.id in seen:
                raise ValueError(f"the ID {requirement.id} is used twice")
            seen.add(requirement.id)
            last = self.last_number.get(requirement.clause_id, 0)
            self.last_number[requirement.clause_id] = max(last, requirement.number)
        return self

    def merge(self, mined: MinedRequirement, page: int) -> list[str]:
        """Add ``mined`` if it is new, and return what a reviewer should know.

        The same quote and text in the same Clause is the same Requirement. It is kept as
        it is, but for the Critic pass's notes: a new one puts it back to ``needs_review``
        if it was accepted.
        """
        same_quote = [
            r
            for r in self.requirement
            if r.clause_id == mined.clause_id and _same(r.verbatim_quote, mined.verbatim_quote)
        ]
        for kept in same_quote:
            if _same(kept.requirement_text, mined.requirement_text):
                return _merge_into(kept, mined)
        number = self.last_number.get(mined.clause_id, 0) + 1
        self.last_number[mined.clause_id] = number
        new = Requirement(id=f"{mined.clause_id}/R{number}", page=page, **mined.model_dump())
        self.requirement.append(new)
        shared = ", ".join(r.id for r in same_quote)
        return [f"{new.id}: same quote as {shared}"] if shared else []

    def flag(self, flag: CriticFlag) -> None:
        """Add the note to the Requirement, which a reviewer then has to look at again."""
        for requirement in self.requirement:
            if requirement.id == flag.flag:
                _add_notes(requirement, [flag.note])
                return
        raise UnknownRequirement(f"there is no Requirement {flag.flag} to flag")


def _same(one: str, other: str) -> bool:
    return normalise(one, markdown=True)[0] == normalise(other, markdown=True)[0]


def _add_notes(kept: Requirement, notes: list[str]) -> None:
    if new := [note for note in notes if note not in kept.critic_notes]:
        kept.critic_notes += new
        if kept.status == "accepted":
            kept.status = "needs_review"


def _merge_into(kept: Requirement, mined: MinedRequirement) -> list[str]:
    _add_notes(kept, mined.critic_notes)
    return [
        f"{kept.id}: mined again with {field} {getattr(mined, field)}, kept as {getattr(kept, field)}"
        for field in ("normative_level", "form", "out_of_scope")
        if getattr(mined, field) != getattr(kept, field)
    ]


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
    """Write them in Clause order, then by number, one field per line."""
    parts = [_HEADER]
    for requirement in sorted(
        requirements.requirement, key=lambda r: (clause_number(r.clause_id), r.number)
    ):
        values = requirement.model_dump()
        first = {name: values.pop(name) for name in ("id", "clause_id", "page")}
        last = {name: values.pop(name) for name in ("status", "rejection_reason", "critic_notes")}
        parts.append(_table("[[requirement]]", first | values | last))
    numbers = sorted(requirements.last_number.items(), key=lambda item: clause_number(item[0]))
    parts.append(
        "# The highest number each Clause has given out: never lower one.\n"
        + _table("[last_number]", {json.dumps(clause_id): n for clause_id, n in numbers})
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    whole = path.with_suffix(".tmp")  # so that no other run reads it half written
    whole.write_text("\n".join(parts), encoding="utf-8")
    whole.replace(path)


def _table(heading: str, values: dict[str, object]) -> str:
    # These JSON values are TOML values too, but for a bare DEL, which TOML wants escaped.
    lines = (f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in values.items())
    return "\n".join([heading, *lines]).replace("\x7f", "\\u007f") + "\n"


def describe(error: ValidationError) -> str:
    """Pydantic's findings on one line, each with the field it is about."""
    return "; ".join(
        ": ".join(filter(None, (".".join(map(str, e["loc"])), e["msg"]))) for e in error.errors()
    )
