"""The common output shape of Conversion: clause records.

Every candidate parser is adapted into a flat stream of ``Element`` objects; the
clause builder turns that stream into ``ClauseRecord`` objects. The record's Markdown
is its human-readable body; everything else is provenance, serialised as companion JSON.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from bvp.conversion.grid import Grid
from bvp.conversion.specification_profile import FigureNumber

# The clause_id of the record holding content before the first Clause heading.
FRONT_MATTER = "front-matter"

ElementKind = Literal["heading", "text", "table", "picture", "formula"]

# (x0, y0, x1, y1) in PDF points, origin at the page's top-left corner.
BBox = tuple[float, float, float, float]


Repair = Literal[
    "list marker removed", "interleaved lines rejoined", "caption restored", "cell bullets split"
]
"""What ``bvp.conversion.repairs`` corrected, always from the PDF's text layer."""


Source = Literal["parser", "pdf", "reviewer"]
"""Who a grid or LaTeX comes from: the parser's model, the rules that read it off the PDF
(``bvp.conversion.rebuild``), or the human who reviewed it."""

_MOSTLY = 0.5


class Span(BaseModel):
    """Where on the PDF page a piece of converted text came from, as the parser says."""

    page: int
    """1-based PDF page number."""
    bbox: BBox


def lies_in(provenance: list[Span], outer: Span) -> bool:
    """Whether any of a block's boxes lies mostly inside ``outer``, a table's or formula's box.

    A block reaching out of it goes whole: the "nothing lost" check then reports its
    lines outside, where keeping it would repeat the table's text with no miss at all.
    """
    return any(
        span.page == outer.page and _share_inside(span.bbox, outer.bbox) >= _MOSTLY
        for span in provenance
    )


def centre_in(inner: BBox, outer: BBox, tolerance: float = 1.0) -> bool:
    """Whether the centre of ``inner`` lies in ``outer``."""
    x, y = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
    return (
        outer[0] - tolerance <= x <= outer[2] + tolerance
        and outer[1] - tolerance <= y <= outer[3] + tolerance
    )


def _share_inside(box: BBox, outer: BBox) -> float:
    width = max(0.0, min(box[2], outer[2]) - max(box[0], outer[0]))
    height = max(0.0, min(box[3], outer[3]) - max(box[1], outer[1]))
    area = (box[2] - box[0]) * (box[3] - box[1])
    return width * height / area if area > 0 else 0.0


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
    clause_id: str | None = None
    """For headings the PDF prints as a Clause's (``clause_headings``): its Clause ID."""
    crop_path: str | None = None
    """For pictures: the image file the parser cropped."""
    provenance: list[Span] = []
    """Every (page, box) the parser read this element from, in order."""
    cells: list[Cell] = []
    """For tables: each non-empty cell."""
    grid: Grid = []
    """For tables: its rows, with merged cells marked (``bvp.conversion.grid``)."""
    caption: str = ""
    """For tables: the caption attached to it."""
    caption_provenance: list[Span] = []
    source: Source = "parser"
    replaced: str = ""
    """For tables and formulas rebuilt from the PDF: the Markdown the parser read."""
    agreed: bool = False
    """For tables and formulas: the parser and the PDF's own rules read the same grid or
    LaTeX (``bvp.conversion.rebuild``), so it needs no human check (ADR 0017)."""


class Block(BaseModel):
    kind: Literal["text", "table", "formula"]
    markdown: str
    """For tables, the parser's caption (if any) above the pipe table, as ISO prints it."""
    page: int
    informative: bool = False
    """True for an Informative block, as the Specification profile marks them: it explains but
    imposes no obligation."""
    provenance: list[Span] = []
    """Every (page, box) the block was read from; empty when the parser gives none."""
    cells: list[Cell] = []
    grid: Grid = []
    """For tables: its rows, with merged cells marked (``bvp.conversion.grid``)."""
    source: Source = "parser"
    """For tables and formulas."""
    replaced: str = ""
    """For tables and formulas rebuilt from the PDF: the Markdown the parser read."""
    agreed: bool = False
    """For tables and formulas: as ``Element.agreed``."""
    verified: bool = False
    """True once the grid is a Verified Table's, or the LaTeX a Verified Formula's: checked
    by a human, or agreed on by two readings."""
    caption: str = ""
    caption_provenance: list[Span] = []
    text_layer: str | None = None
    """For formulas: the plain text the PDF's text layer holds inside the formula's box."""
    machine_transcribed: bool = False
    """For formulas: the LaTeX was transcribed by a model and no human has checked it."""
    repairs: list[Repair] = []
    """How this block was repaired from the text layer; empty when it is as the parser read it."""


class FigureEntry(BaseModel):
    number: FigureNumber | None
    """From the Figure's caption; None when no caption was paired."""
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
