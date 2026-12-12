"""The review page: one card per Figure, Table part and text miss, doubtful ones first."""

import json
import re
from pathlib import Path

import pymupdf

from canary.conversion.figure_registry import RegisteredFigure
from canary.conversion.figure_review import Verdict, fingerprint, pairing_fingerprint
from canary.conversion.table_registry import RegisteredTable
from canary.conversion.table_review import TableProposal, TableVerdict
from canary.conversion.table_review import fingerprint as table_fingerprint
from canary.conversion.text_review import MissVerdict
from canary.conversion.traceability import Miss
from canary.review.page import figure_cards, miss_cards, table_cards, write_review_page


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


def test_a_table_card_shows_the_cells_proposed_for_its_current_grid(tmp_path):
    pdf = make_pdf(tmp_path / "spec.pdf")
    registry = [table_part("Table 1"), table_part("Table 2")]
    proposals = {
        t.key: TableProposal(key=t.key, fingerprint=mark, cells=[["SOF", "1 b"]], note="b was lost")
        for t, mark in zip(registry, [table_fingerprint(registry[0]), "lapsed"])
    }

    shown = table_cards(pdf, registry, {}, tmp_path, proposals)

    assert [c["proposal"] and c["proposal"]["cells"] for c in shown] == [[["SOF", "1 b"]], None]
    assert [c["status"] for c in shown] == ["unreviewed", "unreviewed"]  # a human still decides


def test_a_cell_cannot_break_out_of_the_pages_data(tmp_path):
    pdf = make_pdf(tmp_path / "spec.pdf")
    nasty = table_part("Table 1", grid=[["</script><!--<script>", "<"]])

    index = write_review_page(tmp_path, {"tables": table_cards(pdf, [nasty], {}, tmp_path)})

    assert cards(index, "tables")[0]["grid"] == nasty.grid


def miss(fingerprint: str, page: int = 1, **changes) -> Miss:
    fields = dict(
        page=page, box=(119.0, 84.2, 476.0, 168.4), kind="lost", category="genuinely lost",
        clause_id="6.4", text="A dropped line", fingerprint=fingerprint,
    )
    return Miss.model_validate({**fields, **changes})


def test_miss_cards_show_each_miss_on_its_page_with_undecided_ones_first(tmp_path):
    pdf = make_pdf(tmp_path / "spec.pdf")
    misses = [miss("a"), miss("b"), miss("c", page=2), miss("d", page=2)]
    decided = dict(page=1, box=misses[0].box, kind="lost", reviewed_at="2026-12-12T10:00:00Z")
    verdicts = {
        "a": MissVerdict.model_validate(
            {**decided, "fingerprint": "a", "must_fix": False, "reason": "artefact"}
        ),
        "b": MissVerdict.model_validate({**decided, "fingerprint": "b", "must_fix": True}),
    }
    out = tmp_path / "review"

    index = write_review_page(out, {"texts": miss_cards(pdf, misses, verdicts, out)})

    shown = cards(index, "texts")
    assert [(c["fingerprint"], c["status"]) for c in shown] == [
        ("c", "undecided"), ("d", "undecided"), ("b", "must fix"), ("a", "explained"),
    ]
    card = shown[0]
    assert card["region"] == [0.2, 0.1, 0.8, 0.2]
    assert (card["kind"], card["category"], card["clause_id"], card["text"]) == (
        "lost", "genuinely lost", "6.4", "A dropped line"
    )
    # The close-up is cut around the miss: its box is larger there than on the page.
    x0, y0, x1, y1 = card["crop_region"]
    assert 0 < x0 < x1 < 1 and x1 - x0 > 0.6 and 0 < y0 < y1 < 1 and y1 - y0 > 0.1
    assert card["box"] == [119.0, 84.2, 476.0, 168.4]
    assert all((out / c["page_image"]).is_file() and (out / c["crop_image"]).is_file() for c in shown)
    assert shown[-1]["verdict"]["reason"] == "artefact"


def test_a_miss_with_no_place_on_a_page_still_has_a_card(tmp_path):
    pdf = make_pdf(tmp_path / "spec.pdf")
    nowhere = miss("a", page=0, box=(0, 0, 0, 0), kind="invented", category="no provenance")

    [card] = miss_cards(pdf, [nowhere], {}, tmp_path)

    assert (card["page_image"], card["crop_image"], card["region"]) == (None, None, None)
