"""The bake-off's yardstick, read from the Specification PDF's own raw text.

Parsers are scored against what the PDF says about itself: its printed contents
(Clause IDs, titles, start pages), its ``Figure N —`` captions and its NOTE/EXAMPLE
lines. Nothing here depends on any candidate parser.
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel

from canary.conversion.clauses import INFORMATIVE
# Re-exported: the bake-off scores against the same Figure regions Conversion uses.
from canary.conversion.figure_regions import FigureRegion, load_figure_regions  # noqa: F401
from canary.conversion.records import FRONT_MATTER

_LEADER = re.compile(r"\.{4,}\s*(?P<page>[ivxlcdm]+|\d+)\s*$")
_CONTENTS_ID = re.compile(r"^(?P<id>\d+(?:\.\d+)*|Annex [A-Z])(?:\s+(?P<rest>.*))?$")
_CAPTION = re.compile(r"^Figure (?P<number>\d+) — ")


class TocEntry(BaseModel):
    clause_id: str
    title: str
    page: int
    """1-based PDF page on which the Clause starts."""


class ReferenceFigure(BaseModel):
    number: int
    page: int
    clause_id: str
    """The Clause the caption sits under, or ``FRONT_MATTER`` if it precedes every Clause."""


class Reference(BaseModel):
    toc: list[TocEntry]
    figures: list[ReferenceFigure]
    informative_per_page: dict[int, int]
    body_words: int
    """Words in the text layer of every page except the contents."""

    @property
    def informative_total(self) -> int:
        return sum(self.informative_per_page.values())


def _norm(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text.replace("\xa0", " ")).strip()


def _is_contents_page(text: str) -> bool:
    return sum(1 for line in text.split("\n") if _LEADER.search(line)) >= 3


def _parse_contents(text: str) -> list[tuple[str, str, str]]:
    """(clause_id, title, printed page) for each numbered or Annex entry.

    Entries wrap: an ID may sit alone on a line, and a title may run over several
    lines until the dot leader and page number close it.
    """
    entries: list[tuple[str, str, str]] = []
    pending: list[str] = []
    for raw in text.split("\n"):
        line = _norm(raw)
        if not line:
            continue
        pending.append(line)
        leader = _LEADER.search(line)
        if not leader:
            continue
        joined = " ".join(pending)
        pending = []
        heading = _norm(_LEADER.sub("", joined))
        # Drop running header text that precedes the first entry.
        match = None
        for start in range(len(heading)):
            if start == 0 or heading[start - 1] == " ":
                match = _CONTENTS_ID.match(heading[start:])
                if match and match["rest"]:
                    break
                match = None
        if match:
            entries.append((match["id"], _norm(match["rest"]), leader["page"]))
    return entries


def _heading_pattern(entry: TocEntry) -> re.Pattern[str]:
    """A body line opening this Clause: its ID alone, or its ID and title's first word."""
    clause_id = re.escape(entry.clause_id)
    if entry.clause_id.startswith("Annex"):
        return re.compile(rf"^{clause_id}$")
    first_word = re.escape(entry.title.split()[0])
    return re.compile(rf"^{clause_id}(?:\s*$|\s+{first_word})")


def build_reference(page_texts: list[str], page_labels: list[str]) -> Reference:
    """Build the reference from each page's raw text and printed label (1-based order)."""
    pdf_page = {label: number for number, label in enumerate(page_labels, start=1) if label}
    contents_pages = {n for n, text in enumerate(page_texts, start=1) if _is_contents_page(text)}

    toc: list[TocEntry] = []
    for number in sorted(contents_pages):
        for clause_id, title, printed in _parse_contents(page_texts[number - 1]):
            if printed in pdf_page:
                toc.append(TocEntry(clause_id=clause_id, title=title, page=pdf_page[printed]))

    # Raw lines of body pages, in reading order, keyed by (page, line index).
    body = [
        (number, index, line.replace("\xa0", " ").strip())
        for number, text in enumerate(page_texts, start=1)
        if number not in contents_pages
        for index, line in enumerate(text.split("\n"))
    ]

    # Locate each contents entry's heading, in order, no earlier than its start page.
    starts: list[tuple[tuple[int, int], str]] = []
    cursor = (0, 0)
    for entry in toc:
        pattern = _heading_pattern(entry)
        for page, index, line in body:
            if (page, index) >= cursor and page >= entry.page and pattern.match(line):
                cursor = (page, index)
                starts.append((cursor, entry.clause_id))
                break

    figures: list[ReferenceFigure] = []
    informative: dict[int, int] = {}
    for page, index, line in body:
        caption = _CAPTION.match(line)
        if caption:
            before = [clause for position, clause in starts if position <= (page, index)]
            figures.append(
                ReferenceFigure(
                    number=int(caption["number"]),
                    page=page,
                    clause_id=before[-1] if before else FRONT_MATTER,
                )
            )
        if INFORMATIVE.match(line):
            informative[page] = informative.get(page, 0) + 1

    return Reference(
        toc=toc,
        figures=figures,
        informative_per_page=informative,
        body_words=sum(len(line.split()) for _, _, line in body),
    )


def load_reference(pdf: Path) -> Reference:
    import pymupdf

    with pymupdf.open(pdf) as document:
        texts = [str(page.get_text()) for page in document]
        labels = [page.get_label() for page in document]
    return build_reference(texts, labels)
