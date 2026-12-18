"""The Table registry: every Table part, each caption paired with the grid below it."""

from bvp.conversion.records import Span
from bvp.conversion.table_registry import attach_table_captions, build_table_registry
from bvp.conversion.text_layer import load_text_layer
from table_fixtures import box, clause, make_pdf, table, text
from specification_profiles import ISO

BITS = [["SOF", "1"]]


def layer_of(tmp_path, *pages):
    return load_text_layer(make_pdf(tmp_path / "s.pdf", list(pages)))


def test_each_printed_caption_is_paired_with_the_grid_directly_below_it(tmp_path):
    layer = layer_of(
        tmp_path,
        {100: "1 Scope", 120: "Table 1 — Bits", 140: "SOF 1", 200: "Table A.2 — Modes", 220: "EOF 7"},
        {100: "Table 1 (continued)", 120: "ACK 2"},
    )
    records = [
        # The parser read the first caption as loose text, and lost the third.
        clause("1", 100, text("Table 1 - Bits", 120), table(BITS, 140),
               table([["EOF", "7"]], 220, caption=("Table A.2 - Modes", 200)),
               table([["ACK", "2"]], 120, page=2)),
    ]

    registry = build_table_registry(records, layer, ISO)

    assert [(t.key, t.caption, t.clause_id, t.page, t.grid) for t in registry] == [
        ("Table 1", "Table 1 — Bits", "1", 1, BITS),
        ("Table A.2", "Table A.2 — Modes", "1", 1, [["EOF", "7"]]),
        ("Table 1 (continued)", "Table 1 (continued)", "1", 2, [["ACK", "2"]]),
    ]
    assert registry[0].box == box(140)


def test_a_caption_with_no_grid_directly_below_it_is_a_table_with_no_grid(tmp_path):
    layer = layer_of(
        tmp_path,
        {100: "1 Scope", 120: "Table 1 — Bits", 140: "A paragraph in between.", 160: "SOF 1"},
    )
    records = [clause("1", 100, text("A paragraph in between.", 140), table(BITS, 160))]

    captioned, uncaptioned = build_table_registry(records, layer, ISO)

    assert (captioned.key, captioned.clause_id, captioned.box, captioned.grid) == ("Table 1", "1", None, [])
    assert (uncaptioned.key, uncaptioned.caption, uncaptioned.grid) == ("1 #1", "", BITS)


def test_uncaptioned_tables_are_keyed_by_their_clause_and_order_in_it(tmp_path):
    layer = layer_of(tmp_path, {100: "1 Scope", 120: "SOF 1", 200: "EOF 7", 300: "2 Terms", 320: "ACK 2"})
    records = [
        clause("1", 100, table(BITS, 120), table([["EOF", "7"]], 200)),
        clause("2", 300, table([["ACK", "2"]], 320)),
    ]

    assert [t.key for t in build_table_registry(records, layer, ISO)] == ["1 #1", "1 #2", "2 #1"]


def test_the_cover_and_the_contents_list_hold_no_tables(tmp_path):
    contents = {100: "1 Scope ........ 1", 114: "Table 1 — Bits ........ 2", 128: "3 Bits ........ 3"}
    layer = layer_of(tmp_path, {100: "Cover 1"}, contents, {100: "Foreword 1"})
    front = clause("front-matter", 0, table(BITS, 100), table(BITS, 100, page=2), table(BITS, 100, page=3))
    front = front.model_copy(update={"heading_provenance": []})

    assert [(t.key, t.page) for t in build_table_registry([front], layer, ISO)] == [("front-matter #1", 3)]


def test_a_caption_read_as_a_heading_is_attached_to_its_grid_and_dropped(tmp_path):
    layer = layer_of(
        tmp_path, {100: "1 Scope", 120: "Table 1 — Bits", 140: "SOF 1", 160: "Table 1 shows the bits."}
    )
    records = [
        clause("1", 100, text("Table 1 - Bits", 120), table(BITS, 140), text("Table 1 shows the bits.", 160))
    ]

    [record] = attach_table_captions(records, layer, ISO)

    grid, prose = record.blocks
    assert grid.caption == "Table 1 - Bits"
    assert [s.bbox for s in grid.caption_provenance] == [box(120)]
    assert grid.markdown == "Table 1 - Bits\n\n| SOF | 1 |\n| --- | --- |"
    assert prose.markdown == "Table 1 shows the bits."


def test_an_embedded_caption_row_is_lifted_out_of_its_table(tmp_path):
    layer = layer_of(tmp_path, {100: "1 Scope", 126: "Table 1 — Bits", 140: "SOF 1", 154: "ACK 2"})
    swallowing = table([["Table 1 — Bits", ""], ["SOF", "1"], ["ACK", "2"]], 118)
    [record] = attach_table_captions([clause("1", 100, swallowing)], layer, ISO)
    [block] = record.blocks

    assert block.caption == "Table 1 — Bits"
    assert [s.page for s in block.caption_provenance] == [1]
    assert block.grid == [["SOF", "1"], ["ACK", "2"]]
    assert [cell.text for cell in block.cells] == ["SOF", "1", "ACK", "2"]
    assert block.markdown == "Table 1 — Bits\n\n| SOF | 1 |\n| --- | --- |\n| ACK | 2 |"
    assert block.provenance[0].bbox[1] >= block.caption_provenance[0].bbox[3]


def test_a_caption_row_at_the_bottom_of_a_grid_is_lifted_too(tmp_path):
    layer = layer_of(tmp_path, {100: "1 Scope", 118: "SOF 1", 132: "ACK 2", 146: "Table 1 — Bits"})
    swallowing = table([["SOF", "1"], ["ACK", "2"], ["Table 1 — Bits", ""]], 118)
    [record] = attach_table_captions([clause("1", 100, swallowing)], layer, ISO)
    [block] = record.blocks

    assert block.caption == "Table 1 — Bits"
    assert block.grid == [["SOF", "1"], ["ACK", "2"]]
    assert block.provenance[0].bbox[3] <= block.caption_provenance[0].bbox[1]


def test_a_caption_row_is_lifted_when_a_later_row_has_a_vertical_merge(tmp_path):
    layer = layer_of(tmp_path, {100: "1 Scope", 126: "Table 1 — Bits", 140: "SOF 1", 154: "ACK 2"})
    swallowing = table([["Table 1 — Bits", ""], ["SOF", "1"], ["^", "2"]], 118)

    [record] = attach_table_captions([clause("1", 100, swallowing)], layer, ISO)
    [block] = record.blocks

    assert block.caption == "Table 1 — Bits"
    assert block.grid == [["SOF", "1"], ["^", "2"]]


def test_a_caption_cell_without_provenance_is_dropped_with_its_row(tmp_path):
    layer = layer_of(tmp_path, {100: "1 Scope", 126: "Table 1 — Bits", 140: "SOF 1", 154: "ACK 2"})
    swallowing = table([["Table 1 — Bits", ""], ["SOF", "1"], ["ACK", "2"]], 118)
    swallowing = swallowing.model_copy(update={
        "cells": [
            cell.model_copy(update={"provenance": []})
            if cell.text.startswith("Table 1") else cell
            for cell in swallowing.cells
        ]
    })

    [record] = attach_table_captions([clause("1", 100, swallowing)], layer, ISO)
    [block] = record.blocks

    assert block.caption == "Table 1 — Bits"
    assert [cell.text for cell in block.cells] == ["SOF", "1", "ACK", "2"]


def test_a_wrapped_caption_row_keeps_all_its_printed_text(tmp_path):
    layer = layer_of(
        tmp_path, {100: "1 Scope", 126: "Table 1 — Bits", 140: "continued", 154: "SOF 1", 168: "ACK 2"}
    )
    swallowing = table([["Table 1 — Bits continued", ""], ["SOF", "1"], ["ACK", "2"]], 118)
    swallowing = swallowing.model_copy(update={
        "cells": [
            cell.model_copy(update={"provenance": [Span(page=1, bbox=box(126, lines=2))]})
            if cell.text.startswith("Table 1") else cell
            for cell in swallowing.cells
        ]
    })

    [record] = attach_table_captions([clause("1", 100, swallowing)], layer, ISO)
    [block] = record.blocks

    assert block.caption == "Table 1 — Bits continued"
    assert block.grid == [["SOF", "1"], ["ACK", "2"]]
    assert [cell.text for cell in block.cells] == ["SOF", "1", "ACK", "2"]


def test_a_caption_with_no_grid_below_it_stays_where_it_is(tmp_path):
    layer = layer_of(tmp_path, {100: "1 Scope", 120: "Table 1 — Bits"})
    records = [clause("1", 100, text("Table 1 - Bits", 120))]

    assert attach_table_captions(records, layer, ISO) == records


def test_a_caption_inside_its_grids_box_names_that_grid(tmp_path):
    layer = layer_of(tmp_path, {100: "1 Scope", 126: "Table 1 — Bits", 140: "SOF 1", 154: "ACK 2"})
    swallowing = table([["Table 1 — Bits", ""], ["SOF", "1"], ["ACK", "2"]], 118)
    attached = swallowing.model_copy(
        update={"caption": "Table 1 - Bits", "caption_provenance": [Span(page=1, bbox=box(126))]}
    )

    for block in (swallowing, attached):
        registry = build_table_registry([clause("1", 100, block)], layer, ISO)
        assert [(t.key, len(t.grid)) for t in registry] == [("Table 1", 3)]


def test_a_caption_with_no_grid_does_not_take_the_next_tables_grid(tmp_path):
    layer = layer_of(tmp_path, {100: "1 Scope", 120: "Table 5 — Lost", 160: "Table 6 — Bits", 180: "SOF 1"})
    attached = table(BITS, 180, caption=("Table 6 - Bits", 160))

    for block in (attached, table(BITS, 180)):  # its caption attached, or lost by the parser
        registry = build_table_registry([clause("1", 100, block)], layer, ISO)
        assert [(t.key, t.grid) for t in registry] == [("Table 5", []), ("Table 6", BITS)]
