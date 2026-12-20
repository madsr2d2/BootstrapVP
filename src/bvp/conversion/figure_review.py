"""Figure review: a human's verdict on each Figure's region and caption pairing.

A Figure whose current registry entry carries a "correct" verdict is a Verified
Figure, and only Verified Figures go downstream. The reviewer either confirms the
heuristic region or draws the right box, which then is the Figure's region. A verdict
holds a fingerprint of what the reviewer judged: page, region and caption for a
confirmed region, page and caption for a drawn box (the box itself is the authority).
If a rerun changes any of them, the verdict lapses and the Figure goes back for
review. Verdicts derive from the licensed Specification, so their file lives under the
gitignored ``specs/local/`` (ADR 0001).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, field_validator

from bvp.conversion.figure_registry import RegisteredFigure
from bvp.conversion.records import BBox, Span
from bvp.conversion.specification_profile import FigureNumber, figure_order

ReviewStatus = Literal["unreviewed", "verified", "agreed", "wrong", "stale"]
"""``agreed``: no current verdict, but two independent readings of the PDF agree on the
source, so it goes downstream without one (ADR 0017). A human's current verdict, either
way, outranks agreement."""

TRUSTED: tuple[ReviewStatus, ...] = ("verified", "agreed")
"""The statuses a Figure, Table or formula goes downstream with."""


class Verdict(BaseModel):
    number: FigureNumber
    fingerprint: str
    correct: bool
    """True: the region holds the whole drawing and nothing else, under this caption."""
    region: BBox | None = None
    """The box the reviewer drew, in PDF points; None when they confirmed the heuristic's."""
    note: str = ""
    reviewed_at: str
    """ISO 8601 time of the verdict."""

    @field_validator("region")
    @classmethod
    def _proper_rectangle(cls, region: BBox | None) -> BBox | None:
        if region is not None and not (region[0] < region[2] and region[1] < region[3]):
            raise ValueError("a drawn box needs x0 < x1 and y0 < y1")
        return region

    @property
    def region_source(self) -> Literal["human", "heuristic"]:
        return "human" if self.region is not None else "heuristic"


def _digest(*seen: object) -> str:
    return hashlib.sha256(json.dumps(seen, ensure_ascii=False).encode()).hexdigest()[:16]


def fingerprint(figure: RegisteredFigure) -> str:
    """For a confirmed region: page, region (to 0.1 pt, ignoring rerun noise), caption."""
    region = [round(v, 1) for v in figure.region] if figure.region else None
    return _digest(figure.page, region, figure.caption)


def pairing_fingerprint(figure: RegisteredFigure) -> str:
    """For a drawn box: page and caption only."""
    return _digest(figure.page, figure.caption)


def load_verdicts(path: Path) -> dict[FigureNumber, Verdict]:
    if not path.exists():
        return {}
    return {
        v.number: v for v in (Verdict.model_validate(d) for d in json.loads(path.read_text()))
    }


def record_verdict(path: Path, verdict: Verdict) -> None:
    """Store a verdict, replacing any earlier one for the same Figure."""
    verdicts = load_verdicts(path)
    verdicts[verdict.number] = verdict
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(verdicts.values(), key=lambda v: figure_order(v.number))
    path.write_text(json.dumps([v.model_dump() for v in ordered], indent=1) + "\n")


def is_current(verdict: Verdict, figure: RegisteredFigure) -> bool:
    """Whether the verdict was made on this registry entry as it stands now."""
    expected = pairing_fingerprint(figure) if verdict.region else fingerprint(figure)
    return verdict.number == figure.number and verdict.fingerprint == expected


def import_verdicts(
    path: Path, entries: list[dict], registry: list[RegisteredFigure]
) -> tuple[list[FigureNumber], list[FigureNumber]]:
    """Store verdicts saved by the review page; skip those on outdated or unknown Figures.

    Returns the Figure numbers imported and skipped.
    """
    figures = {f.number: f for f in registry}
    imported, skipped = [], []
    for entry in entries:
        verdict = Verdict.model_validate(entry)
        figure = figures.get(verdict.number)
        if figure is not None and is_current(verdict, figure):
            record_verdict(path, verdict)
            imported.append(verdict.number)
        else:
            skipped.append(verdict.number)
    return imported, skipped


def review_status(figure: RegisteredFigure, verdicts: dict[FigureNumber, Verdict]) -> ReviewStatus:
    verdict = verdicts.get(figure.number)
    if verdict is not None and is_current(verdict, figure):
        return "verified" if verdict.correct else "wrong"
    if figure.region is not None and figure.docling_agrees:
        return "agreed"
    return "unreviewed" if verdict is None else "stale"


def verified_region(figure: RegisteredFigure, verdicts: dict[FigureNumber, Verdict]) -> BBox | None:
    """The region to crop a Figure from once trusted; None until it is."""
    status = review_status(figure, verdicts)
    if status not in TRUSTED:
        return None
    return (status == "verified" and verdicts[figure.number].region) or figure.region


def verified_regions(registry: list[RegisteredFigure], verdicts: dict[FigureNumber, Verdict]) -> list[Span]:
    """The region of each Verified Figure: its text belongs to its crop, not to any block."""
    return [
        Span(page=figure.page, bbox=region)
        for figure in registry
        if (region := verified_region(figure, verdicts)) is not None
    ]
