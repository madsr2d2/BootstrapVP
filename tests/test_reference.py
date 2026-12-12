"""Conversion scoring's yardstick, built from the PDF's own raw page text."""

from canary.evaluation.reference import ReferenceFigure, TocEntry, build_reference
from specification_profiles import ISO

CONTENTS = "\n".join(
    [
        "Doc header",
        "Foreword.............................................v",
        "1\t",
        "Purpose................................................. 1",
        "2\t",
        "Frames..................................................1",
        "2.1\t",
        "Frame layout and a title that wraps",
        "onto a second line...................................... 2",
        "Annex\xa0A (informative)  Extra material..................3",
        "Bibliography..............................................4",
    ]
)

PAGES = [
    "Cover",
    CONTENTS,
    "Foreword\nNOTE\t This NOTE is front matter.\nv",
    # printed page 1
    "Doc header\n1 Purpose\n2 frames are covered here.\n2\t\nFrames\n"
    "Figure\xa01\xa0— Summary\nNOTE 1\t First.\nNOTE 2\t Second.\n1",
    # printed page 2
    "2.1\t Frame layout and a title that wraps onto a second line\n"
    "Figure 2 — Layout\nEXAMPLE\t Something.\n2",
    # printed page 3
    "Annex\xa0A\n(informative)\nExtra material\nFigure 3 — Extra\n3",
]
LABELS = ["", "iv", "v", "1", "2", "3"]


def test_contents_entries_map_printed_pages_to_pdf_pages():
    reference = build_reference(PAGES, LABELS, ISO)

    assert reference.toc == [
        TocEntry(clause_id="1", title="Purpose", page=4),
        TocEntry(clause_id="2", title="Frames", page=4),
        TocEntry(
            clause_id="2.1",
            title="Frame layout and a title that wraps onto a second line",
            page=5,
        ),
        TocEntry(clause_id="Annex A", title="(informative) Extra material", page=6),
    ]


def test_each_figure_caption_is_placed_under_the_last_clause_heading_before_it():
    reference = build_reference(PAGES, LABELS, ISO)

    assert reference.figures == [
        ReferenceFigure(number=1, page=4, clause_id="2"),
        ReferenceFigure(number=2, page=5, clause_id="2.1"),
        ReferenceFigure(number=3, page=6, clause_id="Annex A"),
    ]


def test_informative_blocks_are_counted_per_page_outside_the_contents():
    reference = build_reference(PAGES, LABELS, ISO)

    assert reference.informative_per_page == {3: 1, 4: 2, 5: 1}


def test_words_in_the_text_layer_are_counted_outside_the_contents():
    reference = build_reference(PAGES, LABELS, ISO)

    assert reference.body_words == 60
