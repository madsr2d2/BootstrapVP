"""Clause bundles: what Chunks are assembled from, one per Clause (ADR 0009, ADR 0012).

A bundle holds a Clause's converted text and, as context, the Clauses, Tables and Figures
it refers to. References are followed one level deep: what a referenced Clause refers to
in turn is not. Tables, formulas and Figures not verified yet are included all the same,
marked unverified: they are reviewed on the cards of the Requirements that cite them
(ADR 0017). What the Clause gate refuses, or what cannot be found, is named with the reason
it is missing, so the miner knows what it has not seen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from bvp.conversion.clause_gate import ClauseGate, ConvertedTable, RefusedClauses
from bvp.conversion.clauses import parent_clause, plain
from bvp.conversion.figure_crops import FigureCrop
from bvp.conversion.grid import Grid
from bvp.conversion.records import FRONT_MATTER, Block, ClauseRecord
from bvp.conversion.specification_profile import FigureNumber, SpecificationProfile
from bvp.mining.references import Reference, find_references
from bvp.mining.sources import clause_fingerprint, crop_fingerprint

NOT_FOUND = "not found in the converted Specification"
FIGURE_UNCROPPED = "no region found for it: draw its box in Figure review"

_INFORMATIVE_ANNEX = re.compile(r"^\(informative\)", re.I)


class BundleBlock(BaseModel):
    kind: Literal["text", "table", "formula"]
    markdown: str
    """Exactly as in the clause records."""
    page: int
    informative: bool
    """Context, never mined: an Informative block, or any block of an informative Annex."""
    grid: Grid | None = None
    """For tables: the Table's rows, with merged cells marked."""


class BundleFigure(BaseModel):
    number: FigureNumber
    caption: str
    page: int
    crop_path: str
    """The Figure's crop, relative to the bundle's directory."""
    verified: bool = True
    """False for a provisional crop, cut from the region found and not yet reviewed."""
    source_fingerprint: str = ""
    """Fingerprint of the crop's caption, page, region and turn, carried into Chunks."""


class BundleTable(BaseModel):
    """A Table part from another Clause, verified or not."""

    key: str
    caption: str
    clause_id: str
    page: int
    markdown: str
    grid: Grid
    verified: bool = True


class BundleClause(BaseModel):
    clause_id: str
    title: str
    page_start: int
    page_end: int
    blocks: list[BundleBlock]
    figures: list[BundleFigure]
    subclauses: list[str]
    """The ID and title of each direct sub-clause: its text is not part of this one's."""
    informative: bool = False
    """Whether it is in an informative Annex, where nothing binds, a Figure included."""
    source_fingerprint: str = ""
    """Fingerprint of this Clause bundle as a cited source."""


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


def load_bundles(directory: Path) -> dict[str, ClauseBundle]:
    """Each bundle ``bvp-bundle`` wrote, by its Clause, in printed order."""
    bundles = (
        ClauseBundle.model_validate_json(path.read_text()) for path in sorted(directory.glob("*.json"))
    )
    return {bundle.clause.clause_id: bundle for bundle in bundles}


def build_bundles(
    gate: ClauseGate,
    verified: list[FigureCrop],
    unverified: list[FigureCrop],
    profile: SpecificationProfile,
) -> tuple[dict[int, ClauseBundle], list[RefusedClause]]:
    """A bundle for each Clause the gate passes, by its place in the records, and the others.

    ``verified`` and ``unverified`` are the Figures' crops, with paths relative to where
    the bundles will be written.
    """
    specification = _Specification(gate, verified, unverified, profile)
    bundles, refused = {}, []
    for index, record in enumerate(gate.records):
        if record.clause_id == FRONT_MATTER:
            continue
        if reasons := gate.refusals({record.clause_id}):
            refused.append(RefusedClause(record.clause_id, reasons))
        else:
            bundles[index] = _Bundler(specification, record).bundle()
    return bundles, refused


class _Specification:
    """The converted Specification, looked up by what a reference names."""

    def __init__(
        self,
        gate: ClauseGate,
        verified: list[FigureCrop],
        unverified: list[FigureCrop],
        profile: SpecificationProfile,
    ) -> None:
        self.gate = gate
        self.profile = profile
        self.crops = {str(crop.number): crop for crop in verified}
        self.provisional = {str(crop.number): crop for crop in unverified if crop.provisional_path}
        self.unverified_figures = {str(crop.number) for crop in unverified}
        self.unverified_tables = {table.key for table in gate.unverified_tables}
        self.records = {r.clause_id: r for r in reversed(gate.records)}

    def subclauses(self, clause_id: str) -> list[str]:
        return [
            f"{r.clause_id} {r.title}".strip()
            for r in self.gate.records
            if parent_clause(r.clause_id) == clause_id
        ]

    def is_informative(self, clause_id: str) -> bool:
        """Whether the Clause is listed in ``informative_clauses`` or in an informative Annex."""
        if self.profile.is_informative_clause(clause_id):
            return True
        top = clause_id
        while (parent := parent_clause(top)) is not None:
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
                and self.profile.table_part(plain(block.caption)) == name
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
        bundle = ClauseBundle(clause=self._clause(self.record))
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

    def _clause(self, record: ClauseRecord) -> BundleClause:
        informative = self.specification.is_informative(record.clause_id)
        figures: list[BundleFigure] = []
        for entry in record.figures:
            if entry.number is None:
                self._omit(f"Uncaptioned picture, p. {entry.page}", "not a Verified Figure")
            else:
                figures += self._figure(str(entry.number))
        bundle = BundleClause(
            clause_id=record.clause_id,
            title=record.title,
            page_start=record.page_start,
            page_end=record.page_end,
            blocks=[
                BundleBlock(
                    kind=block.kind,
                    markdown=block.markdown,
                    page=block.page,
                    informative=block.informative or informative,
                    grid=block.grid if block.kind == "table" else None,
                )
                for block in record.blocks
            ],
            figures=figures,
            subclauses=self.specification.subclauses(record.clause_id),
            informative=informative,
        )
        return bundle.model_copy(update={"source_fingerprint": clause_fingerprint(bundle)})

    def _referenced_clause(self, reference: Reference) -> list[BundleClause]:
        record = self.specification.records.get(reference.id)
        if record is None:
            if reference.certain:
                self._omit(reference.label, NOT_FOUND)
            return []
        if record.clause_id == self.record.clause_id:
            return []
        if reasons := self.specification.gate.refusals({record.clause_id}):
            why = "; ".join(str(reason) for reason in reasons)
            self._omit(reference.label, f"refused by the Clause gate: {why}")
            return []
        return [self._clause(record)]

    def _referenced_table(self, reference: Reference) -> list[BundleTable]:
        parts = self.specification.table_parts(reference.id)
        if not parts:
            self._omit(reference.label, NOT_FOUND)
        tables = []
        for part in parts:
            if part.clause_id == self.record.clause_id:
                continue
            block = self.specification.table_block(part)
            if block is None:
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
                        verified=part.key not in self.specification.unverified_tables,
                    )
                )
        return tables

    def _figure(self, number: str) -> list[BundleFigure]:
        crop = self.specification.crops.get(number)
        verified = crop is not None and crop.crop_path is not None
        if not verified:
            crop = self.specification.provisional.get(number)
        if crop is None:
            unfound = number in self.specification.unverified_figures
            self._omit(f"Figure {number}", FIGURE_UNCROPPED if unfound else NOT_FOUND)
            return []
        path = crop.crop_path if verified else crop.provisional_path
        region = crop.region if verified else crop.provisional_region
        assert path is not None
        return [
            BundleFigure(
                number=crop.number,
                caption=crop.caption,
                page=crop.page,
                crop_path=path,
                verified=verified,
                source_fingerprint=crop_fingerprint(
                    number=crop.number,
                    caption=crop.caption,
                    page=crop.page,
                    region=region,
                    turned=crop.turned,
                ),
            )
        ]
