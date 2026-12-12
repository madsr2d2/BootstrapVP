"""Subscripts and superscripts are read from the PDF, not guessed and not flattened."""

from pathlib import Path

import pymupdf
import pytest

from canary.conversion.records import Cell, Element, Span
from canary.conversion.scripts import with_scripts
from canary.conversion.text_layer import load_text_layer

PLAIN, SUB, SUP = (10, 0), (7, 2.5), (7, -3)


def make_layer(path: Path, *lines: list[tuple[str, tuple[float, float]]]):
    """A page whose lines, 40 pt apart from y=100, are runs of (text, (size, baseline shift))."""
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    for number, runs in enumerate(lines):
        x = 72.0
        for text, (size, shift) in runs:
            page.insert_text((x, 100 + 40 * number + shift), text, fontsize=size)
            x += pymupdf.get_text_length(text, fontsize=size)
    document.save(path)
    return load_text_layer(path)


def span(line: int = 0, lines: int = 1) -> Span:
    return Span(page=1, bbox=(70, 85 + 40 * line, 525, 110 + 40 * (line + lines - 1)))


def restored(layer, text: str, where: Span | None = None) -> str:
    [element] = with_scripts(
        [Element(kind="text", text=text, page=1, provenance=[where or span()])], layer
    )
    return element.text


QUANTUM = [("The quantum (t", PLAIN), ("q.min", SUB), (") is 1 t", PLAIN), ("q", SUB), (" long.", PLAIN)]


def test_the_text_layer_marks_subscripts_and_superscripts(tmp_path):
    layer = make_layer(tmp_path / "s.pdf", QUANTUM, [("39E7", PLAIN), ("16", SUB), (" = x", PLAIN), ("13", SUP), ("+1", PLAIN)])

    assert layer.text_in(1, span(0).bbox) == "The quantum (t<sub>q.min</sub>) is 1 t<sub>q</sub> long."
    assert layer.text_in(1, span(1).bbox) == "39E7<sub>16</sub> = x<sup>13</sup>+1"


def test_smaller_print_on_the_same_baseline_is_no_script(tmp_path):
    layer = make_layer(tmp_path / "s.pdf", [("Big ", PLAIN), ("small", (7, 0))])

    assert layer.text_in(1, span().bbox) == "Big small"


@pytest.mark.parametrize(
    ("converted", "expected"),
    [
        ("The quantum (t q.min ) is 1 t q long.", "The quantum (t<sub>q.min</sub>) is 1 t<sub>q</sub> long."),
        ("- The quantum (tq.min) is 1 tq long.", "- The quantum (t<sub>q.min</sub>) is 1 t<sub>q</sub> long."),
        # Not what is printed: left as it is, for the traceability check to report.
        ("The quantum (t q.max ) is 1 t q long.", "The quantum (t q.max ) is 1 t q long."),
    ],
)
def test_scripts_the_parser_flattened_are_restored_as_printed(tmp_path, converted, expected):
    layer = make_layer(tmp_path / "s.pdf", QUANTUM)

    assert restored(layer, converted) == expected


def test_text_without_scripts_is_kept_exactly(tmp_path):
    layer = make_layer(tmp_path / "s.pdf", [("No  scripts here", PLAIN)])

    assert restored(layer, "No scripts  here") == "No scripts  here"


def test_a_line_end_hyphen_does_not_hide_a_script(tmp_path):
    layer = make_layer(tmp_path / "s.pdf", [("The sub-lay-", PLAIN)], [("er takes t", PLAIN), ("q", SUB)])

    assert restored(layer, "The sub-lay- er takes t q", span(0, lines=2)) == "The sub-lay- er takes t<sub>q</sub>"


def test_a_text_printed_both_ways_in_its_box_is_not_guessed(tmp_path):
    layer = make_layer(tmp_path / "s.pdf", [("x2 x", PLAIN), ("2", SUP)])

    assert restored(layer, "x2") == "x2"


def test_a_tables_cells_grid_and_text_all_get_their_scripts(tmp_path):
    layer = make_layer(tmp_path / "s.pdf", [("1 t", PLAIN), ("q", SUB)], [("SJW", PLAIN)])
    table = Element(
        kind="table", page=1, text="Table 1\n\n| 1 t q | < |", caption="Table 1", provenance=[span(0, lines=2)],
        cells=[Cell(text="1 t q", provenance=[span(0)]), Cell(text="SJW", provenance=[span(1)])],
        grid=[["1 t q", "<"], ["SJW", ""]],
    )

    [fixed] = with_scripts([table], layer)

    assert [c.text for c in fixed.cells] == ["1 t<sub>q</sub>", "SJW"]
    assert fixed.grid == [["1 t<sub>q</sub>", "<"], ["SJW", ""]]
    assert fixed.text == (
        "Table 1\n\n| 1 t<sub>q</sub> | 1 t<sub>q</sub> |\n| --- | --- |\n| SJW |  |"
    )


def test_a_box_that_cuts_off_its_text_still_gets_the_scripts_printed_on_the_page(tmp_path):
    """The traceability check reports the box; the value must be right all the same."""
    layer = make_layer(tmp_path / "s.pdf", QUANTUM, [("x2 x", PLAIN), ("2", SUP)])
    cut_off = Span(page=1, bbox=(70, 85, 180, 110))

    assert restored(layer, "The quantum (t q.min ) is 1 t q long.", cut_off) == (
        "The quantum (t<sub>q.min</sub>) is 1 t<sub>q</sub> long."
    )
    assert restored(layer, "t q", Span(page=1, bbox=(300, 400, 320, 410))) == "t q"  # too short to trust
