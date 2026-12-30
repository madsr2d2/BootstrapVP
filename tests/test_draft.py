"""``bvp draft``, against a ``claude`` that replies what the test says."""

import json
import re
import sys
from pathlib import Path

import pymupdf
import pytest
from fake_claude import faithful, repair, requirement

from bvp.draft import _pages
from bvp.lines import cited
from bvp.model import PROMPTS
from bvp.requirements import read_requirements


def says(*cites: str, rule: str = "The door closes in 5 s", **fields) -> dict:
    """A Requirement whose one claim cites ``cites``."""
    made = requirement(rule=rule + "".join(f" [{i}]" for i in cites) + ".", **fields)
    return {k: v for k, v in made.items() if k != "from"}


CLOSE = says("p1-2")
LOCK = says("p1-3", name="Locking", rule="It locks")
RED = {"permission": "A red lamp.", "applies_to": "lamp", "requirements": [], "from": ["p2-1"]}
GOOD = {"requirements": [CLOSE, LOCK], "permissions": [RED]}
FOUND = faithful("R1", "R2") | {"uncited": [{"lines": "p1-1", "fix": "State it."}]}


def test_a_citation_names_a_line_or_a_run_of_lines():
    assert cited("p12-7") == ["p12-7"]
    assert cited("p12-7:9") == ["p12-7", "p12-8", "p12-9"]
    assert cited("p12-9:7") == cited("Table 2") == cited("") == []


def test_a_good_set_takes_two_calls_that_see_every_page(drafting):
    done = drafting.run(GOOD, faithful("R1", "R2"), more=("--scope", "Clause 4.2"))
    assert done.returncode == 0, done.stderr
    assert drafting.steps() == ["Derive", "Compare"]
    assert drafting.images(1) == drafting.images(2) == ["Page 1", "Page 2"]
    assert "Clause 4.2" in drafting.text(1)
    assert "[p1-1] 4.2 Doors\n[p1-2]* The door shall close in 5 s." in drafting.text(1)
    assert [r["id"] for r in drafting.answer()["requirements"]] == ["R1", "R2"]
    assert drafting.answer()["source"]["pages"] == [1, 2]
    assert "0 findings left by code; 0 not repaired; 0 rejected by the repair; 0 not compared" in done.stdout
    assert "door" not in done.stdout.lower().replace(str(drafting.root).lower(), "")  # counts only


def test_a_binding_line_that_nothing_cites_is_repaired_and_the_change_compared(drafting):
    wider = says("p1-2:3", id="R1")
    done = drafting.run({"requirements": [CLOSE], "permissions": [RED]}, faithful("R1"), repair(wider), faithful("R1"))
    assert done.returncode == 0, done.stderr
    assert drafting.steps() == ["Derive", "Compare", "Repair", "Compare"]
    assert "State and cite, or explain: p1-3." in drafting.text(3)
    assert '"id": "R1"' in drafting.text(3)  # whole, to be extended
    assert drafting.images(3) == drafting.images(4) == ["Page 1"]
    assert "0 findings left by code" in done.stdout


def test_a_requirement_whose_questions_were_left_blank_is_not_compared(drafting):
    blank = faithful("R1", "R2")
    blank["requirements"][1]["who"] = {"answer": "the door", "settled_by": ""}
    done = drafting.run(GOOD, blank)
    assert "1 not compared as they stand" in done.stdout, done.stderr
    assert "passed over by it\n\n- R2" in (drafting.root / "out/report.md").read_text()


def test_what_was_not_compared_goes_into_the_next_comparison(drafting):
    given = {"requirements": [CLOSE], "permissions": [RED]}
    blank = faithful("R1")
    del blank["requirements"][0]["by_when"]
    explained = repair(uncited=[{"lines": "p1-3", "why": "out of scope"}])
    done = drafting.run(given, blank, explained, faithful("R1"))
    assert "0 not compared as they stand" in done.stdout, done.stderr
    assert drafting.steps() == ["Derive", "Compare", "Repair", "Compare"]


def test_a_reason_accounts_for_a_line_and_can_come_from_the_repair(drafting):
    explained = repair(uncited=[{"lines": "p1-3", "why": "out of scope"}])
    done = drafting.run({"requirements": [CLOSE], "permissions": [RED]}, faithful("R1"), explained)
    assert done.returncode == 0, done.stderr
    assert "0 findings left by code" in done.stdout


def test_a_line_that_does_not_exist_is_found(drafting):
    wrong = says("p1-3", "p1-9", name="Locking")
    fixed = LOCK | {"id": "R2"}
    done = drafting.run(GOOD | {"requirements": [CLOSE, wrong]}, faithful("R1", "R2"), repair(fixed), faithful("R2"))
    assert "There is no line 'p1-9'" in drafting.text(3)
    assert "0 findings left by code" in done.stdout


def test_a_requirement_without_a_field_is_refused_and_named_in_the_report(drafting):
    broken = {k: v for k, v in LOCK.items() if k != "rule"}
    done = drafting.run(GOOD | {"requirements": [CLOSE, broken]}, faithful("R1", "R2"), repair(), faithful())
    assert done.returncode == 0, done.stderr
    assert "R2 (of the draft, not in the file): refused: rule: Field required" in (drafting.root / "out/report.md").read_text()


def test_a_repair_removes_merges_and_links(drafting):
    told = {"assumption": "Locked means bolted.", "alternative": "Shut.", "why": "Policy [p1-3]."}
    found = faithful("R1") | {"uncited": [{"lines": "p2-2", "text": "is lit", "fix": "Say it."}]}
    merged = says("p1-2:3", id="R1") | {"rule": "It closes [p1-2:3]. Lit is lit [decided A2]."}
    locked = LOCK | {"rule": "It locks [p1-3]. Bolted [decided A1]."}
    new = told | {"id": "A2", "assumption": "Lit means above 5 lux."}
    done = drafting.run(
        GOOD | {"requirements": [CLOSE, locked], "assumptions": [told]}, found, repair(merged, removed=["R2"], removed_assumptions=["A1"], assumptions=[new]), faithful("R1")
    )
    assert done.returncode == 0, done.stderr
    answer = drafting.answer()
    assert [r["id"] for r in answer["requirements"]] == ["R1"]
    assert [(a["id"], a["requirements"]) for a in answer["assumptions"]] == [("A2", ["R1"])]
    assert "The next free ID is A2." in drafting.text(3)


def test_a_decision_no_rule_marks_is_found_and_so_is_a_mark_of_none(drafting):
    told = {"assumption": "Shut means bolted.", "alternative": "Closed.", "why": "Open [p1-2]."}
    stray = CLOSE | {"rule": "It closes [p1-2]. Bolted [decided A7]."}
    right = stray | {"id": "R1", "rule": "It closes [p1-2]. Bolted [decided A1]."}
    done = drafting.run(GOOD | {"requirements": [stray, LOCK], "assumptions": [told]}, faithful("R1", "R2"), repair(right), faithful("R1"))
    assert "There is no assumption A7." in drafting.text(3) and "No rule holds [decided A1]." in drafting.text(3)
    assert "0 findings left by code" in done.stdout, done.stderr
    file = read_requirements(drafting.requirements)
    assert file.question[0].updated == ["R1"] and file.requirement[0].rule == "It closes [p1-2]. Bolted [decided Q1]."


def test_a_part_of_a_rule_that_cites_nothing_is_found(drafting):
    rule = "It closes [p1-2, p2-2].\n\nBy side:\n\n| side | s |\n|---|---|\n| front | 5 [p1-2] |\n\nThen it rings."
    done = drafting.run(
        GOOD | {"requirements": [CLOSE | {"rule": rule}, LOCK]}, faithful("R1", "R2"), repair(CLOSE | {"id": "R1"}), faithful("R1")
    )
    assert done.returncode == 0, done.stderr
    assert re.findall('"kind": "unsourced".*', drafting.text(3)) == [
        '"kind": "unsourced", "fix": "No citation stands in: Then it rings."}'
    ]
    assert "It closes [p1-2] [p2-2]." in drafting.text(2)  # each in a mark of its own
    assert "0 findings left by code" in done.stdout


def test_an_assumption_that_cites_nothing_is_found(drafting):
    bare = {"assumption": "Red is pure red.", "alternative": "Any red.", "why": "Policy.", "from": ["p2-1"]}
    locked = LOCK | {"rule": "It locks [p1-3]. Pure red [decided A1]."}
    done = drafting.run(
        GOOD | {"requirements": [CLOSE, locked], "assumptions": [bare]}, faithful("R1", "R2"), repair(assumptions=[bare | {"id": "A1", "why": "Open [p2-1]."}]), faithful("R2")
    )
    assert '"id": "A1", "kind": "unsourced"' in drafting.text(3)
    assert "0 findings left by code" in done.stdout, done.stderr
    assert "from" not in drafting.answer()["assumptions"][0]


def test_a_citation_that_does_not_exist_is_taken_out_of_the_rule(drafting):
    wrong = says("p1-3", "p1-9", name="Locking")
    done = drafting.run(GOOD | {"requirements": [CLOSE, wrong]}, faithful("R1", "R2"), repair(accept=False), repair(accept=False))
    assert done.returncode == 0, done.stderr
    assert [r.rule for r in read_requirements(drafting.requirements).requirement][1] == "The door closes in 5 s [p1-3]."


def test_a_repair_gets_both_requirements_that_overlap_with_their_pages(drafting):
    lamp = says("p2-1", name="Lamp", rule="It is red")
    found = faithful("R1", "R2", "R3")
    found["requirements"][0]["findings"] = [{"kind": "overlap", "requirement": "R3", "fix": "Fold it in."}]
    done = drafting.run(GOOD | {"requirements": [CLOSE, LOCK, lamp]}, found, repair(accept=False), repair(accept=False))
    assert done.returncode == 0, done.stderr
    whole = drafting.text(3).split("# The other Requirements")[0]
    assert '"id": "R1"' in whole and '"id": "R3"' in whole and '"id": "R2"' not in whole
    assert drafting.images(3) == ["Page 1", "Page 2"]


def test_a_rejected_finding_is_reported_with_its_reason(drafting):
    found = faithful("R1", "R2") | {"uncited": [{"lines": "p2-2", "text": "is lit", "fix": "Say it."}]}
    done = drafting.run(GOOD, found, repair(accept=False))
    assert "1 rejected by the repair" in done.stdout
    assert "p2-2: uncited: Say it. **Rejected:** Because." in (drafting.root / "out/report.md").read_text()


def test_the_cap_stops_it_before_the_call_and_keeps_what_there_is(drafting):
    first = drafting.run(GOOD, more=("--cap", "1000"))
    assert first.returncode == 3 and drafting.steps() == []
    second = drafting.run(GOOD | {"tokens": 140_000}, more=("--cap", "150000"))
    assert second.returncode == 3 and drafting.steps() == ["Derive"]
    assert len(drafting.answer("unfinished.json")["requirements"]) == 2
    assert not (drafting.root / "out/answer.json").exists()
    assert not drafting.requirements.exists()  # no Comparison has seen it


def test_a_stop_after_a_comparison_gives_a_set_to_review_and_what_is_open(drafting):
    found = faithful("R1", "R2")
    found["requirements"][0] |= {"faithful": False, "findings": [{"kind": "lost", "fix": "Say it, as R2 does."}]}
    found["tokens"] = 60_000
    given = GOOD | {"requirements": [LOCK, CLOSE], "tokens": 140_000}
    stopped = drafting.run(given, found, more=("--cap", "200000"))
    assert stopped.returncode == 3 and "1 not repaired" in stopped.stdout, stopped.stderr
    assert drafting.steps() == ["Derive", "Compare"]
    assert [r.name for r in read_requirements(drafting.requirements).requirement] == ["Closing", "Locking"]
    assert "- R2: lost: Say it, as R1 does." in (drafting.root / "out/report.md").read_text()  # as numbered in the file

    more = ("--requirements", str(drafting.root / "second.toml"))
    done = drafting.run(given, found, repair(LOCK | {"id": "R1"}), faithful("R1"), more=more)
    assert done.returncode == 0 and "0 not repaired" in done.stdout, done.stderr
    assert drafting.steps() == ["Derive", "Compare", "Repair", "Compare"]  # the first two were kept


def test_without_a_cap_it_runs_to_the_end_and_says_what_to_expect(drafting):
    done = drafting.run(GOOD | {"tokens": 5_000_000}, faithful("R1", "R2"))
    assert done.returncode == 0, done.stderr
    assert "Expect up to about 18,000,000 tokens in all" in done.stdout


def test_after_a_failed_call_the_same_command_goes_on(drafting):
    found = faithful("R1", "R2")
    found["requirements"][0] |= {"faithful": False, "findings": [{"kind": "lost", "fix": "Say it."}]}
    stopped = drafting.run(GOOD, found)  # there is no third reply, so the repair fails
    assert stopped.returncode == 3 and "the same command goes on" in stopped.stderr
    assert not drafting.requirements.exists()
    for asked in drafting.root.glob("asked-3.json"):
        asked.unlink()
    done = drafting.run(GOOD, found, repair(accept=False))
    assert done.returncode == 0 and drafting.requirements.exists(), done.stderr
    assert drafting.steps() == ["Derive", "Compare", "Repair"] and "Expect" not in done.stdout


def test_a_word_may_bind_in_capitals_or_not(drafting):
    drafting.run({"requirements": []}, more=("--binding", "SHALL,may"))
    assert re.findall(r"\[(\S+)\]\*", drafting.text(1)) == ["p1-2", "p1-3", "p2-1"]


def test_only_the_pages_asked_for_are_read(drafting):
    done = drafting.run({"requirements": [], "permissions": [RED]}, more=("--pages", "2"))
    assert done.returncode == 0, done.stderr
    assert drafting.images(1) == ["Page 2"] and "p1-2" not in drafting.text(1)
    assert drafting.run(more=("--pages", "3")).returncode == 2


def test_pages_that_name_none_are_refused_and_not_dropped():
    assert _pages("3, 5 - 6,5", 9) == [3, 5, 6]
    for wrong in ("4-", "-4", "6-5,3", "", "3,", "x"):
        with pytest.raises(ValueError, match="names no pages"):
            _pages(wrong, 9)
    for outside in ("0", "8-10"):
        with pytest.raises(ValueError, match="1 to 9"):
            _pages(outside, 9)


def test_a_pdf_without_text_is_refused(drafting):
    scan = pymupdf.open()
    scan.new_page().draw_rect((10, 10, 90, 90))
    scan.save(drafting.root / "scan.pdf")
    done = drafting.run_module(
        "bvp.draft", str(drafting.root / "scan.pdf"), "--out", str(drafting.root / "o"),
        "--requirements", str(drafting.requirements), replies=(),
    )  # fmt: skip
    assert done.returncode == 2 and "no text" in done.stderr


def test_a_pdf_that_cannot_be_opened_is_refused(drafting):
    locked = pymupdf.open()
    locked.new_page()
    locked.save(drafting.root / "locked.pdf", encryption=5, user_pw="a", owner_pw="b")
    for name, why in (("none.pdf", "no such file"), ("locked.pdf", "password")):
        done = drafting.run_module("bvp.draft", str(drafting.root / name), replies=())
        assert done.returncode == 2 and why in done.stderr and "Traceback" not in done.stderr


def test_prompts_and_skills_name_no_protocol():
    """They serve every Specification: none may be fitted to one."""
    root = Path(__file__).resolve().parents[1]
    files = [*PROMPTS.glob("*.md"), *(root / "skills").glob("*/*.md")]
    assert len(files) == 6
    of_one = re.compile(r"\bCAN\b|\b(?:11898|MQTT|Wishbone|SOF|EOF|bus|buses|arbitration|dominant|recessive|bit[- ]stuffing)\b")
    assert {f.name: found for f in files if (found := of_one.findall(f.read_text()))} == {}


def test_every_step_knows_the_defaults_for_what_the_text_leaves_open(drafting):
    done = drafting.run({"requirements": [CLOSE], "permissions": [RED]}, faithful("R1"), repair(accept=False), repair(accept=False))
    assert done.returncode == 0, done.stderr
    assert all("- **How soon:** at the first opportunity" in call["prompt"] for call in drafting.asked())


def test_the_agent_that_reviews_goes_by_the_same_defaults():
    defaults = (PROMPTS / "RULES.md").read_text().split("## Defaults")[1]
    skill = (Path(__file__).resolve().parents[1] / "skills/bootstrap-pv/REVIEW.md").read_text()
    listed = [line for line in defaults.splitlines() if line.startswith("- ")]
    assert len(listed) == 8 and "\n".join(listed) in skill


def test_a_reply_cut_at_the_output_limit_is_put_together_again(drafting):
    claude = drafting.root / "bin/claude"
    whole = json.dumps({"requirements": []})
    events = [
        *({"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}} for t in (whole[:9], whole[9:])),
        {"type": "result", "is_error": False, "num_turns": 2, "result": whole[9:], "usage": {"input_tokens": 9}},
    ]
    lines = "\n".join(map(json.dumps, events))
    claude.write_text(f"#!{sys.executable}\nimport sys\nsys.stdin.read()\nprint({lines!r})\n")
    done = drafting.run(more=("--pages", "2", "--binding", "never"))
    assert done.returncode == 0, done.stderr
    assert drafting.answer()["requirements"] == []


def test_the_set_is_written_to_be_reviewed_in_printed_order(drafting):
    assumed = {"question": "Which red counts?", "assumption": "Red is pure red.", "alternative": "Any red.", "why": "No colour is given [p2-1]."}
    done = drafting.run(
        GOOD | {
            "requirements": [LOCK, CLOSE | {"rule": "It closes [p1-2]. Pure red [decided A1]."}],
            "permissions": [RED | {"requirements": ["R1"]}],
            "assumptions": [assumed, assumed | {"assumption": "It glows."}],
            "questions": [{"question": "Which lamp?", "context": "Two are drawn [p2-1, p2-9]."}],
            "uncited": [{"lines": "p2-2", "why": "an overview"}],
        },
        faithful("R1", "R2"), repair(accept=False), repair(accept=False),
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    file = read_requirements(drafting.requirements)
    assert [(r.id, r.name, r.pages, r.status) for r in file.requirement] == [
        ("R1", "Closing", [1], "needs_review"), ("R2", "Locking", [1], "needs_review"),
    ]  # fmt: skip
    assert file.permission[0].requirements == ["R2"]
    assert [(q.answer, q.updated) for q in file.question] == [("", []), ("Red is pure red.", ["R1"]), ("", [])]
    assert [q.cites for q in file.question] == [["p2-1"]] * 3
    assert file.question[1].question == "Which red counts?"
    assert file.requirement[0].rule.endswith("Pure red [decided Q2].")  # after the open question
    assert file.question[0].context == "Two are drawn [p2-1]."  # there is no p2-9
    assert file.uncited[0].sentence == "p2-2"
    assert file.source and file.source.pages == [1, 2]


def test_what_cannot_be_reviewed_is_left_out_and_said(drafting):
    broken = {"requirements": [CLOSE, LOCK | {"rule": " "}], "permissions": [RED]}
    same = repair(accept=False)
    done = drafting.run(broken, faithful("R1", "R2"), same, same)
    assert done.returncode == 0, done.stderr
    assert "Left out: Invalid Requirement fields of R2: rule" in done.stderr
    assert [r.name for r in read_requirements(drafting.requirements).requirement] == ["Closing"]


def test_an_earlier_review_is_never_overwritten(drafting):
    drafting.requirements.write_text("# a review\n")
    done = drafting.run(GOOD)
    assert done.returncode == 2 and "may hold a review" in done.stderr
    assert drafting.requirements.read_text() == "# a review\n"
    assert drafting.steps() == []


@pytest.mark.parametrize(("wrong", "named"), [
    ([{"requirements": ["R1"]}], "requirements.0"),
    ([GOOD, {"requirements": [{"findings": []}]}], "requirements.0.id"),
    ([GOOD, faithful("R1", "R2") | {"uncited": [{"lines": "p1-1"}]}], "uncited.0.fix"),
    ([GOOD, FOUND, repair(CLOSE)], "changed.0.id"),
    ([GOOD, FOUND, repair(CLOSE | {"id": "R1b"})], "changed.0.id"),
])  # fmt: skip
def test_a_reply_that_lacks_what_the_code_reads_stops_the_run(drafting, wrong, named):
    done = drafting.run(*wrong)
    assert done.returncode == 3 and named in done.stderr and "delete it to ask again" in done.stderr
    assert "Traceback" not in done.stderr


def test_new_assumptions_without_an_id_are_all_kept(drafting):
    new = [{"question": f"Which {n}?", "assumption": n, "alternative": "None.", "why": "Open [p1-2]."} for n in ("one", "two")]
    drafting.run(GOOD, FOUND, repair(assumptions=new), repair())
    assert [(a["id"], a["assumption"]) for a in drafting.answer()["assumptions"]] == [("A1", "one"), ("A2", "two")]


def test_an_assumption_given_and_removed_in_one_reply_is_gone(drafting):
    new = {"id": "A1", "question": "Which?", "assumption": "One.", "alternative": "None.", "why": "Open [p1-2]."}
    done = drafting.run(GOOD, FOUND, repair(assumptions=[new], removed_assumptions=["A1"]), repair())
    assert done.returncode == 0, done.stderr
    assert drafting.answer()["assumptions"] == []


def test_two_questions_with_the_same_words_can_be_told_apart(drafting):
    same = [{"question": "How soon?", "context": f"Open [{i}]."} for i in ("p1-2", "p1-3")]
    drafting.run(GOOD | {"questions": same}, faithful("R1", "R2"))
    assert {q.question for q in read_requirements(drafting.requirements).question} == {"How soon?", "How soon? (2)"}
