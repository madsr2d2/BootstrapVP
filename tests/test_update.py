"""``bvp review update``: what the agent may change, and what is checked first."""

import json

import pytest
from fake_claude import requirement

from bvp.requirements import Permission, read_requirements, write_requirements
from bvp.review.cli import main as review_main
from bvp.review.update import (
    add_requirement,
    delete_requirement,
    freeze,
    merge_requirements,
    set_question,
    set_requirement_scope,
    update_question,
    update_requirement,
)

LOCK = requirement("p1-3", name="Lock", rule="It locks.")


def test_an_edit_may_cite_only_lines_there_are(path):
    changed, _ = update_requirement(path, "R1", patch={"rule": "It closes.", "from": ["p1-2", "p2-1"]})
    assert (changed.pages, changed.status) == ([1, 2], "needs_review")
    with pytest.raises(ValueError, match="p1-9: there is no such line"):
        update_requirement(path, "R1", patch={"from": ["p1-9"]})
    asked: dict[str, object] = {"question": "Which red?", "from": ["p1-9"]}
    with pytest.raises(ValueError, match="no such line"):
        set_question(path, data=asked)
    assert set_question(path, data=asked | {"from": ["p2-1"]}).cites == ["p2-1"]


def test_a_rule_that_cites_keeps_its_citations_with_its_claims(path):
    changed, _ = update_requirement(path, "R1", patch={"rule": "It closes [p1-2] and locks [p1-3, p2-1]."})
    assert (changed.rule, changed.cites) == ("It closes [p1-2] and locks [p1-3] [p2-1].", ["p1-2", "p1-3", "p2-1"])
    assert read_requirements(path).requirement[0].cites == changed.cites
    refused: tuple[tuple[dict[str, object], str], ...] = (
        ({"rule": "It closes."}, "lost its citations"), ({"from": ["p1-2"]}, "change it there"),
        ({"rule": "It closes [p1-9]."}, "no such line"),
    )  # fmt: skip
    for patch, why in refused:
        with pytest.raises(ValueError, match=why):
            update_requirement(path, "R1", patch=patch)
    with pytest.raises(ValueError, match="merged 'rule'"):
        merge_requirements(path, "R1", ["R2"], patch={"name": "Door"})


def test_a_question_cites_in_its_context(path):
    made = set_question(path, data={"question": "Which red?", "context": "It says red [p2-1]."})
    assert made.cites == ["p2-1"]
    assert set_question(path, index=1, data={"context": "Red [p2-1], as the door [p1-2]."}).cites == ["p2-1", "p1-2"]
    for data, why in (({"context": "Red."}, "lost its citations"), ({"from": ["p1-2"]}, "change it there")):
        with pytest.raises(ValueError, match=why):
            set_question(path, index=1, data=dict(data))


def test_the_marks_in_the_rules_say_what_rests_on_a_question(path):
    def answered(name):
        return {"question": f"{name}?", "answer": name, "alternative": "Not.", "context": "Open [p2-1].", "requirements": ["R1"]}

    for name in ("First", "Second"):
        set_question(path, data=answered(name))
    update_requirement(path, "R2", patch={"rule": "It locks [p1-3]. So it is [decided Q2]."})
    file = read_requirements(path)
    assert [q.updated for q in file.question] == [["R1"], ["R1", "R2"]]
    with pytest.raises(ValueError, match="edit the rule first"):
        update_question(path, index=2, not_affected={"R2": "It is not."})
    with pytest.raises(ValueError, match="edit the rule first"):
        set_question(path, index=2, data={"requirements": ["R1"]})
    with pytest.raises(ValueError, match="out of range"):
        update_requirement(path, "R1", patch={"rule": "It closes [p1-2]. So it is [decided Q9]."})
    with pytest.raises(ValueError, match="names no question"):
        update_requirement(path, "R1", patch={"rule": "It closes [p1-2]. So it is [decided A2]."})
    set_question(path, index=1)  # removes it, and the other is now the first
    assert read_requirements(path).requirement[1].rule == "It locks [p1-3]. So it is [decided Q1]."
    _, warnings = update_requirement(path, "R2", patch={"rule": "It locks [p1-3]."})
    assert "R2 no longer rests on Q1" in warnings[0]
    assert read_requirements(path).question[0].updated == ["R1"]


def test_only_the_human_accepts_and_a_rejection_has_a_reason(asked):
    for patch, why in (({"status": "accepted"}, "protected"), ({"colour": "red"}, "Unknown"), ({}, "at least one field")):
        with pytest.raises(ValueError, match=why):
            update_requirement(asked, "R1", patch=dict(patch))
    changed, _ = update_requirement(asked, "R2", patch={"rule": "It locks in 2 s."})
    assert changed.status == "needs_review"  # it was accepted as it stood before
    with pytest.raises(ValueError, match="empty"):
        update_requirement(asked, "R1", reject_reason="  ")
    rejected, _ = update_requirement(asked, "R1", reject_reason="Same as R2.")
    assert (rejected.status, rejected.rejection_reason) == ("rejected", "Same as R2.")


def test_requirements_are_added_merged_and_deleted_in_printed_order(path):
    file = read_requirements(path)
    file.permission = [Permission(permission="It may glow.", applies_to="a lamp", requirements=["R2"], cites=["p2-1"])]
    write_requirements(path, file)

    def names() -> dict[str, str]:
        return {r.id: r.name for r in read_requirements(path).requirement}

    added = add_requirement(path, data=dict(LOCK))
    assert (added.id, added.status) == ("R2", "needs_review")
    assert names() == {"R1": "Closing", "R2": "Lock", "R3": "Lamp"}
    assert read_requirements(path).permission[0].requirements == ["R3"]  # still the lamp
    merged, _ = merge_requirements(path, "R1", ["R2", "R3"], patch={"rule": "It closes, locks and is red."})
    assert (merged.cites, merged.pages) == (["p1-2:3", "p1-3", "p2-1"], [1, 2])
    assert names() == {"R1": "Closing"} and read_requirements(path).permission[0].requirements == ["R1"]
    delete_requirement(path, "R1")
    assert names() == {} and read_requirements(path).permission[0].requirements == []


def test_once_frozen_an_id_is_neither_changed_nor_reused(path, capsys):
    assert review_main(["update", "freeze", "--requirements", str(path)]) == 0
    assert "2 Requirements are final" in capsys.readouterr().out
    assert add_requirement(path, data=dict(LOCK)).id == "R3"
    assert delete_requirement(path, "R1") == {} == delete_requirement(path, "R3")
    assert [r.id for r in read_requirements(path).requirement] == ["R2"]
    assert add_requirement(path, data=dict(LOCK)).id == "R4"
    with pytest.raises(ValueError, match="not found"):
        freeze(path.with_name("none.toml"))


def test_scope_leaves_the_review_as_it_is(asked):
    [changed] = set_requirement_scope(asked, ["R2"], scope="out_of_scope", reason="Phase 2")
    assert (changed.status, changed.scope, changed.scope_reason) == ("accepted", "out_of_scope", "Phase 2")


def test_the_command_says_what_it_did_or_why_not(path, capsys):
    def run(*arguments: str) -> int:
        return review_main(["update", *arguments, "--requirements", str(path)])

    assert run("requirement", "R1", "--json", '{"rule": "It shuts."}') == 0
    assert run("add", "--json", json.dumps(LOCK)) == 0
    assert run("merge", "R1", "R2") == run("scope", "R1", "--out-of-scope", "--reason", "Later.") == 0
    assert run("requirement", "R2", "--reject", "--reason", "No lamp.") == run("delete", "R1") == 0
    said = capsys.readouterr().out
    assert [line.split(".")[0] for line in said.splitlines()] == [
        "Updated R1, to review again", "Added R2, to review", "Merged into R1, to review again",
        "Set out_of_scope on R1", "Rejected R2: No lamp", "Deleted R1",
    ]  # fmt: skip
    for refused in (("requirement", "R9", "--json", "{}"), ("requirement", "R1"), ("add", "--json", "[]"), ("add", "--json", "{")):
        assert run(*refused) == 2 and capsys.readouterr().err.startswith("Refused: ")
