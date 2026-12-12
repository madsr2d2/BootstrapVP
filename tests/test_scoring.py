"""Conversion-fidelity metrics over clause records."""

import pytest

from canary.evaluation.reference import ReferenceFigure, TocEntry
from canary.evaluation.scoring import (
    FigureLabels,
    best_table_accuracy,
    clause_structure,
    figure_crop_alignment,
    figure_gaps,
    figure_scores,
    figure_text_leakage,
    informative_recall,
    table_cell_accuracy,
    word_ratio,
)
from canary.conversion.records import FRONT_MATTER, BBox, Block, ClauseRecord, FigureEntry
from canary.conversion.specification_profile import FigureNumber


def record(clause_id: str, title: str, page: int, **fields) -> ClauseRecord:
    return ClauseRecord(clause_id=clause_id, title=title, page_start=page, page_end=page, **fields)


TOC = [
    TocEntry(clause_id="1", title="Purpose", page=7),
    TocEntry(clause_id="6.4", title="Upper layer", page=21),
    TocEntry(clause_id="6.4.1", title="Summary", page=21),
    TocEntry(clause_id="Annex A", title="(normative) Small devices — answer rules", page=78),
]


def test_clause_structure_scores_id_recall_title_recall_and_start_pages():
    records = [
        record("1", "Purpose", 7),
        record("6.4", "Upper  layer", 22),  # right title, wrong page
        record("6.4.1", "Sumary and more", 21),  # wrong title
        record("Annex A", "(normative) Small devices - Answer rules", 78),
        record("6.4.1.2", "Deeper than the contents go", 21),
        record("A.1", "Annex sub-clause", 78),
        record("9.9", "Not in the contents", 80),
    ]

    scores = clause_structure(records, TOC)

    assert scores.id_recall == pytest.approx(4 / 4)
    assert scores.title_recall == pytest.approx(3 / 4)
    assert scores.page_anchor_accuracy == pytest.approx(3 / 4)
    assert scores.unlisted_clauses == 1


def test_informative_recall_counts_flagged_blocks_per_page_capped_at_the_reference():
    records = [
        record(
            "7",
            "Clocking",
            40,
            blocks=[
                Block(kind="text", markdown="NOTE a", page=40, informative=True),
                Block(kind="text", markdown="NOTE b", page=40, informative=True),
                Block(kind="text", markdown="NOTE c", page=40, informative=True),  # surplus
                Block(kind="text", markdown="Normative.", page=41),
                Block(kind="text", markdown="NOTE d", page=43, informative=True),  # not expected
            ],
        )
    ]

    assert informative_recall(records, {40: 2, 41: 1, 42: 1}) == pytest.approx(2 / 4)


REFERENCE_FIGURES = [
    ReferenceFigure(number=1, page=6, clause_id=FRONT_MATTER),
    ReferenceFigure(number=2, page=16, clause_id="5.2"),
    ReferenceFigure(number=3, page=20, clause_id="6.1"),
    ReferenceFigure(number=4, page=21, clause_id="6.3"),
]


def figure(number: int | None, page: int, crop: str | None = "crop.png") -> FigureEntry:
    caption = f"Figure {number} — x" if number else ""
    return FigureEntry(number=number, caption=caption, page=page, crop_path=crop)


def test_figure_recall_needs_a_crop_paired_with_its_caption():
    records = [
        record(FRONT_MATTER, "Front matter", 6, figures=[figure(1, 6)]),
        record("5.2", "Frames", 16, figures=[figure(2, 16, crop=None), figure(None, 16)]),
        record("6.1", "Basics", 20, figures=[figure(3, 20)]),
    ]

    scores = figure_scores(records, REFERENCE_FIGURES, contents_ids={"5.2", "6.1", "6.3"})

    assert scores.recall == pytest.approx(2 / 4)


def test_figure_anchoring_needs_the_right_clause_and_page():
    records = [
        record(FRONT_MATTER, "Front matter", 6, figures=[figure(1, 6)]),
        record("5.1", "Misplaced", 16, figures=[figure(2, 16)]),
        record("6.1", "Basics", 20, figures=[figure(3, 21)]),  # wrong page
        record("6.3", "Stacking", 21, figures=[figure(4, 21, crop=None)]),  # caption only
    ]

    scores = figure_scores(records, REFERENCE_FIGURES, contents_ids={"5.2", "6.1", "6.3"})

    assert scores.anchoring == pytest.approx(2 / 4)


def test_a_figure_under_a_sub_clause_deeper_than_the_contents_anchors_to_its_listed_ancestor():
    records = [
        record("5.2.1", "Deeper", 16, figures=[figure(2, 16)]),
        record("6.1.4.2", "Deeper still", 20, figures=[figure(3, 20)]),
        record("6.30.1", "Sibling of a listed clause, not a child", 21, figures=[figure(4, 21)]),
    ]

    scores = figure_scores(records, REFERENCE_FIGURES, contents_ids={"5.2", "6.1", "6.3"})

    assert scores.anchoring == pytest.approx(2 / 4)


def test_a_figure_leaks_when_a_short_body_block_on_its_page_is_made_only_of_its_labels():
    labels: dict[FigureNumber, FigureLabels] = {
        10: FigureLabels(page=37, words={"STX", "K7", "Q3", "Z9", "arbiter", "lane"}),
        11: FigureLabels(page=37, words={"VX", "w1"}),
        12: FigureLabels(page=38, words={"LEN", "HDR"}),
    }
    records = [
        record(
            "6.6.11",
            "Packet layout",
            37,
            blocks=[
                Block(kind="text", markdown="**STX** K7 | Q3", page=37),  # leaked from 10
                Block(kind="text", markdown="The Q3 flag is sent high.", page=37),
                Block(kind="text", markdown="VX, w1 and a long tail of prose", page=37),
                Block(kind="text", markdown="LEN HDR", page=39),  # wrong page for 12
                Block(kind="table", markdown="| VX | w1 |", page=37),  # tables are not loose
            ],
        )
    ]

    assert figure_text_leakage(records, labels) == 1


GOLD = [
    ["Field", "Bits", "Value"],
    ["ID", "11", "any"],
    ["^", "1", "high"],
    ["Spare", "<", "<"],
]


def test_table_cells_are_compared_one_by_one_with_merged_cells_either_blank_or_repeated():
    exact = "| Field | Bits | Value |\n|---|---|---|\n| ID | 11 | any |\n| ID | 1 | **high** |\n| Spare | | |"
    one_wrong = "| Field | Bits | Value |\n|---|---|---|\n| ID | 11 | any |\n|  | 1 | low |\n| Spare | Spare | Spare |"
    missing_row = "| Field | Bits | Value |\n|:--|--:|---|\n| ID | 11 | any |\n| | 1 | high |"

    assert table_cell_accuracy(GOLD, exact) == pytest.approx(1.0)
    assert table_cell_accuracy(GOLD, one_wrong) == pytest.approx(11 / 12)
    assert table_cell_accuracy(GOLD, missing_row) == pytest.approx(9 / 12)


def test_a_table_with_extra_columns_is_penalised_for_the_cells_it_invented():
    wide = "| Field | Bits | Value | x |\n|---|---|---|---|\n| ID | 11 | any | x |\n| | 1 | high | x |\n| Spare | | | x |"

    assert table_cell_accuracy(GOLD, wide) == pytest.approx(12 / 16)


def test_the_best_matching_table_on_the_gold_page_is_scored():
    records = [
        record(
            "6.4",
            "Upper layer",
            22,
            blocks=[
                Block(kind="table", markdown="| a | b |\n|---|---|\n| c | d |", page=22),
                Block(kind="table", markdown="| Field | Bits | Value |\n|---|---|---|\n| ID | 11 | any |", page=22),
                Block(kind="table", markdown="| Field | Bits | Value |\n|---|---|---|\n| ID | 11 | any |\n| | 1 | high |\n| Spare | | |", page=23),
            ],
        )
    ]

    assert best_table_accuracy(records, GOLD, page=22) == pytest.approx(6 / 12)
    assert best_table_accuracy(records, GOLD, page=24) == 0.0


def test_word_ratio_compares_record_words_with_the_pdf_text_layer():
    records = [
        record(
            "1",
            "Purpose",
            7,
            blocks=[
                Block(kind="text", markdown="**One** two three.", page=7),
                Block(kind="table", markdown="| four | five |\n|---|---|", page=7),
            ],
        )
    ]

    assert word_ratio(records, pdf_words=10) == pytest.approx(5 / 10)


def test_an_extra_parsed_row_costs_only_its_own_cells_not_every_row_after_it():
    plain_gold = [["Field", "Bits"], ["ID", "11"], ["Spare", "4"], ["End", "1"]]
    extra_row = "| Field | Bits |\n|---|---|\n| Field | Bits |\n| ID | 11 |\n| Spare | 4 |\n| End | 1 |"

    assert table_cell_accuracy(plain_gold, extra_row) == pytest.approx(8 / 10)


def boxed(number: int, page: int, bbox) -> FigureEntry:
    return figure(number, page).model_copy(update={"bbox": bbox})


def test_a_crop_is_aligned_when_it_overlaps_its_own_figures_region():
    # Figure number -> (page, box) of its caption-anchored region.
    regions: dict[FigureNumber, tuple[int, BBox]] = {
        10: (37, (179, 286, 416, 337)),
        11: (37, (179, 383, 416, 434)),
        12: (37, (60, 480, 535, 530)),
        13: (37, (60, 577, 535, 627)),
    }
    records = [
        record(
            "6.6",
            "Layouts",
            37,
            figures=[
                boxed(10, 37, (178, 382, 417, 434)),  # cropped the next Figure down
                boxed(11, 37, (179, 380, 416, 440)),
                boxed(12, 37, (60, 470, 300, 530)),  # cut in half: IoU below 0.5
                figure(13, 37, crop=None),
            ],
        )
    ]

    assert figure_crop_alignment(records, regions) == pytest.approx(1 / 4)


def test_crop_alignment_is_not_measurable_without_crop_boxes():
    records = [record("6.6", "Layouts", 37, figures=[figure(10, 37)])]

    assert figure_crop_alignment(records, {10: (37, (0.0, 0.0, 10.0, 10.0))}) is None


def test_figure_gaps_count_uncaptioned_crops_and_name_captions_never_found():
    records = [
        record(FRONT_MATTER, "Front matter", 6, figures=[figure(1, 6), figure(None, 6)]),
        record("5.2", "Frames", 16, figures=[figure(2, 16, crop=None), figure(None, 16)]),
        record("6.1", "Basics", 20, figures=[figure(None, 20, crop=None)]),  # no crop: not a picture
    ]

    gaps = figure_gaps(records, REFERENCE_FIGURES)

    assert gaps.uncaptioned_crops == 2
    assert gaps.missing_captions == [3, 4]
