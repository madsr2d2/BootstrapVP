"""build_clause_records: parser-neutral elements -> clause records."""

from bvp.conversion.clauses import build_clause_records
from bvp.conversion.records import FRONT_MATTER, Element, Span
from specification_profiles import ISO, MQTT, RFC


def heading(text: str, page: int) -> Element:
    return Element(kind="heading", text=text, page=page)


def text(body: str, page: int) -> Element:
    return Element(kind="text", text=body, page=page)


def test_numbered_headings_start_clauses_with_id_title_and_page_range():
    records = build_clause_records(
        [
            heading("5 Core ideas", 14),
            text("Intro prose.", 14),
            heading("5.1 Traits", 14),
            text("First page.", 14),
            text("Second page.", 15),
            heading("## 5.2 Packet exchange", 15),
        ], ISO
    )

    assert [(r.clause_id, r.title, r.page_start, r.page_end) for r in records] == [
        ("5", "Core ideas", 14, 14),
        ("5.1", "Traits", 14, 15),
        ("5.2", "Packet exchange", 15, 15),
    ]
    assert records[1].markdown == "First page.\n\nSecond page."


def test_a_text_line_that_is_wholly_bold_and_numbered_is_a_heading():
    records = build_clause_records(
        [
            text("**6.4 Upper layer**", 21),
            text("**6.4.1** **Summary**", 21),
            text("**2** of the bits are **reserved**.", 21),
        ], ISO
    )

    assert [(r.clause_id, r.title) for r in records] == [
        ("6.4", "Upper layer"),
        ("6.4.1", "Summary"),
    ]
    assert records[1].markdown == "**2** of the bits are **reserved**."


def test_annex_headings_and_their_subclauses_get_letter_ids():
    records = build_clause_records(
        [
            heading("Annex A (normative) Small devices", 78),
            heading("A.1 Basics", 78),
            heading("Annex\xa0B\n(informative)\nSettings panel", 86),
        ], ISO
    )

    assert [(r.clause_id, r.title) for r in records] == [
        ("Annex A", "(normative) Small devices"),
        ("A.1", "Basics"),
        ("Annex B", "(informative) Settings panel"),
    ]


def test_note_and_example_blocks_are_flagged_informative_and_tables_keep_their_kind():
    records = build_clause_records(
        [
            heading("7 Clocking", 40),
            text("A node shall sample once.", 40),
            text("NOTE 1 Sampling is explained elsewhere.", 40),
            text("**EXAMPLE** One sample per bit.", 40),
            Element(kind="table", text="| a | b |\n|---|---|\n| 1 | 2 |", page=41),
            text("NOTES are not a keyword here.", 41),
        ], ISO
    )

    blocks = records[0].blocks
    assert [(b.kind, b.informative) for b in blocks] == [
        ("text", False),
        ("text", True),
        ("text", True),
        ("table", False),
        ("text", False),
    ]


def test_a_picture_is_paired_with_the_figure_caption_next_to_it():
    records = build_clause_records(
        [
            heading("6.3 Stacking", 20),
            Element(kind="picture", page=20, crop_path="p20.png", provenance=[Span(page=20, bbox=(10, 20, 300, 200))]),
            text("**Figure 4 — How layers talk**", 20),
            text("Prose after the figure.", 20),
            text("Figure 5\xa0— Caption printed before its picture", 21),
            Element(kind="picture", page=21, crop_path="p21.png"),
            Element(kind="picture", page=22, text="Figure 6 — Caption on the picture"),
            text("Figure 7 — A caption whose picture was lost", 22),
        ], ISO
    )

    figures = records[0].figures
    assert [(f.number, f.caption, f.page, f.crop_path) for f in figures] == [
        (4, "Figure 4 — How layers talk", 20, "p20.png"),
        (5, "Figure 5 — Caption printed before its picture", 21, "p21.png"),
        (6, "Figure 6 — Caption on the picture", 22, None),
        (7, "Figure 7 — A caption whose picture was lost", 22, None),
    ]
    assert figures[0].bbox == (10, 20, 300, 200)
    assert records[0].markdown == "Prose after the figure."


def test_a_picture_with_no_caption_nearby_is_kept_uncaptioned():
    records = build_clause_records(
        [
            heading("6.3 Stacking", 20),
            Element(kind="picture", page=20, crop_path="logo.png"),
            text("Prose.", 20),
        ], ISO
    )

    assert [(f.number, f.crop_path) for f in records[0].figures] == [(None, "logo.png")]


def test_content_before_the_first_clause_is_kept_as_front_matter():
    records = build_clause_records(
        [
            text("Introduction prose.", 6),
            text("Figure 1 — Summary", 6),
            heading("1 Purpose", 7),
        ], ISO
    )

    assert [(r.clause_id, r.page_start) for r in records] == [(FRONT_MATTER, 6), ("1", 7)]
    assert [f.number for f in records[0].figures] == [1]


def test_a_repeated_heading_for_the_current_clause_does_not_start_a_new_record():
    records = build_clause_records(
        [
            heading("6.4 Upper layer", 21),
            text("Body.", 21),
            text("**6.4 Upper layer**", 21),
            text("More body.", 21),
        ], ISO
    )

    assert [r.clause_id for r in records] == ["6.4"]
    assert records[0].markdown == "Body.\n\nMore body."


def test_captions_with_a_hyphen_or_en_dash_still_name_their_figure():
    records = build_clause_records(
        [
            heading("6.3 Stacking", 20),
            Element(kind="picture", page=20, text="Figure 2 - Packet shapes"),
            Element(kind="picture", page=20, text="Figure 3 – Stacking"),
        ], ISO
    )

    assert [f.number for f in records[0].figures] == [2, 3]


def test_an_annex_heading_split_over_several_heading_elements_is_joined():
    records = build_clause_records(
        [
            heading("Annex A", 78),
            heading("(normative)", 78),
            heading("Small devices - answer rules", 78),
            heading("A.1 Basics", 78),
            text("Body.", 78),
            heading("Annex B", 86),
            text("Body without a title line.", 86),
        ], ISO
    )

    assert [(r.clause_id, r.title) for r in records] == [
        ("Annex A", "(normative) Small devices - answer rules"),
        ("A.1", "Basics"),
        ("Annex B", ""),
    ]
    assert records[2].markdown == "Body without a title line."


def test_empty_html_anchors_around_headings_and_captions_are_ignored():
    records = build_clause_records(
        [
            heading('#### <span id="page-20-1"></span>6.3 Stacking', 20),
            text('<span id="page-21-0"></span>**6.4 Upper layer**', 21),
            Element(kind="picture", page=21, crop_path="p21.png"),
            text('<span id="page-21-2"></span>**Figure 4 — Interactions**', 21),
        ], ISO
    )

    assert [(r.clause_id, r.title) for r in records] == [("6.3", "Stacking"), ("6.4", "Upper layer")]
    assert [(f.number, f.caption) for f in records[1].figures] == [(4, "Figure 4 — Interactions")]


def test_a_bold_run_in_heading_opens_its_clause_and_the_rest_of_the_paragraph_is_body():
    records = build_clause_records(
        [
            heading("6.6.7 Quiet line", 35),
            text("**6.6.8 Start** A start mark opens each packet.", 36),
            text("**6.6.9.1** **Basics** The elements follow.", 36),
            text("**2** of the bits are **reserved**.", 36),
        ], ISO
    )

    assert [(r.clause_id, r.title) for r in records] == [
        ("6.6.7", "Quiet line"),
        ("6.6.8", "Start"),
        ("6.6.9.1", "Basics"),
    ]
    assert records[1].markdown == "A start mark opens each packet."
    assert records[2].markdown == "The elements follow.\n\n**2** of the bits are **reserved**."


def test_a_label_on_its_own_line_marks_the_paragraph_below_it():
    records = build_clause_records(
        [
            heading("4.2 Doors", 40),
            text("Non-normative comment", 40),
            text("1042", 40),  # a printed line number
            text("Doors are useful.", 40),
            text("The door is red.", 40),
        ], MQTT
    )
    assert [b.informative for b in records[0].blocks] == [True, True, True, False]


def test_a_word_that_binds_keeps_a_note_citable_only_where_such_words_decide():
    elements = [heading("4 Doors", 40), text("Note: A door MAY stay open.", 40), text("Note: Doors are red.", 40)]
    assert [b.informative for b in build_clause_records(elements, RFC)[0].blocks] == [False, True]
    note = [heading("4 Doors", 40), text("NOTE The door may stay open.", 40)]
    assert [b.informative for b in build_clause_records(note, ISO)[0].blocks] == [True]


def test_an_appendix_is_an_annex_with_its_title_joined():
    records = build_clause_records(
        [
            heading("Appendix B. Mandatory statements (non-", 121),
            text("3900", 121),
            heading("normative)", 121),
            text("The door is red.", 121),
            heading("Appendix C. New features", 136),
            heading("(non-normative)", 136),
            heading("Doors", 136),
        ], MQTT
    )
    assert [(r.clause_id, r.title) for r in records] == [
        ("Annex B", "Mandatory statements (non- normative)"),
        ("Annex C", "New features (non-normative)"),
    ]
    assert records[1].markdown == "Doors"


def test_a_date_is_no_clause():
    assert build_clause_records([heading("07 March 2019", 1)], MQTT)[0].clause_id == "front-matter"
