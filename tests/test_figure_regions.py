"""Figure regions located from captions in a synthetic PDF (no licensed content)."""

from pathlib import Path

import pymupdf

from canary.conversion.figure_regions import load_figure_regions
from specification_profiles import ISO

LINE = 13.0  # baseline-to-baseline distance for 11 pt text


def make_pdf(path: Path, caption_lines: list[str]) -> Path:
    document = pymupdf.open()
    page = document.new_page()
    # Embedded from PyMuPDF's own fonts, so the em dash of ``Figure N —`` survives.
    page.insert_font(fontname="bold", fontbuffer=pymupdf.Font("tibo").buffer)
    page.insert_font(fontname="regular", fontbuffer=pymupdf.Font("tiro").buffer)
    page.draw_rect(pymupdf.Rect(100, 100, 400, 300), color=(0, 0, 0))
    y = 320.0
    for text in caption_lines:
        page.insert_text((100, y), text, fontname="bold", fontsize=11)
        y += LINE
    page.insert_text((100, y), "Prose that follows the Figure.", fontname="regular", fontsize=11)
    page.insert_text((100, y + 60), "A bold heading further down", fontname="bold", fontsize=11)
    document.save(path)
    return path


def test_a_caption_on_one_line_is_read_whole(tmp_path):
    pdf = make_pdf(tmp_path / "one.pdf", ["Figure 1 — Bit timing"])

    assert load_figure_regions(pdf, ISO)[1].caption == "Figure 1 — Bit timing"


def test_a_caption_wrapped_over_lines_is_read_whole_and_stops_at_other_text(tmp_path):
    pdf = make_pdf(
        tmp_path / "wrapped.pdf",
        ["Figure 1 — Bit timing of a frame sent", "by one node and received by another"],
    )

    region = load_figure_regions(pdf, ISO)[1]

    assert region.caption == "Figure 1 — Bit timing of a frame sent by one node and received by another"
    assert region.bbox is not None
