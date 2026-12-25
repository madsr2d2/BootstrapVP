"""Specification profiles: each Specification's house style, kept out of the code (ADR 0009).

A Specification profile says how one document is written: its Figure and Table captions, how
it marks Informative blocks, its list glyphs and its Normative vocabulary. It tunes no
parser: the converter has no settings of its own (ADR 0018).
Each is a TOML file in ``specs/profiles/``, and ``bvp-convert`` records the one it used
beside its output.
"""

from __future__ import annotations

import re
import tomllib
from collections import Counter
from functools import cached_property
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

DEFAULT_SPECIFICATION_PROFILE = Path("specs/profiles/iso-11898-1.toml")
SPECIFICATION_PROFILE_JSON = "specification-profile.json"

FigureNumber = int | str
"""A Figure's number as printed: ``9``, or ``"3-5"`` where it is numbered per chapter."""
NormativeLevel = Literal["SHALL", "SHOULD", "MAY"]


def figure_order(number: FigureNumber) -> list[tuple[bool, int, str]]:
    """Sorts Figures as a Specification numbers them: 3-5 before 3-10."""
    parts = re.split(r"[.-]", str(number))
    return [(not p.isdigit(), int(p) if p.isdigit() else 0, p) for p in parts]


def _names_its_number(pattern: re.Pattern[str]) -> re.Pattern[str]:
    if "number" not in pattern.groupindex:
        raise ValueError("a caption pattern needs a group (?P<number>...)")
    return pattern


CaptionPattern = Annotated[re.Pattern[str], AfterValidator(_names_its_number)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class InformativeBlocks(_Model):
    """How a Specification marks text that explains but imposes no obligation."""

    labels: list[str] = Field(min_length=1)
    """The words that open an Informative block, with or without a number after them."""
    extent: Literal["block", "until next binding label"]
    """What a label marks: the block it opens, or also all that follows in its Clause, up to
    the next label that binds. The second is for labels on a line of their own."""


class NormativeVocabulary(_Model):
    """Which statements bind, and at what Normative level."""

    marked_by: Literal["verbal form", "label"]
    """Whether a binding statement is told by a word in it, or by a label above it."""
    levels: dict[str, NormativeLevel] = Field(min_length=1)
    declarative: bool
    """Whether a statement in Normative text that has none of these binds too, as SHALL."""


class SpecificationProfile(_Model):
    name: str
    figure_caption: CaptionPattern
    table_caption: CaptionPattern
    """May have a group ``continued``, for the later parts of a Table split over pages."""
    list_glyphs: str = Field(min_length=1)
    """Every character that opens a printed list item."""
    informative_blocks: InformativeBlocks
    normative_vocabulary: NormativeVocabulary
    glossary_headings: list[str] = Field(default_factory=list)
    """Regexes matching Clause headings that hold terms, definitions or abbreviations.
    Empty uses the built-in common headings."""
    informative_clauses: list[str] = Field(default_factory=list)
    """Clause IDs (e.g. ``"5"`` or ``"5.1"``) whose text and subclauses are treated as
    Informative (context only; no Requirements derived from them)."""

    @field_validator("informative_clauses")
    @classmethod
    def _valid_informative_clauses(cls, clauses: list[str]) -> list[str]:
        cleaned: list[str] = []
        for clause in clauses:
            stripped = clause.strip()
            if not stripped:
                raise ValueError("an informative_clauses entry must not be empty")
            cleaned.append(stripped)
        return cleaned

    @field_validator("glossary_headings")
    @classmethod
    def _valid_glossary_headings(cls, patterns: list[str]) -> list[str]:
        for pattern in patterns:
            if not pattern.strip():
                raise ValueError("a glossary heading pattern must not be empty")
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError(f"invalid glossary heading pattern {pattern!r}: {error}") from error
        return patterns

    def figure_number(self, text: str) -> FigureNumber | None:
        """The number of the Figure whose caption ``text`` opens with; None for no caption."""
        match = self.figure_caption.match(text)
        if not match:
            return None
        number = match["number"]
        return int(number) if number.isdecimal() else number

    def table_part(self, text: str) -> str | None:
        """``Table N`` or ``Table N (continued)``, as the caption ``text`` names it; None for
        no caption."""
        match = self.table_caption.match(text)
        if not match:
            return None
        continued = match.groupdict().get("continued")
        return f"Table {match['number']}" + (" (continued)" if continued else "")

    def is_informative_clause(self, clause_id: str) -> bool:
        """Whether ``clause_id`` or one of its ancestor Clauses is listed in ``informative_clauses``."""
        return any(clause_id == c or clause_id.startswith(f"{c}.") for c in self.informative_clauses)

    def opens_informative(self, text: str) -> bool:
        """Whether ``text`` opens with the label of an Informative block."""
        return bool(self._informative_label.match(text))

    def is_informative_label(self, text: str) -> bool:
        """Whether ``text`` is the label of an Informative block and nothing more."""
        labels = "|".join(map(re.escape, self.informative_blocks.labels))
        return bool(re.fullmatch(rf"(?:{labels})(?:\s+\d[\d.]*)?\s*:?", text.strip()))

    def binding_words(self, text: str) -> Counter[str]:
        """How often ``text`` has each word, or line-opening label, of the Normative vocabulary."""
        words = "|".join(map(re.escape, sorted(self.normative_vocabulary.levels, key=len, reverse=True)))
        if self.normative_vocabulary.marked_by == "label":
            return Counter(re.findall(rf"^({words})(?:[:\s]|$)", text, re.M))
        return Counter(re.findall(rf"\b(?:{words})\b", text))

    def opens_binding(self, text: str) -> bool:
        """Whether ``text`` opens with a label that binds; never where no label does."""
        return bool(self._binding_label and self._binding_label.match(text))

    @cached_property
    def list_marker(self) -> re.Pattern[str]:
        """A list glyph opening a text, and the space after it."""
        return re.compile(rf"^[{re.escape(self.list_glyphs)}]\s*")

    def without_glyphs(self, text: str) -> str:
        """``text`` without its list glyphs, which a symbol font may draw from private use."""
        return re.sub(f"[{re.escape(self.list_glyphs)}]", "", text)

    @cached_property
    def _informative_label(self) -> re.Pattern[str]:
        return _opening(self.informative_blocks.labels)

    @cached_property
    def _binding_label(self) -> re.Pattern[str] | None:
        vocabulary = self.normative_vocabulary
        return _opening(list(vocabulary.levels)) if vocabulary.marked_by == "label" else None


def _opening(labels: list[str]) -> re.Pattern[str]:
    return re.compile(rf"^(?:{'|'.join(map(re.escape, labels))})(?:[:\s]|$)")


def load_specification_profile(path: Path) -> SpecificationProfile:
    return SpecificationProfile.model_validate(tomllib.loads(path.read_text()))


def record_specification_profile(profile: SpecificationProfile, conversion_dir: Path) -> None:
    (conversion_dir / SPECIFICATION_PROFILE_JSON).write_text(profile.model_dump_json(indent=2))


def recorded_specification_profile(conversion_dir: Path) -> SpecificationProfile | None:
    """The profile a Specification was converted under; None if none was recorded."""
    path = conversion_dir / SPECIFICATION_PROFILE_JSON
    return SpecificationProfile.model_validate_json(path.read_text()) if path.exists() else None
