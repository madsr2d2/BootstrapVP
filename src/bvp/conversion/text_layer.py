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
from functools import lru_cache
from itertools import groupby
from pathlib import Path
from typing import Literal

from bvp.conversion.records import BBox, Span, centre_in

Script = Literal["", "sub", "sup"]

_SCRIPT_SIZE = 0.85
"""A subscript or superscript is printed at most this large, against its line's largest print."""
_SCRIPT_SHIFT = 0.1
"""... and its baseline is moved by at least this share of that size."""
_SCRIPT_TAG = re.compile(r"</?su[bp]>")

_BOLD_FLAG = 16
"""pymupdf's flag for a bold font."""

_STRAIGHT = 0.5
"""A line whose ends differ by less than this, in points, is horizontal or vertical."""
_THIN_RULE = 3.0
"""A filled rectangle whose thinner side is at most this (and longer side wider) is a rule."""

INSIDE = 0.5
"""A line falls inside a box when at least this share of its characters do."""

MARGIN = 0.08
"""Share of the page height, at top and at bottom, where running headers and footers sit."""

RUNNING_PAGES = 3
"""A margin line printed on at least this many pages (digits aside) is a running header or footer."""

# Dot or underscore leader and page number closing a contents entry.
LEADER = re.compile(r"(?:\.{4,}|_{4,})\s*(?P<page>[ivxlcdm]+|\d+)\s*$", re.I)
# A leader line on a contents page; the page number is sometimes a separate text span.
LEADER_LINE = re.compile(r"(?:\.{4,}|_{4,})\s*(?:[ivxlcdm]+|\d+)?\s*$", re.I)

_DASHES = re.compile("[‐‑‒–—―]")
_BULLET_VARIANTS = re.compile("[·∙⋅]")
_SINGLE_QUOTES = re.compile("[‘’‚‛]")
_DOUBLE_QUOTES = re.compile("[“”„‟]")
_ZERO_WIDTH = re.compile("[​‌‍⁠﻿]")
_SOFT_HYPHEN = re.compile("­[ \t]*\n?")
# A hyphen ending a printed line, or a converter's "lay- er" for the same line break.
_LINE_END_HYPHEN = re.compile(r"(?<=\w)-(?:[ \t]*\n\s*| )(?=\w)")
_BULLETS = "•▪◦‣"
"""Unicode's own list bullets, for comparing converted texts with each other. A comparison
with print takes the glyphs of the Specification profile."""
_MARKDOWN_HEADING = re.compile(r"(?m)^#+[ \t]+")
_MARKDOWN_EMPHASIS = re.compile(r"\*\*|__")


@lru_cache
def _opening_glyph(list_glyphs: str) -> re.Pattern[str]:
    """A list glyph opening a printed line: the list marker Markdown writes as "- "."""
    return re.compile(rf"(?m)^[ \t]*[{re.escape(list_glyphs)}]")


def normalise(
    text: str,
    *,
    markdown: bool = False,
    list_glyphs: str = _BULLETS,
    keep_line_end_hyphen: bool = False,
) -> tuple[str, Counter[str]]:
    """``text`` under the fixed equivalences, and how often each substitution was used.

    The equivalences are those of ``normalise_spaced``, and finally all whitespace is
    dropped (not counted).
    """
    spaced, used = normalise_spaced(
        text,
        markdown=markdown,
        list_glyphs=list_glyphs,
        keep_line_end_hyphen=keep_line_end_hyphen,
    )
    return re.sub(r"\s+", "", spaced), used


def normalise_spaced(
    text: str,
    *,
    markdown: bool = False,
    list_glyphs: str = _BULLETS,
    keep_line_end_hyphen: bool = False,
) -> tuple[str, Counter[str]]:
    """``normalise`` before it drops the whitespace, so that words can still be told apart.

    In order: Markdown heading and emphasis marks (converted text only, ``markdown``);
    Unicode compatibility forms such as ligatures; zero-width characters; soft hyphens;
    line-end hyphenation; dash variants (``Table N —`` may be converted as ``Table N -``);
    quote variants; and one of ``list_glyphs`` opening a line, which Markdown writes as ``-``. The minus
    sign is *not* a hyphen.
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
    sub(_LINE_END_HYPHEN, "-" if keep_line_end_hyphen else "", "line-end hyphenation")
    sub(_DASHES, "-", "dash variant")
    sub(_SINGLE_QUOTES, "'", "quote variant")
    sub(_DOUBLE_QUOTES, '"', "quote variant")
    sub(_opening_glyph(list_glyphs), "-", "list marker")
    sub(_BULLET_VARIANTS, "•", "bullet variant")
    return text, used


def masked(text: str) -> str:
    """``text`` with its digits masked, as running headers and footers are compared."""
    return re.sub(r"\d+", "#", text)


def script_tags(script: str) -> tuple[str, str]:
    """What opens and closes a ``Script`` in converted text."""
    return (f"<{script}>", f"</{script}>") if script else ("", "")


def without_scripts(text: str) -> str:
    """``text`` with its subscripts and superscripts flattened."""
    return _SCRIPT_TAG.sub("", text)


def _tagged(row: list[tuple[str, Script]]) -> str:
    """A printed row with its scripts marked, the spaces around one left outside its tags."""
    parts: list[str] = []
    # A space has no visible script: it belongs to a run only between two of its characters.
    visible = [i for i, (c, _) in enumerate(row) if not c.isspace()]
    position = 0
    for script, members in groupby(visible, key=lambda i: row[i][1]):
        indices = list(members)
        opened, closed = script_tags(script)
        parts.append("".join(c for c, _ in row[position : indices[0]]))
        parts.append(opened + "".join(c for c, _ in row[indices[0] : indices[-1] + 1]) + closed)
        position = indices[-1] + 1
    return "".join(parts) + "".join(c for c, _ in row[position:])


def is_script_size(size: float, largest: float) -> bool:
    """Whether print of this size is small enough for a script beside the largest print."""
    return size <= _SCRIPT_SIZE * largest


@dataclass(frozen=True)
class Glyph:
    """One printed character, as its font draws it."""

    char: str
    bbox: BBox
    size: float
    baseline: float


@dataclass(frozen=True)
class Rule:
    """A straight line drawn on the page, along it (``across``) or down it."""

    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def across(self) -> bool:
        return self.y0 == self.y1


@dataclass(frozen=True)
class TextLine:
    """One printed line: its text and box, and each character with its box."""

    page: int
    text: str
    bbox: BBox
    chars: tuple[tuple[str, BBox], ...] = field(repr=False)
    scripts: tuple[Script, ...] = field(repr=False)
    """For each character, whether it is printed as a subscript or superscript."""
    prints: tuple[tuple[float, float], ...] = field(repr=False)
    """For each character, its font size and baseline."""
    bolds: tuple[bool, ...] = field(default=(), repr=False)
    """For each character, whether it is printed in bold."""

    @property
    def bold(self) -> bool:
        """Whether all of its visible characters are printed in bold."""
        return self.bold_start(len(self.bolds))

    def bold_start(self, length: int) -> bool:
        """Whether its first ``length`` visible characters are all printed in bold."""
        visible = [b for (c, _), b in zip(self.chars, self.bolds, strict=True) if not c.isspace()]
        return bool(visible) and all(visible[:length])

    def outside(self, boxes: list[BBox], tolerance: float = 1.0) -> list[tuple[str, BBox]]:
        """This line's visible characters whose centre lies in none of ``boxes``."""
        return [
            (c, b)
            for c, b in self.chars
            if not c.isspace() and not any(centre_in(b, box, tolerance) for box in boxes)
        ]

    def share_inside(self, boxes: list[BBox], tolerance: float = 1.0) -> float:
        """Share of this line's visible characters whose centre lies inside any of ``boxes``."""
        visible = sum(not c.isspace() for c, _ in self.chars)
        if not visible or not boxes:
            return 0.0
        return 1 - len(self.outside(boxes, tolerance)) / visible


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
    rules: dict[int, list[Rule]] = field(default_factory=dict)
    """The straight horizontal and vertical lines drawn on each page."""

    def lines(self, page: int) -> list[TextLine]:
        return self.pages.get(page, [])

    def glyphs(self, page: int) -> list[Glyph]:
        return [
            Glyph(char, box, size, baseline)
            for line in self.lines(page)
            for (char, box), (size, baseline) in zip(line.chars, line.prints, strict=True)
        ]

    def rows_in(
        self, page: int, box: BBox, tolerance: float = 1.0
    ) -> list[list[tuple[str, Script]]]:
        """The characters whose centre lies inside ``box``, with their scripts, line by line."""
        rows = []
        for line in self.lines(page):
            if not _overlaps(line.bbox, box, tolerance):
                continue
            row = [
                (c, script)
                for (c, b), script in zip(line.chars, line.scripts, strict=True)
                if centre_in(b, box, tolerance)
            ]
            if any(not c.isspace() for c, _ in row):
                rows.append(row)
        return rows

    def text_in(self, page: int, box: BBox, tolerance: float = 1.0) -> str:
        """The text printed inside ``box``, one printed line per row, its scripts marked."""
        return "\n".join(_tagged(row).rstrip() for row in self.rows_in(page, box, tolerance))

    def text_in_spans(self, spans: list[Span]) -> str:
        """The text printed inside each span, in span order."""
        return "\n".join(self.text_in(s.page, s.bbox) for s in spans)

    def in_margin(self, line: TextLine) -> bool:
        """Whether the line is printed where running headers and footers are."""
        height = self.sizes[line.page][1]
        centre = (line.bbox[1] + line.bbox[3]) / 2
        return centre <= MARGIN * height or centre >= (1 - MARGIN) * height

    def running_lines(self) -> set[str]:
        """Margin texts, digits masked, printed on at least ``RUNNING_PAGES`` pages."""
        pages: dict[str, set[int]] = {}
        for page in self.pages:
            for line in self.lines(page):
                if self.in_margin(line):
                    pages.setdefault(masked(line.text), set()).add(page)
        return {text for text, seen in pages.items() if len(seen) >= RUNNING_PAGES}

    def holds_only(self, running: set[str], span: Span) -> bool:
        """Whether all that is printed inside ``span`` is ``running_lines``, and something is."""
        inside = [o for o in self.lines(span.page) if o.share_inside([span.bbox]) > INSIDE]
        return bool(inside) and all(self.in_margin(o) and masked(o.text) in running for o in inside)

    def is_contents_page(self, page: int) -> bool:
        """A page of the printed contents list: at least three leader lines."""
        return sum(bool(LEADER_LINE.search(line.text)) for line in self.lines(page)) >= 3


def _scripts(spans: list[dict]) -> list[Script]:
    """The script of each character of a line, from its spans' sizes and baselines."""
    printed = [s for s in spans if any(not c["c"].isspace() for c in s["chars"])]
    if not printed:
        return []
    main = max(printed, key=lambda s: s["size"])
    scripts: list[Script] = []
    for span in spans:
        script: Script = ""
        shift = span["origin"][1] - main["origin"][1]
        if is_script_size(span["size"], main["size"]) and abs(shift) >= _SCRIPT_SHIFT * main["size"]:
            script = "sub" if shift > 0 else "sup"
        scripts.extend(script for _ in span["chars"])
    return scripts


def _bolds(spans: list[dict]) -> tuple[bool, ...]:
    """Whether each character of a line is bold, by its font's flag or its name."""
    return tuple(
        bool(span["flags"] & _BOLD_FLAG) or "bold" in span["font"].lower()
        for span in spans
        for _ in span["chars"]
    )


def _is_white(color: object) -> bool:
    """Whether a PyMuPDF RGB/gray color tuple is pure white (invisible on paper)."""
    if color is None:
        return True
    if isinstance(color, (tuple, list)):
        return bool(color) and all(isinstance(c, (int, float)) and c >= 0.99 for c in color)
    return False


def _rules(page) -> list[Rule]:
    """The page's straight horizontal and vertical rules, from lines and thin/stroked boxes."""
    rules: list[Rule] = []
    for drawing in page.get_drawings():
        has_stroke = not _is_white(drawing.get("color"))
        has_fill = not _is_white(drawing.get("fill"))
        if not has_stroke and not has_fill:
            continue
        for item in drawing["items"]:
            kind = item[0]
            if kind == "l" and has_stroke:
                (ax, ay), (bx, by) = item[1], item[2]
                if abs(ay - by) < _STRAIGHT:
                    rules.append(Rule(min(ax, bx), ay, max(ax, bx), ay))
                elif abs(ax - bx) < _STRAIGHT:
                    rules.append(Rule(ax, min(ay, by), ax, max(ay, by)))
            elif kind == "re":
                rect = item[1]
                x0, y0, x1, y1 = float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1)
                w, h = x1 - x0, y1 - y0
                if w <= 0 or h <= 0:
                    continue
                if h <= _THIN_RULE and w > _THIN_RULE:
                    y = (y0 + y1) / 2
                    rules.append(Rule(x0, y, x1, y))
                elif w <= _THIN_RULE and h > _THIN_RULE:
                    x = (x0 + x1) / 2
                    rules.append(Rule(x, y0, x, y1))
                elif has_stroke:
                    rules.append(Rule(x0, y0, x1, y0))
                    rules.append(Rule(x0, y1, x1, y1))
                    rules.append(Rule(x0, y0, x0, y1))
                    rules.append(Rule(x1, y0, x1, y1))
    return rules


def load_text_layer(pdf: Path) -> TextLayer:
    import pymupdf

    pages: dict[int, list[TextLine]] = {}
    sizes: dict[int, tuple[float, float]] = {}
    rules: dict[int, list[Rule]] = {}
    with pymupdf.open(pdf) as document:
        for page in document:
            index = (page.number or 0) + 1
            sizes[index] = (page.rect.width, page.rect.height)
            rules[index] = _rules(page)
            raw: dict = page.get_text("rawdict")  # type: ignore[assignment]
            lines = []
            for block in raw["blocks"]:
                for line in block.get("lines", []):
                    chars = tuple(
                        (c["c"], tuple(c["bbox"])) for span in line["spans"] for c in span["chars"]
                    )
                    text = "".join(c for c, _ in chars).replace("\xa0", " ").strip()
                    if text:
                        prints = tuple(
                            (s["size"], s["origin"][1]) for s in line["spans"] for _ in s["chars"]
                        )
                        scripts = tuple(_scripts(line["spans"]))
                        box: BBox = tuple(line["bbox"])  # type: ignore[assignment]
                        bolds = _bolds(line["spans"])
                        lines.append(TextLine(index, text, box, chars, scripts, prints, bolds))  # type: ignore[arg-type]
            pages[index] = lines
    return TextLayer(pages, sizes, rules)
