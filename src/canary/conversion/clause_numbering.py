"""Clause numbering, checked against the PDF: every Clause has a record, under its own ID.

A Requirement's ID is tied to its Clause's and permanent (ADR 0009), so a Clause ID must be
right before Mining reads it. Three things must agree: the records, the Clause headings
the PDF prints (``clause_headings``) and its contents list. A fault names the Clause whose
record is wrong or holds another's text; the Clause gate refuses it (``clause_gate``).
Unlike a Traceability miss, a fault cannot be explained away: Conversion must be repaired.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from itertools import pairwise

from pydantic import BaseModel

from canary.conversion.clause_headings import (
    PrintedHeading,
    is_bold,
    near_headings,
    printed_headings,
)
from canary.conversion.clauses import clause_record_at
from canary.conversion.contents import contents_clause_ids
from canary.conversion.records import FRONT_MATTER, ClauseRecord, centre_in
from canary.conversion.text_layer import TextLayer, masked, normalise

Number = tuple[int, ...]
"""A Clause ID in printed order: 0 then its numbers, or 1 then its Annex's letter as a number."""


class NumberingFault(BaseModel):
    clause_id: str
    """The Clause the gate refuses."""
    reason: str


def clause_number(clause_id: str) -> Number:
    """The Clause ID as numbers, which sort in the order the Specification prints."""
    first, *rest = clause_id.removeprefix("Annex ").split(".")
    top = (1, ord(first) - ord("A") + 1) if first.isalpha() else (0, int(first))
    return (*top, *map(int, rest))


def _label(number: Number) -> str:
    kind, first, *rest = number
    if kind == 0:
        return ".".join(map(str, (first, *rest)))
    letter = chr(ord("A") + first - 1)
    return ".".join([letter, *map(str, rest)]) if rest else f"Annex {letter}"


def _skipped(known: set[Number]) -> list[tuple[Number, Number]]:
    """(first, last) of each run of numbers missing before a known sibling, or before the
    sub-clause of one."""
    siblings: dict[Number, set[int]] = {}
    implied: dict[Number, set[int]] = {}
    for number in known:
        siblings.setdefault(number[:-1], set()).add(number[-1])
        for depth in range(2, len(number)):
            implied.setdefault(number[: depth - 1], set()).add(number[depth - 1])
    runs = []
    for parent in sorted(siblings.keys() | implied.keys()):
        present = siblings.get(parent, set())
        previous = 0
        for here in sorted(present):
            if here > previous + 1:
                runs.append(((*parent, previous + 1), (*parent, here - 1)))
            previous = here
        last = max(implied.get(parent, {0}))
        if last > previous:
            runs.append(((*parent, previous + 1), (*parent, last)))
    return runs


def _is_at(record: ClauseRecord, heading: PrintedHeading) -> bool:
    """Whether this is the record of this printed heading: its ID, opened where it is printed."""
    return record.clause_id == heading.clause_id and any(
        span.page == heading.page and centre_in(heading.bbox, span.bbox)
        for span in record.heading_provenance[:1]
    )


def _holder(records: list[ClauseRecord], heading: PrintedHeading) -> str:
    """The Clause whose record holds what is printed here: in a block, else by position."""
    for record in records:
        for block in record.blocks:
            for span in block.provenance:
                if span.page == heading.page and centre_in(heading.bbox, span.bbox):
                    return record.clause_id
    record = clause_record_at(records, heading.page, heading.bbox[1])
    return record.clause_id if record else FRONT_MATTER


def _last_before(clauses: list[ClauseRecord], number: Number) -> str:
    """The Clause numbered last before this one: the likeliest to hold its text."""
    earlier = [r.clause_id for r in clauses if clause_number(r.clause_id) < number]
    return max(earlier, key=clause_number, default=FRONT_MATTER)


def _fault(clause_id: str, reason: str) -> NumberingFault:
    return NumberingFault(clause_id=clause_id, reason=reason)


def _wrong_records(
    clauses: list[ClauseRecord], headings: list[PrintedHeading], listed: list[str], layer: TextLayer
) -> Iterator[NumberingFault]:
    """Records that the PDF's headings or contents list do not bear out.

    One that is no Clause has cut off the text of the Clause before it, so both are at fault.
    """
    parents = {clause_number(clause_id)[:-1] for clause_id in listed}
    previous = FRONT_MATTER
    for record in clauses:
        page, reason = record.page_start, None
        if not any(_is_at(record, heading) for heading in headings):
            reason = f"has a heading on p. {page} that is not printed as one"
        elif record.clause_id not in listed and clause_number(record.clause_id)[:-1] in parents:
            reason = "is not in the contents list, which lists the Clauses beside it"
        elif not is_bold(record.heading_provenance[:1], layer):
            yield _fault(
                record.clause_id,
                f"has a title that takes in text printed on p. {page} that is no heading",
            )
        if reason:
            yield _fault(record.clause_id, reason)
            yield _fault(
                previous, f"may lack text: what follows on p. {page} is in record {record.clause_id}"
            )
        previous = record.clause_id


def _wrong_order(clauses: list[ClauseRecord]) -> Iterator[NumberingFault]:
    ids = [r.clause_id for r in clauses]
    for previous, clause_id in pairwise(ids):
        if clause_number(clause_id) <= clause_number(previous):
            yield _fault(previous, f"is out of order: {clause_id} comes after it")
            yield _fault(clause_id, f"is out of order: it comes after {previous}")
    for clause_id, count in Counter(ids).items():
        if count > 1:
            yield _fault(clause_id, f"has {count} records")


def _missing(
    records: list[ClauseRecord], headings: list[PrintedHeading], listed: list[str], layer: TextLayer
) -> Iterator[NumberingFault]:
    """Clauses with no record, each told once, by the surest sign of it."""
    clauses = [r for r in records if r.clause_id != FRONT_MATTER]
    for heading in headings:
        if not any(_is_at(record, heading) for record in clauses):
            yield _fault(
                _holder(records, heading),
                f"holds the text of {heading.clause_id}, whose heading is printed on "
                f"p. {heading.page} but opens no record",
            )
    known = {r.clause_id for r in clauses} | {h.clause_id for h in headings}
    for clause_id in listed:
        if clause_id not in known:
            yield _fault(
                _last_before(clauses, clause_number(clause_id)),
                f"may hold the text of {clause_id}, which is in the contents list but has no record",
            )
            known.add(clause_id)
    numbers = {clause_number(clause_id) for clause_id in known}
    for near in near_headings(layer):
        number = clause_number(near.clause_id)
        before = number[:-1] if number[-1] == 1 else (*number[:-1], number[-1] - 1)
        if number not in numbers and before in numbers:
            yield _fault(
                _holder(records, near),
                f"may hold the text of {near.clause_id}, printed much like a heading on p. {near.page}",
            )
            numbers.add(number)
    for first, last in _skipped(numbers):
        run = _label(first) if first == last else f"{_label(first)} to {_label(last)}"
        yield _fault(
            _last_before(clauses, first), f"may hold the text of {run}, which the numbering skips"
        )


def _misplaced_text(records: list[ClauseRecord], layer: TextLayer) -> Iterator[NumberingFault]:
    """Text in the record of another Clause than the one it is printed under.

    Running headers and footers are in some record too, but are no Clause's text.
    """
    running = layer.running_lines()
    told = set()
    for record in records:
        for block in record.blocks:
            if not block.provenance or not normalise(block.markdown)[0]:
                continue
            span = block.provenance[0]
            inside = [o for o in layer.lines(span.page) if o.share_inside([span.bbox]) > 0.5]
            if inside and all(layer.in_margin(o) and masked(o.text) in running for o in inside):
                continue
            under = clause_record_at(records, span.page, span.bbox[1])
            printed_under = under.clause_id if under else FRONT_MATTER
            key = (record.clause_id, printed_under, span.page)
            if printed_under != record.clause_id and key not in told:
                told.add(key)
                yield _fault(record.clause_id, f"holds text printed on p. {span.page} under {printed_under}")
                yield _fault(
                    printed_under,
                    f"lacks text printed on p. {span.page} that is in record {record.clause_id}",
                )


def check_numbering(records: list[ClauseRecord], layer: TextLayer) -> list[NumberingFault]:
    """Every fault in the records' Clause numbering, in the order of the records.

    One charged to the front matter refuses no Clause: Mining never reads that text.
    """
    clauses = [r for r in records if r.clause_id != FRONT_MATTER]
    headings, listed = printed_headings(layer), contents_clause_ids(layer)
    found = [
        *_wrong_records(clauses, headings, listed, layer),
        *_wrong_order(clauses),
        *_missing(records, headings, listed, layer),
        *_misplaced_text(records, layer),
    ]
    place = {r.clause_id: i for i, r in reversed(list(enumerate(records)))}
    return sorted(found, key=lambda f: place.get(f.clause_id, -1))
