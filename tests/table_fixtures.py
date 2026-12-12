"""Synthetic PDFs and records for the Table tests; no licensed content."""

from pathlib import Path

import pymupdf

from canary.conversion.grid import MARKS, Grid, pipe_table
from canary.conversion.records import Block, Cell, ClauseRecord, Span

LEFT, RIGHT = 72.0, 523.0


def box(top: float, lines: int = 1) -> tuple[float, float, float, float]:
    """The box of ``lines`` printed lines starting at ``top``, as a parser would give it."""
    return (LEFT - 2, top - 1, RIGHT + 2, top + 14 * lines + 1)


def make_pdf(path: Path, pages: list[dict[float, str]]) -> Path:
    """One page per dict of {top: line}; each line printed in a 14 pt high row."""
    document = pymupdf.open()
    for lines in pages:
        page = document.new_page(width=595, height=842)
        for top, text in lines.items():
            page.insert_htmlbox(pymupdf.Rect(LEFT, top, RIGHT, top + 14), text, css="*{font-size:10px}")
    document.save(path)
    return path


def clause(clause_id: str, heading_top: float, *blocks: Block, page: int = 1) -> ClauseRecord:
    return ClauseRecord(
        clause_id=clause_id, title="", page_start=page, page_end=page, blocks=list(blocks),
        heading_provenance=[Span(page=page, bbox=box(heading_top))],
    )


def text(markdown: str, top: float, lines: int = 1, page: int = 1) -> Block:
    return Block(
        kind="text", markdown=markdown, page=page, provenance=[Span(page=page, bbox=box(top, lines))]
    )


def table(grid: Grid, top: float, page: int = 1, caption: tuple[str, float] | None = None) -> Block:
    """A table whose rows are printed one per line from ``top``, each cell boxed to its row."""
    return Block(
        kind="table",
        markdown="\n\n".join([*([caption[0]] if caption else []), pipe_table(grid)]),
        page=page,
        provenance=[Span(page=page, bbox=box(top, lines=len(grid)))],
        cells=[
            Cell(text=cell, provenance=[Span(page=page, bbox=box(top + 14 * r))])
            for r, row in enumerate(grid) for cell in row if cell and cell not in MARKS
        ],
        grid=grid,
        caption=caption[0] if caption else "",
        caption_provenance=[Span(page=page, bbox=box(caption[1]))] if caption else [],
    )
