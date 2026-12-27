"""Assumptions: decided unclear points stay visible from the model's answer to the human's verdict."""

import json
import re
from pathlib import Path

import pytest

from bvp.mining.requirements import (
    Assumption,
    GroundedRequirement,
    GroundedSet,
    DerivedAssumption,
    DerivedRequirement,
    read_requirements,
    write_requirements,
)
from bvp.review.cli import _format_reject_event
from bvp.review.page import requirement_cards
from bvp.review.tabs import (
    AssumptionVerdict,
    RefusedVerdict,
    RequirementVerdict,
    assumption_tab,
    requirement_tab,
)
from bvp.review.update import main as update
from fake_claude import FakeClaude, faithful, finding, repair, requirement
from test_derive_skill import GOOD, Skill
from test_review_live import _setup_workspace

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


# -- Reviewing ---------------------------------------------------------------------------------


@pytest.fixture
def workspace(tmp_path) -> tuple[Path, Path, Path]:
    """R1 needs review, R2 is accepted, and both rest on one Assumption."""
    path, chunks, conversion = _setup_workspace(tmp_path)
    file = read_requirements(path)
    file.assumption = [Assumption.model_validate(CLOSED)]
    write_requirements(path, file)
    return path, chunks, conversion


def statuses(path: Path) -> dict[str, str]:
    return {r.id: r.status for r in read_requirements(path).requirement}


def test_it_is_written_and_read_back(workspace):
    assert read_requirements(workspace[0]).assumption == [Assumption.model_validate(CLOSED)]
    assert "overturned" not in workspace[0].read_text()


def test_a_card_shows_what_it_assumes_with_its_sources_and_comes_first(workspace, tmp_path):
    path, chunks, conversion = workspace
    file = read_requirements(path)
    file.assumption[0].requirements = ["R2"]
    write_requirements(path, file)
    first, last = requirement_cards(path, tmp_path / "none.pdf", chunks, conversion, cites_index={})
    assert (first["id"], last["id"]) == ("R2", "R1")
    assert first["assumptions"][0]["alternative"] == CLOSED["alternative"] and not last["assumptions"]
    assert [c["id"] for c in first["citations"]] == ["6.2-2", "6.2-1"]
    assert first["fingerprint"] != file.requirement[1].fingerprint


def test_a_card_is_not_accepted_while_a_source_of_its_assumption_is_unverified(workspace):
    tab = requirement_tab(workspace[0], unverified_sources=lambda cites: [c for c in cites if c == "6.2-2"])
    with pytest.raises(RefusedVerdict, match="6.2-2"):
        tab.record(RequirementVerdict(id="R1", status="accepted"))


def test_a_verdict_on_a_card_whose_assumption_changed_since_is_refused(workspace):
    path = workspace[0]
    file = read_requirements(path)
    seen = file.fingerprint(file.requirement[0])
    file.assumption[0].alternative = "Something else."
    write_requirements(path, file)
    tab = requirement_tab(path)
    assert not tab.is_current(RequirementVerdict(id="R1", status="accepted", fingerprint=seen))


def test_overturning_sends_every_requirement_that_rests_on_it_to_be_revised(workspace):
    path = workspace[0]
    tab = assumption_tab(path)
    tab.record(AssumptionVerdict(assumption=CLOSED["assumption"], overturned=CLOSED["alternative"]))
    file = read_requirements(path)
    assert statuses(path) == {"R1": "needs_revision", "R2": "needs_revision"}
    assert all(CLOSED["alternative"] in r.review_note for r in file.requirement)
    assert file.assumption[0].reading == CLOSED["alternative"]
    with pytest.raises(RefusedVerdict, match="does not follow your decision"):
        requirement_tab(path).record(RequirementVerdict(id="R1", status="accepted"))

    tab.record(AssumptionVerdict(assumption=CLOSED["assumption"]))
    assert statuses(path) == {"R1": "needs_review", "R2": "needs_review"}
    assert not any(r.review_note for r in read_requirements(path).requirement)


def test_the_agent_is_told_to_carry_an_overturned_assumption_through(workspace, tmp_path):
    path, chunks, conversion = workspace
    assumption_tab(path).record(AssumptionVerdict(assumption=CLOSED["assumption"], overturned="At 9 s."))
    card = requirement_cards(path, tmp_path / "none.pdf", chunks, conversion, cites_index={})[0]
    said = _format_reject_event({"tab": "requirements", "key": "R1", "action": "overturned", "card": card})
    assert said.startswith("OVERTURNED [requirements] R1") and "Instead: At 9 s." in said
    assert "1: At 9 s." in said and "do not discuss" in said


def test_restoring_after_the_revision_has_it_undone(workspace):
    path = workspace[0]
    tab = assumption_tab(path)
    tab.record(AssumptionVerdict(assumption=CLOSED["assumption"], overturned="At 9 s."))
    file = read_requirements(path)
    for r in file.requirement:  # as a revision leaves them
        r.status, r.review_note = "needs_review", ""
    write_requirements(path, file)
    tab.record(AssumptionVerdict(assumption=CLOSED["assumption"]))
    assert "Not: At 9 s. Instead: Closed is what" in read_requirements(path).requirement[0].review_note


def test_the_agent_records_changes_overturns_and_removes_through_the_cli(workspace, capsys):
    path, chunks, conversion = workspace

    def run(*arguments: str) -> int:
        where = ("--requirements", str(path), "--chunks", str(chunks), "--conversion", str(conversion))
        return update(["--port", "1", "assumption", *arguments, *where])

    new = CLOSED | {"assumption": "It beeps.", "requirements": ["R1"]}
    assert run("--json", json.dumps(new)) == 0
    assert statuses(path)["R2"] == "accepted"  # not concerned
    assert run("--index", "2", "--json", '{"requirements": ["R2"]}') == 0
    assert statuses(path)["R2"] == "needs_review"
    assert run("--index", "2", "--remove") == 0
    assert len(read_requirements(path).assumption) == 1
    assert run("--index", "1", "--overturn", "At 9 s.") == 0
    assert "carry it through to R1, R2" in capsys.readouterr().out
    assert run("--index", "1", "--restore") == 0
    for refused in (
        ("--json", json.dumps(new | {"from": ["6.2-9"]})), ("--json", json.dumps(new | {"requirements": ["R9"]})),
        ("--json", json.dumps(new | {"overturned": "Mine."})), ("--index", "5", "--remove"), ("--index", "1"),
        ("--index", "1", "--overturn", " "),
    ):  # fmt: skip
        assert run(*refused) == 2, refused


def test_merging_and_deleting_requirements_carries_the_assumption(workspace):
    path, chunks, conversion = workspace
    where = ["--requirements", str(path), "--chunks", str(chunks), "--conversion", str(conversion)]
    assert update(["--port", "1", "merge", "R1", "R2", *where]) == 0
    assert read_requirements(path).assumption[0].requirements == ["R1"]
    assert update(["--port", "1", "delete", "R1", *where]) == 0
    assert read_requirements(path).assumption == []


def test_grounding_again_keeps_what_was_overturned_and_reopens_what_assumes_otherwise(workspace):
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

    ground_again()
    assert file.requirement[0].status == "accepted"
    _, notes = ground_again(why="For another reason.")
    assert file.requirement[0].status == "needs_review" and "what it assumes changed" in notes[-1]
    file.assumption[0].overturned = "At 9 s."
    ground_again()
    assert [a.overturned for a in file.assumption] == ["At 9 s."]


def test_a_revision_follows_an_overturned_assumption_and_leaves_it_overturned(workspace, tmp_path):
    path, chunks, conversion = workspace
    assumption_tab(path).record(AssumptionVerdict(assumption=CLOSED["assumption"], overturned=CLOSED["alternative"]))
    fake = FakeClaude(tmp_path)
    changed = [
        requirement("6.2-1", id="R1", rule="The lock engages in 5 s."),
        requirement("6.2-2", id="R2", rule="It locks within 2 s."),
    ]
    # The model tries to put the first reading back: the human's decision stands.
    reply = repair(*changed, assumptions=[CLOSED | {"id": "A1"}])
    done = fake.run_script(
        "revise.py", "--cap", "100000", "--requirements", str(path), "--chunks", str(chunks),
        "--conversion", str(conversion), "--out", str(tmp_path / "revise"), replies=(reply, faithful("R1", "R2")),
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert f'"assumption": "{CLOSED["alternative"]}"' in fake.text(1)
    file = read_requirements(path)
    assert [a.overturned for a in file.assumption] == [CLOSED["alternative"]]
    assert file.requirement[0].rule == "The lock engages in 5 s." and set(statuses(path).values()) == {"needs_review"}


# -- One tool for every Specification ----------------------------------------------------------


def test_prompts_and_skills_name_no_protocol():
    """They serve every Specification: what belongs to one goes into its profile or policies."""
    files = [*(ROOT / "src/bvp/derive").glob("*.md"), *(ROOT / "skills").glob("*/SKILL.md"), ROOT / "specs/policies.md"]
    assert len(files) > 10
    of_one = re.compile(r"\bCAN\b|\b(?:11898|MQTT|Wishbone|SOF|EOF|bus|buses|arbitration|dominant|recessive|bit[- ]stuffing)\b")
    assert {f.name: found for f in files if (found := of_one.findall(f.read_text()))} == {}
