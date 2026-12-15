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

from canary.conversion.clauses import clause_record_at, plain
from canary.conversion.grid import Grid
from canary.conversion.records import FRONT_MATTER, BBox, Block, ClauseRecord, Source, Span
from canary.conversion.specification_profile import SpecificationProfile
from canary.conversion.text_layer import INSIDE, TextLayer, TextLine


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


def _grid_for(line: TextLine, tables: list[Block], covering: list[Span]) -> Block | None:
    """The grid this caption names: directly below, enclosing the caption, or directly above
    (for standards such as IETF RFCs that print table captions underneath)."""
    return (
        next((t for t in tables if directly_below(line, t, covering)), None)
        or next((t for t in tables if inside(line, t.provenance)), None)
        or next((t for t in tables if directly_above(line, t, covering)), None)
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


def attach_table_captions(
    records: list[ClauseRecord], layer: TextLayer, profile: SpecificationProfile
) -> list[ClauseRecord]:
    """The records with each caption the parser left as loose text attached to its grid.

    The grid is the one printed directly below the caption; the loose block is dropped.
    """
    tables, printed = _tables(records), _printed_captions(layer, profile)
    covering = block_spans(records) + _spans(printed)
    attached: dict[int, Block] = {}  # id of the table -> its caption's loose block
    for line in printed:
        table = _grid_for(line, tables, covering)
        loose = next((b for r in records if (b := _loose_caption(r, line, profile))), None)
        if table is not None and loose is not None and not table.caption:
            attached[id(table)] = loose
    dropped = {id(loose) for loose in attached.values()}

    def kept(block: Block) -> Block:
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
            )
        )
    entries.sort(key=lambda t: (t.page, (t.caption_box or t.box or (0, 0, 0, 0))[1]))
    return [entry.model_copy(update={"key": named(entry.key)}) for entry in entries]
