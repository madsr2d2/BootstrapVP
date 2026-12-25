"""The Figure registry: every Figure of a Specification, located from its caption.

Each entry is a Figure's number, caption, page and region, derived deterministically
from the PDF (``figure_regions``). Beside it sits how well the parser's own crop
for that Figure agrees with the region. Only conversions made with docling hold such crops:
today's converter cuts none, so ``docling_iou`` is None and a human confirms every Figure that
is cited (ADR 0018).
"""

from __future__ import annotations

from pydantic import BaseModel

from bvp.conversion.figure_regions import FigureRegion, iou
from bvp.conversion.records import BBox, ClauseRecord
from bvp.conversion.specification_profile import FigureNumber, figure_order

AGREEMENT_IOU = 0.9
"""The parser's crop agrees with a region when their IoU is at least this."""


class RegisteredFigure(BaseModel):
    number: FigureNumber
    page: int
    caption: str
    region: BBox | None
    """None until the region heuristic finds the drawing."""
    docling_iou: float | None
    """Best IoU of a crop the parser paired with this caption on this page; None if none.
    The name is kept because written conversions hold it."""

    @property
    def docling_agrees(self) -> bool:
        return self.docling_iou is not None and self.docling_iou >= AGREEMENT_IOU


def build_registry(
    regions: dict[FigureNumber, FigureRegion], records: list[ClauseRecord]
) -> list[RegisteredFigure]:
    """One entry per located caption, in Figure order."""
    crops: dict[FigureNumber, list[tuple[int, BBox]]] = {}
    for record in records:
        for figure in record.figures:
            if figure.number is not None and figure.crop_path and figure.bbox:
                crops.setdefault(figure.number, []).append((figure.page, figure.bbox))

    registry = []
    for number, located in sorted(regions.items(), key=lambda item: figure_order(item[0])):
        scores = [
            iou(box, located.bbox)
            for page, box in crops.get(number, [])
            if located.bbox is not None and page == located.page
        ]
        registry.append(
            RegisteredFigure(
                number=number,
                page=located.page,
                caption=located.caption,
                region=located.bbox,
                docling_iou=round(max(scores), 4) if scores else None,
            )
        )
    return registry
