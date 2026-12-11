"""Generate the Figure review page: a static, mobile-first HTML page and its images.

The page works opened from disk, with no server: verdicts are kept in the browser
and saved as a ``figure-review.json`` download. When served by ``canary.review.server``
(development only), it saves each verdict to the server instead. Everything it shows
derives from the licensed Specification, so it lives under the gitignored ``out/``
(ADR 0001).
"""

from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path

from canary.conversion.figure_registry import RegisteredFigure
from canary.conversion.figure_review import (
    Verdict,
    fingerprint,
    pairing_fingerprint,
    review_status,
)
from canary.conversion.records import BBox

PAGE_DPI = 110
CROP_DPI = 220
CROP_PADDING = 4.0
"""Points added around a region when cropping, so glyphs on its edge are not shaved."""

_DATA_MARK = "/*FIGURES*/[]"


def _fractions(box: BBox | None, width: float, height: float) -> list[float] | None:
    """A box as fractions of its page, so the page shows it at any image size."""
    if box is None:
        return None
    x0, y0, x1, y1 = box
    return [round(x0 / width, 4), round(y0 / height, 4),
            round(x1 / width, 4), round(y1 / height, 4)]  # fmt: skip


def _order(card: dict) -> tuple[int, int]:
    """Lapsed or wrong verdicts first, then Figures docling doubts, verified ones last."""
    if card["status"] in ("wrong", "stale"):
        group = 0
    elif card["status"] == "verified":
        group = 3
    else:
        group = 1 if card["flagged"] else 2
    return group, card["number"]


def write_review_page(
    pdf: Path, registry: list[RegisteredFigure], verdicts: dict[int, Verdict], out_dir: Path
) -> Path:
    """Render page images and crops into ``out_dir`` and write its ``index.html``."""
    import pymupdf

    (out_dir / "pages").mkdir(parents=True, exist_ok=True)
    (out_dir / "crops").mkdir(parents=True, exist_ok=True)
    cards = []
    with pymupdf.open(pdf) as document:
        for figure in registry:
            page = document[figure.page - 1]
            page_image = f"pages/page-{figure.page}.png"
            if not (out_dir / page_image).exists():
                page.get_pixmap(dpi=PAGE_DPI).save(out_dir / page_image)
            width, height = page.rect.width, page.rect.height
            verdict = verdicts.get(figure.number)
            status = review_status(figure, verdicts)
            # A drawn box replaces the heuristic's, unless its verdict has lapsed.
            drawn = verdict.region if verdict and status != "stale" else None
            shown = drawn or figure.region
            crop_image = None
            if shown is not None:
                clip = pymupdf.Rect(shown) + (-CROP_PADDING, -CROP_PADDING,
                                              CROP_PADDING, CROP_PADDING)  # fmt: skip
                crop_image = f"crops/figure-{figure.number}.png"
                page.get_pixmap(dpi=CROP_DPI, clip=clip & page.rect).save(out_dir / crop_image)
            cards.append(
                {
                    "number": figure.number,
                    "page": figure.page,
                    "caption": figure.caption,
                    "page_size": [width, height],
                    "region": _fractions(shown, width, height),
                    "region_source": "human" if drawn else "heuristic",
                    "heuristic_region": _fractions(figure.region, width, height),
                    "page_image": page_image,
                    "crop_image": crop_image,
                    "docling_iou": figure.docling_iou,
                    "flagged": figure.region is None or not figure.docling_agrees,
                    "status": status,
                    "fingerprint": fingerprint(figure),
                    "pairing_fingerprint": pairing_fingerprint(figure),
                    "note": verdict.note if verdict else "",
                    "verdict": verdict.model_dump() if verdict else None,
                }
            )
    cards.sort(key=_order)

    template = files("canary.review").joinpath("review.html").read_text()
    # Escape "</" so no caption can close the data island's script element.
    data = json.dumps(cards, ensure_ascii=False).replace("</", "<\\/")
    index = out_dir / "index.html"
    index.write_text(template.replace(_DATA_MARK, data))
    return index
