"""Clause bundles: what Mining reads for one Clause, and nothing else (ADR 0009).

A bundle holds a Clause's converted text and, as context, the Clauses, Tables and Figures
it refers to. References are followed one level deep: what a referenced Clause refers to
in turn is not. Only what passed the Clause gate, Table review or Figure review is
included; anything else referred to is named with the reason it is missing, so the miner
knows what it has not seen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from canary.conversion.clause_gate import ClauseGate, ConvertedTable, RefusedClauses
from canary.conversion.clauses import plain
from canary.conversion.figure_crops import FigureCrop
from canary.conversion.grid import Grid
from canary.conversion.records import FRONT_MATTER, Block, ClauseRecord
from canary.conversion.table_registry import part_name
from canary.mining.references import Reference, find_references

NOT_FOUND = "not found in the converted Specification"
TABLE_UNVERIFIED = "not verified in Table review"
FIGURE_UNVERIFIED = "not verified in Figure review"

_INFORMATIVE_ANNEX = re.compile(r"^\(informative\)", re.I)


class BundleBlock(BaseModel):
    kind: Literal["text", "table", "formula"]
    markdown: str
    """Exactly as in the clause records: Grounding looks a quote up there."""
    page: int
    informative: bool
    """Context, never mined: a NOTE or EXAMPLE, or any block of an informative Annex."""
    grid: Grid | None = None
    """For tables: the Verified Table's rows, with merged cells marked."""


class BundleFigure(BaseModel):
    number: int
    caption: str
    page: int
    crop_path: str
    """The Verified Figure's crop, relative to the bundle's directory."""


class BundleTable(BaseModel):
    """A Verified Table part, from another Clause."""

    key: str
    caption: str
    clause_id: str
    page: int
    markdown: str
    grid: Grid


class BundleClause(BaseModel):
    clause_id: str
    title: str
    page_start: int
    page_end: int
    blocks: list[BundleBlock]
    figures: list[BundleFigure]
    subclauses: list[str]
    """The ID and title of each direct sub-clause: its text is not part of this one's."""


class Omission(BaseModel):
    reference: str
    reason: str


class ClauseBundle(BaseModel):
    clause: BundleClause
    """The Clause to mine."""
    clauses: list[BundleClause] = []
    """The rest is context, never mined: first the Clauses it refers to."""
    tables: list[BundleTable] = []
    figures: list[BundleFigure] = []
    omitted: list[Omission] = []
    """What it refers to or holds that is not in the bundle, and why."""


@dataclass(frozen=True)
class RefusedClause:
    clause_id: str
    reasons: list[RefusedClauses]


def build_bundles(
    gate: ClauseGate, verified: list[FigureCrop], unverified: list[FigureCrop]
) -> tuple[dict[int, ClauseBundle], list[RefusedClause]]:
    """A bundle for each Clause the gate passes, by its place in the records, and the others.

    ``verified`` and ``unverified`` are the Figures' crops, with paths relative to where
    the bundles will be written.
    """
    specification = _Specification(gate, verified, unverified)
    bundles, refused = {}, []
    for index, record in enumerate(gate.records):
        if record.clause_id == FRONT_MATTER:
            continue
        if reasons := gate.refusals({record.clause_id}):
            refused.append(RefusedClause(record.clause_id, reasons))
        else:
            bundles[index] = _Bundler(specification, record).bundle()
    return bundles, refused


def _parent(clause_id: str) -> str | None:
    head, _, _ = clause_id.rpartition(".")
    return f"Annex {head}" if head.isalpha() else head or None


def _entries(record: ClauseRecord) -> dict[str, list[Block]]:
    """The record's blocks, split where another Clause's bare ID is printed on its own.

    ISO numbers its terms (``3.34``) without a heading the parser always sees, so one
    record may hold several; each is looked up by its own ID.
    """
    entries: dict[str, list[Block]] = {record.clause_id: []}
    siblings_or_own = {_parent(record.clause_id), record.clause_id}
    current = record.clause_id
    for block in record.blocks:
        text = plain(block.markdown) if block.kind == "text" else ""
        if re.fullmatch(r"[A-Z\d]+(?:\.\d+)+", text) and _parent(text) in siblings_or_own:
            current = text
            entries.setdefault(current, [])
        else:
            entries[current].append(block)
    return entries


class _Specification:
    """The converted Specification, looked up by what a reference names."""

    def __init__(
        self, gate: ClauseGate, verified: list[FigureCrop], unverified: list[FigureCrop]
    ) -> None:
        self.gate = gate
        self.crops = {str(crop.number): crop for crop in verified}
        self.unverified_figures = {str(crop.number) for crop in unverified}
        self.unverified_tables = {table.key for table in gate.unverified_tables}
        self.records = {r.clause_id: r for r in reversed(gate.records)}
        self.holders: dict[str, tuple[ClauseRecord, list[Block]]] = {}
        """Clause ID, terms included -> the record it is in, and its own blocks there."""
        for record in gate.records:
            for clause_id, blocks in _entries(record).items():
                if clause_id == record.clause_id or clause_id not in self.records:
                    self.holders.setdefault(clause_id, (record, blocks))

    def subclauses(self, clause_id: str) -> list[str]:
        return [
            f"{r.clause_id} {r.title}".strip()
            for r in self.gate.records
            if _parent(r.clause_id) == clause_id
        ]

    def is_informative(self, clause_id: str) -> bool:
        """Whether the Clause is in an Annex that is marked informative."""
        top = clause_id
        while (parent := _parent(top)) is not None:
            top = parent
        record = self.records.get(top)
        return record is not None and _INFORMATIVE_ANNEX.match(record.title) is not None

    def table_parts(self, number: str) -> list[ConvertedTable]:
        """Every part of ``Table <number>``, in the order printed."""
        part = re.compile(rf"Table {re.escape(number)}(?: \(continued\))?(?: #\d+)?")
        return [t for t in self.gate.tables if part.fullmatch(t.key)]

    def table_block(self, table: ConvertedTable) -> Block | None:
        """The block holding this Table part's grid."""
        record = self.records.get(table.clause_id)
        name = table.key.split(" #")[0]
        return next(
            (
                block
                for block in (record.blocks if record else [])
                if block.kind == "table"
                and block.page == table.page
                and part_name(plain(block.caption)) == name
            ),
            None,
        )


class _Bundler:
    """Builds the bundle of one Clause."""

    def __init__(self, specification: _Specification, record: ClauseRecord) -> None:
        self.specification = specification
        self.record = record
        self.omitted: dict[tuple[str, str], Omission] = {}

    def bundle(self) -> ClauseBundle:
        bundle = ClauseBundle(clause=self._clause(self.record.clause_id, self.record, self.record.blocks))
        # A formula's numbers are its own: \tag{A.1} is no Clause.
        text = "\n\n".join(b.markdown for b in self.record.blocks if b.kind != "formula")
        for reference in find_references(text):
            if reference.document:
                self._omit(reference.label, f"in another document ({reference.document})")
            elif reference.kind == "clause":
                bundle.clauses += self._referenced_clause(reference)
            elif reference.kind == "table":
                bundle.tables += self._referenced_table(reference)
            elif reference.id not in {str(f.number) for f in self.record.figures}:
                bundle.figures += self._figure(reference.id)
        bundle.omitted = list(self.omitted.values())
        return bundle

    def _omit(self, reference: str, reason: str) -> None:
        self.omitted.setdefault((reference, reason), Omission(reference=reference, reason=reason))

    def _clause(self, clause_id: str, record: ClauseRecord, blocks: list[Block]) -> BundleClause:
        """The Clause ``clause_id``: a whole record, or one term inside it."""
        whole = clause_id == record.clause_id
        informative = self.specification.is_informative(clause_id)
        figures: list[BundleFigure] = []
        for entry in record.figures if whole else []:
            if entry.number is None:
                self._omit(f"Uncaptioned picture, p. {entry.page}", "not a Verified Figure")
            else:
                figures += self._figure(str(entry.number))
        pages = [block.page for block in blocks]
        return BundleClause(
            clause_id=clause_id,
            title=record.title if whole else "",
            page_start=record.page_start if whole else min(pages, default=record.page_start),
            page_end=max(pages, default=record.page_end) if not whole else record.page_end,
            blocks=[
                BundleBlock(
                    kind=block.kind,
                    markdown=block.markdown,
                    page=block.page,
                    informative=block.informative or informative,
                    grid=block.grid if block.kind == "table" else None,
                )
                for block in blocks
            ],
            figures=figures,
            subclauses=self.specification.subclauses(clause_id),
        )

    def _referenced_clause(self, reference: Reference) -> list[BundleClause]:
        holder = self.specification.holders.get(reference.id)
        if holder is None:
            if reference.certain:
                self._omit(reference.label, NOT_FOUND)
            return []
        record, blocks = holder
        if record.clause_id == self.record.clause_id:
            return []
        if reasons := self.specification.gate.refusals({record.clause_id}):
            why = "; ".join(str(reason) for reason in reasons)
            self._omit(reference.label, f"refused by the Clause gate: {why}")
            return []
        return [self._clause(reference.id, record, blocks)]

    def _referenced_table(self, reference: Reference) -> list[BundleTable]:
        parts = self.specification.table_parts(reference.id)
        if not parts:
            self._omit(reference.label, NOT_FOUND)
        tables = []
        for part in parts:
            if part.clause_id == self.record.clause_id:
                continue
            block = self.specification.table_block(part)
            if part.key in self.specification.unverified_tables:
                self._omit(part.key, TABLE_UNVERIFIED)
            elif block is None:
                self._omit(part.key, NOT_FOUND)
            else:
                tables.append(
                    BundleTable(
                        key=part.key,
                        caption=block.caption,
                        clause_id=part.clause_id,
                        page=part.page,
                        markdown=block.markdown,
                        grid=block.grid,
                    )
                )
        return tables

    def _figure(self, number: str) -> list[BundleFigure]:
        crop = self.specification.crops.get(number)
        if crop is None or crop.crop_path is None:
            unverified = number in self.specification.unverified_figures
            self._omit(f"Figure {number}", FIGURE_UNVERIFIED if unverified else NOT_FOUND)
            return []
        return [
            BundleFigure(
                number=crop.number, caption=crop.caption, page=crop.page, crop_path=crop.crop_path
            )
        ]
