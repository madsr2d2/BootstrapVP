"""The common output shape of Conversion: clause records.

Every candidate parser is adapted into a flat stream of ``Element`` objects; the
clause builder turns that stream into ``ClauseRecord`` objects. The record's Markdown
is its human-readable body; everything else is provenance, serialised as companion JSON.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from canary.conversion.grid import Grid

# The clause_id of the record holding content before the first Clause heading.
FRONT_MATTER = "front-matter"

ElementKind = Literal["heading", "text", "table", "picture", "formula"]

# (x0, y0, x1, y1) in PDF points, origin at the page's top-left corner.
BBox = tuple[float, float, float, float]


Repair = Literal["list marker removed", "interleaved lines rejoined", "caption restored"]
"""What ``canary.conversion.repairs`` corrected, always from the PDF's text layer."""


class Span(BaseModel):
    """Where on the PDF page a piece of converted text came from, as the parser says."""

    page: int
    """1-based PDF page number."""
    bbox: BBox


class Cell(BaseModel):
    """One table cell's text and where it is printed."""

    text: str
    provenance: list[Span] = []


class Element(BaseModel):
    """One layout element as a parser emitted it, in reading order."""

    kind: ElementKind
    text: str = ""
    """Markdown for headings, text and tables; the caption (if any) for pictures."""
    page: int
    """1-based PDF page number."""
    crop_path: str | None = None
    """For pictures: the image file the parser cropped."""
    provenance: list[Span] = []
    """Every (page, box) the parser read this element from, in order."""
    cells: list[Cell] = []
    """For tables: each non-empty cell."""
    grid: Grid = []
    """For tables: its rows, with merged cells marked (``canary.conversion.grid``)."""
    caption: str = ""
    """For tables: the caption attached to it."""
    caption_provenance: list[Span] = []


class Block(BaseModel):
    kind: Literal["text", "table", "formula"]
    markdown: str
    """For tables, the parser's caption (if any) above the pipe table, as ISO prints it."""
    page: int
    informative: bool = False
    """True for NOTE and EXAMPLE blocks: they explain but impose no obligation."""
    provenance: list[Span] = []
    """Every (page, box) the block was read from; empty when the parser gives none."""
    cells: list[Cell] = []
    grid: Grid = []
    """For tables: its rows, with merged cells marked (``canary.conversion.grid``)."""
    source: Literal["parser", "reviewer"] = "parser"
    """For tables and formulas: who the grid or LaTeX comes from; ``reviewer`` once review
    replaced it."""
    verified: bool = False
    """True once the grid is a Verified Table's, or the LaTeX a Verified Formula's."""
    caption: str = ""
    caption_provenance: list[Span] = []
    text_layer: str | None = None
    """For formulas: the plain text the PDF's text layer holds inside the formula's box."""
    machine_transcribed: bool = False
    """For formulas: the LaTeX was transcribed by a model and no human has checked it."""
    repairs: list[Repair] = []
    """How this block was repaired from the text layer; empty when it is as the parser read it."""


class FigureEntry(BaseModel):
    number: int | None
    """N from the ``Figure N —`` caption; None when no caption was paired."""
    caption: str
    page: int
    crop_path: str | None = None
    bbox: BBox | None = None
    """The crop's region: the parser's picture box, or the Verified Figure's region."""
    provenance: list[Span] = []
    """Every (page, box) the parser read the picture from."""
    verified: bool = False
    """True once the crop and region are a Verified Figure's, not the parser's."""
    repairs: list[Repair] = []
    """How this entry was repaired from the text layer."""


class ClauseRecord(BaseModel):
    clause_id: str
    title: str
    page_start: int
    page_end: int
    heading_provenance: list[Span] = []
    """Where the Clause's heading is printed: its span runs from here to the next heading."""
    blocks: list[Block] = []
    figures: list[FigureEntry] = []

    @property
    def markdown(self) -> str:
        return "\n\n".join(block.markdown for block in self.blocks)
