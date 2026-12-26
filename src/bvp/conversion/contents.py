"""The contents list a Specification prints: which Clauses it says it has."""

from __future__ import annotations

import re

from bvp.conversion.clauses import as_clause_id
from bvp.conversion.text_layer import LEADER, TextLayer, masked

_CONTENTS_ID = re.compile(r"^(?P<id>(?!0\d)\d+(?:\.\d+)*|(?:Annex|Appendix) [A-Z])\.?(?:\s+(?P<rest>.*))?$")


def _norm(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text.replace("\xa0", " ")).strip()


def contents_entries(text: str) -> list[tuple[str, str, str]]:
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
        leader = LEADER.search(line)
        if not leader:
            continue
        joined = " ".join(pending)
        pending = []
        heading = _norm(LEADER.sub("", joined))
        # Drop running header text that precedes the first entry.
        match = None
        for start in range(len(heading)):
            if start == 0 or heading[start - 1] == " ":
                match = _CONTENTS_ID.match(heading[start:])
                if match and match["rest"]:
                    break
                match = None
        if match:
            entries.append((as_clause_id(match["id"]), _norm(match["rest"]), leader["page"]))
    return entries


def contents_pages(layer: TextLayer) -> list[str]:
    """The text of each page of the contents list, without its running headers and footers."""
    running = layer.running_lines()
    return [
        "\n".join(
            o.text for o in layer.lines(page) if not (layer.in_margin(o) and masked(o.text) in running)
        )
        for page in sorted(layer.pages)
        if layer.is_contents_page(page)
    ]


def contents_clause_ids(layer: TextLayer) -> list[str]:
    """The Clause ID of each numbered or Annex entry, in the order listed."""
    return [
        clause_id
        for text in contents_pages(layer)
        for clause_id, _, _ in contents_entries(text)
    ]
