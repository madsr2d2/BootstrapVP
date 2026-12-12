"""Where each Figure is drawn on its page, located from its caption in the raw PDF.

Captions are text with exact positions, so they anchor each Figure; the drawing is
found as the vector clusters right above it. No parser is involved: this is the
deterministic basis of the Figure registry.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from canary.conversion.records import BBox
from canary.conversion.specification_profile import FigureNumber, SpecificationProfile


def iou(a: BBox, b: BBox) -> float:
    """Intersection over union of two boxes: 1 for the same box, 0 for disjoint ones."""
    width = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = width * height
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


_FIGURE_GAP = 20.0  # points: vector clusters closer than this belong to one Figure


class FigureRegion(BaseModel):
    """Where a Figure is drawn on its page, and the text-layer words inside it."""

    number: FigureNumber
    page: int
    caption: str
    """The caption as printed, e.g. ``Figure 9 — ...``, its lines joined if it wraps."""
    caption_top: float
    caption_bbox: BBox
    """The printed caption's box, over every line it wraps onto."""
    bbox: tuple[float, float, float, float] | None
    """Union of the vector-drawing clusters above the caption, and of the Figure's Key
    if it has one; None if no drawing was found."""
    label_words: set[str]
    """Words whose characters sit inside the drawing (not its Key). Empty when labels
    are outlined paths."""


def _key_above(lines, caption, floor: float):
    """The Figure's Key block right above its caption, as one rectangle, or None.

    A Key opens with a line reading ``Key``; every text line from there down to the
    caption belongs to it.
    """
    import pymupdf

    heads = [
        rect for text, rect in lines if text == "Key" and floor <= rect.y0 < caption.y0
    ]
    if not heads:
        return None
    head = max(heads, key=lambda r: r.y0)
    block = pymupdf.Rect(head)
    for text, rect in lines:
        if text and head.y0 <= rect.y0 and rect.y1 <= caption.y0 + 1:
            block |= rect
    return block


def _wrapped_caption(lines, start: int, profile: SpecificationProfile):
    """The caption that starts at ``lines[start]``, with any lines it wraps onto.

    A line continues the caption when it is set in the caption's font and size, starts
    within half a line of the line above, overlaps it across, and is no new caption.
    Returns the joined text and the caption's box.
    """
    def is_caption(text: str) -> bool:
        return profile.figure_number(text) is not None

    text, rect, style = lines[start]
    parts, last, whole = [text], rect, rect
    for next_text, next_rect, next_style in lines[start + 1 :]:
        if next_rect.y0 <= last.y0:  # side by side with the line above, not below it
            continue
        below = next_rect.y0 - last.y1 <= last.height / 2
        across = next_rect.x0 < last.x1 and last.x0 < next_rect.x1
        if not (below and across and next_style == style) or is_caption(next_text):
            break
        parts.append(next_text)
        last = next_rect
        whole = whole | next_rect
    return " ".join(parts), whole


def load_figure_regions(
    pdf: Path, profile: SpecificationProfile
) -> dict[FigureNumber, FigureRegion]:
    """Locate each Figure from its caption.

    The region grows upwards from the caption over adjacent clusters of vector
    drawings, so prose and the previous Figure's caption are left out. A Key printed
    between drawing and caption (a ``Key`` line, then one line per abbreviation) is
    part of the Figure: the drawing is searched for above it. Label words
    are found by character origin: word boxes in some PDFs are much taller than
    their glyphs and would pull in the prose above. Where running text repeats a
    caption, it does so before the Figure: the last one printed is taken.
    """
    import pymupdf

    regions: dict[FigureNumber, FigureRegion] = {}
    with pymupdf.open(pdf) as document:
        for page in document:
            styled: list[tuple[str, pymupdf.Rect, tuple[str, float]]] = []
            chars: list[tuple[pymupdf.Point, int, str]] = []  # (origin, line id, char)
            words_by_line: dict[int, list[str]] = {}
            raw: dict = page.get_text("rawdict")  # type: ignore[assignment]
            for block in raw["blocks"]:
                for line in block.get("lines", []):
                    line_chars = [c for span in line["spans"] for c in span["chars"]]
                    text = "".join(c["c"] for c in line_chars).replace("\xa0", " ")
                    first = line["spans"][0] if line["spans"] else {"font": "", "size": 0.0}
                    style = (first["font"], round(first["size"], 1))
                    styled.append((text.strip(), pymupdf.Rect(line["bbox"]), style))
                    line_id = len(words_by_line)
                    words_by_line[line_id] = [str(w) for w in text.split()]
                    chars.extend((pymupdf.Point(c["origin"]), line_id, c["c"]) for c in line_chars)
            styled.sort(key=lambda line: (line[1].y0, line[1].x0))
            lines = [(text, rect) for text, rect, _ in styled]
            captions = []
            for i, (text, rect, _) in enumerate(styled):
                number = profile.figure_number(text)
                if number is not None:
                    caption_text, caption_box = _wrapped_caption(styled, i, profile)
                    captions.append((number, rect, caption_text, caption_box))
            if not captions:
                continue
            clusters = page.cluster_drawings()
            floor = 0.0
            for number, caption, caption_text, caption_box in sorted(
                captions, key=lambda c: c[1].y0
            ):
                key = _key_above(lines, caption, floor)
                top = key.y0 if key is not None else caption.y0
                above = [r for r in clusters if r.y1 <= top + 2 and r.y0 >= floor]
                region = None
                for rect in sorted(above, key=lambda r: -r.y1):
                    if region is None:
                        if top - rect.y1 > 3 * _FIGURE_GAP:
                            break
                        region = pymupdf.Rect(rect)
                    elif region.y0 - rect.y1 <= _FIGURE_GAP:
                        region |= rect
                floor = caption_box.y1
                label_words: set[str] = set()
                if region is not None:
                    inside = {line for origin, line, c in chars if c.strip() and origin in region}
                    label_words = {w for line in inside for w in words_by_line[line]}
                if region is not None and key is not None:
                    region = region | key
                regions[number] = FigureRegion(
                    number=number,
                    page=(page.number or 0) + 1,
                    caption=caption_text,
                    caption_top=caption.y0,
                    caption_bbox=tuple(caption_box),  # type: ignore[arg-type]
                    bbox=tuple(region) if region is not None else None,  # type: ignore[arg-type]
                    label_words=label_words,
                )
    return regions
