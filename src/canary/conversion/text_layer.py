"""The Specification PDF's own text layer, and the one normalisation text is compared under.

Conversion text is traced back to this layer: each converted block must occur in the
characters printed inside its own box, and every printed line must fall inside some
block's box (``traceability``). Comparisons go through ``normalise``, a fixed, listed set
of equivalences with no fuzzy threshold, and every substitution it makes is counted.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from canary.conversion.records import BBox, Span

INSIDE = 0.5
"""A line falls inside a box when at least this share of its characters do."""

# Dot leader and page number closing a contents entry.
LEADER = re.compile(r"\.{4,}\s*(?P<page>[ivxlcdm]+|\d+)\s*$")

_DASHES = re.compile("[‐‑‒–—―]")
_SINGLE_QUOTES = re.compile("[‘’‚‛]")
_DOUBLE_QUOTES = re.compile("[“”„‟]")
_ZERO_WIDTH = re.compile("[​‌‍⁠﻿]")
_SOFT_HYPHEN = re.compile("­[ \t]*\n?")
# A hyphen ending a printed line, or docling's "lay- er" for the same line break.
_LINE_END_HYPHEN = re.compile(r"(?<=\w)-(?:[ \t]*\n\s*| )(?=\w)")
# A bullet glyph opening a printed line: the list marker Markdown writes as "- ".
_BULLET = re.compile(r"(?m)^[ \t]*[•▪◦‣]")
_MARKDOWN_HEADING = re.compile(r"(?m)^#+[ \t]+")
_MARKDOWN_EMPHASIS = re.compile(r"\*\*|__")


def normalise(text: str, *, markdown: bool = False) -> tuple[str, Counter[str]]:
    """``text`` under the fixed equivalences, and how often each substitution was used.

    In order: Markdown heading and emphasis marks (converted text only, ``markdown``);
    Unicode compatibility forms such as ligatures; zero-width characters; soft hyphens;
    line-end hyphenation; dash variants (docling writes ``Table N —`` as ``Table N -``);
    quote variants; a bullet opening a line, which Markdown writes as ``-``; and finally
    all whitespace, which is dropped (not counted). The minus sign is *not* a hyphen.
    """
    used: Counter[str] = Counter()

    def sub(pattern: re.Pattern[str], replacement: str, name: str) -> None:
        nonlocal text
        text, count = pattern.subn(replacement, text)
        if count:
            used[name] += count

    if markdown:
        sub(_MARKDOWN_HEADING, "", "markdown mark")
        sub(_MARKDOWN_EMPHASIS, "", "markdown mark")
    compatible = unicodedata.normalize("NFKC", text)
    if compatible != text:
        changed = sum(
            not c.isspace() and unicodedata.normalize("NFKC", c) != c for c in text
        )
        if changed:
            used["compatibility form"] += changed
        text = compatible
    sub(_ZERO_WIDTH, "", "zero-width")
    sub(_SOFT_HYPHEN, "", "soft hyphen")
    sub(_LINE_END_HYPHEN, "", "line-end hyphenation")
    sub(_DASHES, "-", "dash variant")
    sub(_SINGLE_QUOTES, "'", "quote variant")
    sub(_DOUBLE_QUOTES, '"', "quote variant")
    sub(_BULLET, "-", "list marker")
    return re.sub(r"\s+", "", text), used


@dataclass(frozen=True)
class TextLine:
    """One printed line: its text and box, and each character with its box."""

    page: int
    text: str
    bbox: BBox
    chars: tuple[tuple[str, BBox], ...] = field(repr=False)

    def share_inside(self, boxes: list[BBox], tolerance: float = 1.0) -> float:
        """Share of this line's visible characters whose centre lies inside any of ``boxes``."""
        visible = [b for c, b in self.chars if not c.isspace()]
        if not visible or not boxes:
            return 0.0
        inside = sum(any(_centre_in(b, box, tolerance) for box in boxes) for b in visible)
        return inside / len(visible)


def _centre_in(char: BBox, box: BBox, tolerance: float) -> bool:
    x, y = (char[0] + char[2]) / 2, (char[1] + char[3]) / 2
    return (
        box[0] - tolerance <= x <= box[2] + tolerance
        and box[1] - tolerance <= y <= box[3] + tolerance
    )


def _overlaps(a: BBox, b: BBox, tolerance: float) -> bool:
    return (
        a[0] <= b[2] + tolerance
        and b[0] <= a[2] + tolerance
        and a[1] <= b[3] + tolerance
        and b[1] <= a[3] + tolerance
    )


@dataclass(frozen=True)
class TextLayer:
    """Every printed line of a PDF, per 1-based page, in the PDF's own order."""

    pages: dict[int, list[TextLine]]
    sizes: dict[int, tuple[float, float]]
    """(width, height) of each page, in points."""

    def lines(self, page: int) -> list[TextLine]:
        return self.pages.get(page, [])

    def text_in(self, page: int, box: BBox, tolerance: float = 1.0) -> str:
        """The characters whose centre lies inside ``box``, one printed line per row."""
        rows = []
        for line in self.lines(page):
            if not _overlaps(line.bbox, box, tolerance):
                continue
            row = "".join(c for c, b in line.chars if _centre_in(b, box, tolerance))
            if row.strip():
                rows.append(row.rstrip())
        return "\n".join(rows)

    def text_in_spans(self, spans: list[Span]) -> str:
        """The text printed inside each span, in span order."""
        return "\n".join(self.text_in(s.page, s.bbox) for s in spans)

    def is_contents_page(self, page: int) -> bool:
        """A page of the printed contents list: at least three dot-leader lines."""
        return sum(bool(LEADER.search(line.text)) for line in self.lines(page)) >= 3


def load_text_layer(pdf: Path) -> TextLayer:
    import pymupdf

    pages: dict[int, list[TextLine]] = {}
    sizes: dict[int, tuple[float, float]] = {}
    with pymupdf.open(pdf) as document:
        for page in document:
            index = (page.number or 0) + 1
            sizes[index] = (page.rect.width, page.rect.height)
            raw: dict = page.get_text("rawdict")  # type: ignore[assignment]
            lines = []
            for block in raw["blocks"]:
                for line in block.get("lines", []):
                    chars = tuple(
                        (c["c"], tuple(c["bbox"])) for span in line["spans"] for c in span["chars"]
                    )
                    text = "".join(c for c, _ in chars).replace("\xa0", " ").strip()
                    if text:
                        lines.append(TextLine(index, text, tuple(line["bbox"]), chars))  # type: ignore[arg-type]
            pages[index] = lines
    return TextLayer(pages, sizes)
