"""Write Clause bundles and Chunks: JSON for programs, and the Markdown a model reads."""

from __future__ import annotations

import re
from pathlib import Path

from bvp.conversion.export import record_stem
from bvp.mining.bundles import BundleClause, BundleFigure, ClauseBundle
from bvp.conversion.specification_profile import NormativeVocabulary
from bvp.mining.chunks import Chunk
from bvp.mining.glossary import Glossary, glossary_for_text
from bvp.mining.references import clause_label

_INFORMATIVE = "**[Informative: context, never mined]**"


def render_bundle(bundle: ClauseBundle) -> str:
    """The bundle as Markdown: the Clause to mine, then its context, then what is missing."""
    parts = [f"# Mine {_heading(bundle.clause)}", *_body(bundle.clause)]
    if bundle.clauses or bundle.tables or bundle.figures:
        parts.append("# Context: what the Clause refers to, never mined")
    for clause in bundle.clauses:
        parts += [f"## {_heading(clause)}", *_body(clause)]
    for table in bundle.tables:
        parts += [f"## {table.key} (Clause {table.clause_id}, p. {table.page})", table.markdown]
    for figure in bundle.figures:
        parts += [f"## Figure {figure.number} (p. {figure.page})", _link(figure)]
    if bundle.omitted:
        parts.append("# Omitted: not in this bundle")
        parts.append("\n".join(f"- {o.reference}: {o.reason}" for o in bundle.omitted))
    return "\n\n".join(parts) + "\n"


def _heading(clause: BundleClause) -> str:
    pages = (
        f"p. {clause.page_start}"
        if clause.page_start == clause.page_end
        else f"pp. {clause.page_start} to {clause.page_end}"
    )
    return f"{clause_label(clause.clause_id)} {clause.title}".strip() + f" ({pages})"


def _body(clause: BundleClause) -> list[str]:
    parts = [
        _quoted(f"{_INFORMATIVE}\n\n{block.markdown}") if block.informative else block.markdown
        for block in clause.blocks
    ]
    parts += [_link(figure) for figure in clause.figures]
    if clause.subclauses:
        listed = "\n".join(f"- {subclause}" for subclause in clause.subclauses)
        parts.append(f"*Its sub-clauses, not included here:*\n\n{listed}")
    return parts


def _quoted(markdown: str) -> str:
    return "\n".join(f"> {line}".rstrip() for line in markdown.split("\n"))


def _link(figure: BundleFigure) -> str:
    return f"![{figure.caption}]({figure.crop_path})"


def render_chunk(
    chunk: Chunk, vocabulary: NormativeVocabulary, glossary: Glossary | None = None
) -> str:
    """The Chunk as Markdown: its Clauses, the Tables and Figures printed elsewhere, then the
    context and what is missing. Figures are named here, and shown to the model as images.
    A detected glossary is appended as context only, never as evidence."""
    parts = [_what_binds(vocabulary)]
    for clause in chunk.clauses:
        parts.append(f"# {clause.clause_id} {clause.title}".strip())
        for passage in clause.passages:
            mark = " informative" if passage.informative else ""
            between = "\n\n" if "\n" in passage.text else " "
            parts.append(f"[{passage.id}{mark}]{between}{passage.text}")
        parts += [f"({figure.caption}: see the image)" for figure in clause.figures]
    if chunk.elsewhere:
        parts.append("# Tables and Figures it refers to, printed elsewhere")
    for evidence in chunk.elsewhere:
        printed = f"printed in {clause_label(evidence.clause_id)}"
        if evidence.kind == "figure":
            parts.append(f"({evidence.text}, {printed}: see the image)")
        else:
            parts.append(f"[{evidence.id}] ({printed})\n\n{evidence.text}")
    if chunk.context:
        parts.append("# Context: nothing is derived from it")
    for clause in chunk.context:
        parts.append(f"## {clause.clause_id} {clause.title}".strip())
        parts += [block.markdown for block in clause.blocks]
    if chunk.omitted:
        parts.append("# Referred to, but not available here")
        parts.append("\n".join(f"- {o.reference}: {o.reason}" for o in chunk.omitted))
    if glossary is not None and chunk.glossary_fingerprint:
        if relevant := glossary_for_text(glossary, "\n\n".join(parts)):
            parts.append(relevant.rstrip())
    return "\n\n".join(parts) + "\n"


def _what_binds(vocabulary: NormativeVocabulary) -> str:
    levels = ", ".join(f'"{words}" = {level}' for words, level in vocabulary.levels.items())
    if vocabulary.declarative:
        rest = (
            "A plain statement of what a conforming design does, with none of these words, is SHALL. "
            "Other modal words, such as \"can\", impose nothing."
        )
    elif vocabulary.marked_by == "verbal form":
        rest = (
            "Text without such a verbal form imposes nothing, unless it says in other words what a "
            "conforming design does or never does, such as that something is an error: that is SHALL."
        )
    else:
        rest = "Text without such a label imposes nothing."
    return f"What binds, by {vocabulary.marked_by}: {levels}. {rest}"


def write_chunks(
    chunks: list[Chunk],
    vocabulary: NormativeVocabulary,
    directory: Path,
    glossary: Glossary | None = None,
) -> list[Path]:
    """One ``.json`` and one ``.md`` per Chunk, numbered in printed order; the ``.md`` paths."""
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for number, chunk in enumerate(chunks, start=1):
        path = directory / f"{record_stem(number, chunk.name.replace(' ', '-'))}.md"
        path.with_suffix(".json").write_text(chunk.model_dump_json(indent=1) + "\n")
        path.write_text(render_chunk(chunk, vocabulary, glossary))
        written.append(path)
    return written


def clear_bundles(directory: Path) -> None:
    """Delete the bundles or Chunks written there before, and nothing else."""
    for old in directory.glob("*"):
        if re.fullmatch(r"\d{3,}-.+\.(?:json|md)", old.name):
            old.unlink()


def write_bundles(bundles: dict[int, ClauseBundle], directory: Path) -> None:
    """One ``.json`` and one ``.md`` per bundle, named as the Clause's record is."""
    directory.mkdir(parents=True, exist_ok=True)
    for index, bundle in bundles.items():
        stem = record_stem(index, bundle.clause.clause_id)
        (directory / f"{stem}.json").write_text(bundle.model_dump_json(indent=1) + "\n")
        (directory / f"{stem}.md").write_text(render_bundle(bundle))
