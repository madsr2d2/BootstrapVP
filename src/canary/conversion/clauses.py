"""Turn a parser-neutral element stream into clause records.

This is where Conversion knows ISO conventions (``canary.mining`` knows how ISO prints
references): numbered and Annex headings open
Clauses, ``NOTE``/``EXAMPLE`` blocks are informative, and ``Figure N —`` captions name
Figures. Parser adapters only have to emit elements in reading order.
"""

from __future__ import annotations

import re

from canary.conversion.records import FRONT_MATTER, Block, ClauseRecord, Element, FigureEntry

_HEADING = re.compile(
    r"^(?P<id>\d+(?:\.\d+)*|Annex [A-Z]|[A-Z](?:\.\d+)+)\s+(?P<title>\S.*)$"
)
_BARE_ANNEX = re.compile(r"^Annex [A-Z]$")
# A text line made only of bold runs, e.g. "**6.4.1** **Overview**".
_WHOLLY_BOLD = re.compile(r"^(?:\*\*[^*\n]+\*\*\s*)+$")
# Bold runs opening a paragraph, then the paragraph's own text: "**6.6.8 SOF** SOF shall ..."
_RUN_IN = re.compile(r"^(?P<lead>(?:\*\*[^*\n]+\*\*[ \t]*)+)(?P<rest>\S.*)$", re.S)
# A NOTE or EXAMPLE opening a block, optionally numbered: an Informative block.
INFORMATIVE = re.compile(r"^(?:NOTE|EXAMPLE)(?:\s+\d+)?(?:\s|$)")
FIGURE_CAPTION = re.compile(r"^Figure (?P<number>\d+) ?[—–-] ")


_EMPTY_ANCHOR = re.compile(r"<(?P<tag>a|span)\b[^>]*>\s*</(?P=tag)>")


def _without_anchors(markdown: str) -> str:
    """Drop empty HTML anchors such as marker's ``<span id="page-3-1"></span>``."""
    return _EMPTY_ANCHOR.sub("", markdown)


def plain(markdown: str) -> str:
    """Strip heading marks, anchors and emphasis; normalise spaces (incl. no-break)."""
    text = re.sub(r"^#+\s*", "", _without_anchors(markdown).strip())
    text = text.replace("**", "").replace("__", "")
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _is_heading_like(element: Element) -> bool:
    return element.kind == "heading" or (
        element.kind == "text"
        and bool(_WHOLLY_BOLD.match(_without_anchors(element.text).strip()))
    )


def clause_heading(element: Element) -> tuple[str, str] | None:
    """(Clause ID, title) if this element opens a Clause."""
    if element.clause_id:
        return element.clause_id, plain(element.text)[len(element.clause_id) :].strip()
    if not _is_heading_like(element):
        return None
    text = plain(element.text)
    if _BARE_ANNEX.match(text):
        return text, ""
    match = _HEADING.match(text)
    return (match["id"], match["title"]) if match else None


def parent_clause(clause_id: str) -> str | None:
    """The Clause this one is a direct sub-clause of: ``Annex A`` for ``A.1``; None at the top."""
    head, _, _ = clause_id.rpartition(".")
    return f"Annex {head}" if head.isalpha() else head or None


def _caption(element: Element) -> str | None:
    """The normalised caption if this element is a ``Figure N —`` caption."""
    if element.kind in ("text", "heading"):
        caption = plain(element.text)
        if FIGURE_CAPTION.match(caption):
            return caption
    return None


def _figure(picture: Element | None, caption: str | None, page: int) -> FigureEntry:
    match = FIGURE_CAPTION.match(caption or "")
    return FigureEntry(
        number=int(match["number"]) if match else None,
        caption=caption or "",
        page=page,
        crop_path=picture.crop_path if picture else None,
        bbox=picture.provenance[0].bbox if picture and picture.provenance else None,
        provenance=picture.provenance if picture else [],
    )


def _with_figures(elements: list[Element]) -> list[Element | FigureEntry]:
    """Pair each picture with a caption next to it, on the same page.

    A picture claims the caption right after it (ISO prints captions below); a
    caption left unclaimed claims an uncaptioned picture right after it. A caption
    with no picture beside it still names a Figure, with no crop.
    """
    items: list[Element | FigureEntry] = []
    used: set[int] = set()

    def next_caption(index: int, page: int) -> str | None:
        if index < len(elements) and elements[index].page == page:
            return _caption(elements[index])
        return None

    def next_picture(index: int, page: int) -> Element | None:
        if index < len(elements):
            neighbour = elements[index]
            if neighbour.kind == "picture" and neighbour.page == page and not _caption_of(neighbour):
                return neighbour
        return None

    for index, element in enumerate(elements):
        if index in used:
            continue
        if element.kind == "picture":
            caption = _caption_of(element)
            if caption is None and (caption := next_caption(index + 1, element.page)):
                used.add(index + 1)
            items.append(_figure(element, caption, element.page))
        elif caption := _caption(element):
            picture = next_picture(index + 1, element.page)
            if picture is None:
                items.append(_figure(None, caption, element.page))
            else:
                used.add(index + 1)
                items.append(_figure(picture, caption, element.page))
        else:
            items.append(element)
    return items


def _caption_of(picture: Element) -> str | None:
    caption = plain(picture.text)
    return caption if FIGURE_CAPTION.match(caption) else None


def _split_run_in_headings(elements: list[Element]) -> list[Element]:
    """Split a paragraph that opens with a bold numbered heading into heading + body."""
    split: list[Element] = []
    for element in elements:
        match = _RUN_IN.match(_without_anchors(element.text).strip()) if element.kind == "text" else None
        if match and _HEADING.match(plain(match["lead"])):
            split.append(element.model_copy(update={"kind": "heading", "text": match["lead"]}))
            split.append(element.model_copy(update={"text": match["rest"].strip()}))
        else:
            split.append(element)
    return split


def _block(element: Element) -> Block:
    kind = element.kind if element.kind in ("table", "formula") else "text"
    return Block(
        kind=kind,
        markdown=element.text,
        page=element.page,
        informative=kind == "text" and bool(INFORMATIVE.match(plain(element.text))),
        provenance=element.provenance,
        cells=element.cells,
        grid=element.grid,
        caption=element.caption,
        caption_provenance=element.caption_provenance,
        source=element.source,
        replaced=element.replaced,
        machine_transcribed=kind == "formula" and element.source == "parser",
    )


def clause_record_at(records: list[ClauseRecord], page: int, top: float) -> ClauseRecord | None:
    """The record whose Clause's span (its heading to the next heading) holds this position.

    None before the first heading.
    """
    before = [
        (span.page, span.bbox[1], record)
        for record in records
        for span in record.heading_provenance[:1]
        if (span.page, span.bbox[1]) <= (page, top + 1)
    ]
    return max(before, key=lambda h: h[:2])[2] if before else None


def build_clause_records(elements: list[Element]) -> list[ClauseRecord]:
    """Split elements into one record per Clause, in reading order.

    Content before the first Clause heading goes into a ``FRONT_MATTER`` record.
    """
    records: list[ClauseRecord] = []

    def current(page: int) -> ClauseRecord:
        if not records:
            records.append(
                ClauseRecord(
                    clause_id=FRONT_MATTER, title="Front matter", page_start=page, page_end=page
                )
            )
        record = records[-1]
        record.page_end = max(record.page_end, page)
        return record

    # An Annex heading may arrive split: "Annex A", "(normative)", then its title.
    annex_title_open = False
    for item in _with_figures(_split_run_in_headings(elements)):
        if isinstance(item, FigureEntry):
            annex_title_open = False
            current(item.page).figures.append(item)
            continue

        heading = clause_heading(item)
        if heading:
            clause_id, title = heading
            annex_title_open = clause_id.startswith("Annex") and not title
            if not records or records[-1].clause_id != clause_id:
                records.append(
                    ClauseRecord(
                        clause_id=clause_id,
                        title=title,
                        page_start=item.page,
                        page_end=item.page,
                        heading_provenance=item.provenance,
                    )
                )
            continue
        if annex_title_open and _is_heading_like(item):
            records[-1].title = f"{records[-1].title} {plain(item.text)}".strip()
            records[-1].heading_provenance = records[-1].heading_provenance + item.provenance
            continue
        annex_title_open = False
        if not item.text.strip():
            continue
        current(item.page).blocks.append(_block(item))
    return records
