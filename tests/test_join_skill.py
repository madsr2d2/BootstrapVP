"""The bvp-derive skill's join.py, against a ``claude`` that replies what the test says."""

import json
import subprocess
from pathlib import Path

import pytest

from bvp.conversion.specification_profile import record_specification_profile
from bvp.mining.bundles import BundleBlock, BundleClause, ClauseBundle
from bvp.mining.chunks import Chunk
from bvp.mining.chunks_cli import main as write_chunks
from bvp.mining.grounding import Citable, ground
from bvp.mining.render import write_bundles
from fake_claude import FakeClaude, derived, repair, requirement
from specification_profiles import ISO

DOORS = {
    "1": "The front door shall close in 5 s. It shall lock. It may creak.",
    "2": "The rear door shall close in 7 s. It should shine.",
    "3": "The hatch shall close in 9 s.",
}


def named(name: str, *cites: str, **fields) -> dict:
    return requirement(*cites, name=name, **({"rule": f"{name}."} | fields))


ANSWERS = {
    "1": derived(
        named("Front", "1-1", rule="The front door closes in 5 s."), named("Lock", "1-2"),
        permissions=[{"permission": "It creaks.", "applies_to": "doors", "requirements": ["R1", "R2"], "from": ["1-3"]}],
        questions=[{"question": "How fast is the rear door?", "from": ["1-1"]}],
    ),
    "2": derived(
        named("Rear", "2-1", rule="The rear door closes in 7 s."), named("Shine", "2-2", strength="SHOULD"),
    ),
    "3": derived(named("Hatch", "3-1", rule="The hatch closes in 9 s.")),
}  # fmt: skip


def match(*groups: list[str], **fields) -> dict:
    return {"groups": [{"of": list(of), "expected": "It is closed in time."} for of in groups]} | fields


def written(rule: str) -> dict:
    merged = named("Doors close", rule=rule)
    return {k: v for k, v in merged.items() if k != "from"}


def questions(*merges: dict, **fields) -> dict:
    return {"merges": list(merges), "contradictions": [], "texts": []} | fields


def verdicts(*ids: str, **fields) -> dict:
    return {"requirements": [{"id": i, "faithful": True, "findings": []} for i in ids]} | fields


class Skill(FakeClaude):
    def __init__(self, root: Path):
        super().__init__(root)
        bundles = {
            n: ClauseBundle(clause=BundleClause(
                clause_id=clause_id, title=f"Doors {clause_id}", page_start=1, page_end=1, subclauses=[],
                blocks=[BundleBlock(kind="text", markdown=text, page=1, informative=False)], figures=[],
            ))
            for n, (clause_id, text) in enumerate(DOORS.items())
        }  # fmt: skip
        write_bundles(bundles, root / "bundles")
        record_specification_profile(ISO, root)
        write_chunks([
            "--bundles", str(root / "bundles"), "--conversion", str(root),
            "--out", str(root / "chunks"),
        ])  # fmt: skip
        for path in (root / "chunks").glob("*.json"):
            out = root / "derive" / path.stem
            out.mkdir(parents=True)
            answer = ANSWERS[str(int(path.name.partition("-")[0]))]
            (out / "answer.json").write_text(json.dumps(answer))

    def run(
        self, *replies: dict, chunks: str = "1 2", cap: int = 200_000, out: str = "join", more: tuple[str, ...] = ()
    ) -> subprocess.CompletedProcess[str]:
        return self.run_script(
            "join.py", *chunks.split(), "--cap", str(cap), "--chunk-files", str(self.root / "chunks"),
            "--derived", str(self.root / "derive"), "--conversion", str(self.root),
            "--out", str(self.root / out), "--at-once", "1", "--batch-write", "1", "--workers", "1", *more, replies=replies,
        )  # fmt: skip

    def answer(self, out: str = "join") -> dict:
        return json.loads((self.root / out / "answer.json").read_text())

    def joined(self) -> dict[str, dict]:
        return {r["id"]: r for r in self.answer()["requirements"]}

    def report(self) -> str:
        return (self.root / "join/report.md").read_text()


@pytest.fixture
def skill(tmp_path) -> Skill:
    return Skill(tmp_path)


BOTH = written("The front door closes in 5 s, the rear door in 7 s.")


def test_what_belongs_together_is_written_from_its_parts_and_compared(skill):
    done = skill.run(match(["001/R1", "002/R1"]), BOTH, verdicts("M1"))
    assert done.returncode == 0, done.stderr
    assert skill.steps() == ["Match", "Write", "Compare"]
    so_far, new = skill.text(1).split("# Requirements of the next chunk")
    assert '"001/R1"' in so_far and "closes in 5 s." in so_far
    assert '"clauses": ["1"]' in so_far and '"coverage"' in so_far
    assert "The rear door closes in 7 s." in new and "1 Doors 1" in so_far
    assert "[1-1] The front door shall" in skill.text(2)  # writer sees cited text
    assert list(skill.joined()) == ["M1", "001/R2", "002/R2"]
    assert skill.joined()["M1"]["from"] == ["1-1", "2-1"]
    assert "[1-1] The front door shall" in skill.text(3) and "It should shine" not in skill.text(3)
    [permission] = skill.answer()["permissions"]
    assert permission["requirements"] == ["M1", "001/R2"]
    assert "M1 Doors close: written from 001/R1 Front; 002/R1 Rear" in skill.report()
    assert "door" not in done.stdout.lower()  # counts only


def test_nothing_that_matches_takes_one_call(skill):
    assert skill.run(match()).returncode == 0
    assert len(skill.joined()) == 4 and skill.steps() == ["Match"]


@pytest.mark.parametrize(
    ("reply", "why"),
    [
        (match(["001/R1", "002/R9"]), "002/R9 is unknown"),
        (match(["001/R1", "002/R2"]), "differ in strength"),
        (match(covered=[{"id": "002/R2", "by": ["001/R1"]}]), "differ in strength"),
        (match(covered=[{"id": "002/R1", "by": ["002/R1"]}]), "an ID is unknown"),
        (match(answered=[{"question": "Q7", "by": ["001/R1"], "answer": "Yes."}]), "an ID is unknown"),
    ],
)
def test_a_match_that_cannot_be_is_not_carried_out(skill, reply, why):
    done = skill.run(reply)
    assert done.returncode == 0, done.stderr
    assert len(skill.joined()) == 4
    assert why in skill.report().split("# Matches not carried out")[1]


TWO = match(["001/R1", "002/R1"], ["001/R1", "001/R2"])
TWO["groups"][1] |= {"expected": "It is locked.", "monitor": "the lock", "against": "the door position"}


def test_a_requirement_with_two_comparisons_goes_into_two_merges(skill):
    done = skill.run(TWO, BOTH, written("The front door closes in 5 s and locks."), verdicts("M1", "M2"))
    assert done.returncode == 0, done.stderr
    assert skill.steps() == ["Match", "Write", "Write", "Compare"]
    assert "001/R1 is also part of the one judged by: It is locked." in skill.text(2)
    assert "001/R1 is also part of the one judged by: It is closed in time." in skill.text(3)
    assert "The one comparison: the lock, against the door position" in skill.text(3)
    assert set(skill.joined()) == {"M1", "M2", "002/R2"}
    assert skill.answer()["permissions"][0]["requirements"] == ["M1", "M2"]


def test_a_requirement_stays_when_one_of_its_two_merges_is_refused(skill):
    done = skill.run(TWO, BOTH, {"refused": "Two things."}, verdicts("M1"))
    assert done.returncode == 0, done.stderr
    assert set(skill.joined()) == {"M1", "001/R1", "001/R2", "002/R2"}


def test_the_writer_may_refuse_a_merge(skill):
    assert skill.run(match(["001/R1", "002/R1"]), {"refused": "Two checkers."}).returncode == 0
    assert len(skill.joined()) == 4 and "Two checkers." in skill.report()


def test_a_covered_requirement_leaves_its_citations_to_those_that_cover_it(skill):
    reply = match(covered=[{"id": "001/R2", "by": ["001/R1", "002/R1"]}])
    done = skill.run(reply, verdicts("001/R1", "002/R1"))
    assert done.returncode == 0, done.stderr
    assert set(skill.joined()) == {"001/R1", "002/R1", "002/R2"}
    assert all("1-2" in skill.joined()[i]["from"] for i in ("001/R1", "002/R1"))
    assert "[1-2] It shall lock." in skill.text(2)
    assert skill.answer()["permissions"][0]["requirements"] == ["001/R1", "002/R1"]


LOSSY = written("The doors close in 5 s.")


def test_what_a_comparison_finds_in_a_merge_is_repaired(skill):
    found = {"kind": "lost", "sentence": "2-1", "text": "", "requirement": "", "fix": "Add 7 s."}
    lost = {"requirements": [{"id": "M1", "faithful": False, "findings": [found]}]}
    better = BOTH | {"id": "M1", "from": ["1-1", "2-1"]}
    repaired = {"decisions": [{"finding": 1, "accept": True, "reason": "Right."}], "changed": [better]}
    done = skill.run(match(["001/R1", "002/R1"]), LOSSY, lost, repaired, verdicts("M1"))
    assert done.returncode == 0, done.stderr
    assert skill.steps() == ["Match", "Write", "Compare", "Repair", "Compare"]
    assert "# The other Requirements\n\n001/R2 Lock" in skill.text(4) and "Shine" in skill.text(4)
    assert "in 7 s" in skill.joined()["M1"]["rule"]


def test_a_number_lost_in_a_merge_is_reported_but_not_repaired(skill):
    assert skill.run(match(["001/R1", "002/R1"]), LOSSY, verdicts("M1")).returncode == 0
    assert skill.steps() == ["Match", "Write", "Compare"]
    assert "- M1 Doors close: 002/R1 Rear has 7" in skill.report()


def given_as_context(skill: Skill, clause_id: str, to: str) -> None:
    """Chunk ``to`` gets the Clause printed in Chunk ``clause_id`` as context, as a Chunk
    whose text refers to it does."""
    [own] = (skill.root / "chunks").glob(f"*-{clause_id}.json")
    [path] = (skill.root / "chunks").glob(f"*-{to}.json")
    chunk = json.loads(path.read_text())
    printed = json.loads(own.read_text())["clauses"][0]
    chunk["context"].append({
        "clause_id": clause_id, "title": printed["title"], "page_start": 1, "page_end": 1, "subclauses": [],
        "blocks": [{"kind": "text", "markdown": DOORS[clause_id], "page": 1, "informative": False}], "figures": [],
    })  # fmt: skip
    path.write_text(json.dumps(chunk))


def cites_also(skill: Skill, chunk: str, *cites: str) -> None:
    [path] = (skill.root / "derive").glob(f"00{chunk}-*/answer.json")
    answer = json.loads(path.read_text())
    answer["requirements"][0]["from"] += cites
    path.write_text(json.dumps(answer))


def test_a_clause_whose_sentences_are_judged_in_the_set_is_only_named(skill):
    given_as_context(skill, "2", to="1")
    cites_also(skill, "1", "Clause 2")
    done = skill.run(match(["001/R1", "003/R1"]), BOTH, verdicts("M1"), chunks="all", more=("--at-once", "9"))
    assert done.returncode == 0, done.stderr
    assert skill.joined()["M1"]["from"] == ["1-1", "Clause 2", "3-1"]
    assert "[Clause 2] Doors 2 (its sentences are judged" in skill.text(3)
    assert "It should shine." not in skill.text(3)


def test_a_merge_does_not_cite_a_clause_beside_its_own_sentences(skill):
    given_as_context(skill, "2", to="1")
    cites_also(skill, "1", "Clause 2")
    assert skill.run(match(["001/R1", "002/R1"]), BOTH, verdicts("M1")).returncode == 0
    assert skill.joined()["M1"]["from"] == ["1-1", "2-1"]


@pytest.mark.parametrize(("verdict", "closed"), [("right", True), ("unsettled", False)])
def test_an_answer_closes_a_question_only_if_the_text_settles_it(skill, verdict, closed):
    reply = match(answered=[{"question": "Q1", "by": ["002/R1"], "answer": "7 s."}])
    judged = verdicts(answers=[{"question": "Q1", "verdict": verdict, "sentence": "2-1", "why": ""}])
    done = skill.run(reply, judged)
    assert done.returncode == 0, done.stderr
    assert "[2-1]" in skill.text(2) and "002/R1 Rear" in skill.text(2) and "How fast" in skill.text(2)
    assert bool(skill.answer()["questions"]) != closed
    assert ("How fast is the rear door? **7 s.**" in skill.report()) == closed


CONFLICT = match(contradictions=[{"between": ["001/R1", "002/R1"], "what": "5 s or 7 s."}])
SLOWEST = {
    "assumption": "Every door has 7 s.", "alternative": "The front door has 5 s.", "why": "It is the later Clause.",
    "requirements": ["001/R1", "002/R1"], "from": ["1-1", "2-1"],
}  # fmt: skip


def test_a_contradiction_is_decided_with_the_text_of_both_sides_and_recorded(skill):
    changed = named("Front", "1-1", id="001/R1", rule="The front door closes in 7 s.")
    named_it = questions(texts=[{"id": "A1", "question": "How fast is every door?"}])
    done = skill.run(CONFLICT, repair(changed, assumptions=[SLOWEST]), verdicts("001/R1", "002/R1"), named_it)
    assert done.returncode == 0, done.stderr
    assert skill.steps() == ["Match", "Repair", "Compare", "Keep"]
    assert "[1-1]" in skill.text(2) and "[2-1]" in skill.text(2) and '"kind": "conflict"' in skill.text(2)
    assert "Every door has 7 s." in skill.text(3).split("# Assumptions")[1]
    assert skill.answer()["assumptions"] == [SLOWEST | {"id": "A1", "question": "How fast is every door?"}]
    assert skill.joined()["001/R1"]["rule"] == "The front door closes in 7 s."
    assert len(skill.answer()["questions"]) == 1  # the one its Chunk asked


def test_a_rejected_contradiction_is_reported(skill):
    done = skill.run(CONFLICT, repair(accept=False))
    assert done.returncode == 0, done.stderr
    assert "5 s or 7 s. **Rejected:** Because." in skill.report()
    assert len(skill.answer()["questions"]) == 1


def test_an_assumption_follows_its_requirement_into_a_merge_and_names_no_working_id(skill):
    [path] = (skill.root / "derive").glob("002-*/answer.json")
    assumed = SLOWEST | {"requirements": ["R1"], "from": ["2-1"], "why": "As 002/R1 has it."}
    path.write_text(json.dumps(ANSWERS["2"] | {"assumptions": [assumed]}))
    done = skill.run(match(["001/R1", "002/R1"]), BOTH, verdicts("M1"), questions())
    assert done.returncode == 0, done.stderr
    assert "002/R1: Every door has 7 s." in skill.text(1)
    [kept] = skill.answer()["assumptions"]
    assert kept["requirements"] == ["M1"] and kept["why"] == 'As "Rear" has it.'


def test_a_contradiction_a_repair_passes_over_becomes_an_open_question(skill):
    done = skill.run(CONFLICT, repair(), questions())
    assert done.returncode == 0, done.stderr
    question = skill.answer()["questions"][-1]
    assert question["question"] == '"Front", "Rear" contradict each other: 5 s or 7 s.'
    assert question["from"] == ["1-1", "2-1"]


# -- Questions that stand alone --------------------------------------------------------------


def citable_of(skill: Skill) -> Citable:
    chunks = [Chunk.model_validate_json(p.read_text()) for p in sorted((skill.root / "chunks").glob("*.json"))]
    return Citable(chunks, ISO.normative_vocabulary)


def assumed(text: str, *cites: str, to: str = "R1") -> dict:
    return {"assumption": text, "alternative": f"Not: {text}", "why": "It fits.", "requirements": [to], "from": list(cites)}


@pytest.fixture
def with_answers(skill) -> Skill:
    """The Chunks 1 and 2 answered an open point each, and Chunk 1 another one."""
    for number, *made in (
        ("1", assumed("Closed is what the sensor says in 5 s.", "1-1"), assumed("The lock is silent.", "1-2", to="R2")),
        ("2", assumed("The rear is closed when its sensor says so.", "2-1")),
    ):
        [path] = (skill.root / "derive").glob(f"00{number}-*/answer.json")
        path.write_text(json.dumps(ANSWERS[number] | {"assumptions": made}))
    return skill


CLOSED = {
    "of": ["A1", "A3"], "why_one": "Both define closed.", "question": "When is a door closed?",
    "answer": "When its sensor says so, in 5 s.", "alternative": "When it locks.", "why": "It can be seen.",
}  # fmt: skip


def test_questions_of_different_chunks_that_decide_the_same_become_one(with_answers):
    silent = questions(texts=[{"id": "A2", "question": "Is the lock silent?"}])
    done = with_answers.run(match(), questions(CLOSED), silent)
    assert done.returncode == 0, done.stderr
    assert with_answers.steps() == ["Match", "Keep", "Keep"]  # what was merged is looked at again
    assert "When is a door closed?" in with_answers.text(3) and "A3" not in with_answers.text(3)
    one, other = with_answers.answer()["assumptions"]
    assert one["requirements"] == ["001/R1", "002/R1"] and one["from"] == ["1-1", "2-1"]
    assert (one["question"], one["assumption"]) == (CLOSED["question"], CLOSED["answer"])
    assert other["question"] == "Is the lock silent?"
    assert "Both define closed." in with_answers.report() and "It may have lost" not in with_answers.report()
    grounded, _ = ground(with_answers.answer(), citable_of(with_answers))
    assert [a.question for a in grounded.assumptions] == [CLOSED["question"], "Is the lock silent?"]


def test_a_number_lost_with_a_question_is_reported(with_answers):
    done = with_answers.run(match(), questions(CLOSED | {"answer": "When its sensor says so."}), questions())
    assert done.returncode == 0, done.stderr
    assert "It may have lost 5." in with_answers.report()


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"of": ["A1", "A9"]}, "A9 is unknown"),
        ({"of": ["A1"]}, "one is alone"),
        ({"alternative": ""}, "not complete"),
        ({"question": "how fast is the rear door?"}, "the same question"),
    ],
)
def test_a_merge_of_questions_that_cannot_be_is_not_carried_out(with_answers, change, why):
    done = with_answers.run(match(), questions(CLOSED | change))
    assert done.returncode == 0, done.stderr
    assert len(with_answers.answer()["assumptions"]) == 3
    assert why in with_answers.report().split("# Matches not carried out")[1]


def test_an_answer_that_settles_an_open_question_takes_it_in(with_answers):
    done = with_answers.run(match(), questions(CLOSED | {"of": ["Q1", "A3"]}), questions())
    assert done.returncode == 0, done.stderr
    assert with_answers.answer()["questions"] == [] and len(with_answers.answer()["assumptions"]) == 3


def test_answers_that_contradict_each_other_are_repaired_with_their_requirements(with_answers):
    against = questions(contradictions=[{"between": ["A1", "A3"], "what": "One sensor or two."}])
    changed = named("Rear", "2-1", id="002/R1", rule="The rear door closes in 7 s, by the sensor.")
    answer = assumed("The rear is closed when both sensors say so.", "2-1", to="002/R1") | {"id": "A3"}
    done = with_answers.run(
        match(), against, repair(changed, assumptions=[answer]), verdicts("002/R1"), questions()
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert with_answers.steps() == ["Match", "Keep", "Repair", "Compare", "Keep"]
    assert "One sensor or two." in with_answers.text(3) and "The rear is closed" in with_answers.text(3)
    assert "both sensors" in with_answers.text(5)


def test_a_contradiction_a_repair_rejects_is_not_raised_again(with_answers):
    against = questions(contradictions=[{"between": ["A1", "A3"], "what": "One sensor or two."}])
    done = with_answers.run(match(), against, repair(accept=False))
    assert done.returncode == 0, done.stderr
    assert with_answers.steps() == ["Match", "Keep", "Repair"]


ALL_THREE = written("The front door closes in 5 s, the rear door in 7 s, the hatch in 9 s.")


def test_a_later_merge_is_written_from_the_originals_and_the_whole_list_is_looked_through(skill):
    done = skill.run(
        match(["001/R1", "002/R1"]), BOTH, verdicts("M1"),
        match(["M1", "003/R1"]), ALL_THREE, verdicts("M2"), match(),
        chunks="all",
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert '"001/R1"' in skill.text(5) and '"002/R1"' in skill.text(5) and "M1" not in skill.text(5)
    assert set(skill.joined()) == {"M2", "001/R2", "002/R2"}
    assert skill.joined()["M2"]["from"] == ["1-1", "2-1", "3-1"]
    assert skill.text(7).split("# Requirements of the next chunk")[1].startswith("\n\n# Assumptions\n\n# Open questions")


def test_a_join_with_a_chunk_more_pays_only_for_that(skill):
    first = (match(["001/R1", "002/R1"]), BOTH, verdicts("M1"))
    assert skill.run(*first).returncode == 0
    assert skill.run(*first, match(), match(), chunks="1 2 3").returncode == 0
    assert skill.steps() == ["Match", "Write", "Compare", "Match", "Match"]


def test_the_cap_stops_it_before_the_call(skill):
    done = skill.run(match(), cap=1_000)
    assert done.returncode == 3 and "over the cap" in done.stderr and skill.asked() == []


def test_a_stopped_join_leaves_the_set_of_the_chunks_it_finished(skill):
    costly = verdicts("M1", tokens=195_000)
    done = skill.run(match(["001/R1", "002/R1"]), BOTH, costly, chunks="1 2 3")
    assert done.returncode == 3 and "1 Chunks are still to do" in done.stderr
    assert not (skill.root / "join/answer.json").exists()  # nothing takes it for a finished set
    left = json.loads((skill.root / "join/unfinished.json").read_text())
    assert [r["id"] for r in left["requirements"]] == ["M1", "001/R2", "002/R2"]


def test_two_orders_are_compared(skill):
    assert skill.run(match(["001/R1", "002/R1"]), BOTH, verdicts("M1")).returncode == 0
    again = (*[{}] * 3, match(["001/R1", "002/R1"], ["001/R2", "002/R2"]), BOTH, verdicts("M1"))
    done = skill.run(*again, out="back", more=("--reverse", "--against", str(skill.root / "join")))
    assert done.returncode == 0, done.stderr
    assert '"002/R1"' in skill.text(4).split("# Requirements of the next chunk")[0]
    assert "3 and 3 Requirements. Of 1 pairs of originals" in done.stdout and "with 1." in done.stdout


def test_a_chunk_that_is_not_derived_is_named(skill):
    [path] = (skill.root / "derive").glob("002-*/answer.json")
    path.unlink()
    done = skill.run()
    assert done.returncode == 2 and "Chunk 002 is not derived yet" in done.stderr


def test_the_joined_answer_is_what_bvp_ground_takes(skill):
    from bvp.mining.ground_cli import main as ground

    skill.run(match(["001/R1", "002/R1"]), BOTH, verdicts("M1"))
    answer = skill.root / "join/answer.json"
    arguments = [str(answer), "--of", "1", "2", "--chunks", str(skill.root / "chunks"), "--conversion", str(skill.root)]
    for name in ("requirements", "findings", "metrics"):
        arguments += [f"--{name}", str(skill.root / f"kept-{name}")]
    assert ground(arguments) == 0
    assert (skill.root / "kept-requirements").read_text().count("[[requirement]]") == 3


def test_several_chunks_are_matched_in_one_call(skill):
    done = skill.run(match(["001/R1", "002/R1", "003/R1"]), ALL_THREE, verdicts("M1"), chunks="all", more=("--at-once", "9"))
    assert done.returncode == 0, done.stderr
    assert skill.steps() == ["Match", "Write", "Compare"]
    assert "compare: 1 calls, 950 tokens in, 50 out" in done.stdout


def test_a_repair_cannot_overwrite_a_hidden_requirement(skill):
    # Fold 1..3 together; M1 merges 001/R1 and 002/R1, leaving 003/R1 in another clause (hidden from near()).
    # Repair on M1 adds a new Requirement that accidentally collides with ID "003/R1".
    found = {"kind": "lost", "sentence": "2-1", "text": "", "requirement": "", "fix": "Split out extra rule."}
    lost = {"requirements": [{"id": "M1", "faithful": False, "findings": [found]}]}
    better = BOTH | {"id": "M1", "from": ["1-1", "2-1"]}
    extra = named("Extra", "2-1", id="003/R1", rule="Extra rule from repair.")
    repaired = {"decisions": [{"finding": 1, "accept": True, "reason": "Split."}], "changed": [better, extra]}
    done = skill.run(
        match(["001/R1", "002/R1"]), LOSSY, lost, repaired, verdicts("M1", "M2"),
        chunks="all", more=("--at-once", "9"),
    )
    assert done.returncode == 0, done.stderr
    joined = skill.joined()
    assert joined["003/R1"]["name"] == "Hatch"  # untouched!
    assert any(r["name"] == "Extra" and i != "003/R1" for i, r in joined.items())


def test_reopening_a_repaired_merge_preserves_its_fix_as_a_note(skill):
    found = {"kind": "lost", "sentence": "2-1", "text": "", "requirement": "", "fix": "Add 7 s."}
    lost = {"requirements": [{"id": "M1", "faithful": False, "findings": [found]}]}
    better = BOTH | {"id": "M1", "from": ["1-1", "2-1"]}
    repaired = {"decisions": [{"finding": 1, "accept": True, "reason": "Right."}], "changed": [better]}
    done = skill.run(
        match(["001/R1", "002/R1"]), LOSSY, lost, repaired, verdicts("M1"),
        match(["M1", "003/R1"]), ALL_THREE, verdicts("M2"), match(),
        chunks="all",
    )
    assert done.returncode == 0, done.stderr
    # Call 7 is the second Write (reopening M1 with 003/R1).
    assert "Earlier repair on the merged Requirement" in skill.text(7)
    assert "the rear door in 7 s." in skill.text(7)


def test_batched_write_merges_several_groups_in_one_call(skill):
    batched = {
        "written": [
            {"group": 1} | BOTH,
            {"group": 2} | written("The front door closes in 5 s and locks."),
        ]
    }
    done = skill.run(TWO, batched, verdicts("M1", "M2"), more=("--batch-write", "4"))
    assert done.returncode == 0, done.stderr
    assert skill.steps() == ["Match", "Write", "Compare"]
    assert "# Group 1" in skill.text(2) and "# Group 2" in skill.text(2)
    assert set(skill.joined()) == {"M1", "M2", "002/R2"}


def test_batched_write_handles_refusal_of_one_group(skill):
    batched = {"written": [{"group": 1} | BOTH, {"group": 2, "refused": "Two things."}]}
    done = skill.run(TWO, batched, verdicts("M1"), more=("--batch-write", "4"))
    assert done.returncode == 0, done.stderr
    assert skill.steps() == ["Match", "Write", "Compare"]
    assert set(skill.joined()) == {"M1", "001/R1", "001/R2", "002/R2"}


def test_duplicate_open_questions_are_merged_before_review():
    from bvp.derive.join import consolidate_questions

    questions = [
        {"id": "Q1", "question": "Must the door use one latch or may it use separate latches?",
         "context": "Clause 1 requires one latch while Clause 2 permits separate latches.",
         "from": ["1-1", "2-1"]},
        {"id": "Q2", "question": "Are separate door latches permitted alongside one latch?",
         "context": "Clause 1 requires one latch while Clause 2 permits separate latches.",
         "from": ["1-1"]},
        {"id": "Q3", "question": "What colour is the lamp?", "context": "The lamp colour is not stated.",
         "from": ["1-1"]},
        {"id": "Q4", "question": "How long does the door take to close?", "context": "No time is stated.",
         "from": ["3-1"]},
    ]  # fmt: skip
    merged = consolidate_questions(questions)
    assert [q["id"] for q in merged] == ["Q1", "Q3", "Q4"]
    assert merged[0]["from"] == ["1-1", "2-1"]


def test_match_receives_sees_for_context_clause_citations(skill):
    # Add Clause 2 as context in chunk 1 and cite it from 001/R1.
    chunk_path = next((skill.root / "chunks").glob("001-*.json"))
    chunk = json.loads(chunk_path.read_text())
    chunk["context"] = [{
        "clause_id": "2", "title": "Doors 2", "page_start": 1, "page_end": 1,
        "subclauses": [], "blocks": [], "figures": [],
    }]
    chunk_path.write_text(json.dumps(chunk))
    ans_path = next((skill.root / "derive").glob("001-*/answer.json"))
    ans = json.loads(ans_path.read_text())
    ans["requirements"][0]["from"].append("Clause 2")
    ans_path.write_text(json.dumps(ans))

    done = skill.run(match())
    assert done.returncode == 0, done.stderr
    assert '"sees": ["Clause 2"]' in skill.text(1)
