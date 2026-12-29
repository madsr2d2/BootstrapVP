"""Questions: which Requirements an answer affects, how the agent carries it through, and when a
human may accept it."""

import json

import pytest

from bvp.lines import Lines
from bvp.requirements import DerivedAssumption, KeptQuestion, read_requirements, write_requirements
from bvp.review.cards import review_cards
from bvp.review.cli import main as review_main
from bvp.review.update import (
    add_requirement,
    delete_requirement,
    merge_requirements,
    set_requirement_scope,
    update_question,
    update_requirement,
)
from bvp.review.verdicts import QuestionVerdict, Refused, RequirementVerdict, judge_question, judge_requirement

EARLY = {
    "name": "Early check", "rule": "The door closes in 5 s.", "strength": "SHALL",
    "signals": ["door"], "check": "Request.",
    "coverage": [], "from": ["p1-2"],
}  # fmt: skip
ASKED = "When does the door count as closed?"
CLOSED = {
    "question": ASKED, "assumption": "Closed is what the sensor reports.", "alternative": "Closed is when the lock engages.",
    "why": "The sensor is visible outside.", "requirements": ["R1", "R2"], "from": ["p1-2", "p1-3"],
}  # fmt: skip


@pytest.fixture
def decided(asked):
    """The set with one question, which the model answered; both Requirements are written by it."""
    file = read_requirements(asked)
    file.question = [KeptQuestion.decide(DerivedAssumption.model_validate(CLOSED), ["R1", "R2"])]
    write_requirements(asked, file)
    return asked


def _cards(path):
    file = read_requirements(path)
    assert file.source
    return review_cards(file, Lines(file.source))


def _question(path):
    return read_requirements(path).question[0]


def _accept(path):
    kept = _question(path)
    judge_question(path, QuestionVerdict(question=kept.question, answer=kept.answer, accepted=True))


def _card(path):
    return _cards(path)["questions"][0]


def verdict(answer: str = CLOSED["assumption"], **more) -> QuestionVerdict:
    return QuestionVerdict(question=ASKED, answer=answer, **more)


def take(path, requirement_id: str, **said) -> None:
    [found] = [r for r in read_requirements(path).requirement if r.id == requirement_id]
    judge_requirement(path, RequirementVerdict(id=found.id, fingerprint=found.fingerprint, **said))


def test_a_shared_citation_only_makes_a_candidate(asked):
    assert _card(asked)["affected"] == [{"id": "R1", "name": "Closing", "outcome": "open", "reason": ""}]
    update_question(asked, index=1, answer="No.", to_check=["R2"])
    update_question(asked, index=1, not_affected={"R1": "Only about closing."})
    assert [(a["id"], a["outcome"], a["reason"]) for a in _card(asked)["affected"]] == [
        ("R1", "not_affected", "Only about closing."), ("R2", "open", ""),
    ]


def test_an_answer_is_accepted_only_once_the_agent_checked_each_candidate(asked):
    update_question(asked, index=1, answer="No.", to_check=["R2"])
    with pytest.raises(Refused, match="R1, R2"):
        _accept(asked)

    update_requirement(asked, "R1", patch={"rule": "The door closes in 4 s."}, for_question=1)
    with pytest.raises(Refused, match="yet: R2"):
        _accept(asked)
    assert not _question(asked).accepted

    update_question(asked, index=1, not_affected={"R2": "Locks only."})
    with pytest.raises(Refused, match="not searched"):
        _accept(asked)
    update_question(asked, index=1, search=["beep"])
    _accept(asked)
    question = _question(asked)
    assert question.accepted and question.checked
    assert question.updated == ["R1"] and question.not_affected == {"R2": "Locks only."}

    # Another answer has everything checked again.
    update_question(asked, index=1, answer="Yes.")
    question = _question(asked)
    assert (question.accepted, question.checked, question.updated, question.not_affected) == (False, False, [], {})
    assert question.to_check == ["R1", "R2"]


def test_candidates_follow_add_merge_and_delete(asked):
    update_question(asked, index=1, answer="No.", not_affected={"R2": "Locks only."})
    add_requirement(asked, data=EARLY, for_question=1)
    question = _question(asked)
    names = {r.id: r.name for r in read_requirements(asked).requirement}
    assert {names[i]: why for i, why in question.not_affected.items()} == {"Locking": "Locks only."}
    assert [names[i] for i in question.updated] == ["Early check"]

    # A merge writes the text anew, so it is to be checked again.
    merge_requirements(asked, "R1", ["R3"], patch={})
    question = _question(asked)
    assert "R1" in question.to_check and "R1" not in question.updated and not question.not_affected

    for _ in range(2):
        delete_requirement(asked, "R1")
    question = _question(asked)
    assert not question.to_check and not question.updated


def test_recording_an_answer_shows_the_agent_what_to_check(asked, capsys):
    command = ["update", "question", "--index", "1", "--requirements", str(asked)]
    assert review_main([*command, "--answer", "No.", "--to-check", "R9"]) == 2
    assert _question(asked).answer == ""
    capsys.readouterr()

    assert review_main([*command, "--answer", "No."]) == 0
    printed = capsys.readouterr().out
    assert "R1 Closing" in printed and "The door closes in 5 s." in printed
    assert "R2 " not in printed.split("- Affected")[0]
    assert review_main(command) == 0
    assert "The door closes in 5 s." in capsys.readouterr().out

    assert review_main([*command, "--not-affected", "R1"]) == 2
    assert "ID=REASON" in capsys.readouterr().err
    assert review_main([*command, "--not-affected", "R1=Beeps = sound, not speed."]) == 0
    assert "Every candidate is checked." in capsys.readouterr().out
    assert _question(asked).not_affected == {"R1": "Beeps = sound, not speed."}


def test_an_edit_cannot_follow_from_an_unanswered_question(asked):
    with pytest.raises(ValueError, match="no answer yet"):
        update_requirement(asked, "R1", patch={"rule": "Other."}, for_question=1)
    assert read_requirements(asked).requirement[0].rule == "The door closes in 5 s."


def test_a_question_names_only_requirements_there_are(asked):
    file = read_requirements(asked)
    file.question = [KeptQuestion(question="Why?", cites=["p1-2"], not_affected={"R9": "Other."})]
    write_requirements(asked, file)
    with pytest.raises(ValueError, match="unknown Requirement R9"):
        read_requirements(asked)


def test_an_answer_accepted_before_its_candidates_were_checked_stays_accepted_meanwhile(asked):
    file = read_requirements(asked)
    file.question[0].answer, file.question[0].accepted = "No.", True
    write_requirements(asked, file)
    assert _card(asked)["affected"][0]["outcome"] == "open"
    update_question(asked, index=1)
    assert _question(asked).accepted and not _question(asked).checked
    update_question(asked, index=1, not_affected={"R1": "Only about closing."}, search=["beep"])
    assert _question(asked).accepted and _question(asked).checked


def test_only_the_human_can_accept_an_answer(asked):
    with pytest.raises(SystemExit):
        review_main(["update", "question", "--index", "1", "--answer", "No.", "--accept", "--requirements", str(asked)])
    assert _question(asked).answer == ""


def test_an_edit_said_to_follow_an_answer_must_change_something(asked):
    update_question(asked, index=1, answer="No.")
    same: dict[str, object] = {"rule": "The door closes in 5 s."}
    with pytest.raises(ValueError, match="changes nothing in R1"):
        update_requirement(asked, "R1", patch=same, for_question=1)
    with pytest.raises(ValueError, match="changes nothing in R1"):
        set_requirement_scope(asked, ["R1"], scope="in_scope", for_question=1)
    assert _question(asked).updated == []
    update_requirement(asked, "R1", patch=same)  # follows no answer
    set_requirement_scope(asked, ["R1"], scope="out_of_scope", reason="Other part.", for_question=1)
    assert _question(asked).updated == ["R1"]


def test_the_topic_search_shows_what_was_not_listed_and_is_recorded(asked, capsys):
    command = ["update", "question", "--index", "1", "--requirements", str(asked)]
    assert review_main([*command, "--search", "door"]) == 2  # no answer yet
    update_question(asked, index=1, answer="No.")
    assert review_main([*command, "--search", "a"]) == 2
    capsys.readouterr()
    assert review_main([*command, "--search", "LOCK", "closes in"]) == 0
    printed = capsys.readouterr().out
    assert "  R2 Locking: ..." in printed and "  R1 " not in printed
    assert "Still to check: R1" in printed
    assert _card(asked)["searched"] == ["LOCK", "closes in"]
    update_question(asked, index=1, answer="Yes.")
    assert _question(asked).searched == []


def test_checking_again_has_every_requirement_judged_anew_and_keeps_the_acceptance(asked, capsys):
    update_question(asked, index=1, answer="No.", not_affected={"R1": "Only about closing."}, search=["beep"])
    _accept(asked)
    command = ["update", "question", "--index", "1", "--requirements", str(asked)]
    assert review_main([*command, "--recheck"]) == 0
    assert "R1 Closing" in capsys.readouterr().out
    assert _question(asked).accepted and _question(asked).to_check == ["R1"]


# -- Those the model answered itself ------------------------------------------------------------


def test_open_questions_come_first_then_those_most_requirements_rest_on(decided):
    file = read_requirements(decided)
    narrow = file.question[0].model_copy(update={"question": "Narrow?", "updated": ["R1"]})
    file.question = [narrow, file.question[0], KeptQuestion(question="Open?", cites=["p1-2"])]
    write_requirements(decided, file)
    cards = _cards(decided)
    assert [(c["index"], c["question"]) for c in cards["questions"]] == [(3, "Open?"), (2, ASKED), (1, "Narrow?")]
    assert cards["questions"][1]["as_decided"] and cards["questions"][1]["alternative"] == CLOSED["alternative"]
    first = cards["requirements"][0]
    assert first["id"] == "R1" and [q["index"] for q in first["questions"]] == [1, 2, 3]


def test_a_requirement_is_accepted_only_after_the_questions_it_rests_on(decided):
    with pytest.raises(Refused, match="Q1"):
        take(decided, "R1", accepted=True)
    judge_question(decided, verdict(accepted=True))  # written by the answer: nothing else to do
    take(decided, "R1", accepted=True)
    assert read_requirements(decided).requirement[0].status == "accepted" and _question(decided).accepted
    judge_question(decided, verdict())  # and it does not stay accepted when its question does not
    assert read_requirements(decided).requirement[0].status == "needs_review"


def test_another_answer_has_its_requirements_checked_before_it_is_accepted(decided):
    judge_question(decided, verdict(other=True))
    question = _question(decided)
    assert (question.answer, question.alternative) == (CLOSED["alternative"], CLOSED["assumption"])
    assert not question.as_decided and question.to_check == ["R1", "R2"]
    with pytest.raises(Refused, match="R1, R2"):
        judge_question(decided, verdict(CLOSED["alternative"], accepted=True))
    with pytest.raises(Refused):  # a page from before the change
        judge_question(decided, verdict(other=True))

    update_requirement(decided, "R1", patch={"rule": "The lock engages in 5 s."}, for_question=1)
    update_question(decided, index=1, not_affected={"R2": "It is about the lock."}, search=["lock"])
    judge_question(decided, verdict(CLOSED["alternative"], accepted=True))
    assert _question(decided).accepted


def test_the_agent_adds_changes_and_removes_answered_questions(decided):
    def run(*arguments: str) -> int:
        return review_main(["update", "question", *arguments, "--requirements", str(decided)])

    new = {
        "question": "Does it beep?", "answer": "It beeps.", "alternative": "It is silent.", "context": "Safer.",
        "requirements": ["R1"], "from": ["p1-2"],
    }  # fmt: skip
    assert run("--json", json.dumps(new)) == 0
    judge_question(decided, QuestionVerdict(question="Does it beep?", answer="It beeps.", accepted=True))
    assert run("--index", "2", "--json", '{"answer": "It beeps twice."}') == 0
    changed = read_requirements(decided).question[1]
    assert changed.as_decided and not changed.accepted and changed.updated == ["R1"]
    for refused in (
        ("--json", json.dumps(new | {"question": ASKED})), ("--json", json.dumps(new | {"from": ["p1-9"]})),
        ("--json", json.dumps(new | {"question": "New?", "requirements": ["R9"]})), ("--index", "5", "--remove"),
        ("--json", json.dumps(new | {"question": "New?", "alternative": ""})), ("--remove",),
        ("--index", "1", "--json", '{"accepted": true}'),
    ):  # fmt: skip
        assert run(*refused) == 2, refused
    assert run("--index", "2", "--remove") == 0
    assert _question(decided).question == ASKED
    judge_question(decided, verdict(other=True))
    assert run("--index", "1", "--remove") == 2  # the user's answer is not the agent's to remove
    assert run("--index", "1", "--json", '{"answer": "Mine."}') == 2


def test_merging_and_deleting_requirements_carries_the_question(decided):
    merge_requirements(decided, "R1", ["R2"], patch={})
    assert _question(decided).updated == ["R1"]
    delete_requirement(decided, "R1")
    assert read_requirements(decided).question == []


def test_an_edit_for_a_question_names_it_as_it_was_numbered(decided):
    file = read_requirements(decided)
    [first] = file.question
    first.updated = ["R1"]
    file.question.append(KeptQuestion(question="Which lock?", cites=["p1-3"], answer="Any."))
    write_requirements(decided, file)
    assert delete_requirement(decided, "R1", for_question=2) == {"R2": "R1"}  # its own question goes with it
    assert [q.question for q in read_requirements(decided).question] == ["Which lock?"]


def test_a_merge_shifts_no_question(decided):
    file = read_requirements(decided)
    file.question[0].updated = []
    file.question += [KeptQuestion(question=f"{n}?", cites=["p2-1"], answer="Any.") for n in ("Second", "Third")]
    write_requirements(decided, file)
    merge_requirements(decided, "R1", ["R2"], patch={}, for_question=2)
    assert {q.question: q.updated for q in read_requirements(decided).question} == {ASKED: [], "Second?": ["R1"], "Third?": []}


def test_the_card_says_when_the_answer_is_the_humans_and_why(decided):
    assert not _cards(decided)["questions"][0]["overruled"]
    with pytest.raises(ValueError, match="an answer the user gave"):
        update_question(decided, index=1, reason="It is ours.")
    update_question(decided, index=1, answer="Closed is when it is shut.", reason="Our sensor is late.")
    card = _cards(decided)["questions"][0]
    assert card["overruled"] and card["reason"] == "Our sensor is late." and card["alternative"] == CLOSED["assumption"]
    update_question(decided, index=1, answer=CLOSED["assumption"])  # the draft's own again
    card = _cards(decided)["questions"][0]
    assert not card["overruled"] and card["reason"] == ""
