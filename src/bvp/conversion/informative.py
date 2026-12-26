"""Which text of a Specification binds nothing, and signs that this was read wrongly.

Text wrongly marked Informative loses Requirements, and text wrongly left unmarked is mined as
if it bound. Neither fails anything later on, so Conversion reports the signs of both.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Literal

from bvp.conversion.clauses import parent_clause, plain
from bvp.conversion.records import ClauseRecord
from bvp.conversion.specification_profile import SpecificationProfile

Role = Literal["binds", "explains"]
"""What a Clause is to the Requirements: a source of them, or background."""

_SAYS_INFORMATIVE = re.compile(r"\(informative\)|\bnon-?\s?normative\b", re.I)
_ANNEX_STATUS = re.compile(r"\bnormative\b|\(informative\)", re.I)


def says_informative(title: str) -> bool:
    """Whether a title calls its Clause informative, as ISO does an Annex or OASIS a section."""
    return _SAYS_INFORMATIVE.search(title) is not None


def clause_role(clause_id: str, titles: dict[str, str], profile: SpecificationProfile) -> Role:
    """The role of a Clause: its own, else that of the nearest Clause above it that has one.

    The profile's lists say it, as a human approved them, else the title. ``titles`` holds every
    Clause's title by its ID.
    """
    above: str | None = clause_id
    while above is not None:
        if above in profile.binding_clauses:
            return "binds"
        if above in profile.informative_clauses or says_informative(titles.get(above, "")):
            return "explains"
        above = parent_clause(above)
    return "binds"


def informative_warnings(records: list[ClauseRecord], profile: SpecificationProfile) -> list[str]:
    """What a human should look at before relying on what is, and is not, marked Informative."""
    titles = {r.clause_id: r.title for r in reversed(records)}
    warnings = [
        f"{clause_id} is not said to be normative or informative, so it is read as binding"
        for clause_id, title in titles.items()
        if clause_id.startswith("Annex ")
        and not _ANNEX_STATUS.search(title)
        and clause_id not in (*profile.binding_clauses, *profile.informative_clauses)
    ]
    warnings.reverse()
    bare: Counter[str] = Counter()
    for record in records:
        if clause_role(record.clause_id, titles, profile) != "binds":
            text = "\n".join(
                plain(b.markdown) for b in record.blocks if b.kind == "text" and not b.informative
            )
            if words := profile.binding_words(text):
                warnings.append(
                    f"{record.clause_id} is left out as Informative, but has binding words: "
                    + ", ".join(f"{word} ({n}x)" for word, n in words.most_common())
                )
        elif profile.informative_blocks.extent == "block":
            texts = [plain(b.markdown) for b in record.blocks if not b.markdown.strip().isdigit()]
            bare[record.clause_id] += bool(texts) and profile.is_informative_label(texts[-1])
    if bare.total():
        warnings.append(
            f"{bare.total()} Informative labels stand apart from their text, so that text "
            f"may be read as binding, in {', '.join(clause_id for clause_id, n in bare.items() if n)}"
        )
    return warnings
