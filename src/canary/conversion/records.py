"""The common output shape of Conversion: clause records.

Every candidate parser is adapted into a flat stream of ``Element`` objects; the
clause builder turns that stream into ``ClauseRecord`` objects. The record's Markdown
is its human-readable body; everything else is provenance, serialised as companion JSON.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

# The clause_id of the record holding content before the first Clause heading.
FRONT_MATTER = "front-matter"

ElementKind = Literal["heading", "text", "table", "picture"]

# (x0, y0, x1, y1) in PDF points, origin at the page's top-left corner.
BBox = tuple[float, float, float, float]


class Element(BaseModel):
    """One layout element as a parser emitted it, in reading order."""

    kind: ElementKind
    text: str = ""
    """Markdown for headings, text and tables; the caption (if any) for pictures."""
    page: int
    """1-based PDF page number."""
    crop_path: str | None = None
    """For pictures: the image file the parser cropped."""
    bbox: BBox | None = None


class Block(BaseModel):
    kind: Literal["text", "table"]
    markdown: str
    page: int
    informative: bool = False
    """True for NOTE and EXAMPLE blocks: they explain but impose no obligation."""


class FigureEntry(BaseModel):
    number: int | None
    """N from the ``Figure N —`` caption; None when no caption was paired."""
    caption: str
    page: int
    crop_path: str | None = None
    bbox: BBox | None = None
    verified: bool = False
    """True once the crop and region are a Verified Figure's, not the parser's."""


class ClauseRecord(BaseModel):
    clause_id: str
    title: str
    page_start: int
    page_end: int
    blocks: list[Block] = []
    figures: list[FigureEntry] = []

    @property
    def markdown(self) -> str:
        return "\n\n".join(block.markdown for block in self.blocks)
