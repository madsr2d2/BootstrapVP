"""Which text of a Specification binds nothing, and signs that this was read wrongly.

Text wrongly marked Informative loses Requirements, and text wrongly left unmarked is mined as
if it bound. Neither fails anything later on, so Conversion reports the signs of both.
"""

from __future__ import annotations

import re
from collections import Counter

from bvp.conversion.clauses import parent_clause, plain
from bvp.conversion.records import ClauseRecord
from bvp.conversion.specification_profile import SpecificationProfile

_INFORMATIVE_ANNEX = re.compile(r"^\(informative\)", re.I)
_ANNEX_STATUS = re.compile(r"^\((?:normative|informative)\)", re.I)


def is_informative(clause_id: str, titles: dict[str, str], profile: SpecificationProfile) -> bool:
    """Whether the Clause is listed in ``informative_clauses`` or in an informative Annex.

    ``titles`` holds every Clause's title by its ID.
    """
    if profile.is_informative_clause(clause_id):
        return True
    top = clause_id
    while (parent := parent_clause(top)) is not None:
        top = parent
    return _INFORMATIVE_ANNEX.match(titles.get(top, "")) is not None


def informative_warnings(records: list[ClauseRecord], profile: SpecificationProfile) -> list[str]:
    """What a human should look at before relying on what is, and is not, marked Informative."""
    titles = {r.clause_id: r.title for r in reversed(records)}
    warnings = [
        f"{clause_id} is titled neither (normative) nor (informative), so it is read as binding"
        for clause_id, title in titles.items()
        if clause_id.startswith("Annex ") and not _ANNEX_STATUS.match(title)
    ]
    warnings.reverse()
    bare: Counter[str] = Counter()
    for record in records:
        if is_informative(record.clause_id, titles, profile):
            text = "\n".join(
                plain(b.markdown) for b in record.blocks if b.kind == "text" and not b.informative
            )
            if words := profile.binding_words(text):
                warnings.append(
                    f"{record.clause_id} is left out as Informative, but has binding words: "
                    + ", ".join(f"{word} ({n}x)" for word, n in words.most_common())
                )
        elif profile.informative_blocks.extent == "block":
            bare[record.clause_id] += sum(
                b.kind == "text" and profile.is_informative_label(plain(b.markdown))
                for b in record.blocks
            )
    if bare.total():
        warnings.append(
            f"{bare.total()} Informative labels stand apart from their text, so the text after them "
            f"is read as binding, in {', '.join(clause_id for clause_id, n in bare.items() if n)}"
        )
    return warnings
