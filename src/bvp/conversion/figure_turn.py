"""Which way up a Figure is printed, told by which way its labels read.

A wide Figure is often printed sideways on the page. Its labels may be drawn as shapes,
as all of ISO 11898-1's are, so the PDF's text does not tell; local OCR does (ADR 0004).

Labels alone mislead: a wide drawing of narrow fields has their names written upwards and is
not sideways. But a Figure is laid on its side only because it is too wide for the page, so
one printed wider than high is upright whatever its labels do.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

TURNS = (0, 90, 270)
"""Clockwise degrees tried. An upside-down page is not a way Figures are printed."""
SIDEWAYS_SHARE = 0.25
"""Least text in upright boxes, against that in lying ones, for a turn to be tried at all.
Upright Figures stay under 0.1, also one with a few labels along a vertical axis."""
CLEARLY_BETTER = 1.5
"""How much more a turned Figure has to read than the Figure as printed."""


def upright_turn(crop: Path) -> int:
    """The clockwise degrees that turn the image at ``crop`` upright; 0 if it is, or if unclear."""
    try:
        from PIL import Image
    except ModuleNotFoundError:
        return 0

    with Image.open(crop) as opened:
        image = opened.convert("RGB")
    if image.width >= image.height:
        return 0
    try:
        lying, upright = _read(image)
    except ModuleNotFoundError:
        return 0
    if upright <= SIDEWAYS_SHARE * lying:
        return 0
    read = {turn: _read(image.rotate(-turn, expand=True))[0] for turn in TURNS if turn}
    best = max(read, key=lambda turn: read[turn])
    return best if read[best] >= CLEARLY_BETTER * max(lying, 1.0) else 0


def turn_image(path: Path, degrees: int) -> None:
    """Turn the image at ``path`` clockwise by quarter turns, pixel for pixel."""
    from PIL import Image

    with Image.open(path) as opened:
        turned = opened.rotate(-degrees, expand=True)
    turned.save(path)


def _read(image) -> tuple[float, float]:
    """The characters read, weighted by confidence, in boxes wider than high and in the others."""
    import numpy
    from rapidocr.utils.output import RapidOCROutput

    result = _engine()(numpy.array(image), use_cls=False)
    if not isinstance(result, RapidOCROutput):  # nothing found
        return 0.0, 0.0
    lying = upright = 0.0
    boxes = result.boxes if result.boxes is not None else []
    for box, text, score in zip(boxes, result.txts or (), result.scores or (), strict=True):
        if len(text) < 2:  # a single character has no direction
            continue
        if numpy.ptp(box[:, 0]) >= numpy.ptp(box[:, 1]):
            lying += len(text) * score
        else:
            upright += len(text) * score
    return float(lying), float(upright)


@lru_cache(maxsize=1)
def _engine():
    from rapidocr import RapidOCR

    return RapidOCR()
