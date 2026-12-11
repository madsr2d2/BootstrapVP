"""Conversion-fidelity metrics: each compares clause records with the reference or gold."""

from __future__ import annotations

import difflib
import re

from pydantic import BaseModel

from canary.bakeoff.reference import ReferenceFigure, TocEntry
from canary.conversion.records import FRONT_MATTER, BBox, ClauseRecord


def _title_key(title: str) -> str:
    """Compare titles ignoring case, spacing and which dash was used."""
    title = re.sub(r"[—–-]", "-", title.replace("\xa0", " "))
    return re.sub(r"\s+", " ", title).strip().casefold()


def listed_ancestor(clause_id: str, contents_ids: set[str]) -> str | None:
    """The Clause itself if the contents list it, else its nearest listed ancestor.

    The printed contents stop at a fixed depth, so ``6.6.10.2`` maps to ``6.6.10`` and
    ``A.1`` to ``Annex A``. None when no ancestor is listed.
    """
    if clause_id == FRONT_MATTER:
        return FRONT_MATTER
    parts = clause_id.split(".")
    while parts:
        candidate = ".".join(parts)
        if candidate in contents_ids:
            return candidate
        if len(parts) == 1 and f"Annex {candidate}" in contents_ids:
            return f"Annex {candidate}"
        parts.pop()
    return None


class ClauseStructure(BaseModel):
    id_recall: float
    """Share of contents entries with a record of that Clause ID."""
    title_recall: float
    """Share of contents entries whose record also has the right title."""
    page_anchor_accuracy: float
    """Share of contents entries whose record starts on the right page."""
    unlisted_clauses: int
    """Records with no listed ancestor in the contents (e.g. list items read as headings)."""


def clause_structure(records: list[ClauseRecord], toc: list[TocEntry]) -> ClauseStructure:
    by_id: dict[str, ClauseRecord] = {}
    for record in records:
        by_id.setdefault(record.clause_id, record)
    found = [(entry, by_id[entry.clause_id]) for entry in toc if entry.clause_id in by_id]
    total = len(toc) or 1
    contents_ids = {entry.clause_id for entry in toc}
    return ClauseStructure(
        id_recall=len(found) / total,
        title_recall=sum(_title_key(e.title) == _title_key(r.title) for e, r in found) / total,
        page_anchor_accuracy=sum(e.page == r.page_start for e, r in found) / total,
        unlisted_clauses=sum(listed_ancestor(r.clause_id, contents_ids) is None for r in records),
    )


def informative_recall(records: list[ClauseRecord], expected_per_page: dict[int, int]) -> float:
    """Share of the PDF's NOTE/EXAMPLE blocks found flagged informative.

    Matched per page and capped at the expected count, so a parser that repeats
    text cannot score above what the page holds.
    """
    found: dict[int, int] = {}
    for record in records:
        for block in record.blocks:
            if block.informative:
                found[block.page] = found.get(block.page, 0) + 1
    total = sum(expected_per_page.values()) or 1
    return sum(min(found.get(page, 0), n) for page, n in expected_per_page.items()) / total


class FigureScores(BaseModel):
    recall: float
    """Share of captioned Figures captured as a crop paired with their caption."""
    anchoring: float
    """Share of captioned Figures placed under the right Clause, on the right page.

    Clauses are compared at the depth the contents list them (see ``listed_ancestor``).
    """


def figure_scores(
    records: list[ClauseRecord], reference: list[ReferenceFigure], *, contents_ids: set[str]
) -> FigureScores:
    placed: dict[int, list[tuple[str | None, int, bool]]] = {}
    for record in records:
        clause = listed_ancestor(record.clause_id, contents_ids)
        for entry in record.figures:
            if entry.number is not None:
                placed.setdefault(entry.number, []).append(
                    (clause, entry.page, entry.crop_path is not None)
                )
    total = len(reference) or 1
    recalled = sum(any(crop for _, _, crop in placed.get(f.number, [])) for f in reference)
    anchored = sum(
        (f.clause_id, f.page) in {(clause, page) for clause, page, _ in placed.get(f.number, [])}
        for f in reference
    )
    return FigureScores(recall=recalled / total, anchoring=anchored / total)


class FigureGaps(BaseModel):
    uncaptioned_crops: int
    """Crops paired with no ``Figure N —`` caption: logos, or Figures whose caption was lost."""
    missing_captions: list[int]
    """Figure numbers whose caption appears nowhere in the records."""


def figure_gaps(records: list[ClauseRecord], reference: list[ReferenceFigure]) -> FigureGaps:
    figures = [f for r in records for f in r.figures]
    found = {f.number for f in figures}
    return FigureGaps(
        uncaptioned_crops=sum(f.number is None and f.crop_path is not None for f in figures),
        missing_captions=[f.number for f in reference if f.number not in found],
    )


_ALIGNED_IOU = 0.5


def _iou(a: BBox, b: BBox) -> float:
    width = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = width * height
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def figure_crop_alignment(
    records: list[ClauseRecord], regions: dict[int, tuple[int, BBox]]
) -> float | None:
    """Share of Figures whose paired crop covers that Figure's own region of the page.

    ``regions`` maps each Figure number to the (page, box) located from its caption in
    the PDF. A crop is aligned when its box overlaps the region with IoU of at least
    0.5: a crop of a neighbouring Figure, or one cut badly, is not. None when no paired
    crop carries a box, so alignment cannot be measured.
    """
    crops = [
        (f.number, f.page, f.bbox)
        for r in records
        for f in r.figures
        if f.number is not None and f.crop_path and f.bbox
    ]
    if not crops:
        return None
    aligned = {
        number
        for number, page, box in crops
        if number in regions
        and regions[number][0] == page
        and _iou(box, regions[number][1]) >= _ALIGNED_IOU
    }
    return len(aligned) / (len(regions) or 1)


class FigureLabels(BaseModel):
    """The words drawn inside a Figure's region of the PDF page."""

    page: int
    words: set[str]


_LOOSE_FRAGMENT_MAX_WORDS = 12


def _words(markdown: str) -> list[str]:
    tokens = re.split(r"[\s|*_#`]+", markdown.replace("\xa0", " "))
    return [t.strip(".,;:()[]{}") for t in tokens if t.strip(".,;:()[]{}-—")]


def figure_text_leakage(records: list[ClauseRecord], labels: dict[int, FigureLabels]) -> int:
    """Number of Figures whose labels leaked into the body as loose text fragments.

    A loose fragment is a short text block on the Figure's page made only of words
    drawn inside that Figure.
    """
    leaked: set[int] = set()
    for record in records:
        for block in record.blocks:
            if block.kind != "text":
                continue
            words = _words(block.markdown)
            if not words or len(words) > _LOOSE_FRAGMENT_MAX_WORDS:
                continue
            for number, figure in labels.items():
                if figure.page == block.page and all(w in figure.words for w in words):
                    leaked.add(number)
    return len(leaked)


# Gold-table marks for a cell merged with the one above / to the left.
SPAN_UP = "^"
SPAN_LEFT = "<"


def _cell_key(cell: str) -> str:
    cell = re.sub(r"<br\s*/?>", " ", cell)
    cell = cell.replace("**", "").replace("__", "").replace("\\", "")
    return re.sub(r"\s+", " ", cell.replace("\xa0", " ")).strip()


def parse_markdown_table(markdown: str) -> list[list[str]]:
    """Rows of cells from a pipe table, without its alignment row."""
    rows: list[list[str]] = []
    for line in markdown.strip().split("\n"):
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [_cell_key(c) for c in line.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c) and any(cells):
            continue
        rows.append(cells)
    return rows


def _span_origin(gold: list[list[str]], row: int, col: int) -> str:
    while gold[row][col] in (SPAN_UP, SPAN_LEFT):
        if gold[row][col] == SPAN_UP:
            row -= 1
        else:
            col -= 1
    return _cell_key(gold[row][col])


def _row_pairs(gold: list[list[str]], parsed: list[list[str]]) -> list[tuple[int, int]]:
    """Pair gold rows with parsed rows, so an extra or missing row shifts nothing else.

    Rows are aligned on their text (merged-cell marks compare as blank); unmatched
    stretches between aligned rows are paired in order.
    """
    def key(row: list[str]) -> tuple[str, ...]:
        return tuple("" if c in (SPAN_UP, SPAN_LEFT) else _cell_key(c) for c in row)

    matcher = difflib.SequenceMatcher(
        None, [key(r) for r in gold], [key(r) for r in parsed], autojunk=False
    )
    pairs: list[tuple[int, int]] = []
    for tag, g1, g2, p1, p2 in matcher.get_opcodes():
        if tag in ("equal", "replace"):
            pairs.extend(zip(range(g1, g2), range(p1, p2)))
    return pairs


def table_cell_accuracy(gold: list[list[str]], markdown: str) -> float:
    """Matching cells over the larger of the gold and parsed grids.

    Rows are aligned first (see ``_row_pairs``), then cells by column. A gold cell
    marked ``^`` or ``<`` is merged into its neighbour: the parser may leave it blank
    or repeat the merged value.
    """
    parsed = parse_markdown_table(markdown)
    matches = 0
    for r, p in _row_pairs(gold, parsed):
        for c, gold_cell in enumerate(gold[r]):
            if c >= len(parsed[p]):
                continue
            cell = parsed[p][c]
            if gold_cell in (SPAN_UP, SPAN_LEFT):
                matches += cell in ("", _span_origin(gold, r, c))
            else:
                matches += cell == _cell_key(gold_cell)
    size = max(sum(map(len, gold)), sum(map(len, parsed))) or 1
    return matches / size


def best_table_accuracy(records: list[ClauseRecord], gold: list[list[str]], *, page: int) -> float:
    """Accuracy of the best-matching table block on the gold table's page (0 if none)."""
    return max(
        (
            table_cell_accuracy(gold, block.markdown)
            for record in records
            for block in record.blocks
            if block.kind == "table" and block.page == page
        ),
        default=0.0,
    )


def word_ratio(records: list[ClauseRecord], *, pdf_words: int) -> float:
    """Words in the records' bodies over words in the PDF's text layer.

    Well above 1 means repeated text; well below 1 means lost text. Markdown syntax
    (emphasis, table pipes, alignment rows) is not counted.
    """
    words = sum(
        len([w for w in _words(block.markdown) if not re.fullmatch(r":?-+:?", w)])
        for record in records
        for block in record.blocks
    )
    return words / (pdf_words or 1)
