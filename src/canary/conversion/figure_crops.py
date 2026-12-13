"""Figure crops cut from Verified Figures, each with its provenance.

Every crop is rendered with PyMuPDF from its Verified Figure's region, never taken from
the parser: docling's crops miss part of the verified region even where they agree with
it (ADR 0005). A Figure that is not verified gets no crop at all, so nothing unchecked
can reach the vision step.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from canary.conversion.figure_registry import RegisteredFigure
from canary.conversion.figure_review import Verdict, load_verdicts, verified_region
from canary.conversion.figure_turn import turn_image, upright_turn
from canary.conversion.records import BBox, ClauseRecord
from canary.conversion.specification_profile import FigureNumber, figure_order

CROP_DPI = 220
"""Renders 10 pt labels, the smallest in ISO 11898-1's Figures, about 30 px tall."""
CROP_PADDING = 4.0
"""Points added around a region when cropping, so glyphs on its edge are not shaved."""


class FigureCrop(BaseModel):
    """A Figure's crop and where it came from."""

    number: FigureNumber
    caption: str
    page: int
    region: BBox | None
    """The verified region cut, in PDF points; None for a Figure not verified."""
    region_source: Literal["heuristic", "human"] | None
    """Found from the caption and confirmed, or drawn by the reviewer."""
    source: Literal["pymupdf"] = "pymupdf"
    padding: float = CROP_PADDING
    dpi: int = CROP_DPI
    turned: int = 0
    """Clockwise degrees the crop was turned, for a Figure printed sideways on its page."""
    verified: bool
    verdict_fingerprint: str | None
    """The fingerprint of the verdict the crop was cut under, to tell if it changed since."""
    docling_iou: float | None
    """How far docling's own crop overlapped the Figure's region, kept to re-check ADR 0005."""
    crop_path: str | None
    """The crop file; relative to ``figure-crops.json`` once written there."""


class UnverifiedFigures(Exception):
    """Figures the vision step must not see: not verified, re-reviewed since cut, or lost."""


def render_crop(page, region: BBox, path: Path) -> None:
    """Render ``region`` of a PyMuPDF ``page``, padded and clipped to the page, to ``path``."""
    import pymupdf

    clip = pymupdf.Rect(region) + (-CROP_PADDING, -CROP_PADDING, CROP_PADDING, CROP_PADDING)
    page.get_pixmap(dpi=CROP_DPI, clip=clip & page.rect).save(path)


def cut_figure_crops(
    pdf: Path, registry: list[RegisteredFigure], verdicts: dict[FigureNumber, Verdict], out_dir: Path
) -> list[FigureCrop]:
    """Cut a crop into ``out_dir`` for each Verified Figure, upright; record every Figure."""
    import pymupdf

    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("figure-*.png"):  # a Figure no longer verified keeps no crop
        old.unlink()
    crops = []
    with pymupdf.open(pdf) as document:
        for figure in registry:
            region = verified_region(figure, verdicts)
            crop_path, turned = None, 0
            if region is not None:
                path = out_dir / f"figure-{figure.number}.png"
                render_crop(document[figure.page - 1], region, path)
                if turned := upright_turn(path):
                    turn_image(path, turned)
                crop_path = str(path)
            crops.append(
                FigureCrop(
                    number=figure.number,
                    caption=figure.caption,
                    page=figure.page,
                    region=region,
                    region_source=verdicts[figure.number].region_source if region else None,
                    verified=region is not None,
                    verdict_fingerprint=verdicts[figure.number].fingerprint if region else None,
                    docling_iou=figure.docling_iou,
                    turned=turned,
                    crop_path=crop_path,
                )
            )
    return crops


def write_figure_crops(crops: list[FigureCrop], path: Path) -> None:
    """Write the crops' provenance to ``path``, with crop files relative to it."""
    import os

    path.parent.mkdir(parents=True, exist_ok=True)
    entries = [
        crop.model_dump()
        | {"crop_path": crop.crop_path and Path(os.path.relpath(crop.crop_path, path.parent)).as_posix()}
        for crop in crops
    ]
    path.write_text(json.dumps(entries, indent=1))


def load_verified_crops(
    crops_path: Path, verdicts_path: Path
) -> tuple[list[FigureCrop], list[FigureCrop]]:
    """The crops still verified, and those refused.

    A crop is refused when its Figure was not verified, when its verdict is no longer
    the one it was cut under, or when its file is gone.
    """
    verdicts = load_verdicts(verdicts_path)
    verified, refused = [], []
    for crop in map(FigureCrop.model_validate, json.loads(crops_path.read_text())):
        if crop.crop_path:
            crop = crop.model_copy(update={"crop_path": str(crops_path.parent / crop.crop_path)})
        verdict = verdicts.get(crop.number)
        current = (
            crop.verified
            and crop.crop_path is not None
            and Path(crop.crop_path).is_file()
            and verdict is not None
            and verdict.correct
            and verdict.fingerprint == crop.verdict_fingerprint
            and verdict.region in (None, crop.region)
        )
        (verified if current else refused).append(crop)
    return verified, refused


def load_vision_crops(crops_path: Path, verdicts_path: Path) -> list[FigureCrop]:
    """Every Figure crop, for the vision step; refuses unless every one is still verified."""
    crops, refused = load_verified_crops(crops_path, verdicts_path)
    if refused:
        numbers = [crop.number for crop in refused]
        raise UnverifiedFigures(f"Figures not verified, or re-reviewed since cut: {numbers}")
    return crops


def pin_figure_crops(
    records: list[ClauseRecord], crops: list[FigureCrop]
) -> tuple[list[ClauseRecord], list[FigureNumber]]:
    """The records with each Figure's crop and region replaced by its verified ones.

    A Figure that is not verified keeps no crop: the parser's is not trusted. Pictures
    with no Figure caption are left as they are. Also returns the Figures with no entry
    in the records, whose crops therefore could not be placed in a Clause.
    """
    by_number = {crop.number: crop for crop in crops}
    placed: set[FigureNumber] = set()
    pinned = []
    for record in records:
        figures = []
        for entry in record.figures:
            crop = by_number.get(entry.number) if entry.number is not None else None
            if crop is not None:
                placed.add(crop.number)
                entry = entry.model_copy(
                    update={"crop_path": crop.crop_path, "bbox": crop.region, "verified": crop.verified}
                )
            figures.append(entry)
        pinned.append(record.model_copy(update={"figures": figures}))
    return pinned, sorted(set(by_number) - placed, key=figure_order)
