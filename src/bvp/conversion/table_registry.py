"""The Table registry: every Table part of a Specification, with its converted grid.

A Table is any grid printed outside the cover and the contents list (ADR 0008). Each
page of a split Table is its own part. Captions are located in the PDF and paired with
the grid printed directly below them, so a caption the parser mislabelled cannot hide
its Table. A captioned Table may have no grid; an uncaptioned one is known by its Clause
and its order in it. A human confirms each grid, or writes its cells, before anything
downstream uses it (a Verified Table).
"""

from __future__ import annotations

from collections import Counter

from pydantic import BaseModel

from bvp.conversion.clauses import clause_record_at, plain
from bvp.conversion.grid import SPAN_LEFT, SPAN_UP, Grid, pipe_table, printed
from bvp.conversion.records import FRONT_MATTER, BBox, Block, ClauseRecord, Source, Span
from bvp.conversion.specification_profile import SpecificationProfile
from bvp.conversion.text_layer import INSIDE, TextLayer, TextLine, normalise


class RegisteredTable(BaseModel):
    key: str
    """``Table N``, ``Table N (continued)``, or for an uncaptioned Table ``<Clause> #<order>``."""
    caption: str
    """The caption as printed; empty for an uncaptioned Table."""
    clause_id: str
    page: int
    box: BBox | None
    """The converted table's box; None when the parser found no table under the caption."""
    caption_box: BBox | None
    grid: Grid
    source: Source = "parser"
    replaced: str = ""
    """What the parser read, where the grid was rebuilt from the PDF."""
    agreed: bool = False
    """The parser and the PDF's rules read the same grid (ADR 0017)."""


def inside(line: TextLine, spans: list[Span]) -> bool:
    return line.share_inside([s.bbox for s in spans if s.page == line.page]) >= INSIDE


def block_spans(records: list[ClauseRecord]) -> list[Span]:
    """Every box converted text was read from: headings, blocks and table captions."""
    return [
        span
        for record in records
        for spans in (
            record.heading_provenance,
            *(block.provenance + block.caption_provenance for block in record.blocks),
        )
        for span in spans
    ]


def directly_below(line: TextLine, table: Block, covering: list[Span]) -> bool:
    """Whether ``table`` starts below ``line`` with no other block's box in between (ADR 0006)."""
    tops = [s.bbox[1] for s in table.provenance if s.page == line.page and s.bbox[1] >= line.bbox[1]]
    if not tops:
        return False
    own = list(table.provenance)
    if inside(line, table.caption_provenance):
        own += table.caption_provenance  # otherwise it is another caption, in between
    return not any(
        span.page == line.page and span not in own and line.bbox[3] <= span.bbox[1] < min(tops)
        for span in covering
    )


def _tables(records: list[ClauseRecord]) -> list[Block]:
    return [b for r in records for b in r.blocks if b.kind == "table" and b.provenance]


def _printed_captions(layer: TextLayer, profile: SpecificationProfile) -> list[TextLine]:
    """Every Table caption line, those of continued parts too, outside the contents list, once.

    Some PDFs print a line twice in the same place to embolden it.
    """
    found: dict[tuple[int, str], TextLine] = {}
    for page in sorted(layer.pages):
        if not layer.is_contents_page(page):
            for line in layer.lines(page):
                if profile.table_part(line.text):
                    found.setdefault((page, line.text), line)
    return list(found.values())


def _spans(lines: list[TextLine]) -> list[Span]:
    return [Span(page=line.page, bbox=line.bbox) for line in lines]


def directly_above(line: TextLine, table: Block, covering: list[Span]) -> bool:
    """Whether ``table`` ends above ``line`` with no other block's box in between."""
    bottoms = [s.bbox[3] for s in table.provenance if s.page == line.page and s.bbox[3] <= line.bbox[3]]
    if not bottoms:
        return False
    own = list(table.provenance)
    if inside(line, table.caption_provenance):
        own += table.caption_provenance
    return not any(
        span.page == line.page and span not in own and max(bottoms) <= span.bbox[1] < line.bbox[1]
        for span in covering
    )


def _placement(line: TextLine, table: Block, covering: list[Span]) -> str | None:
    """How a printed caption line sits by ``table``: below, inside, above, or not at all."""
    if directly_below(line, table, covering):
        return "below"
    if inside(line, table.provenance):
        return "inside"
    if directly_above(line, table, covering):
        return "above"
    return None


def _grid_for(line: TextLine, tables: list[Block], covering: list[Span]) -> Block | None:
    """The grid this caption names: directly below, enclosing the caption, or directly above
    (for standards such as IETF RFCs that print table captions underneath)."""
    placements = [(table, _placement(line, table, covering)) for table in tables]
    for where in ("below", "inside", "above"):
        if found := next((table for table, place in placements if place == where), None):
            return found
    return None


def caption_attached(line: TextLine, table: Block, covering: list[Span]) -> bool:
    """Whether a printed caption line is attached to ``table`` in the records."""
    return inside(line, table.caption_provenance) and (
        _placement(line, table, covering) is not None
        or (table.verified and not table.provenance)
    )


def _loose_caption(
    record: ClauseRecord, line: TextLine, profile: SpecificationProfile
) -> Block | None:
    """The text block holding only this caption, e.g. one the parser read as a heading."""
    return next(
        (
            block
            for block in record.blocks
            if block.kind == "text"
            and profile.table_part(plain(block.markdown))
            and inside(line, block.provenance)
        ),
        None,
    )


def _caption_row(block: Block, line: TextLine, profile: SpecificationProfile) -> int | None:
    """The grid row holding an embedded caption line, when it is a spanning first or last row."""
    if not block.grid or len(block.grid) < 2 or not inside(line, block.provenance):
        return None
    wanted = normalise(line.text, list_glyphs=profile.list_glyphs)[0]
    for index in sorted({0, len(block.grid) - 1}):
        row = block.grid[index]
        if not row or row[0] in (SPAN_LEFT, SPAN_UP):
            continue
        if not all(cell in (SPAN_LEFT, "") for cell in row[1:]):
            continue
        if index == 0 and SPAN_UP in block.grid[1]:
            continue
        row_text = normalise(printed(row[0]), list_glyphs=profile.list_glyphs)[0]
        if row_text == wanted or row_text.startswith(wanted):
            return index
    return None


def _lift_caption_row(block: Block, index: int, line: TextLine, profile: SpecificationProfile) -> Block:
    """``block`` with its embedded caption row moved into ``caption`` and out of the grid."""
    caption = plain(printed(block.grid[index][0]))
    wanted = normalise(caption, list_glyphs=profile.list_glyphs)[0]

    def overlaps_line(cell) -> bool:
        return any(
            span.page == line.page and span.bbox[1] < line.bbox[3] and line.bbox[1] < span.bbox[3]
            for span in cell.provenance
        )

    candidates = [
        cell
        for cell in block.cells
        if normalise(printed(cell.text), list_glyphs=profile.list_glyphs)[0] == wanted
    ]
    caption_cell = next((cell for cell in candidates if overlaps_line(cell)), None)
    if caption_cell is None and candidates:
        caption_cell = candidates[0]
    caption_spans = list(caption_cell.provenance) if caption_cell is not None else []
    if not caption_spans or not inside(line, caption_spans):
        caption_spans.append(Span(page=line.page, bbox=line.bbox))
    edges = [span.bbox for span in caption_spans if span.page == line.page]
    grid = [row for row_index, row in enumerate(block.grid) if row_index != index]
    is_last = index == len(block.grid) - 1

    def trimmed(span: Span) -> Span:
        if not inside(line, [span]):
            return span
        x0, y0, x1, y1 = span.bbox
        if is_last:
            return span.model_copy(update={"bbox": (x0, y0, x1, min(y1, min(edge[1] for edge in edges)))})
        return span.model_copy(update={"bbox": (x0, max(y0, max(edge[3] for edge in edges)), x1, y1)})

    provenance = [trimmed(span) for span in block.provenance]
    return block.model_copy(
        update={
            "grid": grid,
            "cells": [cell for cell in block.cells if cell is not caption_cell],
            "provenance": provenance,
            "caption": caption,
            "caption_provenance": caption_spans,
            "markdown": f"{caption}\n\n{pipe_table(grid)}",
        }
    )


def attach_table_captions(
    records: list[ClauseRecord], layer: TextLayer, profile: SpecificationProfile
) -> list[ClauseRecord]:
    """The records with each printed caption attached to its grid.

    A caption the parser left as loose text is moved into the block and its loose block is
    dropped. A caption row embedded in the grid is lifted out of the grid.
    """
    tables, printed = _tables(records), _printed_captions(layer, profile)
    covering = block_spans(records) + _spans(printed)
    attached: dict[int, Block] = {}  # id of the table -> its caption's loose block
    embedded: dict[int, tuple[int, TextLine]] = {}  # id -> (row index, printed line)
    for line in printed:
        table = _grid_for(line, tables, covering)
        if table is None or table.caption:
            continue
        if (row := _caption_row(table, line, profile)) is not None:
            embedded.setdefault(id(table), (row, line))
            continue
        loose = next((b for r in records if (b := _loose_caption(r, line, profile))), None)
        if loose is not None:
            attached[id(table)] = loose
    dropped = {id(loose) for loose in attached.values()}

    def kept(block: Block) -> Block:
        if id(block) in embedded:
            row, line = embedded[id(block)]
            return _lift_caption_row(block, row, line, profile)
        loose = attached.get(id(block))
        if loose is None:
            return block
        caption = plain(loose.markdown)
        return block.model_copy(
            update={
                "caption": caption,
                "caption_provenance": loose.provenance,
                "markdown": f"{caption}\n\n{block.markdown}",
            }
        )

    return [
        r.model_copy(update={"blocks": [kept(b) for b in r.blocks if id(b) not in dropped]})
        for r in records
    ]


def build_table_registry(
    records: list[ClauseRecord], layer: TextLayer, profile: SpecificationProfile
) -> list[RegisteredTable]:
    """One entry per Table part, in page order."""
    contents = [page for page in sorted(layer.pages) if layer.is_contents_page(page)]
    body = [
        (record, block)
        for record in records
        for block in record.blocks
        if block.kind == "table"
        and block.provenance
        and not (contents and (block.page < contents[0] or block.page in contents))
    ]
    printed = _printed_captions(layer, profile)
    covering = block_spans(records) + _spans(printed)
    captions: dict[int, TextLine] = {}  # id of the table -> its printed caption
    entries: list[RegisteredTable] = []
    names: Counter[str] = Counter()

    def named(name: str) -> str:
        """``name``, made unique: a Table split over three pages is continued twice."""
        names[name] += 1
        return name if names[name] == 1 else f"{name} #{names[name]}"

    for line in printed:
        table = _grid_for(line, [b for _, b in body], covering)
        if table is not None and id(table) not in captions:
            captions[id(table)] = line
            continue
        holder = next((r for r in records if _loose_caption(r, line, profile)), None)
        holder = holder or clause_record_at(records, line.page, line.bbox[1])
        entries.append(
            RegisteredTable(
                key=profile.table_part(line.text) or line.text,
                caption=line.text,
                clause_id=holder.clause_id if holder else FRONT_MATTER,
                page=line.page,
                box=None,
                caption_box=line.bbox,
                grid=[],
            )
        )
    uncaptioned: Counter[str] = Counter()
    for record, block in body:
        line = captions.get(id(block))
        if line is None:
            uncaptioned[record.clause_id] += 1
        entries.append(
            RegisteredTable(
                key=(profile.table_part(line.text) if line else None)
                or f"{record.clause_id} #{uncaptioned[record.clause_id]}",
                caption=line.text if line else "",
                clause_id=record.clause_id,
                page=block.provenance[0].page,
                box=block.provenance[0].bbox,
                caption_box=line.bbox if line else None,
                grid=block.grid,
                source=block.source,
                replaced=block.replaced,
                agreed=block.agreed,
            )
        )
    entries.sort(key=lambda t: (t.page, (t.caption_box or t.box or (0, 0, 0, 0))[1]))
    return [entry.model_copy(update={"key": named(entry.key)}) for entry in entries]
