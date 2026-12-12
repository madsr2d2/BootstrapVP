"""Traceable Conversion text: nothing invented, nothing lost.

Two checks trace converted text back to the Specification PDF's own text layer:

- **Nothing invented.** Each block's text, each table cell and each table caption must
  occur exactly in the characters printed inside its own box, under the fixed
  normalisation of ``text_layer.normalise``, subscripts and superscripts included
  (``scripts``). A Figure caption must match the caption
  printed in the PDF. Formula LaTeX cannot be compared with the text layer: it is
  counted as unchecked, and marked machine-transcribed on its block.
- **Nothing lost.** Every printed line must fall inside some block's box. Inside a table
  every character must fall inside some cell's box: a cell the parser dropped, or read as loose text
  beside the grid, is lost. The exclusions are explicit and counted: running headers and
  footers (in the page margin, repeated on several pages), page numbers, the contents
  list, text inside a Verified Figure's region (it belongs to the Figure crop), lines
  inside a Verified Table (a human confirmed its grid) and Figure captions (checked
  against their Figure entry instead). Every ``Table N —`` caption must be attached to
  the table printed directly below it.

Each miss is located (page, box), attributed to a Clause, classified by category and
fingerprinted, so a human can explain it (``clause_gate``).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel

from canary.conversion.clauses import INFORMATIVE, clause_record_at
from canary.conversion.figure_regions import FigureRegion
from canary.conversion.records import FRONT_MATTER, BBox, Block, ClauseRecord, Span
from canary.conversion.table_registry import TABLE_CAPTION, directly_below
from canary.conversion.table_registry import inside as _inside
from canary.conversion.text_layer import TextLayer, TextLine, normalise, without_scripts

MissKind = Literal["invented", "lost"]
MissCategory = Literal[
    # invented
    "no provenance",
    "formula layout",
    "informative block read as list item",
    "list marker",
    "minus sign changed",
    "flattened script",
    "box misses its text",
    "genuinely invented",
    # lost
    "header or footer the rules missed",
    "dropped table cell",
    "inside an unverified picture",
    "mislabelled caption",
    "genuinely lost",
    # either
    "figure caption",
]

MARGIN = 0.08
"""Share of the page height, at top and at bottom, where running headers and footers sit."""
RUNNING_PAGES = 3
"""A margin line printed on at least this many pages (digits aside) is a running header or footer."""

_PAGE_NUMBER = re.compile(r"^(?:\d+|[ivxlcdm]+)$", re.I)
_PRIVATE_USE = re.compile("[-]")  # bracket pieces of typeset formulas
_LIST_MARKER = re.compile(r"^- ")


class PrintedCaption(BaseModel):
    """A ``Figure N —`` caption as printed in the PDF, with its box."""

    number: int
    page: int
    caption: str
    bbox: BBox


class Miss(BaseModel):
    """Converted text not found in its box (invented), or a printed line no block holds (lost)."""

    page: int
    box: BBox
    kind: MissKind
    category: MissCategory
    clause_id: str
    text: str
    fingerprint: str


def miss_fingerprint(page: int, box: BBox, kind: str, text: str) -> str:
    """Page, box to 0.1 pt (ignoring rerun noise), kind, and a hash of the normalised text."""
    text_hash = hashlib.sha256(normalise(text, markdown=True)[0].encode()).hexdigest()[:16]
    seen = [page, [round(v, 1) for v in box], kind, text_hash]
    return hashlib.sha256(json.dumps(seen).encode()).hexdigest()[:16]


class TraceabilityReport(BaseModel):
    misses: list[Miss]
    """Every miss after exclusions, in page order."""
    misses_found: int
    """Misses before exclusions: every uncovered line counts, excluded or not."""
    lines: int
    """Printed lines in the text layer."""
    excluded: dict[str, int]
    """Lines taken out of the lost check, per exclusion."""
    covered: int
    """Lines not excluded that fall inside some block's box or, in a table, some cell's."""
    checked: dict[str, int]
    """Items compared against the text layer, per kind."""
    unchecked: dict[str, int]
    """Items that cannot be compared: formula LaTeX, the contents list."""
    substitutions: dict[str, int]
    """How often each normalisation substitution was used, over every comparison."""

    @property
    def coverage(self) -> float:
        """Share of the lines not excluded that are covered."""
        considered = self.lines - sum(self.excluded.values())
        return self.covered / considered if considered else 1.0

    def counts(self) -> dict:
        """Counts only, for committed metrics (ADR 0001)."""
        return {
            "misses_found": self.misses_found,
            "misses": len(self.misses),
            "coverage": round(self.coverage, 4),
            "lines": self.lines,
            "covered": self.covered,
            "excluded": dict(sorted(self.excluded.items())),
            "checked": dict(sorted(self.checked.items())),
            "unchecked": dict(sorted(self.unchecked.items())),
            "by_kind": dict(sorted(Counter(m.kind for m in self.misses).items())),
            "by_category": dict(sorted(Counter(m.category for m in self.misses).items())),
            "substitutions": dict(sorted(self.substitutions.items())),
        }


class _Checker:
    def __init__(
        self,
        records: list[ClauseRecord],
        layer: TextLayer,
        figure_captions: list[PrintedCaption],
        figure_regions: list[Span],
        table_regions: list[Span],
    ) -> None:
        self.records = records
        self.layer = layer
        self.figure_captions = figure_captions
        self.figure_regions = figure_regions
        self.table_regions = table_regions
        self.misses: list[Miss] = []
        self.found = 0
        self.substitutions: Counter[str] = Counter()
        self.checked: Counter[str] = Counter()
        self.unchecked: Counter[str] = Counter()
        self.excluded: Counter[str] = Counter()
        self.formula_spans = [
            span for r in records for b in r.blocks if b.kind == "formula" for span in b.provenance
        ]
        self.table_spans = [
            span for r in records for b in r.blocks if b.kind == "table" for span in b.provenance
        ]
        self.picture_spans = [span for r in records for f in r.figures for span in f.provenance]

    # -- helpers ---------------------------------------------------------------

    def norm(self, text: str, *, markdown: bool = False) -> str:
        normalised, used = normalise(text, markdown=markdown)
        self.substitutions.update(used)
        return normalised

    def clause_at(self, page: int, top: float) -> str:
        """The Clause whose span (its heading to the next heading) holds this position."""
        record = clause_record_at(self.records, page, top)
        return record.clause_id if record else FRONT_MATTER

    def miss(
        self, page: int, box: BBox, kind: MissKind, category: MissCategory, clause_id: str, text: str
    ) -> None:
        self.found += 1
        self.misses.append(
            Miss(
                page=page,
                box=box,
                kind=kind,
                category=category,
                clause_id=clause_id,
                text=text,
                fingerprint=miss_fingerprint(page, box, kind, text),
            )
        )

    def on_contents_page(self, spans: list[Span]) -> bool:
        return bool(spans) and all(self.layer.is_contents_page(s.page) for s in spans)

    # -- nothing invented ------------------------------------------------------

    def invented_category(self, text: str, spans: list[Span], printed: str) -> MissCategory | None:
        """None when ``text`` occurs in the text printed inside ``spans``; else why not."""
        found = self.norm(printed)
        wanted = self.norm(text, markdown=True)
        if wanted in found:
            return None
        # Classifying a miss: these comparisons are not counted as substitutions.
        flat = normalise(without_scripts(printed))[0]
        if normalise(without_scripts(text), markdown=True)[0] in flat:
            return "flattened script"
        page_text = normalise(
            "\n".join(self.layer.text_in(s.page, (0, 0, *self.layer.sizes[s.page])) for s in spans)
        )[0]
        without_marker = _LIST_MARKER.sub("", text, count=1)
        unmarked = normalise(without_marker, markdown=True)[0]
        if _PRIVATE_USE.search(printed) or any(
            f.page == s.page and _overlap(f.bbox, s.bbox) for f in self.formula_spans for s in spans
        ):
            return "formula layout"
        if _LIST_MARKER.match(text) and unmarked and unmarked in found:
            if INFORMATIVE.match(without_marker):
                return "informative block read as list item"
            return "list marker"
        if wanted in normalise(printed.replace("−", "-"))[0]:
            return "minus sign changed"
        if wanted in page_text:
            return "box misses its text"
        return "genuinely invented"

    def check_text(self, text: str, spans: list[Span], clause_id: str, what: str) -> None:
        if not normalise(text, markdown=True)[0]:
            return
        if self.on_contents_page(spans):
            self.unchecked["contents list"] += 1
            return
        self.checked[what] += 1
        if not spans:
            self.miss(0, (0, 0, 0, 0), "invented", "no provenance", clause_id, text)
            return
        category = self.invented_category(text, spans, self.layer.text_in_spans(spans))
        if category:
            self.miss(spans[0].page, spans[0].bbox, "invented", category, clause_id, text)

    def check_block(self, block: Block, clause_id: str) -> None:
        if block.kind == "formula":
            self.unchecked["formula LaTeX"] += 1
        elif block.kind == "table":
            if block.verified:
                # A human confirmed the grid, and the reviewer's own cells have no boxes.
                self.unchecked["inside Verified Table"] += len(block.cells)
            else:
                if not block.provenance:  # a parser with no boxes gives no cells either
                    self.check_text(block.markdown, [], clause_id, "table cells")
                for cell in block.cells:
                    self.check_text(cell.text, cell.provenance, clause_id, "table cells")
            if block.caption:
                self.check_text(block.caption, block.caption_provenance, clause_id, "table captions")
        else:
            self.check_text(block.markdown, block.provenance, clause_id, "blocks")

    def check_figure_captions(self) -> None:
        entries: dict[int, list[str]] = {}
        for record in self.records:
            for figure in record.figures:
                if figure.number is not None:
                    entries.setdefault(figure.number, []).append(figure.caption)
        for printed in self.figure_captions:
            self.checked["figure captions"] += 1
            clause = self.clause_at(printed.page, printed.bbox[1])
            captions = entries.get(printed.number)
            if not captions:
                self.miss(printed.page, printed.bbox, "lost", "figure caption", clause, printed.caption)
            elif self.norm(printed.caption) not in {
                self.norm(without_scripts(c), markdown=True) for c in captions
            }:
                text = captions[0]
                self.miss(printed.page, printed.bbox, "invented", "figure caption", clause, text)

    # -- nothing lost ----------------------------------------------------------

    def running_lines(self) -> set[str]:
        """Margin texts, digits masked, printed on at least ``RUNNING_PAGES`` pages."""
        pages: dict[str, set[int]] = {}
        for page in self.layer.pages:
            for line in self.layer.lines(page):
                if self.in_margin(line):
                    pages.setdefault(_masked(line.text), set()).add(page)
        return {text for text, seen in pages.items() if len(seen) >= RUNNING_PAGES}

    def in_margin(self, line: TextLine) -> bool:
        height = self.layer.sizes[line.page][1]
        centre = (line.bbox[1] + line.bbox[3]) / 2
        return centre <= MARGIN * height or centre >= (1 - MARGIN) * height

    def exclusion(self, line: TextLine, running: set[str]) -> str | None:
        if self.in_margin(line) and _PAGE_NUMBER.match(line.text):
            return "page number"
        if self.in_margin(line) and _masked(line.text) in running:
            return "header or footer"
        if self.layer.is_contents_page(line.page):
            return "contents list"
        if _inside(line, self.figure_regions):
            return "figure region"
        # A caption there must still be attached to its table: the human confirmed the grid.
        if _inside(line, self.table_regions) and not TABLE_CAPTION.match(line.text):
            return "inside Verified Table"
        if _inside(line, [Span(page=c.page, bbox=c.bbox) for c in self.figure_captions]):
            return "figure caption"
        return None

    def lost_category(self, line: TextLine) -> MissCategory:
        if _inside(line, self.table_spans):
            return "dropped table cell"
        if self.in_margin(line):
            return "header or footer the rules missed"
        if _PRIVATE_USE.search(line.text):
            return "formula layout"
        if _inside(line, self.picture_spans):
            return "inside an unverified picture"
        return "genuinely lost"

    def check_table_caption(self, line: TextLine, covering: list[Span], tables: list[Block]) -> bool:
        """Whether this ``Table N —`` line is attached to the table printed directly below it."""
        self.checked["table caption lines"] += 1
        attached = any(
            _inside(line, table.caption_provenance)
            # A table the reviewer wrote where the parser found no grid has no box to be below.
            and (directly_below(line, table, covering) or (table.verified and not table.provenance))
            for table in tables
        )
        if not attached:
            category = "mislabelled caption" if _inside(line, covering) else "genuinely lost"
            clause = self.clause_at(line.page, line.bbox[1])
            self.miss(line.page, line.bbox, "lost", category, clause, line.text)
        return attached

    def check_lines(self) -> tuple[int, int]:
        """(lines, covered) after checking every printed line."""
        covering: list[Span] = []
        in_tables: list[Span] = []  # what holds a line inside a table: cells and captions
        tables: list[Block] = []
        for record in self.records:
            covering += record.heading_provenance
            for block in record.blocks:
                covering += block.provenance + block.caption_provenance
                if block.kind == "table":
                    tables.append(block)
                    in_tables += block.caption_provenance
                    in_tables += [span for cell in block.cells for span in cell.provenance]
        covering_on, in_tables_on = _by_page(covering), _by_page(in_tables)

        running = self.running_lines()
        lines = covered = 0
        for page in sorted(self.layer.pages):
            for line in self.layer.lines(page):
                if not normalise(line.text)[0]:
                    continue
                lines += 1
                excluded = self.exclusion(line, running)
                if excluded is None and TABLE_CAPTION.match(line.text):
                    # Judged by attachment to its table, not by coverage alone.
                    covered += self.check_table_caption(line, covering_on.get(page, []), tables)
                    continue
                in_table = _inside(line, self.table_spans)
                if in_table:
                    # Character by character: half a line in a cell is no reason to lose the rest.
                    dropped = line.outside([s.bbox for s in in_tables_on.get(page, [])])
                    inside = not dropped
                else:
                    dropped = []
                    inside = _inside(line, covering_on.get(page, []))
                if excluded is not None:
                    self.excluded[excluded] += 1
                    self.found += not inside
                elif inside:
                    covered += 1
                else:
                    clause = self.clause_at(page, line.bbox[1])
                    box, text = line.bbox, line.text
                    if dropped and len(dropped) < sum(not c.isspace() for c, _ in line.chars):
                        box, text = _around([b for _, b in dropped]), "".join(c for c, _ in dropped)
                    self.miss(page, box, "lost", self.lost_category(line), clause, text)
        return lines, covered

    def run(self) -> TraceabilityReport:
        for record in self.records:
            if record.heading_provenance:
                heading = f"{record.clause_id} {record.title}"
                self.check_text(heading, record.heading_provenance, record.clause_id, "headings")
            for block in record.blocks:
                self.check_block(block, record.clause_id)
        self.check_figure_captions()
        lines, covered = self.check_lines()
        return TraceabilityReport(
            misses=sorted(self.misses, key=lambda m: (m.page, m.box[1], m.kind)),
            misses_found=self.found,
            lines=lines,
            excluded=dict(self.excluded),
            covered=covered,
            checked=dict(self.checked),
            unchecked=dict(self.unchecked),
            substitutions=dict(self.substitutions),
        )


def _by_page(spans: list[Span]) -> dict[int, list[Span]]:
    pages: dict[int, list[Span]] = {}
    for span in spans:
        pages.setdefault(span.page, []).append(span)
    return pages


def _around(boxes: list[BBox]) -> BBox:
    x0, y0, x1, y1 = zip(*boxes, strict=True)
    return min(x0), min(y0), max(x1), max(y1)


def _masked(text: str) -> str:
    return re.sub(r"\d+", "#", text)


def _overlap(a: BBox, b: BBox) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def check_traceability(
    records: list[ClauseRecord],
    layer: TextLayer,
    *,
    figure_captions: list[PrintedCaption] | None = None,
    figure_regions: list[Span] | None = None,
    table_regions: list[Span] | None = None,
) -> TraceabilityReport:
    """Check the records against the PDF's text layer: nothing invented, nothing lost.

    ``figure_captions`` are the ``Figure N —`` captions printed in the PDF;
    ``figure_regions`` the regions of the Verified Figures, whose text belongs to their
    Figure crops; ``table_regions`` the boxes of the Verified Tables, whose grids a human
    has confirmed or rewritten (ADR 0008).
    """
    return _Checker(
        records, layer, figure_captions or [], figure_regions or [], table_regions or []
    ).run()


def printed_captions(regions: dict[int, FigureRegion]) -> list[PrintedCaption]:
    """Each Figure caption printed in the PDF, as the Figure registry located it."""
    return [
        PrintedCaption(number=r.number, page=r.page, caption=r.caption, bbox=r.caption_bbox)
        for r in regions.values()
    ]


def with_formula_text(records: list[ClauseRecord], layer: TextLayer) -> list[ClauseRecord]:
    """The records with each formula block holding the plain text printed in its box.

    The LaTeX stays machine-transcribed and unverified; the text layer is what the PDF
    itself says, kept beside it for the human review of formulas.
    """
    def kept(block: Block) -> Block:
        if block.kind != "formula":
            return block
        return block.model_copy(update={"text_layer": layer.text_in_spans(block.provenance)})

    return [r.model_copy(update={"blocks": [kept(b) for b in r.blocks]}) for r in records]
