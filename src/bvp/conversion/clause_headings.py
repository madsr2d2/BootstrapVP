"""Clause headings as the PDF prints them.

A parser may label a Clause's number as anything, and read it apart from its title: ISO
prints a term's number (``3.34``) on a line of its own. So what opens a Clause is decided
from the PDF: a Clause ID printed in bold, with nothing but bold print beside it, at the
left margin of the running text and outside any ruled grid. An Annex's heading may also
be centred. A number in a table, a list or running text fails one of these.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from bvp.conversion.clauses import as_clause_id, clause_heading, plain
from bvp.conversion.records import BBox, Element, Span, centre_in
from bvp.conversion.text_layer import LEADER, RUNNING_PAGES, TextLayer, TextLine, normalise

_CLAUSE_ID = re.compile(r"^(?P<id>Annex [A-Z]|Appendix [A-Z](?!\s+[–—-])|(?!0\d)\d+(?:\.\d+)*|[A-Z](?:\.\d+)+)\.?(?:\s|$)")
_LIST_MARKER = re.compile(r"^- ")

_AT_MARGIN = 2.0
"""How far from the left margin, in points, a heading may start."""
_TITLE_GAP = 1.0
"""A title starts at most this many line heights below its number."""


@dataclass(frozen=True)
class PrintedHeading:
    clause_id: str
    text: str
    """The whole printed row: the ID, and the title where it is printed beside it."""
    page: int
    bbox: BBox
    """The box of the printed ID's line."""


def _is_line_number(line: TextLine) -> bool:
    """A non-bold bare integer, such as a left-margin line number in OASIS/draft specs."""
    return not line.bold and line.text.strip().isdigit()


def _left_margins(layer: TextLayer) -> dict[int, float]:
    """Where most lines start, for odd and for even pages (a printed book mirrors them)."""
    starts: dict[int, Counter[int]] = {0: Counter(), 1: Counter()}
    for page in layer.pages:
        if not layer.is_contents_page(page):
            starts[page % 2].update(
                round(line.bbox[0]) for line in layer.lines(page) if not _is_line_number(line)
            )
    return {
        parity: max(counts, key=lambda x: (counts[x], -x)) for parity, counts in starts.items() if counts
    }


def _row(line: TextLine, lines: list[TextLine]) -> list[TextLine]:
    """``line`` and what is printed beside it, left to right."""
    beside = [o for o in lines if line.bbox[1] <= (o.bbox[1] + o.bbox[3]) / 2 <= line.bbox[3]]
    return sorted({id(o): o for o in (line, *beside)}.values(), key=lambda o: o.bbox[0])


def _in_ruled_grid(line: TextLine, layer: TextLayer) -> bool:
    """Whether a line is drawn down the page on either side. One side alone is a change bar."""
    middle = (line.bbox[1] + line.bbox[3]) / 2
    at = [r.x0 for r in layer.rules.get(line.page, []) if not r.across and r.y0 <= middle <= r.y1]
    return any(x <= line.bbox[0] + 1 for x in at) and any(x >= line.bbox[2] - 1 for x in at)


def printed_headings(layer: TextLayer) -> list[PrintedHeading]:
    """Every Clause heading printed in the PDF, outside the contents list, in page order."""
    margins = _left_margins(layer)
    # Word for word, unlike other running lines: 3.12 and 3.25 may each open a page.
    repeated = Counter(
        text
        for page in layer.pages
        for text in {line.text for line in layer.lines(page) if layer.in_margin(line)}
    )
    headings = []
    for page in sorted(layer.pages):
        if layer.is_contents_page(page):
            continue
        lines = layer.lines(page)
        for line in sorted(lines, key=lambda o: o.bbox[1]):
            match = _CLAUSE_ID.match(line.text)
            if not match or not line.bold:
                continue
            row = _row(line, lines)
            while row and row[0] is not line and _is_line_number(row[0]):
                row = row[1:]
            text = " ".join(" ".join(o.text for o in row).split())
            if row[0] is not line or not all(o.bold for o in row) or LEADER.search(text):
                continue
            centred_annex = match["id"].startswith("A") and "." not in match["id"] and text == match["id"]
            if abs(line.bbox[0] - margins[page % 2]) > _AT_MARGIN and not centred_annex:
                continue
            page_number = text.isdigit()
            if layer.in_margin(line) and (page_number or repeated[line.text] >= RUNNING_PAGES):
                continue
            if _in_ruled_grid(line, layer):
                continue
            headings.append(PrintedHeading(as_clause_id(match["id"]), text, page, line.bbox))
    return headings


def near_headings(layer: TextLayer) -> list[PrintedHeading]:
    """Every sub-clause ID in bold opening a line, but failing another rule for a heading.

    Most are references or values; the numbering check tells which might be a heading
    these rules misjudge. One in a ruled grid is certainly none.
    """
    certain = {(h.page, h.bbox) for h in printed_headings(layer)}
    return [
        PrintedHeading(as_clause_id(match["id"]), line.text, page, line.bbox)
        for page in sorted(layer.pages)
        if not layer.is_contents_page(page)
        for line in layer.lines(page)
        if (match := _CLAUSE_ID.match(line.text))
        and "." in match["id"]
        and (page, line.bbox) not in certain
        and line.bold_start(len(match["id"]))
        and not _in_ruled_grid(line, layer)
    ]


def is_bold(provenance: list[Span], layer: TextLayer) -> bool:
    """Whether everything printed in these boxes is bold."""
    inside = [
        line
        for span in provenance
        for line in layer.lines(span.page)
        if line.share_inside([span.bbox]) > 0.5
    ]
    return bool(inside) and all(line.bold for line in inside)


def _is_title_of(element: Element, number: Element, heading: PrintedHeading, layer: TextLayer) -> bool:
    """Whether ``element`` is the bold print right beside or below a number printed alone."""
    if element.kind not in ("heading", "text") or not element.provenance or not element.text.strip():
        return False
    span = element.provenance[0]
    top, bottom = heading.bbox[1], heading.bbox[3]
    near = top - 1 <= span.bbox[1] <= bottom + _TITLE_GAP * (bottom - top)
    return span.page == number.page and near and is_bold(element.provenance, layer)


def with_printed_headings(elements: list[Element], layer: TextLayer) -> list[Element]:
    """The elements with each one that is printed as a Clause heading made to open its Clause.

    A number the parser read on its own takes the bold line after it as its title. Where
    the parser ran a heading and other text together, nothing is changed: the numbering
    check reports it (``clause_numbering``).
    """
    by_page: dict[int, list[PrintedHeading]] = {}
    for heading in printed_headings(layer):
        by_page.setdefault(heading.page, []).append(heading)

    def printed_as(element: Element) -> PrintedHeading | None:
        if element.kind not in ("heading", "text") or not element.provenance:
            return None
        span = element.provenance[0]
        text = _LIST_MARKER.sub("", plain(element.text))
        return next(
            (
                heading
                for heading in by_page.get(span.page, [])
                if centre_in(heading.bbox, span.bbox)
                and normalise(text)[0] in (normalise(heading.clause_id)[0], normalise(heading.text)[0])
            ),
            None,
        )

    out: list[Element] = []
    printed = [printed_as(e) for e in elements]
    taken = False
    for index, (element, heading) in enumerate(zip(elements, printed, strict=True)):
        if taken:
            taken = False
            continue
        if heading is None or clause_heading(element):
            out.append(element)
            continue
        text = _LIST_MARKER.sub("", plain(element.text))
        title, provenance = _CLAUSE_ID.sub("", text, count=1).strip(), element.provenance
        after = elements[index + 1] if index + 1 < len(elements) else None
        if (
            not title
            and after is not None
            and printed[index + 1] is None
            and _is_title_of(after, element, heading, layer)
        ):
            title, provenance, taken = plain(after.text), provenance + after.provenance, True
        out.append(
            element.model_copy(
                update={
                    "kind": "heading",
                    "text": f"{heading.clause_id} {title}".strip(),
                    "provenance": provenance,
                    "clause_id": heading.clause_id,
                }
            )
        )
    return out
