"""Read a Specification PDF for a model: numbered lines to cite, and an image of each page.

The model reads the image. The lines give it the exact characters, and a citation its place on
the page. Nothing here knows what a sentence, a Table or a Clause is.
"""

from dataclasses import dataclass
from pathlib import Path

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


def read_lines(page: pymupdf.Page) -> list[Line]:
    """The page's words, from top to bottom: those at one height are one line."""
    rows: list[list[tuple[float, float, float, float, str]]] = []
    small = pymupdf.TOOLS.set_small_glyph_heights()
    pymupdf.TOOLS.set_small_glyph_heights(True)  # some fonts claim to be several lines tall
    words = []
    for *corners, text, _, _, _ in page.get_text("words"):
        shown = pymupdf.Rect(corners) * page.rotation_matrix
        words.append((shown.x0, shown.y0, shown.x1, shown.y1, text))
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
        x0, y0, x1, y1, texts = zip(*row, strict=True)
        box = (min(x0), min(y0), max(x1), max(y1))
        lines.append(Line(f"p{page.number + 1}-{number}", " ".join(texts), box))
    return lines


def write_image(page: pymupdf.Page, path: Path) -> None:
    zoom = LONG_SIDE / max(page.rect.width, page.rect.height)
    page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(path)
