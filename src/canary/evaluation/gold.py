"""Hand-labelled gold data for Conversion scoring, and the checklist that asks for it.

The gold file is derived from the licensed Specification, so it lives under the
gitignored ``specs/local/`` (ADR 0001). The harness creates it as a template and
never overwrites what the maintainer has filled in.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

from canary.evaluation.reference import FigureRegion
from canary.evaluation.scoring import SPAN_LEFT, SPAN_UP


class GoldTable(BaseModel):
    name: str
    page: int
    why: str
    cells: list[list[str]] | None = None
    """Row-major cell text, header row included; None until labelled."""


class GoldCrop(BaseModel):
    figure: int
    page: int
    why: str
    verdicts: dict[str, bool | None] = {}
    """Per candidate: is its crop of this Figure complete? None until checked."""


class Gold(BaseModel):
    tables: list[GoldTable]
    crops: list[GoldCrop]


# Chosen by location only (ADR 0001). Edit the gold file to change the selection.
DEFAULT_TABLES = [
    GoldTable(name="Table 4", page=22, why="bit-field layout; first part of a split table"),
    GoldTable(name="Table 4 (continued)", page=23, why="continuation of the split table"),
    GoldTable(name="Table 8", page=42, why="wide bit-coding table"),
    GoldTable(name="Table 11", page=61, why="configuration ranges with merged cells"),
    GoldTable(name="Table 13", page=62, why="configuration ranges with merged cells"),
]
DEFAULT_CROPS = [
    GoldCrop(figure=32, page=59, why="bit-timing diagram"),
    GoldCrop(figure=24, page=43, why="frame layout"),
    GoldCrop(figure=43, page=77, why="state machine"),
]


def load_or_create_gold(path: Path, candidates: list[str]) -> Gold:
    """Load the gold file, adding a template entry for any new candidate."""
    if path.exists():
        gold = Gold.model_validate_json(path.read_text())
    else:
        gold = Gold(
            tables=[t.model_copy(deep=True) for t in DEFAULT_TABLES],
            crops=[c.model_copy(deep=True) for c in DEFAULT_CROPS],
        )
    for crop in gold.crops:
        for name in candidates:
            crop.verdicts.setdefault(name, None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(gold.model_dump(), indent=2) + "\n")
    return gold


def write_checklist(
    path: Path,
    gold: Gold,
    gold_path: Path,
    regions: dict[int, FigureRegion],
    crop_paths: dict[str, dict[int, str | None]],
) -> None:
    """A Markdown checklist naming each item to label, its page, and where to put it.

    ``crop_paths`` maps candidate -> Figure number -> that candidate's crop file.
    """
    lines = [
        "# Scoring gold data checklist",
        "",
        f"Fill in `{gold_path}`, then rerun `uv run canary-score`.",
        "Pages are 1-based PDF page numbers (not the printed page labels).",
        "",
        "## Tables",
        "",
        "For each table, set `cells` to its rows, top to bottom, header row first,",
        "one string per grid cell, text as printed. For a merged cell, write the text",
        f'in its top-left grid cell, then `"{SPAN_UP}"` in each cell it spans below and',
        f'`"{SPAN_LEFT}"` in each cell it spans to the right.',
        "",
    ]
    for table in gold.tables:
        done = "x" if table.cells else " "
        lines.append(f"- [{done}] {table.name}, p. {table.page}: {table.why}")
    lines += [
        "",
        "## Figure crops",
        "",
        "Open each candidate's crop beside the PDF page and set its verdict to `true`",
        "if the crop holds the whole Figure (every box, line and label; caption optional),",
        "`false` if anything is cut off. A missing crop is `false`.",
        "",
    ]
    for crop in gold.crops:
        region = regions.get(crop.figure)
        box = (
            f"; drawn region about ({', '.join(f'{v:.0f}' for v in region.bbox)}) pt"
            if region and region.bbox
            else ""
        )
        lines.append(f"### Figure {crop.figure}, p. {crop.page}: {crop.why}{box}")
        lines.append("")
        for name, verdict in crop.verdicts.items():
            done = " " if verdict is None else "x"
            crop_file = crop_paths.get(name, {}).get(crop.figure) or "(no crop)"
            lines.append(f"- [{done}] {name}: `{crop_file}`")
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))
