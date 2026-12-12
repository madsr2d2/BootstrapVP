"""The review page: one card per Figure and per Table part, doubtful ones first."""

import json
import re
from pathlib import Path

import pymupdf

from canary.conversion.figure_registry import RegisteredFigure
from canary.conversion.figure_review import Verdict, fingerprint, pairing_fingerprint
from canary.conversion.table_registry import RegisteredTable
from canary.conversion.table_review import TableVerdict
from canary.conversion.table_review import fingerprint as table_fingerprint
from canary.review.page import figure_cards, table_cards, write_review_page


def make_pdf(path: Path) -> Path:
    document = pymupdf.open()
    for number in (1, 2):
        page = document.new_page(width=595, height=842)
        page.draw_rect(pymupdf.Rect(100, 100, 400, 300), color=(0, 0, 0))
        page.insert_text((100, 320), f"Figure {number} - Box")
    document.save(path)
    return path


def entry(number: int, page: int, docling_iou: float | None) -> RegisteredFigure:
    return RegisteredFigure(
        number=number,
        page=page,
        caption=f"Figure {number} — Box",
        region=(100.0, 100.0, 400.0, 300.0),
        docling_iou=docling_iou,
    )


def figure_page(pdf: Path, registry, verdicts, out_dir: Path) -> Path:
    return write_review_page(out_dir, {"figures": figure_cards(pdf, registry, verdicts, out_dir)})


def cards(index: Path, tab: str = "figures") -> list[dict]:
    match = re.search(
        rf'<script type="application/json" id="{tab}">(.*?)</script>', index.read_text(), re.S
    )
    assert match
    return json.loads(match[1])


def test_the_page_shows_doubtful_figures_first_and_verified_ones_last(tmp_path):
    pdf = make_pdf(tmp_path / "spec.pdf")
    registry = [
        entry(1, 1, docling_iou=0.97),  # docling agrees, already verified
        entry(2, 2, docling_iou=0.95),  # docling agrees, unreviewed
        entry(3, 2, docling_iou=0.0),  # docling disagrees
        entry(4, 1, docling_iou=None),  # no docling crop at all
    ]
    verdicts = {
        1: Verdict(
            number=1,
            fingerprint=fingerprint(registry[0]),
            correct=True,
            reviewed_at="2026-12-11T20:00:00Z",
        )
    }

    index = figure_page(pdf, registry, verdicts, tmp_path / "review")

    shown = cards(index)
    assert [(c["number"], c["status"], c["flagged"]) for c in shown] == [
        (3, "unreviewed", True),
        (4, "unreviewed", True),
        (2, "unreviewed", False),
        (1, "verified", False),
    ]
    assert shown[0]["caption"] == "Figure 3 — Box"
    assert shown[0]["fingerprint"] == fingerprint(registry[2])


def test_each_card_has_its_page_image_with_the_region_and_a_crop(tmp_path):
    pdf = make_pdf(tmp_path / "spec.pdf")

    index = figure_page(pdf, [entry(2, 2, docling_iou=0.95)], {}, tmp_path / "review")

    [card] = cards(index)
    assert (index.parent / card["page_image"]).is_file()
    assert (index.parent / card["crop_image"]).is_file()
    # The region as fractions of the page, so the box scales with the image.
    assert card["region"] == [
        round(100 / 595, 4), round(100 / 842, 4), round(400 / 595, 4), round(300 / 842, 4)
    ]


def test_a_figure_with_a_drawn_box_shows_that_box(tmp_path):
    pdf = make_pdf(tmp_path / "spec.pdf")
    figure = entry(2, 2, docling_iou=0.95)
    verdicts = {
        2: Verdict(
            number=2,
            fingerprint=pairing_fingerprint(figure),
            correct=True,
            region=(119.0, 84.2, 476.0, 336.8),
            reviewed_at="2026-12-11T20:00:00Z",
        )
    }

    index = figure_page(pdf, [figure], verdicts, tmp_path / "review")

    [card] = cards(index)
    assert card["status"] == "verified"
    assert card["region_source"] == "human"
    assert card["region"] == [0.2, 0.1, 0.8, 0.4]
    assert card["heuristic_region"] == [
        round(100 / 595, 4), round(100 / 842, 4), round(400 / 595, 4), round(300 / 842, 4)
    ]
    assert card["page_size"] == [595.0, 842.0]
    assert card["pairing_fingerprint"] == pairing_fingerprint(figure)


def table_part(key: str, page: int = 1, **changes) -> RegisteredTable:
    fields = dict(
        key=key, caption=f"{key} — Bits", clause_id="6.4", page=page, box=(100.0, 120.0, 400.0, 300.0),
        caption_box=(150.0, 100.0, 300.0, 115.0), grid=[["SOF", "1"]],
    )
    return RegisteredTable(**{**fields, **changes})


def table_verdict(table: RegisteredTable, **changes) -> TableVerdict:
    fields = dict(
        key=table.key, fingerprint=table_fingerprint(table), correct=True,
        reviewed_at="2026-12-12T10:00:00Z",
    )
    return TableVerdict(**{**fields, **changes})


def test_table_cards_show_lapsed_and_wrong_verdicts_first_and_verified_ones_last(tmp_path):
    pdf = make_pdf(tmp_path / "spec.pdf")
    registry = [
        table_part("Table 1"),
        table_part("Table 2"),
        table_part("Table 3", page=2, box=None, grid=[]),
        table_part("Table 4"),
        table_part("6.4 #1", page=2, caption="", caption_box=None),
    ]
    verdicts = {
        "Table 1": table_verdict(registry[0], correct=False, cells=[["SOF", "2"]]),
        "Table 4": table_verdict(registry[3], correct=False),
        "6.4 #1": table_verdict(registry[4], fingerprint="lapsed"),
    }
    out = tmp_path / "review"

    index = write_review_page(out, {"tables": table_cards(pdf, registry, verdicts, out)})

    shown = cards(index, "tables")
    assert [(c["key"], c["status"]) for c in shown] == [
        ("Table 4", "wrong"),
        ("6.4 #1", "stale"),
        ("Table 3", "unreviewed"),  # no grid: its cells must be written
        ("Table 2", "unreviewed"),
        ("Table 1", "verified"),
    ]
    assert shown[-1]["verdict"]["cells"] == [["SOF", "2"]]
    assert shown[-1]["grid"] == [["SOF", "1"]]
    assert all((out / c["crop_image"]).is_file() and (out / c["page_image"]).is_file() for c in shown)


def test_a_cell_cannot_break_out_of_the_pages_data(tmp_path):
    pdf = make_pdf(tmp_path / "spec.pdf")
    nasty = table_part("Table 1", grid=[["</script><!--<script>", "<"]])

    index = write_review_page(tmp_path, {"tables": table_cards(pdf, [nasty], {}, tmp_path)})

    assert cards(index, "tables")[0]["grid"] == nasty.grid
