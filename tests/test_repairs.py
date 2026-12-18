"""Repairs put back what the PDF prints, under exact conditions, and record themselves."""

from pathlib import Path

import pymupdf

from bvp.conversion.records import Block, Cell, ClauseRecord, FigureEntry, Span
from bvp.conversion.repairs import repair_misses, without_running_lines
from bvp.conversion.text_layer import load_text_layer
from bvp.conversion.traceability import PrintedCaption, check_traceability
from specification_profiles import ISO


def make_layer(path: Path, *lines: tuple[float, str]):
    """A page printing each (x, text) on its own line, 20 pt apart from y=100."""
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    for number, (x, text) in enumerate(lines):
        page.insert_text((x, 100 + 20 * number), text, fontsize=10)
    document.save(path)
    return load_text_layer(path)


def box(first: int, last: int | None = None, x0: float = 70, x1: float = 525) -> list[Span]:
    last = first if last is None else last
    return [Span(page=1, bbox=(x0, 88 + 20 * first, x1, 104 + 20 * last))]


def record(*blocks: Block, clause_id="5", figures=(), line=0) -> ClauseRecord:
    return ClauseRecord(
        clause_id=clause_id, title="T", page_start=1, page_end=1,
        heading_provenance=box(line), blocks=list(blocks), figures=list(figures),
    )


def text(markdown: str, where: list[Span]) -> Block:
    return Block(kind="text", markdown=markdown, page=1, provenance=where)


HEADING = (72, "5 T")


def test_a_note_read_as_a_list_item_becomes_an_informative_block(tmp_path):
    layer = make_layer(tmp_path / "s.pdf", HEADING, (72, "NOTE 1 Nodes may sleep."))

    [fixed] = repair_misses([record(text("- NOTE 1 Nodes may sleep.", box(1)))], layer, [], ISO)

    [note] = fixed.blocks
    assert (note.markdown, note.informative) == ("NOTE 1 Nodes may sleep.", True)
    assert note.repairs == ["list marker removed"]
    assert check_traceability([fixed], layer, ISO).misses == []


def test_a_list_marker_the_pdf_prints_is_kept_even_just_outside_the_box(tmp_path):
    layer = make_layer(tmp_path / "s.pdf", HEADING, (72, "- inside"), (60, "- outside"))
    blocks = [text("- inside", box(1)), text("- outside", box(2, x0=64))]

    [same] = repair_misses([record(*blocks)], layer, [], ISO)

    assert same.blocks == blocks


def test_a_list_item_whose_text_is_not_printed_there_stays_a_miss(tmp_path):
    layer = make_layer(tmp_path / "s.pdf", HEADING, (72, "NOTE 1 Nodes may sleep."))
    wrong = record(text("- NOTE 1 Nodes shall sleep.", box(1)))

    assert repair_misses([wrong], layer, [], ISO) == [wrong]


SPLIT = [HEADING, (72, "- Remote service"), (90, "This is used to ask for a node to send"), (90, "without a connection.")]


def test_a_paragraph_split_over_two_overlapping_blocks_is_made_whole(tmp_path):
    layer = make_layer(tmp_path / "s.pdf", *SPLIT, (72, "Next."))
    broken = record(
        text("This is used to ask for a node to send", box(2, x0=88)),
        text("- Remote service without a connection.", box(1, 3, x1=200)),
        text("Next.", box(4)),
    )

    [fixed] = repair_misses([broken], layer, [], ISO)

    assert [b.markdown for b in fixed.blocks] == [
        "- Remote service This is used to ask for a node to send without a connection.", "Next.",
    ]
    assert [b.repairs for b in fixed.blocks] == [["interleaved lines rejoined"], []]
    assert check_traceability([fixed], layer, ISO).misses == []


def test_overlapping_blocks_that_do_not_hold_all_that_is_printed_stay_as_they_are(tmp_path):
    layer = make_layer(tmp_path / "s.pdf", *SPLIT)
    broken = record(
        text("This is used to ask for a node", box(2, x0=88)),
        text("- Remote service without a connection.", box(1, 3, x1=200)),
    )

    assert repair_misses([broken], layer, [], ISO) == [broken]


def test_a_dropped_figure_caption_names_its_figure_in_the_clause_that_prints_it(tmp_path):
    layer = make_layer(
        tmp_path / "s.pdf", HEADING, (72, "Figure 2 - A"), (72, "Figure 3 - B"), (72, "6 T")
    )
    captions = [
        PrintedCaption(number=n, page=1, caption=f"Figure {n} - {c}", bbox=box(n - 1)[0].bbox)
        for n, c in ((2, "A"), (3, "B"))
    ]
    known = FigureEntry(number=3, caption="Figure 3 - B", page=1)

    five, six = repair_misses(
        [record(figures=[known]), record(clause_id="6", line=3)], layer, captions, ISO
    )

    assert five.figures == [
        FigureEntry(number=2, caption="Figure 2 - A", page=1, repairs=["caption restored"]), known,
    ]
    assert six.figures == []


def test_a_table_cell_with_joined_bullets_is_split_back(tmp_path):
    layer = make_layer(
        tmp_path / "s.pdf",
        HEADING,
        (140, "•"),
        (158, "First item"),
        (140, "•"),
        (158, "Second item"),
    )
    span = box(1, 4, x0=134)
    cell = Cell(text="· First item · Second item", provenance=span)
    table = Block(
        kind="table", markdown="", page=1, provenance=span, cells=[cell],
        grid=[["· First item · Second item"]],
    )
    profile = ISO.model_copy(update={"list_glyphs": "·•"})

    [fixed] = repair_misses([record(table)], layer, [], profile)

    [cell] = fixed.blocks[0].cells
    assert cell.text == "- First item\n- Second item"
    assert fixed.blocks[0].repairs == ["cell bullets split"]
    assert check_traceability([fixed], layer, profile).misses == []


def test_a_running_header_is_no_text_but_the_same_words_in_a_sentence_are(tmp_path):
    document = pymupdf.open()
    for number in range(1, 5):
        page = document.new_page(width=595, height=842)
        page.insert_text((72, 40), f"DOOR {number}:2024", fontsize=10)
        page.insert_text((72, 120), "DOOR 7:2024", fontsize=10)
        page.insert_text((72, 60), f"Only on page {'one two three four'.split()[number - 1]}.", fontsize=10)
    document.save(tmp_path / "a.pdf")
    layer = load_text_layer(tmp_path / "a.pdf")
    header, body, once = (
        text(words, [Span(page=1, bbox=(70, y - 12, 525, y + 4))])
        for words, y in (("DOOR 1:2024", 40), ("DOOR 7:2024", 120), ("Only on page one.", 60))
    )

    [own], left_out = without_running_lines([record(header, body, once)], layer)

    assert [b.markdown for b in own.blocks] == ["DOOR 7:2024", "Only on page one."]
    assert left_out == {"DOOR #:#": 1}
