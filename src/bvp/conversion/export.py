"""Write clause records as Markdown (the human-readable view) plus companion JSON."""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from bvp.conversion.records import ClauseRecord


def record_stem(index: int, clause_id: str) -> str:
    """The file name of a record, without its extension: its place in the records and its ID."""
    return f"{index:03d}-" + re.sub(r"[^A-Za-z0-9.]+", "-", clause_id).strip("-")


def render_markdown(record: ClauseRecord, directory: Path) -> str:
    """The record as Markdown, linking crops relative to ``directory``."""
    parts = [f"# {record.clause_id} {record.title}", record.markdown]
    for figure in record.figures:
        label = figure.caption or "Uncaptioned picture"
        if figure.crop_path:
            link = Path(os.path.relpath(figure.crop_path, directory)).as_posix()
            parts.append(f"![{label}]({link})")
        else:
            parts.append(f"*{label}*")
    return "\n\n".join(part for part in parts if part) + "\n"


def write_records(records: list[ClauseRecord], directory: Path) -> None:
    """One ``<clause>.md`` per record, and ``clauses.json`` with every record's provenance."""
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    for index, record in enumerate(records):
        (directory / f"{record_stem(index, record.clause_id)}.md").write_text(render_markdown(record, directory))
    (directory / "clauses.json").write_text(
        json.dumps([record.model_dump() for record in records], indent=1)
    )


def load_records(directory: Path) -> list[ClauseRecord]:
    """The records ``write_records`` wrote there."""
    return [ClauseRecord.model_validate(r) for r in json.loads((directory / "clauses.json").read_text())]
