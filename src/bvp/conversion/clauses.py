"""Turn a parser-neutral element stream into clause records.

Numbered and Annex headings open Clauses. What marks an Informative block and what names a
Figure is the Specification's own house style, read from its Specification profile. Parser adapters only have to emit elements in reading order.
"""

from __future__ import annotations

import re

from bvp.conversion.records import FRONT_MATTER, Block, ClauseRecord, Element, FigureEntry
from bvp.conversion.specification_profile import SpecificationProfile

_HEADING = re.compile(
    r"^(?P<id>(?!0\d)\d+(?:\.\d+)*|Annex [A-Z]|Appendix [A-Z](?!\s+[–—-])|[A-Z](?:\.\d+)+)\.?\s+(?P<title>\S.*)$"
)
_ANNEX_STATUS = re.compile(r"^\((?:normative|informative|non-?normative)\)$", re.I)
_BARE_ANNEX = re.compile(r"^(?:Annex|Appendix) [A-Z]$")
# A text line made only of bold runs, e.g. "**6.4.1** **Overview**".
_WHOLLY_BOLD = re.compile(r"^(?:\*\*[^*\n]+\*\*\s*)+$")
# Bold runs opening a paragraph, then the paragraph's own text: "**6.6.8 SOF** SOF shall ..."
_RUN_IN = re.compile(r"^(?P<lead>(?:\*\*[^*\n]+\*\*[ \t]*)+)(?P<rest>\S.*)$", re.S)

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


def as_clause_id(printed: str) -> str:
    """The Clause ID a printed one stands for: an Appendix is an Annex by another name."""
    return printed.replace("Appendix ", "Annex ")


def clause_heading(element: Element) -> tuple[str, str] | None:
    """(Clause ID, title) if this element opens a Clause."""
    if element.clause_id:
        return element.clause_id, plain(element.text)[len(element.clause_id) :].strip()
    if not _is_heading_like(element):
        return None
    text = plain(element.text)
    if _BARE_ANNEX.match(text):
        return as_clause_id(text), ""
    match = _HEADING.match(text)
    return (as_clause_id(match["id"]), match["title"]) if match else None


def parent_clause(clause_id: str) -> str | None:
    """The Clause this one is a direct sub-clause of: ``Annex A`` for ``A.1``; None at the top."""
    head, _, _ = clause_id.rpartition(".")
    return f"Annex {head}" if head.isalpha() else head or None


def _caption(element: Element, profile: SpecificationProfile) -> str | None:
    """The normalised caption if this element is a Figure caption of its own."""
    return _caption_in(element, profile) if element.kind in ("text", "heading") else None


def _caption_in(element: Element, profile: SpecificationProfile) -> str | None:
    caption = plain(element.text)
    return caption if profile.figure_number(caption) is not None else None


def _figure(
    picture: Element | None, caption: str | None, page: int, profile: SpecificationProfile
) -> FigureEntry:
    return FigureEntry(
        number=profile.figure_number(caption or ""),
        caption=caption or "",
        page=page,
        crop_path=picture.crop_path if picture else None,
        bbox=picture.provenance[0].bbox if picture and picture.provenance else None,
        provenance=picture.provenance if picture else [],
    )


def _with_figures(
    elements: list[Element], profile: SpecificationProfile
) -> list[Element | FigureEntry]:
    """Pair each picture with a caption next to it, on the same page.

    A picture claims the caption right after it (ISO prints captions below); a
    caption left unclaimed claims an uncaptioned picture right after it. A caption
    with no picture beside it still names a Figure, with no crop, unless a picture
    elsewhere has that caption's number: then it is prose that names the Figure.
    """
    items: list[Element | FigureEntry] = []
    alone: dict[int, Element] = {}  # place in items of a caption with no picture -> the caption
    used: set[int] = set()

    def next_caption(index: int, page: int) -> str | None:
        if index < len(elements) and elements[index].page == page:
            return _caption(elements[index], profile)
        return None

    def next_picture(index: int, page: int) -> Element | None:
        if index < len(elements):
            neighbour = elements[index]
            if neighbour.kind == "picture" and neighbour.page == page and not _caption_in(neighbour, profile):
                return neighbour
        return None

    for index, element in enumerate(elements):
        if index in used:
            continue
        if element.kind == "picture":
            caption = _caption_in(element, profile)
            if caption is None and (caption := next_caption(index + 1, element.page)):
                used.add(index + 1)
            items.append(_figure(element, caption, element.page, profile))
        elif caption := _caption(element, profile):
            picture = next_picture(index + 1, element.page)
            if picture is None:
                alone[len(items)] = element
                items.append(_figure(None, caption, element.page, profile))
            else:
                used.add(index + 1)
                items.append(_figure(picture, caption, element.page, profile))
        else:
            items.append(element)
    pictured = {f.number for f in items if isinstance(f, FigureEntry) and f.provenance}
    for place, element in alone.items():
        if profile.figure_number(plain(element.text)) in pictured:
            items[place] = element
    return items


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
        provenance=element.provenance,
        cells=element.cells,
        grid=element.grid,
        caption=element.caption,
        caption_provenance=element.caption_provenance,
        source=element.source,
        replaced=element.replaced,
        agreed=element.agreed,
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


def with_informative_marks(
    records: list[ClauseRecord], profile: SpecificationProfile
) -> list[ClauseRecord]:
    """The records with each block marked informative or not, as its Specification labels it.

    Where only the words of the Normative vocabulary bind, a labelled block that uses one is not
    marked: RFC 9110 grants a MAY in a Note. ISO allows no requirement in a NOTE.
    """
    runs_on = profile.informative_blocks.extent == "until next binding label"

    def marked(blocks: list[Block]) -> list[Block]:
        out, running = [], False
        after_label = False  # a label on a line of its own marks the paragraph below it
        for block in blocks:
            opening = plain(block.markdown) if block.kind == "text" else ""
            labelled = profile.opens_informative(opening)
            if runs_on:
                running = labelled or (running and not profile.opens_binding(opening))
            else:
                binds = not profile.normative_vocabulary.declarative and profile.binding_words(opening)
                running = (labelled or after_label) and not binds
                if not opening.isdigit():  # a printed line number may stand between
                    after_label = profile.is_informative_label(opening)
            out.append(block.model_copy(update={"informative": running}))
        return out

    return [r.model_copy(update={"blocks": marked(r.blocks)}) for r in records]


def build_clause_records(
    elements: list[Element], profile: SpecificationProfile
) -> list[ClauseRecord]:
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

    # An Annex heading may arrive split: "Annex A", "(normative)", then its title. ISO prints
    # the second in plain type, so it need not look like a heading. Where the title comes first,
    # only its status or the rest of an open bracket still belongs to it.
    annex_title_open = titled = False
    for item in _with_figures(_split_run_in_headings(elements), profile):
        if isinstance(item, FigureEntry):
            annex_title_open = False
            current(item.page).figures.append(item)
            continue

        heading = clause_heading(item)
        if heading:
            clause_id, title = heading
            annex_title_open, titled = clause_id.startswith("Annex"), bool(title)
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
        text = plain(item.text)
        in_title = annex_title_open and item.kind in ("text", "heading")
        rest = _is_heading_like(item) and (not titled or "(" in records[-1].title.rpartition(")")[2])
        if in_title and (rest or _ANNEX_STATUS.match(text)):
            records[-1].title = f"{records[-1].title} {text}".strip()
            records[-1].heading_provenance = records[-1].heading_provenance + item.provenance
            continue
        if not text.isdigit():  # a printed line number may stand between
            annex_title_open = False
        if not item.text.strip():
            continue
        current(item.page).blocks.append(_block(item))
    return with_informative_marks(records, profile)
