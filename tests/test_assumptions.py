"""Assumptions: decided open points stay visible from the model's answer to the human's verdict."""

import json
import re
from pathlib import Path

import pytest

from bvp.mining.requirements import (
    DerivedAssumption,
    DerivedRequirement,
    GroundedRequirement,
    GroundedSet,
    KeptQuestion,
    read_requirements,
    write_requirements,
)
from bvp.review.cli import _format_reject_event
from bvp.review.page import question_cards, requirement_cards
from bvp.review.tabs import (
    QuestionVerdict,
    RefusedVerdict,
    RequirementVerdict,
    question_tab,
    requirement_tab,
)
from bvp.review.update import main as update
from fake_claude import FakeClaude, faithful, finding, repair, requirement
from test_derive_skill import GOOD, Skill
from test_review_live import _setup_workspace

ASKED = "When does the door count as closed?"
ROOT = Path(__file__).resolve().parents[1]
CLOSED = {
    "assumption": "Closed is what the sensor reports.", "alternative": "Closed is when the lock engages.",
    "why": "The sensor is visible outside.", "requirements": ["R1", "R2"], "from": ["6.2-1", "6.2-2"],
}  # fmt: skip


# -- Deriving ----------------------------------------------------------------------------------


@pytest.fixture
def skill(tmp_path) -> Skill:
    return Skill(tmp_path)


def test_a_derived_assumption_is_compared_and_kept(skill):
    done = skill.run(GOOD | {"assumptions": [CLOSED]}, faithful("R1", "R2"))
    assert done.returncode == 0, done.stderr
    assert '"id": "A1"' in skill.text(2).split("# Assumptions")[1]
    assert skill.answer()["assumptions"] == [CLOSED | {"id": "A1"}]
    assert "1 assumptions; 0 open questions" in done.stdout


def test_a_repair_changes_adds_and_removes_assumptions_and_they_are_compared_again(skill):
    other = CLOSED | {"assumption": "It locks at once.", "requirements": ["R2"]}
    reply = repair(assumptions=[CLOSED | {"id": "A1", "why": "Better."}, CLOSED | {"assumption": "New.", "requirements": ["R1"]}],
                   removed_assumptions=["A2"])
    done = skill.run(GOOD | {"assumptions": [CLOSED, other]}, finding("R2", "6.2-2"), reply, faithful("R1", "R2"))
    assert done.returncode == 0, done.stderr
    assert "It locks at once." in skill.text(3)
    assert [(a["id"], a["why"]) for a in skill.answer()["assumptions"]] == [
        ("A1", "Better."), ("A2", CLOSED["why"]),
    ]  # fmt: skip
    assert '"id": "R1"' in skill.text(4) and '"id": "R2"' in skill.text(4)


def test_an_assumption_no_requirement_rests_on_is_asked_and_never_dropped(skill):
    done = skill.run(GOOD | {"assumptions": [CLOSED | {"requirements": ["R9"]}]}, faithful("R1", "R2"))
    assert done.returncode == 0, done.stderr
    assert "0 assumptions; 1 open questions" in done.stdout


def test_a_malformed_assumption_is_shown_to_the_repair(skill):
    broken = {k: v for k, v in CLOSED.items() if k != "alternative"}
    done = skill.run(
        GOOD | {"assumptions": [broken]}, faithful("R1", "R2"),
        repair(assumptions=[CLOSED | {"id": "A1"}]), faithful("R1", "R2"),
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert '"refused"' in skill.text(3) and CLOSED["assumption"] in skill.text(3)
    assert skill.answer()["assumptions"] == [CLOSED | {"id": "A1"}]


def test_project_policies_reach_the_steps_that_decide(skill, tmp_path):
    (tmp_path / "policies.md").write_text("- Doors are mandatory.\n")
    more = ("--policies", str(tmp_path / "policies.md"))
    done = skill.run(GOOD, finding("R1", "6.2-1"), repair(accept=False), more=more)
    assert done.returncode == 0, done.stderr
    assert all("## Project policies\n\n- Doors are mandatory." in call["prompt"] for call in skill.asked())


def test_without_policies_the_run_says_so(skill, tmp_path):
    done = skill.run(GOOD, faithful("R1", "R2"), more=("--policies", str(tmp_path / "none.md")))
    assert "No project policies" in done.stdout
    assert "Project policies" not in skill.asked()[0]["prompt"]


# -- Reviewing: each is a question that is answered -------------------------------------------


@pytest.fixture
def workspace(tmp_path) -> tuple[Path, Path, Path]:
    """R1 needs review, R2 is accepted, and both are written by the answer to one question."""
    path, chunks, conversion = _setup_workspace(tmp_path)
    file = read_requirements(path)
    file.question = [KeptQuestion.decide(DerivedAssumption.model_validate(CLOSED | {"question": ASKED}), ["R1", "R2"])]
    write_requirements(path, file)
    return path, chunks, conversion


def statuses(path: Path) -> dict[str, str]:
    return {r.id: r.status for r in read_requirements(path).requirement}


def the_question(path: Path) -> KeptQuestion:
    [question] = read_requirements(path).question
    return question


def verdict(answer: str = CLOSED["assumption"], **more) -> QuestionVerdict:
    return QuestionVerdict(question=ASKED, answer=answer, **more)


def test_a_file_that_keeps_assumptions_apart_is_read_as_answered_questions(workspace):
    path = workspace[0]
    rest = path.read_text().split("[[question]]")[0]
    fields = "\n".join(f"{name} = {json.dumps(value)}" for name, value in CLOSED.items())
    path.write_text(f"{rest}\n[[assumption]]\n{fields}\n\n[[assumption]]\n{fields.replace('Closed is what', 'It is what')}\noverturned = \"At 9 s.\"\n")
    kept, changed = read_requirements(path).question
    assert kept.question == f"Is this the right reading? {CLOSED['assumption']}"
    assert (kept.answer, kept.alternative, kept.context, kept.updated) == (
        CLOSED["assumption"], CLOSED["alternative"], CLOSED["why"], ["R1", "R2"],
    )  # fmt: skip
    assert changed.answer == "At 9 s." and not changed.as_decided and changed.to_check == ["R1", "R2"]
    write_requirements(path, read_requirements(path))
    assert "[[assumption]]" not in path.read_text() and read_requirements(path).question == [kept, changed]


def test_open_questions_come_first_then_those_most_requirements_rest_on(workspace, tmp_path):
    path, chunks, conversion = workspace
    file = read_requirements(path)
    narrow = file.question[0].model_copy(update={"question": "Narrow?", "updated": ["R1"]})
    file.question = [narrow, file.question[0], KeptQuestion(question="Open?", cites=["6.2-1"])]
    write_requirements(path, file)
    cards = question_cards(path, tmp_path / "none.pdf", chunks, conversion, cites_index={})
    assert [(c["index"], c["question"]) for c in cards] == [(3, "Open?"), (2, ASKED), (1, "Narrow?")]
    assert cards[1]["as_decided"] and cards[1]["alternative"] == CLOSED["alternative"]
    first = requirement_cards(path, tmp_path / "none.pdf", chunks, conversion, cites_index={})[0]
    assert first["id"] == "R1" and [q["index"] for q in first["questions"]] == [1, 2, 3]


def test_a_requirement_is_accepted_only_after_the_questions_it_rests_on(workspace):
    path = workspace[0]
    with pytest.raises(RefusedVerdict, match="Q1"):
        requirement_tab(path).record(RequirementVerdict(id="R1", status="accepted"))
    question_tab(path).record(verdict(accepted=True))  # written by the answer: nothing else to do
    requirement_tab(path).record(RequirementVerdict(id="R1", status="accepted"))
    assert statuses(path)["R1"] == "accepted" and the_question(path).accepted


def test_another_answer_has_its_requirements_checked_before_it_is_accepted(workspace):
    path, chunks, conversion = workspace
    tab = question_tab(path)
    tab.record(verdict(other=True))
    question = the_question(path)
    assert (question.answer, question.alternative) == (CLOSED["alternative"], CLOSED["assumption"])
    assert not question.as_decided and question.to_check == ["R1", "R2"]
    with pytest.raises(RefusedVerdict, match="R1, R2"):
        tab.record(verdict(CLOSED["alternative"], accepted=True))
    with pytest.raises(RefusedVerdict):  # a page from before the change
        tab.record(verdict(other=True))

    where = ["--requirements", str(path), "--chunks", str(chunks), "--conversion", str(conversion)]
    edit = ["requirement", "R1", "--json", '{"rule": "The lock engages in 5 s."}', "--for-question", "1", *where]
    assert update(["--port", "1", *edit]) == 0
    rest = ["question", "--index", "1", "--not-affected", "R2=It is about the lock.", "--search", "lock", *where]
    assert update(["--port", "1", *rest]) == 0
    tab.record(verdict(CLOSED["alternative"], accepted=True))
    assert the_question(path).accepted


def test_the_agent_is_told_what_was_answered_and_what_else_could_be(workspace, tmp_path):
    path, chunks, conversion = workspace
    question_tab(path).record(verdict(other=True))
    card = question_cards(path, tmp_path / "none.pdf", chunks, conversion, cites_index={})[0]
    said = _format_reject_event({"tab": "questions", "key": ASKED, "action": "apply_answer", "card": card})
    assert f"answer: {CLOSED['alternative']}" in said and f"alternative: {CLOSED['assumption']}" in said
    assert "R1 (open), R2 (open)" in said and "do not discuss" in said


def test_the_agent_adds_changes_and_removes_answered_questions_through_the_cli(workspace):
    path, chunks, conversion = workspace

    def run(*arguments: str) -> int:
        where = ("--requirements", str(path), "--chunks", str(chunks), "--conversion", str(conversion))
        return update(["--port", "1", "question", *arguments, *where])

    new = {
        "question": "Does it beep?", "answer": "It beeps.", "alternative": "It is silent.", "context": "Safer.",
        "requirements": ["R1"], "from": ["6.2-1"],
    }  # fmt: skip
    assert run("--json", json.dumps(new)) == 0
    question_tab(path).record(QuestionVerdict(question="Does it beep?", answer="It beeps.", accepted=True))
    assert run("--index", "2", "--json", '{"answer": "It beeps twice."}') == 0
    changed = read_requirements(path).question[1]
    assert changed.as_decided and not changed.accepted and changed.updated == ["R1"]
    for refused in (
        ("--json", json.dumps(new | {"question": ASKED})), ("--json", json.dumps(new | {"from": ["6.2-9"]})),
        ("--json", json.dumps(new | {"question": "New?", "requirements": ["R9"]})), ("--index", "5", "--remove"),
        ("--json", json.dumps(new | {"question": "New?", "alternative": ""})), ("--remove",),
        ("--index", "1", "--json", '{"accepted": true}'),
    ):  # fmt: skip
        assert run(*refused) == 2, refused
    assert run("--index", "2", "--remove") == 0
    assert the_question(path).question == ASKED
    question_tab(path).record(verdict(other=True))
    assert run("--index", "1", "--remove") == 2  # the user's answer is not the agent's to remove
    assert run("--index", "1", "--json", '{"answer": "Mine."}') == 2


def test_merging_and_deleting_requirements_carries_the_question(workspace):
    path, chunks, conversion = workspace
    where = ["--requirements", str(path), "--chunks", str(chunks), "--conversion", str(conversion)]
    assert update(["--port", "1", "merge", "R1", "R2", *where]) == 0
    assert the_question(path).updated == ["R1"]
    assert update(["--port", "1", "delete", "R1", *where]) == 0
    assert read_requirements(path).question == []


def test_grounding_again_keeps_what_the_human_answered_or_accepted(workspace):
    path = workspace[0]
    file = read_requirements(path)
    kept = {name: getattr(file.requirement[1], name) for name in DerivedRequirement.model_fields}
    again = GroundedRequirement(
        key="M1", pages=[2], requirement=DerivedRequirement(**kept),
        source_fingerprints=file.requirement[1].source_fingerprints or {},
    )  # fmt: skip

    def ground_again(**changed):
        new = DerivedAssumption.model_validate(CLOSED | {"requirements": ["M1"]} | changed)
        return file.replace(
            GroundedSet(requirements=[again], assumptions=[new]), {"6.2"}, lambda i: i.startswith("6.2"), lambda _: "6.2"
        )

    file.question[0].accepted, file.requirement[1].status = True, "accepted"
    ground_again()
    assert file.requirement[0].status == "accepted" and file.question[0].accepted
    assert file.question[0].question == ASKED
    _, notes = ground_again(why="For another reason.")
    assert file.requirement[0].status == "needs_review" and "a question it rests on changed" in notes[-1]
    assert not file.question[0].accepted
    file.question[0].give("At 9 s.")
    ground_again()
    assert [q.answer for q in file.question] == ["At 9 s."]


def test_a_revision_leaves_the_answer_of_a_human(workspace, tmp_path):
    path, chunks, conversion = workspace
    question_tab(path).record(verdict(other=True))
    file = read_requirements(path)
    file.requirement[0].status, file.requirement[0].review_note = "needs_revision", "Follow the new answer."
    write_requirements(path, file)
    fake = FakeClaude(tmp_path)
    changed = requirement("6.2-1", id="R1", rule="The lock engages in 5 s.")
    # The model tries to put its first answer back: the human's stands.
    reply = repair(changed, assumptions=[CLOSED | {"id": "A1"}])
    done = fake.run_script(
        "revise.py", "--cap", "100000", "--requirements", str(path), "--chunks", str(chunks),
        "--conversion", str(conversion), "--out", str(tmp_path / "revise"), replies=(reply, faithful("R1", "R2")),
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert f'"assumption": "{CLOSED["alternative"]}"' in fake.text(1)
    assert the_question(path).answer == CLOSED["alternative"]
    assert read_requirements(path).requirement[0].rule == "The lock engages in 5 s."


# -- One tool for every Specification ----------------------------------------------------------


def test_prompts_and_skills_name_no_protocol():
    """They serve every Specification: what belongs to one goes into its profile or policies."""
    files = [*(ROOT / "src/bvp/derive").glob("*.md"), *(ROOT / "skills").glob("*/SKILL.md"), ROOT / "specs/policies.md"]
    assert len(files) > 10
    of_one = re.compile(r"\bCAN\b|\b(?:11898|MQTT|Wishbone|SOF|EOF|bus|buses|arbitration|dominant|recessive|bit[- ]stuffing)\b")
    assert {f.name: found for f in files if (found := of_one.findall(f.read_text()))} == {}
