"""The bvp-derive skill's derive.py, against a ``claude`` that replies what the test says."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from bvp.conversion.specification_profile import record_specification_profile
from bvp.mining.bundles import BundleBlock, BundleClause, BundleFigure, ClauseBundle
from bvp.mining.chunks_cli import main as write_chunks
from bvp.mining.render import write_bundles
from fake_claude import FakeClaude, derived, faithful, finding, repair, requirement
from specification_profiles import ISO


class Skill(FakeClaude):
    def __init__(self, root: Path):
        super().__init__(root)
        clause = BundleClause(
            clause_id="6.2", title="Doors", page_start=1, page_end=2, subclauses=[],
            blocks=[
                BundleBlock(kind="text", markdown=text, page=1, informative=False)
                for text in ("The door shall close in 5 s.", "It shall lock.", "The lamp is red.")
            ],
            figures=[
                BundleFigure(number=n, caption=f"Figure {n} — Door", page=2, crop_path=f"../{n}.png")
                for n in (1, 2)
            ],
        )  # fmt: skip
        for n in (1, 2):
            (root / f"{n}.png").write_bytes(b"png%d" % n)
        write_bundles({0: ClauseBundle(clause=clause)}, root / "bundles")
        record_specification_profile(ISO, root)
        write_chunks([
            "--bundles", str(root / "bundles"), "--conversion", str(root),
            "--out", str(root / "chunks"),
        ])  # fmt: skip

    def run(self, *replies: dict, cap: int = 100_000, more: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
        return self.run_script(
            "derive.py", "1", "--cap", str(cap), "--chunks", str(self.root / "chunks"),
            "--conversion", str(self.root), "--out", str(self.root / "derive"), *more, replies=replies,
        )  # fmt: skip

    def answer(self) -> dict:
        [path] = (self.root / "derive").glob("*/answer.json")
        return json.loads(path.read_text())

    def report(self) -> str:
        [path] = (self.root / "derive").glob("*/report.md")
        return path.read_text()


@pytest.fixture
def skill(tmp_path) -> Skill:
    return Skill(tmp_path)


LOCK = requirement("6.2-2", name="Locking", rule="It locks.")
GOOD = derived(requirement("6.2-1"), LOCK, uncited=[{"sentence": "6.2-3", "why": "a colour"}])


def test_a_faithful_set_takes_two_calls_and_no_repair(skill):
    done = skill.run(GOOD, faithful("R1", "R2"))
    assert done.returncode == 0, done.stderr
    assert skill.steps() == ["Derive", "Compare"]
    assert skill.images(1) == skill.images(2) == ["Figure 1 — Door", "Figure 2 — Door"]
    assert "6.2-3: a colour" in skill.text(2)
    assert [r["id"] for r in skill.answer()["requirements"]] == ["R1", "R2"]
    assert "2 Requirements, 2 black box" in done.stdout and "2000 tokens" in done.stdout
    assert "door" not in done.stdout.lower()  # counts only


def test_a_repair_sees_the_figure_found_and_the_other_rules_and_only_its_change_is_compared(skill):
    found = finding("R1", "Figure 2", "Read the value from Figure 2.")
    better = requirement("6.2-1", "Figure 2", id="R1", rule="It closes in 5 s, as drawn.")
    done = skill.run(GOOD, found, repair(better), faithful("R1"))
    assert done.returncode == 0, done.stderr

    assert skill.images(3) == ["Figure 2 — Door"]
    assert "R2 Locking (SHALL): It locks." in skill.text(3)
    assert "[6.2-1] The door shall close in 5 s." in skill.text(3) and "lamp is red" not in skill.text(3)
    compared = skill.text(4).split("# Requirements")[1]
    assert '"id": "R1"' in compared and '"id": "R2"' not in compared
    assert skill.answer()["requirements"][0]["rule"] == "It closes in 5 s, as drawn."
    assert "# Changed after the last Comparison\n\nNone." in skill.report()


def test_what_code_refuses_is_repaired_too(skill):
    broken = requirement("6.2-9", name="Locking", rule="It locks.")
    done = skill.run(
        derived(requirement("6.2-1"), broken, uncited=[{"sentence": "6.2-3", "why": "a colour"}]),
        faithful("R1"), repair(LOCK | {"id": "R2"}), faithful("R2"),
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert '"refused"' in skill.text(3) and '"6.2-9"' in skill.text(3)
    assert [r["name"] for r in skill.answer()["requirements"]] == ["Closing", "Locking"]


def test_after_two_rounds_the_rest_is_the_reviewers(skill):
    once, twice = requirement("6.2-1", id="R1", rule="In 5 s once."), requirement("6.2-1", id="R1", rule="In 5 s twice.")
    done = skill.run(GOOD, finding("R1", "6.2-1"), repair(once), finding("R1", "6.2-1"), repair(twice))
    assert done.returncode == 0, done.stderr
    assert len(skill.asked()) == 5
    assert "# Changed after the last Comparison\n\n- R1 Closing" in skill.report()


def test_a_rejected_finding_is_reported_with_its_reason_and_not_asked_again(skill):
    done = skill.run(GOOD, finding("R1", "6.2-1", "Say why."), repair(accept=False))
    assert done.returncode == 0, done.stderr
    assert len(skill.asked()) == 3
    assert "Say why. **Rejected:** Because." in skill.report()


def test_what_a_repair_removes_goes_from_the_permissions_too(skill):
    permission = {"permission": "It may creak.", "applies_to": "a door", "requirements": ["R1", "R2"], "from": ["6.2-3"]}
    reply = repair(requirement("6.2-1", "6.2-2", id="R1"), removed=["R2"])
    done = skill.run(GOOD | {"permissions": [permission]}, finding("R2", "6.2-2"), reply, faithful("R1"))
    assert done.returncode == 0, done.stderr
    assert [r["id"] for r in skill.answer()["requirements"]] == ["R1"]
    assert skill.answer()["permissions"][0]["requirements"] == ["R1"]


def test_the_cap_stops_before_the_call_and_a_later_run_pays_only_for_the_rest(skill):
    replies = (GOOD | {"tokens": 45_000}, faithful("R1", "R2"))
    for calls, cap in ((0, 1_000), (1, 50_000)):
        stopped = skill.run(*replies, cap=cap)
        assert stopped.returncode == 3 and "over the cap" in stopped.stderr
        assert len(skill.asked()) == calls
        assert not list(skill.root.glob("derive/*/answer.json"))
    assert list(skill.root.glob("derive/*/unfinished.json"))
    for _ in range(2):
        assert skill.run(*replies).returncode == 0
        assert len(skill.asked()) == 2
    assert list(skill.root.glob("derive/*/answer.json"))
    assert not list(skill.root.glob("derive/*/unfinished.json"))


def test_a_reply_that_is_only_a_piece_of_the_answer_stops_the_run(skill):
    # Broken JSON can still hold an object, such as one open question: it is not the answer.
    stopped = skill.run({"question": "Which?", "from": ["1-1"]})
    assert stopped.returncode == 3
    assert "(no 'requirements' list in it): delete it to ask again" in stopped.stderr
    assert not list(skill.root.glob("derive/*/answer.json"))


def test_what_code_still_finds_after_it_was_rejected_is_not_repaired_again(skill):
    limit = requirement("6.2-1", strength="MAY")
    changed = LOCK | {"id": "R2", "rule": "It locks at once."}
    decisions = [{"finding": n, "accept": n == 2, "reason": "Because."} for n in (1, 2)]
    done = skill.run(
        GOOD | {"requirements": [limit, LOCK]}, finding("R2", "6.2-2"),
        repair(changed, decisions=decisions), faithful("R2"),
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert len(skill.asked()) == 4
    assert "strength: R1" in skill.report()


def test_the_answer_is_what_bvp_ground_takes(skill):
    from bvp.mining.ground_cli import main as ground

    skill.run(GOOD, faithful("R1", "R2"))
    [answer] = (skill.root / "derive").glob("*/answer.json")
    arguments = [str(answer), "--of", "1", "--chunks", str(skill.root / "chunks"), "--conversion", str(skill.root)]
    for name in ("requirements", "findings", "metrics"):
        arguments += [f"--{name}", str(skill.root / f"kept-{name}")]
    assert ground(arguments) == 0
    assert (skill.root / "kept-requirements").read_text().count("[[requirement]]") == 2


def test_a_number_nothing_holds_is_reported_but_not_repaired(skill):
    vague = requirement("6.2-1", rule="It closes in time.")
    done = skill.run(GOOD | {"requirements": [vague, LOCK]}, faithful("R1", "R2"))
    assert done.returncode == 0, done.stderr
    assert skill.steps() == ["Derive", "Compare"]
    assert "value: R1 Closing: 6.2-1 has 5" in skill.report()


def test_a_repair_cannot_drop_an_existing_citation(skill):
    two_cites = requirement("6.2-1", "6.2-2", id="R1")
    answer = derived(two_cites, uncited=[{"sentence": "6.2-3", "why": "a colour"}])
    changed = requirement("6.2-1", id="R1", rule="The door closes in 5 s.")
    reply = {"decisions": [{"finding": 1, "accept": True, "reason": "Fix."}], "changed": [changed]}
    done = skill.run(answer, finding("R1", "6.2-1"), reply, faithful("R1"))
    assert done.returncode == 0, done.stderr
    assert skill.answer()["requirements"][0]["from"] == ["6.2-1", "6.2-2"]


def test_an_overlap_finding_can_merge_two_requirements_into_one(skill):
    found = {
        "kind": "overlap", "sentence": "6.2-2", "text": "",
        "requirement": "R1 Closing", "fix": "Fold Locking into Closing.",
    }
    overlap = {"requirements": [
        {"id": "R1", "faithful": False, "findings": [found]},
        {"id": "R2", "faithful": True, "findings": []},
    ]}  # fmt: skip
    merged = requirement("6.2-1", "6.2-2", id="R1", name="Closing and locking", rule="The door closes and locks.")
    reply = {"decisions": [{"finding": 1, "accept": True, "reason": "Same checker."}], "changed": [merged], "removed": ["R2"]}
    done = skill.run(GOOD, overlap, reply, faithful("R1"))
    assert done.returncode == 0, done.stderr
    [kept] = skill.answer()["requirements"]
    assert kept["id"] == "R1" and kept["from"] == ["6.2-1", "6.2-2"]


def test_an_empty_permissions_reply_keeps_existing_permissions(skill):
    permission = {"permission": "It may creak.", "applies_to": "a door", "requirements": ["R1"], "from": ["6.2-3"]}
    reply = repair(requirement("6.2-1", id="R1", rule="The door closes in 5 s."), permissions=[])
    done = skill.run(GOOD | {"permissions": [permission]}, finding("R1", "6.2-1"), reply, faithful("R1"))
    assert done.returncode == 0, done.stderr
    assert skill.answer()["permissions"] == [permission]


HARNESS = """#!{python}
import fcntl, json, pathlib, re, sys, time
root = pathlib.Path({root!r})
request = json.loads(sys.stdin.read())
state_path = root / "harness-state.json"
lock_path = root / "harness.lock"

def update(delta):
    with open(lock_path, "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(state_path.read_text()) if state_path.exists() else {{"active": 0, "max": 0}}
        state["active"] += delta
        if delta > 0:
            state["max"] = max(state["max"], state["active"])
        state_path.write_text(json.dumps(state))
        fcntl.flock(lock, fcntl.LOCK_UN)

update(1)
time.sleep(0.25)
update(-1)
prompt, text = request["system"], request["text"]
if prompt.lstrip().startswith("# Derive"):
    cite = re.search(r"\\[([A-Z]?\\d+(?:\\.\\d+)*-\\d+)\\]", text).group(1)
    reply = {{"draft": [], "plan": [], "requirements": [{{
        "name": "Rule", "rule": "The rule holds.", "strength": "SHALL",
        "monitor": ["signal"], "white_box_signals": [], "trigger": "Always.",
        "coverage": [], "from": [cite],
    }}]}}
elif prompt.lstrip().startswith("# Compare"):
    ids = list(dict.fromkeys(re.findall(r'"id": "([^"]+)"', text)))
    reply = {{"requirements": [{{"id": i, "faithful": True, "findings": []}} for i in ids]}}
else:
    reply = {{"decisions": [], "changed": [], "removed": [], "new_questions": []}}
print(json.dumps(reply))
"""


def test_several_chunks_run_in_parallel_with_prefixed_output(tmp_path):
    root = tmp_path
    clauses = [
        BundleClause(
            clause_id="6.2", title="Doors", page_start=1, page_end=1, subclauses=[],
            blocks=[BundleBlock(kind="text", markdown="The door shall close.", page=1, informative=False)],
            figures=[],
        ),
        BundleClause(
            clause_id="6.3", title="Lamps", page_start=1, page_end=1, subclauses=[],
            blocks=[BundleBlock(kind="text", markdown="The lamp shall light.", page=1, informative=False)],
            figures=[],
        ),
    ]  # fmt: skip
    write_bundles({i: ClauseBundle(clause=c) for i, c in enumerate(clauses)}, root / "bundles")
    record_specification_profile(ISO, root)
    write_chunks([
        "--bundles", str(root / "bundles"), "--conversion", str(root),
        "--out", str(root / "chunks"),
        "--characters", "1",
    ])  # fmt: skip
    harness = root / "bin" / "parallel-harness"
    harness.parent.mkdir()
    harness.write_text(HARNESS.format(python=sys.executable, root=str(root)))
    harness.chmod(0o755)

    done = subprocess.run(
        [
            sys.executable, str(Path(__file__).resolve().parents[1] / "skills/bvp-derive/derive.py"),
            "all", "--cap", "100000", "--jobs", "2",
            "--harness", str(harness), "--model", "custom",
            "--chunks", str(root / "chunks"), "--conversion", str(root),
            "--out", str(root / "derive"),
        ],
        capture_output=True, text=True,
    )  # fmt: skip

    assert done.returncode == 0, done.stderr
    state = json.loads((root / "harness-state.json").read_text())
    assert state["max"] >= 2
    assert "[001] derive:" in done.stdout and "[002] derive:" in done.stdout
    assert sorted(p.parent.name for p in (root / "derive").glob("*/answer.json")) == [
        "001-6.2", "002-6.3",
    ]  # fmt: skip


def test_derive_checks_all_requested_chunks_before_running_any(skill):
    done = skill.run(GOOD, faithful("R1", "R2"), more=("--jobs", "2"))
    assert done.returncode == 0, done.stderr
    missing = skill.run_script(
        "derive.py", "1", "999", "--cap", "100000", "--chunks", str(skill.root / "chunks"),
        "--conversion", str(skill.root), "--out", str(skill.root / "derive-bad"),
        replies=(GOOD, faithful("R1", "R2")),
    )  # fmt: skip
    assert missing.returncode == 2 and "No Chunk 999" in missing.stderr
    assert not (skill.root / "derive-bad").exists()


def test_extract_json_handles_trailing_braces_and_fences():
    import sys
    from fake_claude import SKILL

    sys.path.insert(0, str(SKILL))
    try:
        from steps import _extract_json
    finally:
        sys.path.pop(0)

    assert _extract_json('Here is the answer:\n```json\n{"a": 1}\n```\nNote: {not json}') == {"a": 1}
    assert _extract_json('{"a": 1, "b": {"c": 2}} trailing note with } brace') == {"a": 1, "b": {"c": 2}}


def test_custom_command_harness_passes_prompt_and_image_paths(skill):
    import sys

    runner = skill.root / "bin/custom-harness"
    runner.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"root = pathlib.Path({str(skill.root)!r})\n"
        "req = json.loads(sys.stdin.read())\n"
        "idx = len(list(root.glob('custom-*.json'))) + 1\n"
        "(root / f'custom-{idx}.json').write_text(json.dumps({\n"
        "    'model': req['model'], 'images': [img['caption'] for img in req['images']],\n"
        "    'exists': [pathlib.Path(img['path']).exists() for img in req['images']],\n"
        "}))\n"
        "reply = json.loads((root / 'replies.json').read_text())[idx - 1]\n"
        "print(json.dumps({'result': json.dumps(reply), 'usage': {'input_tokens': 400, 'output_tokens': 100}}))\n"
    )
    runner.chmod(0o755)
    done = skill.run(
        GOOD, faithful("R1", "R2"),
        more=("--harness", str(runner), "--model", "my-custom-model"),
    )
    assert done.returncode == 0, done.stderr
    first = json.loads((skill.root / "custom-1.json").read_text())
    assert first["model"] == "my-custom-model"
    assert first["images"] == ["Figure 1 — Door", "Figure 2 — Door"]
    assert first["exists"] == [True, True]
    assert "1000 tokens" in done.stdout


def test_step_model_overrides_model_for_selected_step(skill):
    import sys

    runner = skill.root / "bin/step-harness"
    runner.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"root = pathlib.Path({str(skill.root)!r})\n"
        "req = json.loads(sys.stdin.read())\n"
        "idx = len(list(root.glob('step-*.json'))) + 1\n"
        "(root / f'step-{idx}.json').write_text(json.dumps({'model': req['model']}))\n"
        "reply = json.loads((root / 'replies.json').read_text())[idx - 1]\n"
        "print(json.dumps({'result': json.dumps(reply), 'usage': {'input_tokens': 100, 'output_tokens': 50}}))\n"
    )
    runner.chmod(0o755)
    done = skill.run(
        GOOD, faithful("R1", "R2"),
        more=("--harness", str(runner), "--model", "big-model", "--step-model", "compare=fast-model"),
    )
    assert done.returncode == 0, done.stderr
    assert json.loads((skill.root / "step-1.json").read_text())["model"] == "big-model"
    assert json.loads((skill.root / "step-2.json").read_text())["model"] == "fast-model"


def test_agy_and_gemini_harnesses_parse_replies_and_usage(skill):
    import sys

    agy_bin = skill.root / "bin/agy"
    agy_bin.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"root = pathlib.Path({str(skill.root)!r})\n"
        "idx = len(list(root.glob('agy-*.json'))) + 1\n"
        "(root / f'agy-{idx}.json').write_text(json.dumps(sys.argv[1:]))\n"
        "reply = json.loads((root / 'replies.json').read_text())[idx - 1]\n"
        "print(json.dumps({'event': 'result', 'result': {\n"
        "    'status': 'SUCCESS', 'response': json.dumps(reply),\n"
        "    'usage': {'input_tokens': 300, 'output_tokens': 75},\n"
        "}}))\n"
    )
    agy_bin.chmod(0o755)
    done = skill.run(GOOD, faithful("R1", "R2"), more=("--harness", "agy", "--model", "neon-test"))
    assert done.returncode == 0, done.stderr
    assert "750 tokens" in done.stdout
    assert "--dangerously-skip-permissions" in json.loads((skill.root / "agy-1.json").read_text())

    gemini_bin = skill.root / "bin/gemini"
    gemini_bin.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"root = pathlib.Path({str(skill.root)!r})\n"
        "idx = len(list(root.glob('gem-*.json'))) + 1\n"
        "(root / f'gem-{idx}.json').write_text(json.dumps(sys.argv[1:]))\n"
        "reply = json.loads((root / 'replies.json').read_text())[idx - 1]\n"
        "print(json.dumps({\n"
        "    'response': json.dumps(reply),\n"
        "    'stats': {'models': {'g': {'tokens': {'input': 200, 'candidates': 40, 'thoughts': 10}}}},\n"
        "}))\n"
    )
    gemini_bin.chmod(0o755)
    done = skill.run(
        GOOD, faithful("R1", "R2"),
        more=("--harness", "gemini", "--model", "gem-test", "--out", str(skill.root / "gem-out")),
    )
    assert done.returncode == 0, done.stderr
    assert "500 tokens" in done.stdout
    assert "--approval-mode" in json.loads((skill.root / "gem-1.json").read_text())

    opencode_bin = skill.root / "bin/opencode"
    opencode_bin.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"root = pathlib.Path({str(skill.root)!r})\n"
        "idx = len(list(root.glob('oc-*.json'))) + 1\n"
        "(root / f'oc-{idx}.json').write_text(json.dumps(sys.argv[1:]))\n"
        "reply = json.loads((root / 'replies.json').read_text())[idx - 1]\n"
        "print(json.dumps({'type': 'text', 'part': {'text': json.dumps(reply)}}))\n"
        "print(json.dumps({'type': 'step_finish', 'part': {\n"
        "    'cost': 0.01, 'tokens': {'input': 100, 'output': 40, 'reasoning': 10, 'cache': {'read': 50, 'write': 0}},\n"
        "}}))\n"
    )
    opencode_bin.chmod(0o755)
    done = skill.run(
        GOOD, faithful("R1", "R2"),
        more=("--harness", "opencode", "--model", "deepseek/deepseek-flash", "--out", str(skill.root / "oc-out")),
    )
    assert done.returncode == 0, done.stderr
    assert "400 tokens" in done.stdout
    oc_args = json.loads((skill.root / "oc-1.json").read_text())
    assert "--archived" in oc_args and oc_args.count("--file") == 2


def test_the_cap_holds_for_a_harness_that_reports_no_usage(skill):
    runner = skill.root / "bin/silent-harness"
    reply = json.dumps({"result": json.dumps(GOOD)})
    runner.write_text(f"#!/bin/sh\ncat > /dev/null\ncat <<'END'\n{reply}\nEND\n")
    runner.chmod(0o755)
    done = skill.run(cap=45_000, more=("--harness", str(runner)))
    assert done.returncode == 3 and "over the cap" in done.stderr
    assert len(list((skill.root / "derive").glob("*/reply-*.json"))) == 1


def test_an_unknown_step_is_named_without_a_traceback(skill):
    done = skill.run(more=("--step-model", "nope=x"))
    assert done.returncode == 2 and "unknown step 'nope'" in done.stderr
    assert "Traceback" not in done.stderr
