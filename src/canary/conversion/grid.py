"""A table's grid: its rows of cell texts, with merged cells marked.

The top-left cell of a merged area holds its text; ``^`` marks a cell merged with the
one above, ``<`` one merged with the cell to its left. A cell that prints exactly one of
those characters is written with a backslash before it. Parsers, reviewers and Conversion
scoring all use this one form.
"""

from __future__ import annotations

import re

Grid = list[list[str]]

SPAN_UP = "^"
SPAN_LEFT = "<"
MARKS = (SPAN_UP, SPAN_LEFT)

_PIPE = re.compile(r"(?<!\\)\|")


def literal(text: str) -> str:
    """``text`` as a grid cell: a printed ``^`` or ``<`` is escaped, so it is no mark."""
    return f"\\{text}" if text.strip() in MARKS else text


def printed(cell: str) -> str:
    """What a cell prints: its text on one line, without the escape of ``literal``."""
    text = re.sub(r"\s+", " ", cell).strip()
    return text[1:] if text.startswith("\\") and text[1:] in MARKS else text


def cell_key(cell: str) -> str:
    """A cell's text as parsers are scored on it: no Markdown marks, escapes or odd spacing."""
    cell = re.sub(r"<br\s*/?>", " ", cell)
    cell = cell.replace("**", "").replace("__", "").replace("\\", "")
    return re.sub(r"\s+", " ", cell.replace("\xa0", " ")).strip()


def span_origin(grid: Grid, row: int, col: int) -> str:
    """The text of the cell at ``row``, ``col``, or of the cell it is merged into."""
    while grid[row][col] in MARKS:
        if grid[row][col] == SPAN_UP:
            row -= 1
        else:
            col -= 1
    return grid[row][col]


def normalised(grid: Grid) -> Grid:
    """``grid`` with spacing differences in its cells removed; their text is kept exactly."""
    return [[c if c in MARKS else literal(printed(c)) for c in row] for row in grid]


def problem(grid: Grid) -> str | None:
    """Why ``grid`` is not a well-formed grid with some text in it; None if it is."""
    if not grid or not any(c.strip() and c not in MARKS for row in grid for c in row):
        return "the grid has no text"
    if len({len(row) for row in grid}) > 1:
        return "every row needs the same number of cells"
    if SPAN_UP in grid[0]:
        return f"the first row has no row above to merge with ({SPAN_UP})"
    if any(row[0] == SPAN_LEFT for row in grid):
        return f"the first column has no cell to its left to merge with ({SPAN_LEFT})"
    return None


def pipe_table(grid: Grid) -> str:
    """``grid`` as a Markdown pipe table, a merged cell's text repeated over its span.

    Every row stays a row: Markdown allows one header row, so the first one is it.
    """
    if not grid:
        return ""
    rows = [
        "| " + " | ".join(
            printed(span_origin(grid, r, c)).replace("|", "\\|") for c in range(len(row))
        ) + " |"
        for r, row in enumerate(grid)
    ]
    rows.insert(1, "| " + " | ".join("---" for _ in grid[0]) + " |")
    return "\n".join(rows)


def parse_markdown_table(markdown: str) -> Grid:
    """Rows of normalised cells from a pipe table, without its alignment row."""
    rows: Grid = []
    for line in markdown.strip().split("\n"):
        line = line.strip()
        if not line.startswith("|"):
            continue
        line = line[1:]
        if line.endswith("|") and not line.endswith("\\|"):
            line = line[:-1]
        cells = [cell_key(c) for c in _PIPE.split(line)]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c) and any(cells):
            continue
        rows.append(cells)
    return rows
