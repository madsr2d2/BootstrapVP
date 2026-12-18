"""A document's glossary, rendered as context for every Chunk.

Definitions and abbreviations are used across many Clauses, but their Clauses are read as
their own Chunks. This extracts glossary Clauses (and all their sub-clauses) from the
verified bundles into one Markdown context file. It is never Evidence: no Requirement can
cite it, and no Requirement is derived from it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from bvp.conversion.clauses import parent_clause
from bvp.mining.sources import source_digest

if TYPE_CHECKING:
    from bvp.conversion.specification_profile import SpecificationProfile
    from bvp.mining.bundles import ClauseBundle

DEFAULT_GLOSSARY_HEADINGS = (
    r"terms?\s+and\s+definitions?",
    r"terms?,?\s+definitions?(?:[,\s]+(?:and\s+)?(?:abbreviations?|symbols?|notation))?",
    r"terms?\s+and\s+abbreviations?",
    r"symbols?\s+and\s+abbreviated\s+terms?",
    r"symbols?,?\s*.*abbreviations?.*",
    r"abbreviations?(?:\s+and\s+symbols?)?",
    r"glossary",
    r"notation",
    r"terminology",
)
"""Common ISO/IEC/IEEE headings for terms, definitions and abbreviations."""

_GLOSSARY_HEADER = (
    "# Glossary (context only, never cite)\n\n"
    "Background for understanding this chunk. It is not evidence: do not cite it or derive "
    "Requirements from it."
)


@dataclass(frozen=True)
class Glossary:
    """The detected glossary, and the metadata needed to attach and fingerprint it."""

    clauses: tuple[str, ...]
    headings: tuple[str, ...]
    markdown: str
    fingerprint: str

    @property
    def available(self) -> bool:
        return bool(self.markdown)


def _matches(title: str, patterns: tuple[str, ...]) -> bool:
    title = re.sub(r"\s+", " ", title.strip())
    title = re.sub(r"\s*\(informative\)$", "", title, flags=re.I)
    return any(re.fullmatch(pattern, title, re.I) for pattern in patterns)


def _glossary_root(
    clause_id: str, titles: dict[str, str], patterns: tuple[str, ...]
) -> str | None:
    current: str | None = clause_id
    while current is not None:
        title = titles.get(current)
        if title is not None and _matches(title, patterns):
            return current
        current = parent_clause(current)
    return None


def build_glossary(bundles: dict[str, ClauseBundle], profile: SpecificationProfile) -> Glossary:
    """The glossary Markdown assembled from glossary Clauses in ``bundles``."""
    patterns = tuple(profile.glossary_headings) or DEFAULT_GLOSSARY_HEADINGS
    titles = {clause_id: bundle.clause.title for clause_id, bundle in bundles.items()}
    included: list[str] = []
    roots: list[str] = []
    for clause_id, bundle in bundles.items():
        if _glossary_root(clause_id, titles, patterns) is None:
            continue
        included.append(clause_id)
        if clause_id not in roots and _matches(bundle.clause.title, patterns):
            roots.append(clause_id)
    if not included:
        return Glossary((), (), "", "")
    sections = [_GLOSSARY_HEADER]
    for clause_id in included:
        clause = bundles[clause_id].clause
        heading = f"{clause.clause_id} {clause.title}".strip()
        sections.append(f"## {heading}")
        for block in clause.blocks:
            text = block.markdown.strip()
            if text:
                sections.append(text)
    markdown = "\n\n".join(sections) + "\n"
    return Glossary(
        clauses=tuple(included),
        headings=tuple(roots),
        markdown=markdown,
        fingerprint=source_digest("glossary", markdown),
    )


def uses_glossary(chunk_clause_ids: list[str], glossary: Glossary) -> bool:
    """Whether a Chunk should carry the glossary, skipping a Chunk that holds it already."""
    return glossary.available and not any(cid in glossary.clauses for cid in chunk_clause_ids)
