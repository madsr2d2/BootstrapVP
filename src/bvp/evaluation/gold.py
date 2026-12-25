"""Gold data for Conversion scoring: Table review's grids, and hand-labelled Figure crops.

Table gold is read from the Table review verdicts (ADR 0008). The Figure crop verdicts are
filled in by hand, in a gold file with a checklist that asks for them. The gold file is derived from the licensed Specification, so it lives under the
gitignored ``specs/local/`` (ADR 0001). The harness creates it as a template and
never overwrites what the maintainer has filled in.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

from bvp.evaluation.reference import FigureRegion
from bvp.conversion.grid import Grid
from bvp.conversion.specification_profile import FigureNumber
from bvp.conversion.table_registry import RegisteredTable
from bvp.conversion.table_review import TableVerdict, verified_grid


class GoldTable(BaseModel):
    name: str
    page: int
    cells: Grid | None
    """The Verified Table's grid; None until the Table is verified."""


class GoldCrop(BaseModel):
    figure: FigureNumber
    page: int
    why: str
    verdicts: dict[str, bool | None] = {}
    """Per candidate: is its crop of this Figure complete? None until checked."""


class Gold(BaseModel):
    crops: list[GoldCrop]


def table_gold(
    registry: list[RegisteredTable], verdicts: dict[str, TableVerdict]
) -> list[GoldTable]:
    """Every Table part with the grid a human confirmed or wrote, if there is one."""
    return [GoldTable(name=t.key, page=t.page, cells=verified_grid(t, verdicts)) for t in registry]


# Chosen by location only (ADR 0001). Edit the gold file to change the selection.
DEFAULT_CROPS = [
    GoldCrop(figure=32, page=59, why="bit-timing diagram"),
    GoldCrop(figure=24, page=43, why="frame layout"),
    GoldCrop(figure=43, page=77, why="state machine"),
]


def load_or_create_gold(path: Path, candidates: list[str]) -> Gold:
    """Load the gold file, adding a template entry for any new candidate.

    Its table entries, from before Table review, are dropped if they were never filled in.
    """
    if path.exists():
        saved = json.loads(path.read_text())
        if filled := [t["name"] for t in saved.get("tables", []) if t.get("cells")]:
            raise ValueError(f"{path} holds cells for {filled}: enter them in Table review, then remove them")
        gold = Gold.model_validate(saved)
    else:
        gold = Gold(crops=[c.model_copy(deep=True) for c in DEFAULT_CROPS])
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
    regions: dict[FigureNumber, FigureRegion],
    crop_paths: dict[str, dict[FigureNumber, str | None]],
) -> None:
    """A Markdown checklist naming each item to label, its page, and where to put it.

    ``crop_paths`` maps candidate -> Figure number -> that candidate's crop file.
    """
    lines = [
        "# Scoring gold data checklist",
        "",
        f"Fill in `{gold_path}`, then score the crops again (the scoring command is gone, see ADR 0018).",
        "Pages are 1-based PDF page numbers (not the printed page labels).",
        "Table gold comes from Table review (`uv run bvp-review`), not from this file.",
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
