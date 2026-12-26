"""Find the Clauses, Tables and Figures a text refers to, as ISO prints references.

ISO names Tables, Figures and Annexes (``Table 4``, ``Figures 20 and 21``, ``Annex A``)
but mostly cites a Clause by its bare ID (``see 6.6.21``). Whether the item exists is not
decided here: a bare ``3.5`` may as well be a value.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Literal

from bvp.conversion.clauses import plain

ReferenceKind = Literal["clause", "table", "figure"]

# No leading zeros, so an ICS code (43.040.15) is no Clause ID.
_PART = r"(?:0|[1-9]\d*)"
_DOTTED = rf"(?:[A-Z]|{_PART})(?:\.{_PART})+"
_ID = rf"(?:{_DOTTED}|{_PART}|[A-Z]\b)"
_WORD = r"(?:Table|Figure|(?:[Ss]ub-?)?[Cc]lause|Annex|Appendix)"
_TO = r"(?: to |[–-])"
_SEPARATOR = rf"(?:, (?:and |or )?| (?:and|or) |{_TO})"
# With its whole number, but not the full stop ending a sentence.
_DOCUMENT = r"(?:ISO|IEC|IEEE|CiA)(?:[/ ](?:[A-Z]+|Std))* \d+(?:[.:-]\d+)*"
_REFERENCE = re.compile(
    # Consumed first, so that their numbers are not read as Clauses.
    rf"\b(?:(?:Formulas?|Equations?) \(?{_ID}|{_DOCUMENT})"
    rf"|\b(?P<plural>{_WORD}e?s) (?P<listed>{_ID}(?:{_SEPARATOR}{_ID})*)"
    rf"|\b(?P<word>{_WORD}) (?P<first>{_ID})(?:{_TO}(?:(?P=word) )?(?P<last>{_ID}))?"
    rf"|(?<![\w.,:-])(?P<bare>{_DOTTED})(?:{_TO}(?P<bare_last>{_DOTTED}))?(?!\w|\.\d)"
)
_INTRODUCED = re.compile(r"\b(?:see|in) $", re.I)
# Between two references of one list: "6.5.1, 6.5.2, and in 6.5.3".
_LISTED = re.compile(r"/|,? (?:(?:and|or) )?(?:in )?")
_DOCUMENT_BEFORE = re.compile(rf"(?P<document>{_DOCUMENT}),? $")
_DOCUMENT_AFTER = re.compile(rf" (?:of|in) (?P<document>{_DOCUMENT})")


def clause_label(clause_id: str) -> str:
    return clause_id if clause_id.startswith("Annex") else f"Clause {clause_id}"


@dataclass(frozen=True)
class Reference:
    kind: ReferenceKind
    id: str
    """``6.6.21``, ``Annex A``, or a Table's or Figure's number."""
    document: str | None = None
    """The other document it points into; None for this Specification."""
    certain: bool = True
    """False for a bare number that may be a value: a reference only if such a Clause exists."""

    @property
    def label(self) -> str:
        if self.kind == "clause":
            return clause_label(self.id)
        return f"{self.kind.capitalize()} {self.id}"


def find_references(markdown: str) -> list[Reference]:
    """Each item ``markdown`` refers to, once, in the order first mentioned."""
    text = plain(markdown)
    found: dict[Reference, Reference] = {}
    for start, end, items in _lists(text):
        match = _DOCUMENT_BEFORE.search(text, 0, start) or _DOCUMENT_AFTER.match(text, end)
        document = match["document"] if match else None
        certain = any(item.certain for item in items)
        for item in items:
            item = replace(item, document=document, certain=certain)
            key = replace(item, certain=True)
            if certain or key not in found:
                found[key] = item
    return list(found.values())


def _lists(text: str) -> list[tuple[int, int, list[Reference]]]:
    """The references in ``text`` with their place, those of one kind listed together as one:
    what introduces a list, or the document it points into, holds for all of it."""
    lists: list[tuple[int, int, list[Reference]]] = []
    for match in _REFERENCE.finditer(text):
        if not (items := _items(match, text)):
            continue
        if lists:
            start, end, listed = lists[-1]
            if listed[0].kind == items[0].kind and _LISTED.fullmatch(text, end, match.start()):
                lists[-1] = (start, match.end(), listed + items)
                continue
        lists.append((match.start(), match.end(), items))
    return lists


def _items(match: re.Match[str], text: str) -> list[Reference]:
    """The items one match names: several for a list or a range."""
    if match["bare"]:
        introduced = _INTRODUCED.search(text, 0, match.start()) is not None
        return [
            # Three parts are no decimal value.
            Reference("clause", item, certain=introduced or item.count(".") > 1)
            for item in _range(match["bare"], match["bare_last"])
        ]
    if match["plural"]:
        ids: list[str] = []
        for separator, item in re.findall(rf"({_SEPARATOR})?({_ID})", match["listed"]):
            ids += _range(ids[-1], item)[1:] if re.fullmatch(_TO, separator) else [item]
        return [_named(match["plural"], item) for item in ids]
    if match["word"]:
        return [_named(match["word"], item) for item in _range(match["first"], match["last"])]
    return []


def _named(word: str, item: str) -> Reference:
    if word.startswith("Table"):
        return Reference("table", item)
    if word.startswith("Figure"):
        return Reference("figure", item)
    return Reference("clause", f"Annex {item}" if item.isalpha() else item)


def _range(first: str, last: str | None) -> list[str]:
    """Every ID from ``first`` to ``last`` where they differ in their last number only."""
    if last is None:
        return [first]
    start, end = first.rpartition("."), last.rpartition(".")
    if start[0] == end[0] and start[2].isdigit() and end[2].isdigit():
        between = range(int(start[2]) + 1, int(end[2]))
        return [first, *(f"{start[0]}{start[1]}{n}" for n in between), last]
    return [first, last]
