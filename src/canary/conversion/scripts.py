"""Subscripts and superscripts, restored from the PDF's text layer.

Parsers flatten them, which changes values: 39E7 in base 16 becomes ``39E7 16``, x to the
13th ``x 13``. The text layer holds each character's size and baseline, so nothing is
guessed: where converted text occurs exactly in the characters printed in its own box, it
takes their scripts, written ``t<sub>q</sub>`` and ``x<sup>13</sup>``. Text that does not
occur there is left alone; the traceability check compares scripts too, and reports it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from canary.conversion.clauses import build_clause_records
from canary.conversion.grid import MARKS, Grid, literal, pipe_table, printed
from canary.conversion.records import Cell, ClauseRecord, Element, Span
from canary.conversion.specification_profile import SpecificationProfile
from canary.conversion.text_layer import Script, TextLayer, normalise, script_tags

_LIST_MARKER = re.compile(r"^- ")
# The hyphen of a word broken over two lines, which a parser may or may not keep.
_LINE_END_HYPHEN = re.compile(r"(?<=\w)-(?=\s+\w)")


_PAGE_MATCH = 20
"""Least characters a text needs to be looked up on its whole page when its box cuts it off."""


@dataclass(frozen=True)
class _Printed:
    folded: str
    """One character under the text layer's normalisation."""
    script: Script
    run: int
    """Which unbroken run of one script on one line it belongs to."""
    spaced: bool
    """Whether white space or a line break is printed before it."""


def _fold(char: str) -> str:
    """``char`` as ``normalise`` compares it; empty for white space and invisible characters."""
    return "" if char == "\N{SOFT HYPHEN}" else normalise(unicodedata.normalize("NFKC", char))[0]


def _line_end_hyphens(text: str) -> set[int]:
    return {m.start() for m in _LINE_END_HYPHEN.finditer(text)}


def _printed_chars(layer: TextLayer, spans: list[Span]) -> list[_Printed]:
    rows = [row for span in spans for row in layer.rows_in(span.page, span.bbox)]
    hyphens = _line_end_hyphens("\n".join("".join(c for c, _ in row) for row in rows))
    chars: list[_Printed] = []
    run = offset = 0
    spaced = False
    for row in rows:
        last: Script | None = None
        for position, (char, script) in enumerate(row, start=offset):
            if not (folded := _fold(char)):
                spaced = spaced or char.isspace()
                continue
            if position in hyphens:
                continue
            if script != last:
                run, last = run + 1, script
            for piece in folded:
                chars.append(_Printed(piece, script, run, spaced))
                spaced = False
        offset += len(row) + 1
        spaced = True
    return chars


def _with_scripts(text: str, spans: list[Span], layer: TextLayer) -> str:
    """``text`` with its scripts, from its own boxes or, where those cut it off, its page."""
    if not spans:
        return text
    if found := _matched(text, _printed_chars(layer, spans)):
        return found
    if len(text) < _PAGE_MATCH:
        return text
    page = spans[0].page
    whole = Span(page=page, bbox=(0, 0, *layer.sizes[page]))
    return _matched(text, _printed_chars(layer, [whole])) or text


def _matched(text: str, chars: list[_Printed]) -> str | None:
    marker = _LIST_MARKER.match(text)
    if marker and (found := _aligned(text[marker.end() :], chars)):
        return marker[0] + found
    return _aligned(text, chars)


def _aligned(text: str, chars: list[_Printed]) -> str | None:
    """``text`` with the scripts of the printed characters it matches; None if it matches none,
    or matches in several places with different scripts."""
    hyphens = _line_end_hyphens(text)
    folded = [("" if i in hyphens else _fold(c)) for i, c in enumerate(text)]
    wanted, printed_text = "".join(folded), "".join(c.folded for c in chars)
    if not wanted:
        return None
    starts = []
    start = printed_text.find(wanted)
    while start >= 0:
        starts.append(start)
        start = printed_text.find(wanted, start + 1)
    found = {tuple(c.script for c in chars[s : s + len(wanted)]) for s in starts}
    if len(found) != 1:
        return None
    if not any(found.pop()):
        return text  # nothing to restore: the parser's spacing stays as it is

    # Spacing is the parser's, except around a script, where it is as printed.
    out: list[str] = []
    gap, at, previous = "", starts[0], None
    for char, piece in zip(text, folded, strict=True):
        if not piece:
            gap += char
            continue
        here = chars[at]
        if previous is not None and (previous.script or here.script):
            kept = "".join(c for c in gap if not c.isspace())
            gap = kept + (" " if here.spaced else "")
        if previous is not None and previous.script and previous.run != here.run:
            out.append(script_tags(previous.script)[1])
        out.append(gap)
        if here.script and (previous is None or previous.run != here.run):
            out.append(script_tags(here.script)[0])
        out.append(char)
        previous, gap = chars[at + len(piece) - 1], ""
        at += len(piece)
    if previous is not None and previous.script:
        out.append(script_tags(previous.script)[1])
    return "".join(out) + gap


def _with_cell_scripts(grid: Grid, before: list[Cell], after: list[Cell]) -> Grid:
    """``grid`` with each restored cell's text: cells with the same text go in reading order."""
    restored: dict[str, list[str]] = {}

    def place(pair: tuple[Cell, Cell]) -> tuple[float, float]:
        box = pair[0].provenance[0].bbox if pair[0].provenance else (0, 0, 0, 0)
        return box[1], box[0]

    for old, new in sorted(zip(before, after, strict=True), key=place):
        restored.setdefault(printed(literal(old.text.strip())), []).append(new.text.strip())

    def cell(text: str) -> str:
        if text in MARKS or not (waiting := restored.get(printed(text))):
            return text
        found = waiting.pop(0)
        return literal(found) if found != printed(text) else text

    return [[cell(text) for text in row] for row in grid]


def with_scripts(elements: list[Element], layer: TextLayer) -> list[Element]:
    """The elements with the subscripts and superscripts printed in their boxes."""

    def restored(text: str, spans: list[Span]) -> str:
        return _with_scripts(text, spans, layer)

    def element(old: Element) -> Element:
        if old.kind == "formula":
            return old
        if old.kind == "picture":
            return old.model_copy(update={"text": restored(old.text, old.caption_provenance)})
        if old.kind != "table":
            return old.model_copy(update={"text": restored(old.text, old.provenance)})
        cells = [
            c.model_copy(update={"text": restored(c.text, c.provenance)}) for c in old.cells
        ]
        caption = restored(old.caption, old.caption_provenance)
        if cells == old.cells and caption == old.caption:
            return old
        grid = _with_cell_scripts(old.grid, old.cells, cells)
        text = "\n\n".join(part for part in (caption, pipe_table(grid)) if part)
        return old.model_copy(
            update={"cells": cells, "caption": caption, "grid": grid, "text": text}
        )

    return [element(e) for e in elements]


def traced_records(
    elements: list[Element], layer: TextLayer, profile: SpecificationProfile
) -> list[ClauseRecord]:
    """The clause records of a parser's elements, with the scripts the PDF prints.

    Everything that reviews, converts or scores builds its records here, so a verdict
    given on one of them holds for all.
    """
    return build_clause_records(with_scripts(elements, layer), profile)
