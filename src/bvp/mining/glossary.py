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
    r"glossary(?:\s+of\s+terms?)?",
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


_PIPE_SEP = re.compile(r"^\|[\s|:-]+\|$")


def _term_in_text(term: str, text: str) -> bool:
    cleaned = term.strip()
    if not cleaned:
        return False
    return bool(re.search(rf"(?<!\w){re.escape(cleaned)}s?(?!\w)", text, re.I))


def _filter_table_block(block: str, text: str) -> str:
    lines = [line for line in block.splitlines() if line.strip()]
    if not lines or not all(line.startswith("|") for line in lines):
        return block
    kept: list[str] = []
    for line in lines:
        if _PIPE_SEP.match(line):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells and _term_in_text(cells[0], text):
            kept.append(line)
    if not kept:
        return ""
    cols = len(kept[0].strip("|").split("|"))
    sep = "| " + " | ".join(["---"] * cols) + " |"
    return "\n".join([kept[0], sep, *kept[1:]])


def glossary_for_text(glossary: Glossary, text: str) -> str:
    """Only the glossary entries and abbreviation rows whose terms appear in ``text``."""
    if not glossary.available:
        return ""
    roots_with_children = {
        h for h in glossary.headings if any(c.startswith(f"{h}.") for c in glossary.clauses)
    }
    raw_sections = re.split(r"\n(?=## )", glossary.markdown.strip())
    kept_sections: list[str] = []
    for section in raw_sections[1:]:
        blocks = [b.strip() for b in section.split("\n\n") if b.strip()]
        if not blocks:
            continue
        heading_line = blocks[0].removeprefix("## ").strip()
        clause_id, _, title = heading_line.partition(" ")
        body_blocks = blocks[1:]
        has_tables = any(
            all(line.strip().startswith("|") for line in b.splitlines() if line.strip())
            for b in body_blocks
        )
        if has_tables:
            filtered_tables = [
                fb for b in body_blocks
                if all(line.strip().startswith("|") for line in b.splitlines() if line.strip())
                and (fb := _filter_table_block(b, text))
            ]
            if filtered_tables:
                kept_sections.append("\n\n".join([blocks[0], *filtered_tables]))
            continue
        if clause_id in roots_with_children:
            continue
        aliases = [title] if title else []
        # ISO term entries often place a short abbreviation (e.g. "CBFF", "DF") on the first line.
        if body_blocks and len(body_blocks[0]) <= 20 and "\n" not in body_blocks[0] and len(body_blocks[0].split()) <= 2:
            aliases.append(body_blocks[0])
        if any(_term_in_text(alias, text) for alias in aliases) or not aliases:
            kept_sections.append(section.strip())
    if not kept_sections:
        return ""
    return "\n\n".join([_GLOSSARY_HEADER, *kept_sections]) + "\n"
