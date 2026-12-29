"""Read a Specification PDF for a model: numbered lines to cite, and an image of each page.

The model reads the image. The lines give it the exact characters, and a citation its place on
the page. Nothing here knows what a sentence, a Table or a Clause is.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf

LONG_SIDE = 1240
"""Pixels on a page image's long side."""


@dataclass(frozen=True)
class Line:
    id: str
    """``p12-7``: the seventh line from the top of the PDF's twelfth page."""
    text: str
    box: tuple[float, float, float, float]
    """Where it stands on the page as shown, in points."""
    words: tuple[tuple[str, float, float], ...] = ()
    """Its words, each with where it begins and ends from left to right."""


def read_lines(page: pymupdf.Page) -> list[Line]:
    """The page's words, from top to bottom: those at one height are one line."""
    rows: list[list[tuple[float, float, float, float, str, pymupdf.Rect]]] = []
    small = pymupdf.TOOLS.set_small_glyph_heights()
    pymupdf.TOOLS.set_small_glyph_heights(True)  # some fonts claim to be several lines tall
    drop = _drop(page)
    words = []
    for *corners, text, _, _, _ in page.get_text("words"):
        x0, y0, x1, y1 = map(float, corners)
        shown = pymupdf.Rect(x0, y0, x1, y1) * page.rotation_matrix
        by = drop.get((round(y0, 1), round(y1, 1)), 0)
        printed = pymupdf.Rect(x0, y0 + by, x1, y1 + by) * page.rotation_matrix
        words.append((shown.x0, shown.y0, shown.x1, shown.y1, text, printed))
    pymupdf.TOOLS.set_small_glyph_heights(small)
    for word in sorted(words, key=lambda w: w[1] + w[3]):
        middle = (word[1] + word[3]) / 2
        if rows and rows[-1][0][1] < middle < rows[-1][0][3]:
            rows[-1].append(word)
        else:
            rows.append([word])
    lines = []
    assert page.number is not None  # it is in a document
    for number, row in enumerate(rows, start=1):
        row.sort(key=lambda w: w[0])
        x0, y0, x1, y1 = zip(*(word[5] for word in row), strict=True)
        box = (min(x0), min(y0), max(x1), max(y1))
        lines.append(Line(f"p{page.number + 1}-{number}", " ".join(word[4] for word in row), box, tuple((w[4], w[5].x0, w[5].x1) for w in row)))
    return lines


def _drop(page: pymupdf.Page) -> dict[tuple[float, float], float]:
    """How far below its place each height's text is reported: a font that claims a wrong height
    misplaces it, but not its baseline. Only boxes are put right with this. Order and grouping
    are not, as other line numbers would break the citations of earlier sets."""
    found = {}
    text: Any = page.get_text("dict", flags=pymupdf.TEXTFLAGS_WORDS)
    for block in text["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"] if line["dir"] == (1, 0) else []:
                _, top, _, bottom = span["bbox"]
                found[round(top, 1), round(bottom, 1)] = span["origin"][1] + 0.22 * span["size"] - bottom
    return found


def write_image(page: pymupdf.Page, path: Path) -> None:
    zoom = LONG_SIDE / max(page.rect.width, page.rect.height)
    page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(path)
