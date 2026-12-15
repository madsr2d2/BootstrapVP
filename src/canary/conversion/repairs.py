"""Mechanical repairs of Traceability misses, taken from the PDF's text layer (ADR 0006).

Each repair has one exact condition and puts back only what the PDF prints; a miss that
does not meet it stays a miss. What was repaired is recorded on its block or Figure entry.
Only ``canary-convert`` repairs: Conversion scoring judges the parser's own output.
"""

from __future__ import annotations

import re
from collections import Counter

from canary.conversion.clauses import clause_record_at, plain, with_informative_marks
from canary.conversion.records import Block, ClauseRecord, FigureEntry, Repair, Span
from canary.conversion.specification_profile import SpecificationProfile, figure_order
from canary.conversion.text_layer import TextLayer, masked, normalise, without_scripts
from canary.conversion.traceability import PrintedCaption

_LIST_MARKER = re.compile(r"^- ")


def _flat(text: str, profile: SpecificationProfile) -> str:
    return normalise(without_scripts(text), markdown=True, list_glyphs=profile.list_glyphs)[0]


def _repaired(block: Block, markdown: str, repair: Repair) -> Block:
    return block.model_copy(
        update={
            "markdown": markdown,
            "repairs": [*block.repairs, repair],
        }
    )


def _without_invented_marker(
    block: Block, layer: TextLayer, profile: SpecificationProfile
) -> Block:
    """``block`` without its list marker, where the PDF prints its text but no marker."""
    if block.kind != "text" or not _LIST_MARKER.match(block.markdown) or not block.provenance:
        return block
    text = _LIST_MARKER.sub("", block.markdown, count=1)
    wanted = normalise(text, markdown=True, list_glyphs=profile.list_glyphs)[0]

    def printed(spans: list[Span]) -> str:
        return normalise(layer.text_in_spans(spans), list_glyphs=profile.list_glyphs)[0]

    if not wanted or wanted not in printed(block.provenance):
        return block
    # Looked for up to the page's edge, as a glyph may stand just outside the box.
    first, *rest = block.provenance
    widened = first.model_copy(update={"bbox": (0.0, *first.bbox[1:])})
    if "-" + wanted in printed([widened, *rest]):
        return block
    return _repaired(block, text, "list marker removed")


def _as_paragraph(printed: str, profile: SpecificationProfile) -> str:
    """Printed rows as one Markdown paragraph, opening with ``- `` where a glyph opens them."""
    rows = [" ".join(row.split()) for row in printed.replace("\N{SOFT HYPHEN}", "").splitlines()]
    joined = re.sub(r"(?<=\w)- (?=\w)", "-", " ".join(row for row in rows if row))
    return profile.list_marker.sub("- ", joined)


def _merged(
    outer: Block, inner: Block, layer: TextLayer, profile: SpecificationProfile
) -> Block | None:
    """The paragraph that ``outer`` has the height of but ``inner`` holds some lines of.

    Only where ``outer`` is not what its box prints, and the two together hold exactly
    the characters printed in their joint box. The result is then what is printed there.
    """
    if {outer.kind, inner.kind} != {"text"}:
        return None
    if len(outer.provenance) != 1 or len(inner.provenance) != 1:
        return None
    [around], [within] = outer.provenance, inner.provenance
    a, b = around.bbox, within.bbox
    if around.page != within.page or not (a[1] <= b[1] and b[3] <= a[3] and a[0] <= b[2] and b[0] <= a[2]):
        return None
    union = (min(a[0], b[0]), a[1], max(a[2], b[2]), a[3])
    printed = layer.text_in(around.page, union)
    found = _flat(printed, profile)
    whole, part = _flat(outer.markdown, profile), _flat(inner.markdown, profile)
    if whole in found:
        return None
    if Counter(whole + part) != Counter(found):
        return None
    merged = _repaired(outer, _as_paragraph(printed, profile), "interleaved lines rejoined")
    return merged.model_copy(update={"provenance": [Span(page=around.page, bbox=union)]})


def _rejoined(
    blocks: list[Block], layer: TextLayer, profile: SpecificationProfile
) -> list[Block]:
    """``blocks`` with each paragraph the parser split over two overlapping neighbours whole."""
    out: list[Block] = []
    for block in blocks:
        whole = None
        if out:
            whole = _merged(out[-1], block, layer, profile) or _merged(
                block, out[-1], layer, profile
            )
        if whole:
            out[-1] = whole
        else:
            out.append(block)
    return out


def _with_dropped_captions(
    records: list[ClauseRecord], captions: list[PrintedCaption]
) -> list[ClauseRecord]:
    """``records`` with an entry for every printed Figure caption the parser dropped.

    It goes to the Clause whose span holds the caption, in Figure order, with no crop:
    that comes from the Verified Figure.
    """
    out = [r.model_copy(update={"figures": list(r.figures)}) for r in records]
    named = {f.number for r in out for f in r.figures}
    for printed in captions:
        record = clause_record_at(out, printed.page, printed.bbox[1])
        if printed.number in named or record is None:
            continue
        entry = FigureEntry(
            number=printed.number,
            caption=printed.caption,
            page=printed.page,
            repairs=["caption restored"],
        )
        later = (
            i
            for i, f in enumerate(record.figures)
            if f.number is not None and figure_order(f.number) > figure_order(printed.number)
        )
        record.figures.insert(next(later, len(record.figures)), entry)
    return out


def without_running_lines(
    records: list[ClauseRecord],
    layer: TextLayer,
    profile: SpecificationProfile | None = None,
) -> tuple[list[ClauseRecord], Counter[str]]:
    """The records without the running headers and footers the parser took for text, and how
    often each was left out, digits masked.

    They are no Clause's text, whatever the Specification prints there: what tells them is the
    PDF, not a list of words. Lines opening a binding or informative label of the profile are
    kept even when they happen to fall in the page margin band.
    """
    running = layer.running_lines()
    left_out: Counter[str] = Counter()

    def is_running(block: Block) -> bool:
        if block.kind != "text" or not block.provenance:
            return False
        if profile is not None:
            text = plain(block.markdown)
            if profile.opens_binding(text) or profile.opens_informative(text):
                return False
        return all(layer.holds_only(running, span) for span in block.provenance)

    own = []
    for record in records:
        left_out.update(masked(b.markdown.strip()) for b in record.blocks if is_running(b))
        blocks = [b for b in record.blocks if not is_running(b)]
        own.append(record.model_copy(update={"blocks": blocks}))
    return own, left_out


def repair_misses(
    records: list[ClauseRecord],
    layer: TextLayer,
    captions: list[PrintedCaption],
    profile: SpecificationProfile,
) -> list[ClauseRecord]:
    """The records with every miss that can be repaired mechanically put right."""

    def repaired(blocks: list[Block]) -> list[Block]:
        unmarked = [_without_invented_marker(b, layer, profile) for b in blocks]
        return _rejoined(unmarked, layer, profile)

    # A repaired block may open with a label it did not open with before.
    return with_informative_marks(
        [
            r.model_copy(update={"blocks": repaired(r.blocks)})
            for r in _with_dropped_captions(records, captions)
        ],
        profile,
    )


def repair_counts(records: list[ClauseRecord]) -> Counter[str]:
    """How often each repair was made."""
    return Counter(
        repair for r in records for item in (*r.blocks, *r.figures) for repair in item.repairs
    )
