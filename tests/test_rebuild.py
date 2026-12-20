"""Tables and formulas are rebuilt from the PDF's lines and characters, or left alone."""

from pathlib import Path

import pymupdf
import pytest

from bvp.conversion.rebuild import rebuild_counts, rebuilt_records
from bvp.conversion.rebuild_formulas import rebuilt_latex, same_latex
from bvp.conversion.rebuild_tables import rebuilt_grid, same_grid
from bvp.conversion.records import Element, Span
from bvp.conversion.table_registry import build_table_registry
from bvp.conversion.table_review import TableVerdict, fingerprint, table_status
from bvp.conversion.text_layer import load_text_layer
from specification_profiles import ISO

BOX = (70.0, 90.0, 500.0, 260.0)


def draw(path: Path, texts=(), lines=()):
    """A page with each (x, baseline, text[, size]) and each line (x0, y0, x1, y1)."""
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    for x, y, text, *size in texts:
        page.insert_text((x, y), text, fontsize=size[0] if size else 10)
    for x0, y0, x1, y1 in lines:
        page.draw_line((x0, y0), (x1, y1))
    document.save(path)
    return load_text_layer(path)


def grid_of(layer, box=BOX):
    found = rebuilt_grid(layer, 1, box)
    return found and found[0]


# Three columns and three rows; "Field" spans two rows, "Bits" two columns.
MERGED_LINES = [
    (80, 100, 380, 100), (180, 120, 380, 120), (80, 140, 380, 140), (80, 160, 380, 160),
    (80, 100, 80, 160), (180, 100, 180, 160), (280, 120, 280, 160), (380, 100, 380, 160),
]
MERGED_TEXT = [
    (85, 114, "Field"), (185, 114, "Bits"), (185, 134, "CC"), (285, 134, "FD"),
    (85, 154, "DLC"), (185, 154, "4"), (285, 154, "t"), (288, 157, "q", 7),
]


def test_ruled_lines_give_the_cells_the_merges_and_the_scripts(tmp_path):
    layer = draw(tmp_path / "s.pdf", MERGED_TEXT, MERGED_LINES)

    assert grid_of(layer) == [
        ["Field", "Bits", "<"], ["^", "CC", "FD"], ["DLC", "4", "t<sub>q</sub>"],
    ]


def test_a_line_drawn_twice_makes_no_row(tmp_path):
    layer = draw(tmp_path / "s.pdf", MERGED_TEXT, [*MERGED_LINES, (80, 143, 380, 143)])

    grid = grid_of(layer)

    assert grid is not None and [row[0] for row in grid] == ["Field", "^", "DLC"]


def test_lines_that_bound_no_rectangles_give_no_grid(tmp_path):
    # The lines bound an L, not a rectangle: no grid can hold it.
    lines = [line for line in MERGED_LINES if line not in ((180, 120, 380, 120), (280, 120, 280, 160))]
    layer = draw(tmp_path / "s.pdf", MERGED_TEXT, [*lines, (280, 120, 380, 120), (280, 100, 280, 120)])

    assert grid_of(layer) is None


def test_columns_with_no_lines_are_told_apart_by_the_blank_between_them(tmp_path):
    layer = draw(tmp_path / "s.pdf", [
        (80, 110, "ACK"), (200, 110, "acknowledgement"),
        (80, 130, "LLC"), (200, 130, "logical link"), (200, 144, "control"),
        (200, 164, "="), (300, 164, "x"), (300, 110, "y"),
    ])

    assert grid_of(layer) == [
        ["ACK", "acknowledgement", "y"], ["LLC", "logical link control", ""], ["", "=", "x"],
    ]


def test_one_column_of_text_is_no_table(tmp_path):
    assert grid_of(draw(tmp_path / "s.pdf", [(80, 110, "Just a line"), (80, 130, "and one")])) is None


def test_merged_text_may_be_repeated_or_marked_but_not_left_out():
    assert same_grid([["a", "<"], ["b", "c"]], [["a", "a"], ["b", "c"]])
    assert not same_grid([["a", "<"], ["b", "c"]], [["a", ""], ["b", "c"]])


# t_bit < (SJW(N) / (2 x 10)) - 1   (3)
FORMULA = [
    (80, 120, "t"), (83, 123, "bit", 7), (95, 120, "<"),
    (112, 112, "SJW"), (134, 112, "("), (138, 112, "N"), (146, 112, ")"),
    (112, 128, "2"), (122, 128, "×"), (132, 128, "10"),
    (160, 120, "-"), (168, 120, "x"), (173, 116, "2", 7), (450, 120, "(3)"),
]
BAR = [(110, 117, 152, 117)]
FORMULA_BOX = (75.0, 95.0, 480.0, 140.0)


def test_a_formula_is_read_from_where_its_characters_stand(tmp_path):
    layer = draw(tmp_path / "s.pdf", FORMULA, BAR)

    assert rebuilt_latex(layer, 1, FORMULA_BOX) == (
        r"t_{\text{bit}} < \frac{\mathit{SJW}(N)}{2 \times 10} - x^{2} \tag{3}"
    )


def test_a_fraction_inside_a_fraction_is_read_too(tmp_path):
    layer = draw(
        tmp_path / "s.pdf",
        [(100, 110, "a"), (92, 130, "b"), (102, 130, "+"), (115, 123, "c"), (115, 138, "d")],
        [(90, 115, 125, 115), (112, 127, 122, 127)],
    )

    assert rebuilt_latex(layer, 1, FORMULA_BOX) == r"\frac{a}{b + \frac{c}{d}}"


@pytest.mark.parametrize(
    ("texts", "lines"),
    [
        ([(80, 120, "a"), (90, 120, "§"), (100, 120, "b")], []),  # a sign with no rule
        ([(80, 110, "a"), (90, 130, "b")], []),  # two lines, no bar
        ([(80, 110, "a")], [(78, 115, 90, 115)]),  # a bar over nothing
        ([(80, 120, "a"), (90, 120, "b")], [(87, 105, 87, 125)]),  # a line down
    ],
)
def test_a_formula_no_rule_covers_is_not_rebuilt(tmp_path, texts, lines):
    assert rebuilt_latex(draw(tmp_path / "s.pdf", texts, lines), 1, FORMULA_BOX) is None


def element(kind, text: str, box=BOX, **changes) -> Element:
    return Element(kind=kind, text=text, page=1, provenance=[Span(page=1, bbox=box)], **changes)


HEADING = element("heading", "5 Bits", (70, 60, 200, 80))


def test_what_the_parser_read_wrong_is_replaced_and_kept_beside_it(tmp_path):
    layer = draw(tmp_path / "s.pdf", MERGED_TEXT, MERGED_LINES)
    wrong = element("table", "| Field Bits |", grid=[["Field Bits"]])
    loose = element("text", "DLC 4", (84, 144, 300, 158))

    [record] = rebuilt_records([HEADING, wrong, loose], layer, ISO)

    [block] = record.blocks
    assert (block.source, block.replaced) == ("pdf", "| Field Bits |")
    assert not block.agreed
    assert block.grid[1] == ["^", "CC", "FD"]
    assert rebuild_counts([record]) == {
        "tables_rebuilt": 1, "tables": 1, "formulas_rebuilt": 0, "formulas": 0,
    }


def test_what_the_parser_read_right_stays_as_it_is(tmp_path):
    layer = draw(tmp_path / "s.pdf", MERGED_TEXT, MERGED_LINES)
    grid = [["Field", "Bits", "Bits"], ["Field", "CC", "FD"], ["DLC", "4", "t<sub>q</sub>"]]

    [record] = rebuilt_records([HEADING, element("table", "| right |", grid=grid)], layer, ISO)

    assert (record.blocks[0].source, record.blocks[0].grid) == ("parser", grid)
    assert record.blocks[0].agreed  # two readings agree: no human check needed (ADR 0017)


def test_a_parser_grid_keeps_the_rule_cell_boxes_for_tracing(tmp_path):
    layer = draw(tmp_path / "s.pdf", MERGED_TEXT, MERGED_LINES)
    grid = [["Field", "Bits", "Bits"], ["Field", "CC", "FD"], ["DLC", "4", "t<sub>q</sub>"]]
    rebuilt = rebuilt_grid(layer, 1, BOX)
    assert rebuilt is not None
    cells = rebuilt[1]
    tight = element("table", "| right |", grid=grid)
    tight = tight.model_copy(update={
        "cells": [cell.model_copy(update={"provenance": [Span(page=1, bbox=(0, 0, 1, 1))]})
                  for cell in cells]
    })

    [record] = rebuilt_records([HEADING, tight], layer, ISO)
    block = record.blocks[0]

    assert block.source == "parser"
    assert block.cells == cells
    assert all(cell.provenance[0].bbox != (0, 0, 1, 1) for cell in block.cells)


@pytest.mark.parametrize(("extra", "source"), [([], "pdf"), ([(155, 108, "§")], "parser")])
def test_a_formula_is_the_models_only_where_the_rules_refuse(tmp_path, extra, source):
    layer = draw(tmp_path / "s.pdf", [*FORMULA, *extra], BAR)

    [record] = rebuilt_records([HEADING, element("formula", "$$t b i t$$", FORMULA_BOX)], layer, ISO)

    [block] = record.blocks
    assert (block.source, block.machine_transcribed) == (source, source == "parser")
    assert (block.markdown == "$$t b i t$$") == (source == "parser")


def test_cells_a_human_wrote_stand_for_a_grid_rebuilt_to_say_the_same(tmp_path):
    layer = draw(tmp_path / "s.pdf", MERGED_TEXT, MERGED_LINES)
    [now] = build_table_registry(
        rebuilt_records([HEADING, element("table", "", grid=[["Field Bits"]])], layer, ISO), layer, ISO
    )
    before = now.model_copy(update={"grid": [["Field Bits"]]})
    written = [["Field", "Bits", "Bits"], ["Field", "CC", "FD"], ["DLC", "4", "t<sub>q</sub>"]]

    def status(cells):
        verdict = TableVerdict(
            key=now.key, fingerprint=fingerprint(before), correct=False, cells=cells, reviewed_at="now"
        )
        return table_status(now, {now.key: verdict})

    assert status(written) == "verified"
    assert status([*written[:2], ["DLC", "5", "t<sub>q</sub>"]]) == "stale"


def test_thin_filled_boxes_work_as_table_borders_and_fraction_bars(tmp_path):
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    for x, y, text, *size in MERGED_TEXT:
        page.insert_text((x, y), text, fontsize=size[0] if size else 10)
    for x0, y0, x1, y1 in MERGED_LINES:
        rect = (
            pymupdf.Rect(x0, y0 - 0.5, x1, y0 + 0.5)
            if y0 == y1
            else pymupdf.Rect(x0 - 0.5, y0, x0 + 0.5, y1)
        )
        page.draw_rect(rect, color=None, fill=(0, 0, 0))

    page2 = document.new_page(width=595, height=842)
    for x, y, text, *size in FORMULA:
        page2.insert_text((x, y), text, fontsize=size[0] if size else 10)
    for x0, y0, x1, _y1 in BAR:
        page2.draw_rect(pymupdf.Rect(x0, y0 - 0.4, x1, y0 + 0.4), color=None, fill=(0, 0, 0))

    pdf = tmp_path / "thin-boxes.pdf"
    document.save(pdf)
    layer = load_text_layer(pdf)

    assert grid_of(layer) == [
        ["Field", "Bits", "<"], ["^", "CC", "FD"], ["DLC", "4", "t<sub>q</sub>"],
    ]
    assert rebuilt_latex(layer, 2, FORMULA_BOX) == (
        r"t_{\text{bit}} < \frac{\mathit{SJW}(N)}{2 \times 10} - x^{2} \tag{3}"
    )


def test_partial_vertical_rules_without_outer_borders_are_refused(tmp_path):
    # LaTeX tabular{c|c|c} has internal vertical rules only: outer columns stand outside them.
    lines = [
        (80, 100, 320, 100), (80, 120, 320, 120), (80, 140, 320, 140),
        (160, 100, 160, 140), (240, 100, 240, 140),
    ]
    texts = [
        (90, 114, "Left"), (170, 114, "Mid"), (250, 114, "Right"),
        (90, 134, "1"), (170, 134, "2"), (250, 134, "3"),
    ]
    layer = draw(tmp_path / "partial.pdf", texts, lines)

    assert grid_of(layer) is None


@pytest.mark.parametrize(
    ("parser", "agreed"),
    [
        (r"$$t _ { b i t } < \frac { S J W ( N ) } { 2 \times 1 0 } - x ^ { 2 }$$", True),
        (r"$$t _ { b i t } < \frac { S J W ( N ) } { 2 \times 1 0 } - x$$", False),  # x² lost
        (r"$$t b i t \prec \frac { S J W ( N ) } { 2 \times 1 0 } - x ^ { 2 }$$", False),
    ],
)
def test_a_formula_both_readings_agree_on_needs_no_human_check(tmp_path, parser, agreed):
    layer = draw(tmp_path / "s.pdf", FORMULA, BAR)

    [record] = rebuilt_records([HEADING, element("formula", parser, FORMULA_BOX)], layer, ISO)

    assert record.blocks[0].agreed is agreed


def test_latex_readings_agree_when_only_markup_differs():
    assert same_latex(r"t_{\text{node\_A}} \tag{2}", r"$$t _ { \mathrm {node_A} }$$")
    assert same_latex(r"\left( a \right) \, b", r"(a)b")
    assert not same_latex(r"t_{\text{PWM}}", r"t_{PW}")
    assert not same_latex(r"a < b", r"a \leq b")
