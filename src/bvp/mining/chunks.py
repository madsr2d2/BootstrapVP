"""Chunks: what a model reads in one go to derive Requirements (ADR 0012).

A Chunk is cut by the Specification's own Clause numbers, so that Clauses which describe one
mechanism are read together. Everything in it that can bind has an ID a Requirement cites: each
sentence its number in its Clause, each Table and Figure the name it is printed with. Code looks
the text up by that ID, so a citation is never copied.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from bvp.conversion.clauses import parent_clause, plain
from bvp.conversion.informative import clause_role
from bvp.conversion.specification_profile import SpecificationProfile
from bvp.mining.bundles import BundleBlock, BundleClause, BundleFigure, ClauseBundle, Omission
from bvp.mining.sources import clause_fingerprint, evidence_fingerprint


class Evidence(BaseModel):
    """What a Requirement may cite: it stands in Normative text, or is referred to from there."""

    id: str
    kind: Literal["sentence", "formula", "table", "figure"]
    clause_id: str
    """The Clause it is printed in, which may lie outside the Chunk for a Table or Figure."""
    page: int
    text: str
    """Exactly as in the Clause bundle; for a Figure, its caption."""
    fingerprint: str = ""
    """Fingerprint of the converted source this Evidence came from (``bvp.mining.sources``)."""


class Passage(BaseModel):
    """A piece of a Clause as printed, in order."""

    id: str
    """An Evidence ID, or ``<Clause ID>-N<n>`` for Informative text."""
    informative: bool
    text: str


class ChunkClause(BaseModel):
    clause_id: str
    title: str
    passages: list[Passage]
    figures: list[BundleFigure]
    source_fingerprint: str = ""
    """Fingerprint of the Clause bundle this Chunk exposes."""


class Chunk(BaseModel):
    first: str
    last: str
    """The sections it runs from and to, each with all its sub-clauses unless those are listed
    in a Chunk of their own."""
    clauses: list[ChunkClause]
    elsewhere: list[Evidence]
    """The Tables and Figures it refers to that are printed in another Chunk."""
    context: list[BundleClause]
    omitted: list[Omission]
    evidence: list[Evidence]
    """All of it, ``elsewhere`` included. Empty if nothing here can bind."""
    figures: list[BundleFigure]
    """Every Figure to show to the model, with its crop."""
    glossary_fingerprint: str = ""
    """Fingerprint of the glossary context attached to this Chunk, if any."""

    @property
    def name(self) -> str:
        return self.first if self.first == self.last else f"{self.first} to {self.last}"


def build_chunks(
    bundles: dict[str, ClauseBundle],
    profile: SpecificationProfile,
    characters: int,
) -> list[Chunk]:
    """Every bundled Clause, in exactly one Chunk, in printed order.

    A Clause that only explains is left out of a Chunk where others bind, unless they refer to it.

    A Chunk has at most ``characters`` of text of its own, unless one Clause alone has more.
    ``bundles`` are in printed order.
    """
    titles = {clause_id: b.clause.title for clause_id, b in bundles.items()}
    explains = {i for i in bundles if clause_role(i, titles, profile) == "explains"}
    return [
        _Assembler(bundles, profile, _without(piece, explains, bundles), explains).chunk()
        for piece in _cut(bundles, characters, explains)
    ]


# -- cutting ---------------------------------------------------------------------------


@dataclass
class _Section:
    """A Clause and all its sub-clauses."""

    clause_id: str
    size: int
    sections: list[_Section] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.size + sum(section.total for section in self.sections)

    def clause_ids(self) -> Iterator[str]:
        yield self.clause_id
        for section in self.sections:
            yield from section.clause_ids()


@dataclass
class _Piece:
    sections: list[str]
    """The sections it is made of, as the heading of each names it."""
    clause_ids: list[str]
    size: int
    whole: bool
    """Made of whole sections of one level, so that it may take in the next one."""


def _without(piece: _Piece, explains: set[str], bundles: dict[str, ClauseBundle]) -> _Piece:
    """The piece without the Clauses that only explain, or as it is where nothing binds."""
    if any(not bundles[i].clause.informative for i in piece.clause_ids):
        piece.clause_ids = [i for i in piece.clause_ids if i not in explains]
    return piece


def _cut(bundles: dict[str, ClauseBundle], characters: int, explains: set[str]) -> list[_Piece]:
    sections: dict[str, _Section] = {}
    top: list[_Section] = []
    for clause_id, bundle in bundles.items():
        size = 0 if clause_id in explains else sum(len(b.markdown) for b in bundle.clause.blocks)
        section = sections[clause_id] = _Section(clause_id, size)
        above = parent_clause(clause_id)
        while above is not None and above not in sections:  # the gate refused it
            above = parent_clause(above)
        (top if above is None else sections[above].sections).append(section)
    return [piece for section in top for piece in _pieces(section, characters) if piece.clause_ids]


def _pieces(section: _Section, characters: int) -> list[_Piece]:
    """The section whole if it fits, else its sub-sections, with small neighbours together."""
    if section.total <= characters or not section.sections:
        return [_Piece([section.clause_id], list(section.clause_ids()), section.total, True)]
    pieces = [_Piece([section.clause_id], [section.clause_id], section.size, True)]
    for below in section.sections:
        cut = _pieces(below, characters)
        if len(cut) > 1:  # parts of one sub-section are not read with its neighbours
            for piece in cut:
                piece.whole = False
        for piece in cut:
            last = pieces[-1]
            fits = last.size + piece.size <= characters and last.whole and piece.whole
            if fits or last.size == 0:  # a heading without text goes with what follows it
                last.sections += piece.sections
                last.clause_ids += piece.clause_ids
                last.size += piece.size
                last.whole = piece.whole
            else:
                pieces.append(piece)
    return pieces


# -- assembling ------------------------------------------------------------------------


class _Assembler:
    """Builds one Chunk from the bundles of its Clauses."""

    def __init__(
        self,
        bundles: dict[str, ClauseBundle],
        profile: SpecificationProfile,
        piece: _Piece,
        explains: set[str],
    ) -> None:
        self.bundles = bundles
        self.profile = profile
        self.piece = piece
        self.explains = explains
        self.printed_in = {
            str(f.number): b.clause for b in bundles.values() for f in b.clause.figures
        }
        self.evidence: dict[str, Evidence] = {}
        self.omitted: dict[tuple[str, str], Omission] = {}

    def chunk(self) -> Chunk:
        own = [self.bundles[i] for i in self.piece.clause_ids]
        clauses = [self._clause(b.clause) for b in own]
        figures = {str(f.number): f for b in own for f in b.clause.figures}
        before = set(self.evidence)
        context = {c.clause_id: c for b in own for c in self._above(b.clause.clause_id)}
        for bundle in own:
            for clause in bundle.clauses:
                if clause.clause_id not in self.piece.clause_ids:
                    context.setdefault(clause.clause_id, clause)
            self._tables_elsewhere(bundle)
            for figure in self._figures_elsewhere(bundle):
                figures.setdefault(str(figure.number), figure)
            for omission in bundle.omitted:
                self._omit(omission.reference, omission.reason)
        order = list(self.bundles)
        return Chunk(
            first=self.piece.sections[0],
            last=self.piece.sections[-1],
            clauses=clauses,
            elsewhere=[e for i, e in self.evidence.items() if i not in before],
            context=sorted(
                context.values(),
                key=lambda c: order.index(c.clause_id) if c.clause_id in order else len(order),
            ),
            omitted=list(self.omitted.values()),
            evidence=list(self.evidence.values()),
            figures=list(figures.values()),
        )

    def _above(self, clause_id: str) -> Iterator[BundleClause]:
        """The Clauses it lies under, which say what it is about and when it applies."""
        above = parent_clause(clause_id)
        while above is not None:
            found = self.bundles.get(above)
            if found and found.clause.blocks and above not in (*self.piece.clause_ids, *self.explains):
                yield found.clause
            above = parent_clause(above)

    def _omit(self, reference: str, reason: str) -> None:
        self.omitted.setdefault((reference, reason), Omission(reference=reference, reason=reason))

    def _clause(self, clause: BundleClause) -> ChunkClause:
        passages: list[Passage] = []
        numbered = {True: 0, False: 0}
        for block, whole in _with_listings(clause.blocks):
            for text in sentences(block.markdown) if block.kind == "text" and not whole else [whole or block.markdown]:
                bare_enum = block.kind == "text" and bool(_BARE_ENUMERATOR.match(text.strip()))
                is_informative = block.informative or bare_enum
                name = None if is_informative else self._table_name(block)
                if name is None or name in self.evidence:
                    numbered[is_informative] += 1
                    mark = "N" if is_informative else ""
                    name = f"{clause.clause_id}-{mark}{numbered[is_informative]}"
                passages.append(Passage(id=name, informative=is_informative, text=text))
                if not is_informative:
                    kind = "sentence" if block.kind == "text" else block.kind
                    self._add(name, kind, clause.clause_id, block.page, text)
        if not clause.informative:
            for figure in clause.figures:
                self._add(
                    f"Figure {figure.number}",
                    "figure",
                    clause.clause_id,
                    figure.page,
                    figure.caption,
                    fingerprint=figure.source_fingerprint,
                )
        return ChunkClause(
            clause_id=clause.clause_id,
            title=clause.title,
            passages=passages,
            figures=clause.figures,
            source_fingerprint=clause.source_fingerprint or clause_fingerprint(clause),
        )

    def _table_name(self, block: BundleBlock) -> str | None:
        """``Table 4``, as its caption opens the block; None for an uncaptioned Table."""
        if block.kind != "table":
            return None
        return self.profile.table_part(plain(block.markdown.split("\n")[0]))

    def _add(
        self,
        name: str,
        kind: Literal["sentence", "formula", "table", "figure"],
        clause_id: str,
        page: int,
        text: str,
        *,
        fingerprint: str = "",
    ) -> None:
        fingerprint = fingerprint or evidence_fingerprint(kind, clause_id, page, text)
        self.evidence.setdefault(
            name,
            Evidence(
                id=name,
                kind=kind,
                clause_id=clause_id,
                page=page,
                text=text,
                fingerprint=fingerprint,
            ),
        )

    def _tables_elsewhere(self, bundle: ClauseBundle) -> None:
        for table in bundle.tables:
            if table.clause_id not in self.piece.clause_ids and self._binds(table.clause_id):
                self._add(table.key, "table", table.clause_id, table.page, table.markdown)

    def _figures_elsewhere(self, bundle: ClauseBundle) -> Iterator[BundleFigure]:
        for figure in bundle.figures:
            name = f"Figure {figure.number}"
            owner = self.printed_in.get(str(figure.number))
            if owner is None:
                self._omit(name, "its Clause has no bundle")
            else:
                if not owner.informative:
                    self._add(
                        name,
                        "figure",
                        owner.clause_id,
                        figure.page,
                        figure.caption,
                        fingerprint=figure.source_fingerprint,
                    )
                yield figure

    def _binds(self, clause_id: str) -> bool:
        return clause_id in self.bundles and not self.bundles[clause_id].clause.informative


_END = re.compile(r"(?<=[.;:])\s+(?=[A-Z\-])")
_ABBREVIATION = re.compile(r"\b(?:e\.g|i\.e|cf|vs|approx|No|Fig)\.$")
_IDENTIFIER = re.compile(r"\w_\s?\w+\.$")
"""A parser may break ``PCS_Mode.Request (XL_Mode)`` after the point."""
_LISTING_KEYWORD = re.compile(
    r"^(?:REPEAT|UNTIL|IF|THEN|ELSE|ELSIF|ENDIF|END\s?IF|WHILE|ENDWHILE|FOR|ENDFOR|DO|LOOP|BEGIN|END)\b"
)
_LISTING_STATEMENT = re.compile(
    r"^[A-Za-z_][\w.]*(?:\([^)]*\))?\s*=[^=][^.]*?;"  # opens with an assignment: RG(3:1) = RG(2:0);
    r"|=.*;\s*(?://.*)?$"  # ends with one
    r"|(?<![:/])//"  # or holds a comment
)


def _is_listing(block: BundleBlock) -> bool:
    """Whether a text block is a line of a code listing, such as an algorithm in pseudocode."""
    text = block.markdown.strip()
    if block.kind != "text" or not text or text[0] in "-•▪◦●‣—–":
        return False
    return bool(_LISTING_KEYWORD.match(text) or _LISTING_STATEMENT.search(text))


def _with_listings(blocks: list[BundleBlock]) -> Iterator[tuple[BundleBlock, str]]:
    """Each block, with the text of a whole code listing beside its first line.

    A listing is cited as one thing: its lines say nothing alone, and ``REPEAT`` or ``ENDIF``
    are not sentences. Its lines are not split as sentences and run on into one passage. Every
    other block comes with "".
    """
    run: list[BundleBlock] = []
    for block in [*blocks, None]:
        if block is not None and _is_listing(block) and (not run or block.informative == run[0].informative):
            run.append(block)
            continue
        if run:
            yield run[0], "\n".join(b.markdown.strip() for b in run)
            run = []
        if block is not None:
            if _is_listing(block):
                run.append(block)
            else:
                yield block, ""


_BARE_ENUMERATOR = re.compile(r"^(?:\d+[.)]|[a-zA-Z][.)]|[-•▪◦●‣—–])$")
"""A standalone list marker with no words (e.g. ``1.``) is never a citable sentence."""


def sentences(text: str) -> list[str]:
    """``text`` cut after each sentence and before each list item, with nothing changed in it."""
    found, start = [], 0
    for end in _END.finditer(text):
        before, after = text[start : end.start()], text[end.end() :]
        if _ABBREVIATION.search(before):
            continue
        if _IDENTIFIER.search(before) and re.match(r"\w+ ?\(", after):
            continue
        found.append(before)
        start = end.end()
    return [s for s in (part.strip("﻿ \n") for part in [*found, text[start:]]) if s]
