from bvp.conversion.informative import informative_warnings
from bvp.conversion.records import Block, ClauseRecord
from specification_profiles import ISO

PROFILE = ISO.model_copy(update={"informative_clauses": ["5"]})


def clause(clause_id: str, title: str, *texts: str) -> ClauseRecord:
    blocks = [Block(kind="text", markdown=t, page=1, informative=t.startswith("NOTE")) for t in texts]
    return ClauseRecord(clause_id=clause_id, title=title, page_start=1, page_end=1, blocks=blocks)


def test_a_sound_conversion_gives_no_warning():
    records = [
        clause("5", "Basics", "This is an overview.", "NOTE It may help."),
        clause("6", "Frames", "It shall work.", "NOTE It is quick."),
        clause("Annex A", "(normative) Nodes", "It shall work."),
        clause("Annex B", "(informative) More", "It helps."),
    ]
    assert informative_warnings(records, PROFILE) == []


def test_lost_marks_and_binding_words_in_what_is_left_out_are_reported():
    records = [
        clause("5", "Basics"),
        clause("5.1", "Nodes", "It shall not fail.", "It may stop. It may start."),
        clause("6", "Frames", "NOTE 1", "It is quick."),
        clause("Annex A", "", "(informative)"),
        clause("Annex B", "(informative) More"),
        clause("B.1", "Hints", "It should help."),
    ]
    annex, binding, hint, bare = informative_warnings(records, PROFILE)
    assert annex.startswith("Annex A is titled neither")
    assert binding.startswith("5.1 ") and binding.endswith("may (2x), shall not (1x)")
    assert hint.startswith("B.1 ") and hint.endswith("should (1x)")
    assert bare.startswith("1 Informative labels") and bare.endswith("in 6")
