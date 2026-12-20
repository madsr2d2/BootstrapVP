"""Table review: a human's verdict on each Table part's converted grid.

A Table whose current grid carries a "correct" verdict, or whose cells the reviewer
wrote instead, is a Verified Table. Only Verified Tables go to Mining, and their grids
are table gold (ADR 0008). A verdict holds a fingerprint of what the reviewer judged:
page, table box and grid. If a rerun changes any of them, the verdict lapses and the
Table goes back for review. Verdicts derive from the licensed Specification, so their
file lives under the gitignored ``specs/local/`` (ADR 0001).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, model_validator

from bvp.conversion.clauses import plain
from bvp.conversion.figure_review import TRUSTED, ReviewStatus
from bvp.conversion.grid import MARKS, Grid, normalised, pipe_table, printed, problem
from bvp.conversion.rebuild_tables import same_grid
from bvp.conversion.records import Block, Cell, ClauseRecord, Span, lies_in
from bvp.conversion.specification_profile import SpecificationProfile
from bvp.conversion.table_registry import RegisteredTable


class TableVerdict(BaseModel):
    key: str
    fingerprint: str
    correct: bool
    """True: rows, columns and each cell's text are as printed."""
    cells: Grid | None = None
    """The right cells, written by the reviewer; None when the grid is correct, or when
    it was marked wrong and its cells are still to be written."""
    note: str = ""
    """What the reviewer says is wrong, for whoever writes the cells."""
    reviewed_at: str
    """ISO 8601 time of the verdict."""

    @model_validator(mode="after")
    def _well_formed(self) -> TableVerdict:
        if self.cells is not None:
            if self.correct:
                raise ValueError("a correct grid needs no cells")
            if found := problem(self.cells):
                raise ValueError(found)
        return self


class TableProposal(BaseModel):
    """Cells prepared for a Table known to be converted wrong, for the reviewer to accept.

    Never used downstream: only accepting them, which makes a verdict, verifies the Table.
    """

    key: str
    fingerprint: str
    """Of the converted grid the proposal corrects: it lapses with it, as a verdict does."""
    cells: Grid
    note: str
    """What was wrong, and where the right cells come from."""

    @model_validator(mode="after")
    def _well_formed(self) -> TableProposal:
        if found := problem(self.cells):
            raise ValueError(found)
        return self


def load_table_proposals(path: Path) -> dict[str, TableProposal]:
    if not path.exists():
        return {}
    return {
        p.key: p for p in (TableProposal.model_validate(d) for d in json.loads(path.read_text()))
    }


def fingerprint(table: RegisteredTable) -> str:
    """Page, table box (to 0.1 pt, ignoring rerun noise) and a hash of the normalised grid.

    A Table with no grid has no box: its caption's box stands in.
    """
    box = table.box or table.caption_box
    grid = hashlib.sha256(json.dumps(normalised(table.grid)).encode()).hexdigest()[:16]
    seen = [table.page, [round(v, 1) for v in box] if box else None, grid]
    return hashlib.sha256(json.dumps(seen).encode()).hexdigest()[:16]


def load_table_verdicts(path: Path) -> dict[str, TableVerdict]:
    if not path.exists():
        return {}
    return {
        v.key: v for v in (TableVerdict.model_validate(d) for d in json.loads(path.read_text()))
    }


def record_table_verdict(path: Path, verdict: TableVerdict) -> None:
    """Store a verdict, replacing any earlier one for the same Table."""
    verdicts = load_table_verdicts(path)
    verdicts[verdict.key] = verdict
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([v.model_dump() for _, v in sorted(verdicts.items())], indent=1, ensure_ascii=False)
        + "\n"
    )


def is_current(verdict: TableVerdict, table: RegisteredTable) -> bool:
    """Whether the verdict was made on this Table's grid as it stands now.

    There is nothing to confirm where there is no grid. Cells the reviewer wrote stand for
    a grid that has changed only to say exactly what they say.
    """
    if verdict.key != table.key or (verdict.correct and not table.grid):
        return False
    return verdict.fingerprint == fingerprint(table) or bool(
        verdict.cells and table.grid and same_grid(verdict.cells, table.grid)
    )


def import_table_verdicts(
    path: Path, entries: list[dict], registry: list[RegisteredTable]
) -> tuple[list[str], list[str]]:
    """Store verdicts saved by the review page; skip those on changed or unknown Tables.

    Returns the keys imported and skipped.
    """
    tables = {t.key: t for t in registry}
    imported, skipped = [], []
    for entry in entries:
        verdict = TableVerdict.model_validate(entry)
        table = tables.get(verdict.key)
        if table is not None and is_current(verdict, table):
            record_table_verdict(path, verdict)
            imported.append(verdict.key)
        else:
            skipped.append(verdict.key)
    return imported, skipped


def table_status(table: RegisteredTable, verdicts: dict[str, TableVerdict]) -> ReviewStatus:
    verdict = verdicts.get(table.key)
    if verdict is not None and is_current(verdict, table):
        return "verified" if verdict.correct or verdict.cells else "wrong"
    if table.agreed and table.grid:
        return "agreed"
    return "unreviewed" if verdict is None else "stale"


def verified_grid(table: RegisteredTable, verdicts: dict[str, TableVerdict]) -> Grid | None:
    """A Verified Table's grid: the confirmed one or the reviewer's cells; else None."""
    status = table_status(table, verdicts)
    if status not in TRUSTED:
        return None
    return (status == "verified" and verdicts[table.key].cells) or table.grid


def table_grid_regions(
    registry: list[RegisteredTable], verdicts: dict[str, TableVerdict]
) -> list[Span]:
    """The box of each Table whose grid Table review answers for, verified or not yet.

    Lines inside it are the grid's to account for, not the text check's: a Table still to
    review is checked on the cards of the Requirements citing it (ADR 0017). One with no
    grid and no cells from the reviewer has nothing to review, and excludes no lines.
    """
    return [
        Span(page=t.page, bbox=t.box)
        for t in registry
        if t.box is not None and (t.grid or table_status(t, verdicts) in TRUSTED)
    ]


def apply_table_review(
    records: list[ClauseRecord],
    registry: list[RegisteredTable],
    verdicts: dict[str, TableVerdict],
    profile: SpecificationProfile,
) -> list[ClauseRecord]:
    """The records with each Verified Table marked, and the reviewer's cells in place.

    Where the reviewer wrote the cells, other blocks inside that table's box are dropped:
    the cells hold their text, and Mining must not read it twice.
    """
    for table in registry:
        status = table_status(table, verdicts)
        if status not in TRUSTED:
            continue
        cells = verdicts[table.key].cells if status == "verified" else None
        if table.box is None:
            assert cells is not None  # ``is_current``: no grid to confirm
            records = _place_written_table(records, table, cells, profile)
            continue
        box = Span(page=table.page, bbox=table.box)

        def reviewed(block: Block) -> Block | None:
            if block.kind == "table":
                if box not in block.provenance:
                    return block
                return _rewritten(block, cells) if cells else block.model_copy(update={"verified": True})
            return None if cells and lies_in(block.provenance, box) else block

        records = [
            r.model_copy(update={"blocks": [kept for b in r.blocks if (kept := reviewed(b))]})
            for r in records
        ]
    return records


def _rewritten(block: Block, cells: Grid) -> Block:
    return block.model_copy(
        update={
            "markdown": "\n\n".join(p for p in (block.caption, pipe_table(cells)) if p),
            "cells": [
                Cell(text=printed(c)) for row in cells for c in row if c.strip() and c not in MARKS
            ],
            "grid": cells,
            "source": "reviewer",
            "verified": True,
        }
    )


def _place_written_table(
    records: list[ClauseRecord],
    table: RegisteredTable,
    cells: Grid,
    profile: SpecificationProfile,
) -> list[ClauseRecord]:
    """The records with a table the parser missed: in place of its loose caption, or where
    the caption is printed in its Clause."""
    assert table.caption_box is not None
    caption = Span(page=table.page, bbox=table.caption_box)

    def written(text: str, spans: list[Span]) -> Block:
        empty = Block(
            kind="table", markdown="", page=table.page, caption=text, caption_provenance=spans
        )
        return _rewritten(empty, cells)

    for r, record in enumerate(records):
        for b, block in enumerate(record.blocks):
            if (
                block.kind == "text"
                and profile.table_part(plain(block.markdown))
                and any(_centre_in(caption, span) for span in block.provenance)
            ):
                placed = written(plain(block.markdown), block.provenance)
                return _with_blocks(records, r, b, b + 1, placed)
    for r, record in enumerate(records):
        if record.clause_id == table.clause_id:
            after = sum(
                (span.page, span.bbox[1]) < (caption.page, caption.bbox[1])
                for block in record.blocks
                for span in (block.provenance or block.caption_provenance)[:1]
            )
            return _with_blocks(records, r, after, after, written(table.caption, [caption]))
    return records


def _with_blocks(
    records: list[ClauseRecord], index: int, start: int, end: int, block: Block
) -> list[ClauseRecord]:
    """The records with blocks ``start`` to ``end`` of one record replaced by ``block``."""
    blocks = records[index].blocks
    changed = records[index].model_copy(
        update={"blocks": [*blocks[:start], block, *blocks[end:]]}
    )
    return [*records[:index], changed, *records[index + 1 :]]


def _centre_in(span: Span, outer: Span) -> bool:
    x, y = (span.bbox[0] + span.bbox[2]) / 2, (span.bbox[1] + span.bbox[3]) / 2
    x0, y0, x1, y1 = outer.bbox
    return span.page == outer.page and x0 <= x <= x1 and y0 <= y <= y1
