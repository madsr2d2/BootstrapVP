"""Table grids rebuilt from the PDF itself: its ruled lines and where its text stands.

Where a Table's cells are ruled, the lines are the grid. Where nothing is ruled, the blank
vertical strips between its columns are. No model is involved, and nothing is guessed: a
grid that would drop or repeat a printed character is not returned (ADR 0010).
"""

from __future__ import annotations

import re
from collections import Counter

from bvp.conversion.grid import MARKS, SPAN_LEFT, SPAN_UP, Grid, literal, printed, span_origin
from bvp.conversion.records import BBox, Cell, Span
from bvp.conversion.text_layer import Rule, TextLayer, normalise, without_scripts

_REACH = 6.0
"""How far outside the parser's box, in points, a Table's outer lines may be drawn."""
_SAME = 2.0
"""Lines closer than this are one: some Tables have theirs drawn twice."""
_STRIP = 5.0
"""Least width of the blank strip between two columns that no line separates."""
_ROW = 4.5
"""Characters whose centres are closer than this in height stand in one row."""


def same_grid(a: Grid, b: Grid) -> bool:
    """Whether two grids say the same, however each writes the text of a merged cell."""

    def flat(grid: Grid) -> Grid:
        return [
            [normalise(printed(span_origin(grid, r, c)))[0] for c in range(len(row))]
            for r, row in enumerate(grid)
        ]

    return flat(a) == flat(b)


def rebuilt_grid(layer: TextLayer, page: int, box: BBox) -> tuple[Grid, list[Cell]] | None:
    """The grid printed at ``box`` and its cells with their boxes; None where unsure."""
    x0, y0, x1, y1 = box
    rules = [
        r
        for r in layer.rules.get(page, [])
        if x0 - _REACH <= r.x0 and r.x1 <= x1 + _REACH and y0 - _REACH <= r.y0 and r.y1 <= y1 + _REACH
    ]
    across = [r for r in rules if r.across]
    down = [r for r in rules if not r.across]
    if across and down:
        return _ruled(layer, page, box, across, down)
    return None if rules else _unruled(layer, page, box)


def _merged(positions: list[float], apart: float = _SAME) -> list[float]:
    out: list[float] = []
    for position in sorted(positions):
        if not out or position - out[-1] > apart:
            out.append(position)
    return out


def _text(layer: TextLayer, page: int, box: BBox) -> str:
    return re.sub(r"\s+", " ", layer.text_in(page, box, 0)).strip()


def _cell(text: str, page: int, box: BBox) -> list[Cell]:
    return [Cell(text=text, provenance=[Span(page=page, bbox=box)])] if text else []


def _holds_all(layer: TextLayer, page: int, box: BBox, cells: list[Cell]) -> bool:
    """Whether the cells hold every character printed in ``box``, each exactly once."""

    def count(text: str) -> Counter[str]:
        return Counter(re.sub(r"\s", "", without_scripts(text)))

    return count("".join(c.text for c in cells)) == count(layer.text_in(page, box, 0))


def _ruled(
    layer: TextLayer, page: int, table_box: BBox, across: list[Rule], down: list[Rule]
) -> tuple[Grid, list[Cell]] | None:
    xs, ys = _merged([r.x0 for r in down]), _merged([r.y0 for r in across])
    rows, columns = len(ys) - 1, len(xs) - 1
    if rows < 1 or columns < 1:
        return None

    def above(row: int, col: int) -> bool:
        """Whether a line is drawn on top of this cell."""
        middle = (xs[col] + xs[col + 1]) / 2
        return any(abs(r.y0 - ys[row]) <= _SAME and r.x0 <= middle <= r.x1 for r in across)

    def before(row: int, col: int) -> bool:
        """Whether a line is drawn at the left of this cell."""
        middle = (ys[row] + ys[row + 1]) / 2
        return any(abs(r.x0 - xs[col]) <= _SAME and r.y0 <= middle <= r.y1 for r in down)

    grid: Grid = [["" for _ in range(columns)] for _ in range(rows)]
    cells: list[Cell] = []
    taken: dict[tuple[int, int], tuple[int, int]] = {}  # which cell each place belongs to
    for row in range(rows):
        for col in range(columns):
            if (row, col) in taken:
                continue
            right, bottom = col + 1, row + 1
            while right < columns and not before(row, right):
                right += 1
            while bottom < rows and not above(bottom, col):
                bottom += 1
            area = {(r, c) for r in range(row, bottom) for c in range(col, right)}
            taken |= dict.fromkeys(area, (row, col))
            for r, c in area:
                grid[r][c] = SPAN_LEFT if c > col else SPAN_UP
            box = (xs[col], ys[row], xs[right], ys[bottom])
            text = _text(layer, page, box)
            grid[row][col] = literal(text)
            cells += _cell(text, page, box)
    # Two neighbours are one cell exactly when no line parts them; else the lines bound
    # something other than rectangles.
    for r, c in taken:
        if c and (taken[r, c] == taken[r, c - 1]) == before(r, c):
            return None
        if r and (taken[r, c] == taken[r - 1, c]) == above(r, c):
            return None
    # Where a line is drawn twice, a row with nothing of its own stands between the two.
    grid = [row for row in grid if any(c and c not in MARKS for c in row)]
    full_box = (
        min(table_box[0], xs[0]),
        min(table_box[1], ys[0]),
        max(table_box[2], xs[-1]),
        max(table_box[3], ys[-1]),
    )
    if not grid or not _holds_all(layer, page, full_box, cells):
        return None
    return grid, cells


def _unruled(layer: TextLayer, page: int, box: BBox) -> tuple[Grid, list[Cell]] | None:
    x0, y0, x1, y1 = box
    boxes = [
        b
        for line in layer.lines(page)
        for c, b in line.chars
        if not c.isspace()
        and x0 - 1 <= (b[0] + b[2]) / 2 <= x1 + 1
        and y0 - 1 <= (b[1] + b[3]) / 2 <= y1 + 1
    ]
    if not boxes:
        return None
    columns, edge = [], float("-inf")
    for left, right in sorted((b[0], b[2]) for b in boxes):
        if left - edge > _STRIP:
            columns.append(left)
        edge = max(edge, right)
    if len(columns) < 2:
        return None
    bounds = [x - _STRIP / 2 for x in columns] + [edge + 1]

    heights: list[list[float]] = []
    for middle in sorted((b[1] + b[3]) / 2 for b in boxes):
        if heights and middle - heights[-1][-1] < _ROW:
            heights[-1].append(middle)
        else:
            heights.append([middle])

    rows: list[list[tuple[str, BBox]]] = []
    for row in heights:
        top, bottom = row[0] - 0.5, row[-1] + 0.5
        areas = [(a, top, b, bottom) for a, b in zip(bounds, bounds[1:])]
        found = [(_text(layer, page, area), area) for area in areas]
        filled = [i for i, (text, _) in enumerate(found) if text]
        if rows and len(filled) == 1 and filled[0] > 0:
            # One column alone, and not the first: the cell above goes on here.
            text, area = rows[-1][filled[0]]
            more, below = found[filled[0]]
            rows[-1][filled[0]] = (f"{text} {more}".strip(), (*area[:3], below[3]))
        else:
            rows.append(found)
    cells = [cell for row in rows for text, area in row for cell in _cell(text, page, area)]
    whole = (bounds[0], heights[0][0] - 0.5, bounds[-1], heights[-1][-1] + 0.5)
    if not _holds_all(layer, page, whole, cells):
        return None
    return [[literal(text) for text, _ in row] for row in rows], cells
