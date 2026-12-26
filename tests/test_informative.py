from bvp.conversion.informative import clause_role, informative_warnings
from bvp.conversion.records import Block, ClauseRecord
from specification_profiles import ISO

PROFILE = ISO.model_copy(update={"informative_clauses": ["5"], "binding_clauses": []})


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
        clause("6", "Frames", "It is quick.", "NOTE 1"),
        clause("Annex A", "", "(informative)"),
        clause("Annex B", "(informative) More"),
        clause("B.1", "Hints", "It should help."),
    ]
    annex, binding, hint, bare = informative_warnings(records, PROFILE)
    assert annex.startswith("Annex A is not said")
    assert binding.startswith("5.1 ") and binding.endswith("may (2x), shall not (1x)")
    assert hint.startswith("B.1 ") and hint.endswith("should (1x)")
    assert bare.startswith("1 Informative labels") and bare.endswith("in 6")


def test_the_nearest_listed_clause_or_title_gives_the_role():
    profile = PROFILE.model_copy(update={"binding_clauses": ["5.1"], "informative_clauses": ["5", "5.1.2"]})
    titles = {"Annex B": "(informative) More", "4.10": "Basics (non-normative)", "2": "Normative references"}
    roles = {i: clause_role(i, titles, profile) for i in ("5", "5.2", "5.1", "5.1.1", "5.1.2.3", "50", "B.1", "4.10.1", "2")}
    assert roles == {
        "5": "explains", "5.2": "explains", "5.1": "binds", "5.1.1": "binds", "5.1.2.3": "explains",
        "50": "binds", "B.1": "explains", "4.10.1": "explains", "2": "binds",
    }  # fmt: skip
