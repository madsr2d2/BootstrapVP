"""The canary-derive skill's script, against a ``claude`` that replies what the test says."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from canary.conversion.specification_profile import record_specification_profile
from canary.mining.bundles import BundleBlock, BundleClause, BundleFigure, ClauseBundle
from canary.mining.chunks_cli import main as write_chunks
from canary.mining.render import write_bundles
from specification_profiles import ISO

SCRIPT = Path(__file__).resolve().parents[1] / "skills/canary-derive/derive.py"
CLAUDE = """#!{python}
import json, pathlib, sys
root = pathlib.Path({root!r})
asked = len(list(root.glob("asked-*.json"))) + 1
(root / f"asked-{{asked}}.json").write_text(json.dumps(
    {{"prompt": sys.argv[sys.argv.index("--system-prompt") + 1],
      "content": json.loads(sys.stdin.read())["message"]["content"]}}))
reply = json.loads((root / "replies.json").read_text())[asked - 1]
takes = reply.pop("tokens", 1000)
print("noise")
print(json.dumps({{"type": "result", "is_error": False, "result": "Here it is: " + json.dumps(reply),
    "usage": {{"input_tokens": takes - 100, "cache_read_input_tokens": 50, "output_tokens": 50}}}}))
"""


def requirement(*cites: str, **fields) -> dict:
    return {
        "name": "Closing", "rule": "The door closes in 5 s.", "strength": "SHALL",
        "watches": "door position", "internal": [], "when": "A request arrives.",
        "passes": "The door is closed.", "parameters": [], "from": list(cites), **fields,
    }  # fmt: skip


def derived(*requirements: dict, **lists) -> dict:
    return {"draft": [], "plan": [], "requirements": list(requirements), **lists}


def faithful(*ids: str) -> dict:
    return {"requirements": [{"id": i, "faithful": True, "findings": []} for i in ids]}


def finding(key: str, sentence: str, fix: str = "Say it.") -> dict:
    """One finding on ``key``, and no other Requirement at fault."""
    found = {"kind": "lost", "sentence": sentence, "text": "", "requirement": "", "fix": fix}
    others = [v for v in faithful("R1", "R2")["requirements"] if v["id"] != key]
    return {"requirements": [{"id": key, "faithful": False, "findings": [found]}, *others]}


def repair(*changed: dict, accept: bool = True, **fields) -> dict:
    return {
        "decisions": [{"finding": 1, "accept": accept, "reason": "Because."}],
        "changed": list(changed), "removed": [], "new_questions": [], **fields,
    }  # fmt: skip


class Skill:
    def __init__(self, root: Path):
        self.root = root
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
        (root / "held-back.toml").write_text("clauses = []\n")
        write_chunks([
            "--bundles", str(root / "bundles"), "--conversion", str(root),
            "--held-back", str(root / "held-back.toml"), "--out", str(root / "chunks"),
        ])  # fmt: skip
        (root / "bin").mkdir()
        claude = root / "bin/claude"
        claude.write_text(CLAUDE.format(python=sys.executable, root=str(root)))
        claude.chmod(0o755)

    def run(self, *replies: dict, cap: int = 100_000) -> subprocess.CompletedProcess[str]:
        """Run the script; ``replies`` are all the model ever gives, from the first call on."""
        (self.root / "replies.json").write_text(json.dumps(replies))
        return subprocess.run(
            [
                sys.executable, str(SCRIPT), "1", "--cap", str(cap), "--chunks", str(self.root / "chunks"),
                "--conversion", str(self.root), "--out", str(self.root / "derive"),
            ],
            env=os.environ | {"PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"},
            capture_output=True, text=True,
        )  # fmt: skip

    def asked(self) -> list[dict]:
        paths = sorted(self.root.glob("asked-*.json"))
        return [json.loads(path.read_text()) for path in paths]

    def text(self, call: int) -> str:
        return self.asked()[call - 1]["content"][0]["text"]

    def images(self, call: int) -> list[str]:
        content = self.asked()[call - 1]["content"]
        return [c["text"] for c, after in zip(content, content[1:]) if after["type"] == "image"]

    def answer(self) -> dict:
        [path] = (self.root / "derive").glob("*/answer.json")
        return json.loads(path.read_text())

    def report(self) -> str:
        [path] = (self.root / "derive").glob("*/requirements.md")
        return path.read_text()


@pytest.fixture
def skill(tmp_path) -> Skill:
    return Skill(tmp_path)


LOCK = requirement("6.2-2", name="Locking", rule="It locks.")
GOOD = derived(requirement("6.2-1"), LOCK, uncited=[{"sentence": "6.2-3", "why": "a colour"}])


def test_a_faithful_set_takes_two_calls_and_no_repair(skill):
    done = skill.run(GOOD, faithful("R1", "R2"))
    assert done.returncode == 0, done.stderr
    assert [a["prompt"].splitlines()[0].split()[1] for a in skill.asked()] == ["Derive", "Compare"]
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
    assert "## R2 Locking" in skill.report()


def test_after_two_rounds_the_rest_is_the_reviewers(skill):
    once, twice = requirement("6.2-1", id="R1", rule="In 5 s once."), requirement("6.2-1", id="R1", rule="In 5 s twice.")
    done = skill.run(GOOD, finding("R1", "6.2-1"), repair(once), finding("R1", "6.2-1"), repair(twice))
    assert done.returncode == 0, done.stderr
    assert len(skill.asked()) == 5
    assert "# Changed after the last Comparison\n\n- R1" in skill.report()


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
    for _ in range(2):
        assert skill.run(*replies).returncode == 0
        assert len(skill.asked()) == 2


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


def test_the_answer_is_what_canary_ground_takes(skill):
    from canary.mining.ground_cli import main as ground

    skill.run(GOOD, faithful("R1", "R2"))
    [answer] = (skill.root / "derive").glob("*/answer.json")
    arguments = [str(answer), "--of", "1", "--chunks", str(skill.root / "chunks"), "--conversion", str(skill.root)]
    for name in ("requirements", "findings", "metrics"):
        arguments += [f"--{name}", str(skill.root / f"kept-{name}")]
    assert ground(arguments) == 0
    assert (skill.root / "kept-requirements").read_text().count("[[requirement]]") == 2
