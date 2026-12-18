"""Traceable Conversion text: nothing invented, nothing lost (synthetic PDFs, no licensed content)."""

from pathlib import Path

import pymupdf

from bvp.conversion.records import Block, Cell, ClauseRecord, FigureEntry, Span
from bvp.conversion.text_layer import TextLayer, TextLine, load_text_layer
from bvp.conversion.traceability import PrintedCaption, check_traceability, with_formula_text
from specification_profiles import ISO

LEFT, RIGHT = 72.0, 523.0


def box(top: float, lines: int = 1) -> tuple[float, float, float, float]:
    """The box of ``lines`` printed lines starting at ``top``, as a parser would give it."""
    return (LEFT - 2, top - 1, RIGHT + 2, top + 14 * lines + 1)


def make_pdf(path: Path, pages: list[dict[float, str]]) -> Path:
    """One page per dict of {top: line}; each line printed in a 14 pt high row."""
    document = pymupdf.open()
    for lines in pages:
        page = document.new_page(width=595, height=842)
        for top, text in lines.items():
            page.insert_htmlbox(pymupdf.Rect(LEFT, top, RIGHT, top + 14), text, css="*{font-size:10px}")
    document.save(path)
    return path


def record(clause_id: str, heading_top: float, *blocks: Block, page: int = 1, figures=()) -> ClauseRecord:
    return ClauseRecord(
        clause_id=clause_id,
        title="",
        page_start=page,
        page_end=page,
        heading_provenance=[Span(page=page, bbox=box(heading_top))],
        blocks=list(blocks),
        figures=list(figures),
    )


def text(markdown: str, top: float, lines: int = 1, page: int = 1) -> Block:
    return Block(kind="text", markdown=markdown, page=page, provenance=[Span(page=page, bbox=box(top, lines))])


def check(tmp_path, pages, records, **kwargs):
    layer = load_text_layer(make_pdf(tmp_path / "s.pdf", pages))
    return check_traceability(records, layer, ISO, **kwargs)


def test_text_found_in_its_own_box_leaves_no_miss(tmp_path):
    report = check(
        tmp_path,
        [{100: "1 Scope", 120: "The frame shall be ﬁne-", 134: "grained and lossless."}],
        [record("1", 100, text("The frame shall be fine- grained and lossless.", 120, lines=2))],
    )

    assert report.misses == []
    assert (report.covered, report.lines) == (3, 3)
    assert report.substitutions["compatibility form"] >= 1


def test_a_changed_word_is_invented_and_located_in_its_clause(tmp_path):
    report = check(
        tmp_path,
        [{100: "1 Scope", 120: "The frame shall be sent."}],
        [record("1", 100, text("The frame should be sent.", 120))],
    )

    [miss] = report.misses
    assert (miss.kind, miss.page, miss.clause_id, miss.category) == ("invented", 1, "1", "genuinely invented")
    assert miss.box == box(120)


def test_a_line_outside_every_box_is_lost_in_the_clause_whose_span_holds_it(tmp_path):
    report = check(
        tmp_path,
        [
            {100: "Foreword text", 200: "1 Scope", 220: "Kept.", 240: "Dropped by the parser."},
            {100: "Dropped on the next page.", 200: "2 Terms", 220: "Also dropped."},
        ],
        [
            ClauseRecord(clause_id="front-matter", title="", page_start=1, page_end=1),
            record("1", 200, text("Kept.", 220)),
            record("2", 200, page=2),
        ],
    )

    lost = [(m.page, m.text, m.clause_id) for m in report.misses]
    assert lost == [
        (1, "Foreword text", "front-matter"),
        (1, "Dropped by the parser.", "1"),
        (2, "Dropped on the next page.", "1"),
        (2, "Also dropped.", "2"),
    ]
    assert {m.kind for m in report.misses} == {"lost"}


def test_running_headers_footers_and_page_numbers_are_excluded_and_counted(tmp_path):
    pages = [
        {30: "SPEC 1234-1:2024(en)", 100: f"{n} Clause", 800: f"© Example Org 2024 – All rights reserved", 815: str(n)}
        for n in (1, 2, 3)
    ]
    pages[1][45] = "A single line in the top margin"
    records = [record(str(n), 100, page=n) for n in (1, 2, 3)]

    report = check(tmp_path, pages, records)

    assert report.excluded == {"header or footer": 6, "page number": 3}
    [miss] = report.misses
    assert (miss.text, miss.category) == ("A single line in the top margin", "header or footer the rules missed")
    assert report.misses_found == 10


def test_a_minus_sign_written_as_a_hyphen_is_invented(tmp_path):
    report = check(
        tmp_path,
        [{100: "1 Scope", 120: "The offset is a − b."}],
        [record("1", 100, text("The offset is a - b.", 120))],
    )

    assert [(m.kind, m.category) for m in report.misses] == [("invented", "minus sign changed")]


def test_a_note_read_as_a_list_item_is_an_invented_list_marker(tmp_path):
    report = check(
        tmp_path,
        [{100: "1 Scope", 120: "NOTE 1 Explains.", 140: "— A real list item."}],
        [record("1", 100, text("- NOTE 1 Explains.", 120), text("- A real list item.", 140))],
    )

    assert [(m.text, m.category) for m in report.misses] == [
        ("- NOTE 1 Explains.", "informative block read as list item")
    ]


def test_table_cells_are_checked_one_by_one_and_the_caption_against_its_table(tmp_path):
    table = Block(
        kind="table",
        markdown="| SOF | 1 |",
        page=1,
        provenance=[Span(page=1, bbox=box(140, lines=2))],
        cells=[
            Cell(text="SOF", provenance=[Span(page=1, bbox=box(140))]),
            Cell(text="EOF", provenance=[Span(page=1, bbox=box(154))]),
        ],
        caption="Table 1 - Bits",
        caption_provenance=[Span(page=1, bbox=box(120))],
    )

    report = check(
        tmp_path,
        [{100: "1 Scope", 120: "Table 1 — Bits", 140: "SOF", 154: "ACK"}],
        [record("1", 100, table)],
    )

    assert [(m.kind, m.text) for m in report.misses] == [("invented", "EOF")]
    assert report.checked["table cells"] == 2
    assert report.checked["table captions"] == 1


def test_a_table_caption_read_as_a_heading_is_a_mislabelled_caption(tmp_path):
    table = Block(
        kind="table",
        markdown="| SOF |",
        page=1,
        provenance=[Span(page=1, bbox=box(140))],
        cells=[Cell(text="SOF", provenance=[Span(page=1, bbox=box(140))])],
    )

    report = check(
        tmp_path,
        [{100: "1 Scope", 120: "Table 2 — Bits", 140: "SOF"}],
        [record("1", 100, text("Table 2 — Bits", 120), table)],
    )

    assert [(m.kind, m.category, m.text) for m in report.misses] == [
        ("lost", "mislabelled caption", "Table 2 — Bits")
    ]


def test_figure_captions_are_checked_against_their_figure_entry(tmp_path):
    pages = [{100: "1 Scope", 300: "Figure 1 — Kept", 500: "Figure 2 — Dropped", 700: "Figure 3 — Changed"}]
    figures = [
        FigureEntry(number=1, caption="Figure 1 — Kept", page=1),
        FigureEntry(number=3, caption="Figure 3 — Altered", page=1),
    ]
    captions = [
        PrintedCaption(number=n, page=1, caption=pages[0][top], bbox=box(top))
        for n, top in ((1, 300), (2, 500), (3, 700))
    ]

    report = check(tmp_path, pages, [record("1", 100, figures=figures)], figure_captions=captions)

    assert [(m.kind, m.category, m.text) for m in report.misses] == [
        ("lost", "figure caption", "Figure 2 — Dropped"),
        ("invented", "figure caption", "Figure 3 — Altered"),
    ]
    assert report.excluded == {"figure caption": 3}


def test_text_inside_a_verified_figure_region_is_excluded(tmp_path):
    report = check(
        tmp_path,
        [{100: "1 Scope", 200: "Key", 214: "SOF start of frame"}],
        [record("1", 100)],
        figure_regions=[Span(page=1, bbox=box(200, lines=2))],
    )

    assert report.misses == []
    assert report.excluded == {"figure region": 2}


def test_the_contents_list_is_excluded(tmp_path):
    report = check(
        tmp_path,
        [{100: "Contents", 120: "1 Scope ........ 1", 134: "2 Terms ........ 2", 148: "3 Bits ........ 3"}],
        [ClauseRecord(clause_id="front-matter", title="", page_start=1, page_end=1)],
    )

    assert report.misses == []
    assert report.excluded == {"contents list": 4}


def test_a_formula_is_unchecked_but_counted_and_its_box_covers_its_lines(tmp_path):
    formula = Block(
        kind="formula", markdown="$$a^2$$", page=1, machine_transcribed=True,
        provenance=[Span(page=1, bbox=box(120))],
    )

    report = check(tmp_path, [{100: "1 Scope", 120: "a2"}], [record("1", 100, formula)])

    assert report.misses == []
    assert report.unchecked == {"formula LaTeX": 1}


def test_a_block_with_no_provenance_cannot_be_traced(tmp_path):
    untraced = Block(kind="text", markdown="From a parser with no boxes.", page=1)

    report = check(tmp_path, [{100: "1 Scope"}], [record("1", 100, untraced)])

    assert [(m.kind, m.category) for m in report.misses] == [("invented", "no provenance")]


def test_a_formula_block_keeps_the_plain_text_printed_in_its_box(tmp_path):
    formula = Block(
        kind="formula", markdown="$$a^2$$", page=1, machine_transcribed=True,
        provenance=[Span(page=1, bbox=box(120))],
    )
    layer = load_text_layer(make_pdf(tmp_path / "s.pdf", [{100: "1 Scope", 120: "a2 + b"}]))

    [kept] = with_formula_text([record("1", 100, formula)], layer)

    assert kept.blocks[0].text_layer == "a2 + b"
    assert kept.blocks[0].machine_transcribed


def test_a_clause_heading_is_checked_against_its_box(tmp_path):
    changed = record("1", 100).model_copy(update={"title": "Scape"})

    report = check(tmp_path, [{100: "1 Scope"}], [changed])

    assert [(m.kind, m.text) for m in report.misses] == [("invented", "1 Scape")]
    assert report.checked["headings"] == 1


def test_a_table_caption_below_its_table_is_attached(tmp_path):
    table = Block(
        kind="table", markdown="", page=1, provenance=[Span(page=1, bbox=box(120))],
        cells=[Cell(text="SOF", provenance=[Span(page=1, bbox=box(120))])],
        caption="Table 1 — Bits", caption_provenance=[Span(page=1, bbox=box(140))],
    )

    report = check(
        tmp_path,
        [{100: "1 Scope", 120: "SOF", 140: "Table 1 — Bits"}],
        [record("1", 100, table)],
    )

    assert [m for m in report.misses if m.category == "mislabelled caption"] == []


def test_a_table_caption_with_other_text_between_it_and_its_table_is_not_attached(tmp_path):
    table = Block(
        kind="table", markdown="| SOF |", page=1, provenance=[Span(page=1, bbox=box(160))],
        cells=[Cell(text="SOF", provenance=[Span(page=1, bbox=box(160))])],
        caption="Table 1 - Bits", caption_provenance=[Span(page=1, bbox=box(120))],
    )

    report = check(
        tmp_path,
        [{100: "1 Scope", 120: "Table 1 — Bits", 140: "A paragraph in between.", 160: "SOF"}],
        [record("1", 100, text("A paragraph in between.", 140), table)],
    )

    assert [(m.kind, m.category) for m in report.misses] == [("lost", "mislabelled caption")]
    assert report.covered == report.lines - 1


def table_of(*cells: Cell, top: float, lines: int) -> Block:
    return Block(
        kind="table", markdown="", page=1, cells=list(cells),
        provenance=[Span(page=1, bbox=box(top, lines=lines))],
    )


def test_a_printed_line_in_a_table_but_in_no_cell_is_a_dropped_table_cell(tmp_path):
    sof = Cell(text="SOF", provenance=[Span(page=1, bbox=box(140))])

    report = check(
        tmp_path,
        [{100: "1 Scope", 140: "SOF", 154: "ACK", 200: "Outside any table."}],
        [record("1", 100, table_of(sof, top=140, lines=2))],
    )

    assert [(m.kind, m.category, m.clause_id, m.text) for m in report.misses] == [
        ("lost", "dropped table cell", "1", "ACK"),
        ("lost", "genuinely lost", "1", "Outside any table."),
    ]
    assert report.covered == 2


def test_a_cell_without_a_box_covers_nothing(tmp_path):
    report = check(
        tmp_path,
        [{100: "1 Scope", 140: "SOF"}],
        [record("1", 100, table_of(Cell(text="SOF"), top=140, lines=1))],
    )

    assert [(m.kind, m.category) for m in report.misses] == [
        ("invented", "no provenance"),
        ("lost", "dropped table cell"),
    ]


def test_lines_inside_a_verified_table_are_excluded_and_counted(tmp_path):
    sof = Cell(text="SOF", provenance=[Span(page=1, bbox=box(140))])

    report = check(
        tmp_path,
        [{100: "1 Scope", 140: "SOF", 154: "ACK", 200: "Dropped."}],
        [record("1", 100, table_of(sof, top=140, lines=2))],
        table_regions=[Span(page=1, bbox=box(140, lines=2))],
    )

    assert [m.text for m in report.misses] == ["Dropped."]
    assert report.excluded == {"inside Verified Table": 2}
    assert report.misses_found == 2


def test_a_table_row_read_as_loose_text_is_still_dropped_from_its_table(tmp_path):
    sof = Cell(text="SOF", provenance=[Span(page=1, bbox=box(140))])

    report = check(
        tmp_path,
        [{100: "1 Scope", 140: "SOF", 154: "ACK"}],
        [record("1", 100, table_of(sof, top=140, lines=2), text("ACK", 154))],
    )

    assert [(m.category, m.text) for m in report.misses] == [("dropped table cell", "ACK")]


def test_characters_a_cell_dropped_from_its_line_are_lost(tmp_path):
    """Half a line in a cell used to count as all of it (Table 8's values lost their "b")."""
    half = Cell(text="SOF is sent", provenance=[Span(page=1, bbox=(70, 139, 124, 155))])

    report = check(
        tmp_path,
        [{100: "1 Scope", 140: "SOF is sent twice"}],
        [record("1", 100, table_of(half, top=140, lines=1))],
    )

    [miss] = [m for m in report.misses if m.kind == "lost"]
    assert (miss.category, miss.text) == ("dropped table cell", "twice")
    assert miss.box[0] > 120


def _line(page: int, text: str, bbox: tuple[float, float, float, float]) -> TextLine:
    chars = tuple((c, bbox) for c in text)
    return TextLine(
        page=page, text=text, bbox=bbox, chars=chars, scripts=("",) * len(text),
        prints=((10.0, bbox[3]),) * len(text),
    )


def test_a_margin_line_on_a_running_row_is_header_or_footer():
    pages = {
        1: [_line(1, "Spec 1234", (72, 20, 200, 34)), _line(1, "Companion", (400, 20, 500, 34)),
            _line(1, "1", (72, 100, 100, 114))],
        2: [_line(2, "Spec 1234", (72, 20, 200, 34))],
        3: [_line(3, "Spec 1234", (72, 20, 200, 34)), _line(3, "2", (72, 100, 100, 114))],
    }
    layer = TextLayer(pages=pages, sizes={p: (595.0, 842.0) for p in pages})
    records = [record("1", 100, page=1), record("2", 100, page=3)]

    report = check_traceability(records, layer, ISO)

    assert report.misses == []
    assert report.excluded == {"header or footer": 4}


def test_cover_and_back_page_margin_lines_are_excluded_and_counted():
    pages = {
        1: [_line(1, "Cover label", (72, 800, 200, 814))],
        2: [_line(2, "1", (72, 100, 100, 114))],
        3: [_line(3, "iso.org", (400, 800, 500, 814))],
    }
    layer = TextLayer(pages=pages, sizes={p: (595.0, 842.0) for p in pages})

    report = check_traceability([record("1", 100, page=2)], layer, ISO)

    assert report.misses == []
    assert report.excluded == {"cover or back page": 2}


def test_cover_page_does_not_hide_an_informative_label():
    pages = {
        1: [_line(1, "NOTE This note matters", (72, 800, 300, 814))],
        2: [_line(2, "1", (72, 100, 100, 114))],
    }
    layer = TextLayer(pages=pages, sizes={p: (595.0, 842.0) for p in pages})

    report = check_traceability([record("1", 100, page=2)], layer, ISO)

    assert [(m.kind, m.text) for m in report.misses] == [("lost", "NOTE This note matters")]
    assert report.excluded == {}


def test_cover_page_does_not_hide_a_verbal_form_obligation():
    pages = {
        1: [_line(1, "The value shall be 5.", (72, 800, 300, 814))],
        2: [_line(2, "1", (72, 100, 100, 114))],
    }
    layer = TextLayer(pages=pages, sizes={p: (595.0, 842.0) for p in pages})

    report = check_traceability([record("1", 100, page=2)], layer, ISO)

    assert [(m.kind, m.text) for m in report.misses] == [("lost", "The value shall be 5.")]
    assert report.excluded == {}


def test_a_heading_with_a_printed_trailing_dot_matches(tmp_path):
    report = check(
        tmp_path,
        [{100: "1.3. Core Semantics"}],
        [record("1.3", 100).model_copy(update={"title": "Core Semantics"})],
    )

    assert report.misses == []


def test_repeated_footer_outside_the_margin_band_is_excluded():
    pages = {
        p: [
            _line(p, str(p), (72, 100, 100, 114)),
            _line(p, "Fielding, et al.", (72, 729 + p * 0.2, 200, 743 + p * 0.2)),
            _line(p, "Page 14", (450, 729, 520, 743)),
        ]
        for p in (1, 2, 3)
    }
    layer = TextLayer(pages=pages, sizes={p: (595.0, 841.0) for p in pages})
    records = [record(str(p), 100, page=p) for p in pages]

    report = check_traceability(records, layer, ISO)

    assert report.misses == []
    assert report.excluded == {"header or footer": 6}


def test_a_dense_last_page_does_not_hide_a_lost_margin_line():
    page1 = [_line(1, "1", (72, 100, 100, 114))] + [
        _line(1, f"Body line {n}.", (72, 140 + n * 20, 300, 154 + n * 20)) for n in range(8)
    ]
    page2 = [_line(2, "See Annex B for details.", (72, 800, 300, 814))] + [
        _line(2, f"More body {n}.", (72, 500 + n * 20, 300, 514 + n * 20)) for n in range(8)
    ]
    pages = {1: page1, 2: page2}
    layer = TextLayer(pages=pages, sizes={p: (595.0, 842.0) for p in pages})

    report = check_traceability([record("1", 100, page=1)], layer, ISO)

    assert "See Annex B for details." in [m.text for m in report.misses]
    assert "cover or back page" not in report.excluded


def test_a_line_break_hyphen_matches_a_hyphenated_conversion(tmp_path):
    report = check(
        tmp_path,
        [{100: "1 Scope", 120: "an 8-", 134: "bit operand"}],
        [record("1", 100, text("an 8-bit operand", 120, lines=2))],
    )

    assert report.misses == []


def test_underscore_leader_lines_mark_a_contents_page():
    pages = {
        1: [
            _line(1, f"{n}.1 Title ____ {n}", (72, 100 + n * 20, 300, 114 + n * 20))
            for n in range(1, 4)
        ]
    }
    layer = TextLayer(pages=pages, sizes={1: (595.0, 842.0)})

    assert layer.is_contents_page(1)


def test_bullet_variant_glyphs_match_as_the_same_separator(tmp_path):
    report = check(
        tmp_path,
        [{100: "1 Scope", 120: "CP 401 · Ch. de Blandonnet 8"}],
        [record("1", 100, text("CP 401 • Ch. de Blandonnet 8", 120))],
    )

    assert report.misses == []
    assert report.substitutions["bullet variant"] >= 1


def test_a_flattened_subscript_is_a_miss(tmp_path):
    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((72, 110), "39E7", fontsize=10)
    page.insert_text((72 + pymupdf.get_text_length("39E7", fontsize=10), 112.5), "16", fontsize=7)
    document.save(tmp_path / "s.pdf")
    layer = load_text_layer(tmp_path / "s.pdf")

    flat = check_traceability([record("1", 600, text("39E7 16", 100))], layer, ISO)
    kept = check_traceability([record("1", 600, text("39E7<sub>16</sub>", 100))], layer, ISO)

    assert [m.category for m in flat.misses if "39E7" in m.text] == ["flattened script"]
    assert [m for m in kept.misses if "39E7" in m.text] == []
