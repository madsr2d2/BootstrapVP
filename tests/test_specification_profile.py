"""What a Specification profile says, and what is refused as one."""

import pytest
from pydantic import ValidationError

from bvp.conversion.specification_profile import SpecificationProfile, figure_order
from specification_profiles import ISO, WISHBONE


def test_a_caption_is_read_in_each_specifications_own_style():
    assert ISO.figure_number("Figure 9 — Bit timing") == 9
    assert ISO.figure_number("Illustration 3-5: Cycle") is None
    assert WISHBONE.figure_number("Illustration 3-5: Cycle") == "3-5"
    assert WISHBONE.figure_number("Figure 3-12 shows a cycle.") is None
    assert ISO.table_part("Table A.2 (continued)") == "Table A.2 (continued)"
    assert WISHBONE.table_part("Table A-1.  WISHBONE DATASHEET") == "Table A-1"
    assert WISHBONE.table_part("Table 4-2 Cycle Type Identifiers") == "Table 4-2"


@pytest.mark.parametrize("sentence", ["Table 4-1 shows a comparison", "Table A-7.", "Table 3-1 lists"])
def test_a_sentence_about_a_table_is_no_caption(sentence):
    assert WISHBONE.table_part(sentence) is None


def test_each_specification_says_what_binds():
    assert ISO.normative_vocabulary.levels["need not"] == "MAY"
    assert ISO.normative_vocabulary.declarative
    assert WISHBONE.normative_vocabulary.levels == {
        "RULE": "SHALL", "RECOMMENDATION": "SHOULD", "PERMISSION": "MAY",
    }
    assert not WISHBONE.normative_vocabulary.declarative


def test_a_recorded_profile_reads_back_the_same():
    for profile in (ISO, WISHBONE):
        assert SpecificationProfile.model_validate_json(profile.model_dump_json()) == profile


@pytest.mark.parametrize(
    "change",
    [
        {"figure_caption": r"^Figure \d+"},  # no group `number`
        {"table_caption": "^Table (?P<number>"},
        {"list_glyphs": ""},
        {"figure_captions": "misspelt"},
        {"glossary_headings": ["Terms ("]},
        {"glossary_headings": ["  "]},
        {"informative_clauses": ["  "]},
    ],
)
def test_a_profile_that_cannot_work_is_refused(change):
    with pytest.raises(ValidationError):
        SpecificationProfile.model_validate(ISO.model_dump() | change)


def test_figures_are_ordered_as_they_are_numbered():
    assert sorted(["3-10", "3-5", "A-1", "1-2"], key=figure_order) == ["1-2", "3-5", "3-10", "A-1"]
    assert sorted([10, 9], key=figure_order) == [9, 10]


def test_informative_clauses_match_exact_and_subclauses():
    profile = ISO.model_copy(update={"informative_clauses": ["5", "6.1"]})
    assert profile.is_informative_clause("5")
    assert profile.is_informative_clause("5.7")
    assert profile.is_informative_clause("6.1.2")
    assert not profile.is_informative_clause("50")
    assert not profile.is_informative_clause("6.2")


def test_profile_check_summarises_top_level_clauses_and_binding_counts():
    from bvp.conversion.profile_tools import check_profile
    from bvp.conversion.text_layer import TextLayer, TextLine

    def line(page: int, text: str, y: float) -> TextLine:
        return TextLine(page=page, bbox=(0.0, y, 100.0, y + 10.0), text=text, chars=(), scripts=(), prints=())

    layer = TextLayer(
        pages={
            1: [
                line(1, "1 Overview ...... 2", 100),
                line(1, "2 Rules ...... 3", 120),
                line(1, "Annex A (informative) Notes ...... 3", 140),
            ],
            2: [line(2, "1 Overview", 100), line(2, "This introduces the system.", 120)],
            3: [line(3, "2 Rules", 100), line(3, "The node shall reply and shall not stall.", 120)],
        },
        sizes={1: (595.0, 842.0), 2: (595.0, 842.0), 3: (595.0, 842.0)},
    )
    report = check_profile(layer, ISO.model_copy(update={"informative_clauses": ["1"]}))
    assert [(c.clause_id, c.binding, c.informative) for c in report.clauses] == [
        ("1", 0, True),
        ("2", 2, False),
        ("Annex A", 2, True),
    ]
