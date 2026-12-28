"""A ``claude`` that replies what the test says, for the bvp-derive skill's scripts."""

import itertools
import json
import os
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/bvp-derive"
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
        "monitor": ["door position"], "white_box_signals": [], "trigger": "A request arrives.",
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


class FakeClaude:
    """Runs a script of the skill with a ``claude`` that never calls a model."""

    def __init__(self, root: Path):
        self.root = root
        (root / "bin").mkdir()
        claude = root / "bin/claude"
        claude.write_text(CLAUDE.format(python=sys.executable, root=str(root)))
        claude.chmod(0o755)

    def run_script(self, name: str, *arguments: str, replies: tuple[dict, ...]) -> subprocess.CompletedProcess[str]:
        """``replies`` are all the model ever gives, from the first call on."""
        return self._run(str(SKILL / name), *arguments, replies=replies)

    def run_module(self, name: str, *arguments: str, replies: tuple[dict, ...]) -> subprocess.CompletedProcess[str]:
        return self._run("-m", name, *arguments, replies=replies)

    def _run(self, *command: str, replies: tuple[dict, ...]) -> subprocess.CompletedProcess[str]:
        (self.root / "replies.json").write_text(json.dumps(replies))
        return subprocess.run(
            [sys.executable, *command],
            env=os.environ | {"PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"},
            capture_output=True, text=True,
        )  # fmt: skip

    def asked(self) -> list[dict]:
        count = len(list(self.root.glob("asked-*.json")))
        return [json.loads((self.root / f"asked-{n}.json").read_text()) for n in range(1, count + 1)]

    def steps(self) -> list[str]:
        """Which prompt each call had, by its first word."""
        return [call["prompt"].split()[1] for call in self.asked()]

    def text(self, call: int) -> str:
        return self.asked()[call - 1]["content"][0]["text"]

    def images(self, call: int) -> list[str]:
        content = self.asked()[call - 1]["content"]
        return [c["text"] for c, after in itertools.pairwise(content) if after["type"] == "image"]
