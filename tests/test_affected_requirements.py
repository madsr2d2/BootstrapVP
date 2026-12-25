"""Which Requirements the answer to an open question affects, and how the agent carries it through."""

import threading
from pathlib import Path

import pytest

from bvp.mining.requirements import KeptQuestion, read_requirements, write_requirements
from bvp.review.cli import _format_reject_event
from bvp.review.cli import main as review_main
from bvp.review.page import question_cards
from bvp.review.server import _LiveState, make_server
from bvp.review.tabs import QuestionVerdict, RefusedVerdict, question_tab
from bvp.review.update import (
    add_requirement,
    delete_requirement,
    merge_requirements,
    set_requirement_scope,
    update_question,
    update_requirement,
)
from test_ground import clause, deriving, requirement  # noqa: F401
from test_review_live import _setup_workspace

NONE = Path("not-there")
"""For what a card with no citations to look up never reads."""

EARLY = {
    "name": "Early check", "rule": "The door closes in 5 s.", "strength": "SHALL",
    "monitor": ["door"], "white_box_signals": [], "trigger": "Request.",
    "coverage": [], "from": ["6.2-1"],
}


@pytest.fixture
def workspace(tmp_path):
    req_path, chunks, conv = _setup_workspace(tmp_path)
    return req_path, {"chunks_dir": chunks, "conversion_dir": conv}


def _question(req_path):
    return read_requirements(req_path).question[0]


def _accept(req_path):
    kept = _question(req_path)
    question_tab(req_path).record(QuestionVerdict(question=kept.question, answer=kept.answer, accepted=True))


def _card(req_path):
    return question_cards(req_path, NONE, NONE, NONE, cites_index={})[0]


def test_a_shared_citation_only_makes_a_candidate(workspace):
    req_path, _ = workspace
    assert _card(req_path)["affected"] == [{"id": "R1", "name": "Closing", "outcome": "open", "reason": ""}]
    update_question(req_path, index=1, answer="No.", to_check=["R2"])
    update_question(req_path, index=1, not_affected={"R1": "Only about closing."})
    assert [(a["id"], a["outcome"], a["reason"]) for a in _card(req_path)["affected"]] == [
        ("R1", "not_affected", "Only about closing."), ("R2", "open", ""),
    ]


def test_an_answer_is_accepted_only_once_the_agent_checked_each_candidate(workspace):
    req_path, paths = workspace
    update_question(req_path, index=1, answer="No.", to_check=["R2"])
    with pytest.raises(RefusedVerdict, match="R1, R2"):
        _accept(req_path)

    update_requirement(req_path, "R1", patch={"rule": "The door closes in 4 s."}, for_question=1, **paths)
    with pytest.raises(RefusedVerdict, match="yet: R2"):
        _accept(req_path)
    assert not _question(req_path).accepted

    update_question(req_path, index=1, not_affected={"R2": "Locks only."})
    with pytest.raises(RefusedVerdict, match="not searched"):
        _accept(req_path)
    update_question(req_path, index=1, search=["beep"])
    _accept(req_path)
    question = _question(req_path)
    assert question.accepted and question.checked
    assert question.updated == ["R1"] and question.not_affected == {"R2": "Locks only."}

    # Another answer has everything checked again.
    update_question(req_path, index=1, answer="Yes.")
    question = _question(req_path)
    assert (question.accepted, question.checked, question.updated, question.not_affected) == (False, False, [], {})
    assert question.to_check == ["R1", "R2"]


def test_candidates_follow_add_merge_and_delete(workspace):
    req_path, paths = workspace
    update_question(req_path, index=1, answer="No.", not_affected={"R2": "Locks only."})
    add_requirement(req_path, data=EARLY, for_question=1, **paths)
    question = _question(req_path)
    names = {r.id: r.name for r in read_requirements(req_path).requirement}
    assert {names[i]: why for i, why in question.not_affected.items()} == {"Locking": "Locks only."}
    assert [names[i] for i in question.updated] == ["Early check"]

    # A merge writes the text anew, so it is to be checked again.
    merge_requirements(req_path, "R1", ["R3"], patch={}, **paths)
    question = _question(req_path)
    assert "R1" in question.to_check and "R1" not in question.updated and not question.not_affected

    for _ in range(2):
        delete_requirement(req_path, "R1", **paths)
    question = _question(req_path)
    assert not question.to_check and not question.updated


def test_recording_an_answer_shows_the_agent_what_to_check(workspace, capsys):
    req_path, _ = workspace
    command = ["update", "--port", "1", "question", "--index", "1", "--requirements", str(req_path)]
    assert review_main([*command, "--answer", "No.", "--to-check", "R9"]) == 2
    assert _question(req_path).answer == ""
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
    assert _question(req_path).not_affected == {"R1": "Beeps = sound, not speed."}


def test_an_edit_cannot_follow_from_an_unanswered_question(workspace):
    req_path, paths = workspace
    with pytest.raises(ValueError, match="no answer yet"):
        update_requirement(req_path, "R1", patch={"rule": "Other."}, for_question=1, **paths)
    assert read_requirements(req_path).requirement[0].rule == "The door closes in 5 s."


def test_a_question_names_only_requirements_there_are(workspace):
    req_path, _ = workspace
    file = read_requirements(req_path)
    file.question = [KeptQuestion(question="Why?", cites=["6.2-1"], not_affected={"R9": "Other."})]
    write_requirements(req_path, file)
    with pytest.raises(ValueError, match="unknown Requirement R9"):
        read_requirements(req_path)


def test_regrounding_keeps_a_checked_question_until_a_candidate_changes(deriving):  # noqa: F811
    deriving.chunks(clause("6.2", "The door shall close."))
    question = {"question": "How fast?", "context": "No limit is given.", "from": ["6.2-1"]}
    deriving.ground(requirement("6.2-1"), questions=[question])
    assert _question(deriving.requirements).context == "No limit is given."
    update_question(deriving.requirements, index=1, answer="5 s.", not_affected={"R1": "Says so."}, search=["fast"])
    _accept(deriving.requirements)
    settled = _question(deriving.requirements)
    assert settled.checked

    deriving.ground(requirement("6.2-1"), questions=[question])
    assert _question(deriving.requirements) == settled

    answer = requirement("6.2-1")
    answer["coverage"] = ["speed (1, 2)"]
    deriving.ground(answer, questions=[question])
    reopened = _question(deriving.requirements)
    assert reopened.answer == "5 s." and reopened.to_check == ["R1"]
    assert not reopened.accepted and not reopened.checked and reopened.not_affected == {}


@pytest.mark.parametrize(
    ("action", "tag", "told"),
    [("discuss", "DISCUSS", "at once check"), ("auto_answer", "AUTO-ANSWER", "at once check"),
     ("apply_answer", "APPLY-ANSWER", "do not discuss it again")],
)
def test_the_waiting_agent_is_told_to_carry_the_answer_through(action, tag, told):
    card = {"index": 4, "affected": [{"id": "R1", "outcome": "open"}]}
    printed = _format_reject_event({"tab": "questions", "key": "Why?", "action": action, "card": card})
    assert printed.startswith(tag) and "R1 (open)" in printed and told in printed


def test_the_agent_cannot_wait_for_the_next_item_with_candidates_unchecked(workspace, tmp_path, capsys):
    req_path, _ = workspace
    server = make_server(
        tmp_path, tabs=[question_tab(req_path)], host="127.0.0.1", port=0,
        reload_cards=lambda: {"questions": question_cards(req_path, NONE, NONE, NONE, cites_index={})},
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    wait = ["wait", "--port", str(server.server_address[1]), "--timeout", "0"]
    try:
        assert review_main(wait) == 1  # nothing answered: it waits
        update_question(req_path, index=1, answer="No.")
        assert review_main(wait) == 3
        assert "Q1: R1" in capsys.readouterr().out
        update_question(req_path, index=1, not_affected={"R1": "Only about closing."})
        assert review_main(wait) == 3
        assert "Q1: topic search" in capsys.readouterr().out
        update_question(req_path, index=1, search=["beep"])
        assert review_main(wait) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_an_answer_accepted_before_its_candidates_were_checked_stays_accepted_meanwhile(workspace):
    req_path, _ = workspace
    file = read_requirements(req_path)
    file.question[0].answer, file.question[0].accepted = "No.", True
    write_requirements(req_path, file)
    assert _card(req_path)["affected"][0]["outcome"] == "open"
    update_question(req_path, index=1)
    assert _question(req_path).accepted and not _question(req_path).checked
    update_question(req_path, index=1, not_affected={"R1": "Only about closing."}, search=["beep"])
    assert _question(req_path).accepted and _question(req_path).checked


def test_only_the_human_can_accept_an_answer(workspace):
    req_path, _ = workspace
    with pytest.raises(SystemExit):
        review_main(["update", "question", "--index", "1", "--answer", "No.", "--accept", "--requirements", str(req_path)])
    assert _question(req_path).answer == ""


def test_an_edit_said_to_follow_an_answer_must_change_something(workspace):
    req_path, paths = workspace
    update_question(req_path, index=1, answer="No.")
    same: dict[str, object] = {"rule": "The door closes in 5 s."}
    with pytest.raises(ValueError, match="changes nothing in R1"):
        update_requirement(req_path, "R1", patch=same, for_question=1, **paths)
    with pytest.raises(ValueError, match="changes nothing in R1"):
        set_requirement_scope(req_path, ["R1"], scope="in_scope", for_question=1)
    assert _question(req_path).updated == []
    update_requirement(req_path, "R1", patch=same, **paths)  # follows no answer
    set_requirement_scope(req_path, ["R1"], scope="out_of_scope", reason="Other part.", for_question=1)
    assert _question(req_path).updated == ["R1"]


def test_the_topic_search_shows_what_was_not_listed_and_is_recorded(workspace, capsys):
    req_path, _ = workspace
    command = ["update", "--port", "1", "question", "--index", "1", "--requirements", str(req_path)]
    assert review_main([*command, "--search", "door"]) == 2  # no answer yet
    update_question(req_path, index=1, answer="No.")
    assert review_main([*command, "--search", "a"]) == 2
    capsys.readouterr()
    assert review_main([*command, "--search", "LOCK", "closes in"]) == 0
    printed = capsys.readouterr().out
    assert "  R2 Locking: ..." in printed and "  R1 " not in printed
    assert "Still to check: R1" in printed
    assert _card(req_path)["searched"] == ["LOCK", "closes in"]
    update_question(req_path, index=1, answer="Yes.")
    assert _question(req_path).searched == []


def test_checking_again_has_every_requirement_judged_anew_and_keeps_the_acceptance(workspace, capsys):
    req_path, _ = workspace
    update_question(req_path, index=1, answer="No.", not_affected={"R1": "Only about closing."}, search=["beep"])
    _accept(req_path)
    card = _card(req_path)
    printed = _format_reject_event({"tab": "questions", "key": "Why?", "action": "apply_answer", "card": card})
    assert "--recheck" in printed
    command = ["update", "--port", "1", "question", "--index", "1", "--requirements", str(req_path)]
    assert review_main([*command, "--recheck"]) == 0
    assert "R1 Closing" in capsys.readouterr().out
    assert _question(req_path).accepted and _question(req_path).to_check == ["R1"]


def test_a_question_shows_as_being_checked_until_the_agent_asks_for_the_next_item():
    state = _LiveState()
    for key in ("Q1", "Q2", "Q1"):
        state.push_reject("questions", key, action="apply_answer")
    assert state.applying == ["Q1", "Q2"] and state.discussing is None
    first = state.next_agent_event(0)
    assert first is not None and first["key"] == "Q1"
    state.bump_refresh()  # an edit by the agent on the way
    assert state.applying == ["Q1", "Q2"]
    event = state.next_agent_event(0)
    assert event is not None and state.applying == ["Q2"]
    state.requeue_agent_event(event)
    assert state.next_agent_event(0) == event and state.applying == ["Q2"]
    assert state.next_agent_event(0) is None and state.applying == []
