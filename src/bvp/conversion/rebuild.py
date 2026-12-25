"""Tables and formulas rebuilt from the PDF, before any model's reading is relied on.

The adapter finds where a Table or formula is; what it says is read from the PDF's own
lines and characters (``rebuild_tables``, ``rebuild_formulas``). Where the rules apply,
their result stands in the records; where they do not, the adapter's reading, if it has one,
stays and is marked as the parser's (ADR 0010). Where both readings say the same, the element is marked
``agreed`` and needs no human check (ADR 0017). The adapter reads cells itself only for Tables ruled between
rows, so nearly every element is left to a human (ADR 0018).
"""

from __future__ import annotations

from collections import Counter

from bvp.conversion.clause_headings import with_printed_headings
from bvp.conversion.clauses import build_clause_records
from bvp.conversion.grid import pipe_table
from bvp.conversion.records import ClauseRecord, Element, Span, lies_in
from bvp.conversion.rebuild_formulas import rebuilt_latex, same_latex
from bvp.conversion.rebuild_tables import rebuilt_grid, same_grid
from bvp.conversion.scripts import with_scripts
from bvp.conversion.specification_profile import SpecificationProfile
from bvp.conversion.text_layer import TextLayer


def _table(element: Element, layer: TextLayer) -> Element:
    """``element`` with the grid the PDF prints; unchanged where the parser's says the same."""
    span = element.provenance[0]
    found = rebuilt_grid(layer, span.page, span.bbox)
    if found is None:
        return element
    grid, cells = found
    if same_grid(grid, element.grid):
        # The parser's grid says the same, but its cell boxes can be too tight around
        # wrapped text. Keep its markdown and take the PDF-rule cell boxes for tracing.
        return element.model_copy(update={"cells": cells, "agreed": True})
    text = "\n\n".join(part for part in (element.caption, pipe_table(grid)) if part)
    return element.model_copy(
        update={"grid": grid, "cells": cells, "text": text, "source": "pdf", "replaced": element.text}
    )


def _formula(element: Element, layer: TextLayer) -> Element:
    span = element.provenance[0]
    latex = rebuilt_latex(layer, span.page, span.bbox)
    if latex is None:
        return element
    return element.model_copy(
        update={
            "text": f"$${latex}$$",
            "source": "pdf",
            "replaced": element.text,
            "agreed": same_latex(latex, element.text),
        }
    )


def with_rebuilt(elements: list[Element], layer: TextLayer) -> list[Element]:
    """The elements with every Table and formula the rules cover rebuilt.

    Loose text the parser also read inside a rebuilt one's box is dropped: it is in there.
    """

    def rebuilt(element: Element) -> Element:
        if len(element.provenance) != 1:
            return element
        if element.kind == "table":
            return _table(element, layer)
        return _formula(element, layer) if element.kind == "formula" else element

    out = [rebuilt(e) for e in elements]
    boxes: list[Span] = [e.provenance[0] for e in out if e.source == "pdf"]
    return [
        e
        for e in out
        if e.kind not in ("text", "heading") or not any(lies_in(e.provenance, b) for b in boxes)
    ]


def rebuilt_records(
    elements: list[Element], layer: TextLayer, profile: SpecificationProfile
) -> list[ClauseRecord]:
    """The clause records Conversion produces and a human reviews."""
    elements = with_rebuilt(with_scripts(elements, layer), layer)
    return build_clause_records(with_printed_headings(elements, layer), profile)


def rebuild_counts(records: list[ClauseRecord]) -> dict[str, int]:
    """How many Tables and formulas stand as the PDF, and how many as the parser, says."""
    blocks = [b for r in records for b in r.blocks if b.kind != "text"]
    counts = Counter((b.kind, b.source) for b in blocks)
    return {
        "tables_rebuilt": counts["table", "pdf"],
        "tables": sum(b.kind == "table" for b in blocks),
        "formulas_rebuilt": counts["formula", "pdf"],
        "formulas": sum(b.kind == "formula" for b in blocks),
    }
