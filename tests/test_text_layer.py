"""The PDF text layer and the fixed normalisation Conversion text is compared under."""

from pathlib import Path

import pymupdf

from bvp.conversion.text_layer import load_text_layer, normalise


def test_normalisation_folds_only_the_listed_equivalences():
    assert normalise("ﬁeld  value") == ("fieldvalue", {"compatibility form": 1})
    assert normalise("A­B​C")[0] == "ABC"
    # docling joins a hyphenated line end as "lay- er"; the text layer holds "lay-\ner".
    assert normalise("sub-lay- er") == ("sub-layer", {"line-end hyphenation": 1})
    assert normalise("frame for-\nmat") == ("frameformat", {"line-end hyphenation": 1})
    assert normalise("Table 4 — Bits")[0] == normalise("Table 4 - Bits")[0]
    assert normalise("frame’s “ID”")[0] == normalise("frame's \"ID\"")[0]


def test_the_minus_sign_is_not_a_hyphen():
    assert normalise("a − b")[0] != normalise("a - b")[0]


def test_markdown_marks_are_dropped_only_from_converted_text():
    assert normalise("**6.4.1** **Overview**", markdown=True) == ("6.4.1Overview", {"markdown mark": 4})
    assert normalise("## Scope", markdown=True)[0] == "Scope"


def test_a_bullet_opening_a_printed_line_is_a_list_marker():
    text, used = normalise("• first\n• second")
    assert text == "-first-second"
    assert used == {"list marker": 2}


def test_a_middle_dot_at_line_start_is_a_list_marker_only_when_the_profile_lists_it():
    text, used = normalise("· item", list_glyphs="•")
    assert text == "•item" and "list marker" not in used
    text, used = normalise("· item", list_glyphs="·")
    assert text == "-item" and used == {"list marker": 1}


def test_line_end_hyphen_can_be_kept_for_matching():
    assert normalise("8-\nbit", keep_line_end_hyphen=True)[0] == "8-bit"


def test_each_substitution_used_is_counted():
    _, used = normalise("a—b–c ‘d’ soft­ly")
    assert used == {"dash variant": 2, "quote variant": 2, "soft hyphen": 1}


def make_pdf(path: Path) -> Path:
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((72, 100), "First line of the paragraph", fontsize=10)
    page.insert_text((72, 112), "second line of it.", fontsize=10)
    page.insert_text((72, 300), "Elsewhere", fontsize=10)
    document.save(path)
    return path


def test_text_in_a_box_holds_only_the_characters_inside_it(tmp_path):
    layer = load_text_layer(make_pdf(tmp_path / "s.pdf"))

    assert layer.text_in(1, (70, 88, 300, 116)) == "First line of the paragraph\nsecond line of it."
    assert layer.text_in(1, (70, 88, 300, 104)) == "First line of the paragraph"


def test_the_layer_lists_every_printed_line_with_its_box(tmp_path):
    layer = load_text_layer(make_pdf(tmp_path / "s.pdf"))

    assert [line.text for line in layer.lines(1)] == [
        "First line of the paragraph", "second line of it.", "Elsewhere"
    ]
    assert layer.lines(1)[2].bbox[1] < 300 < layer.lines(1)[2].bbox[3]
