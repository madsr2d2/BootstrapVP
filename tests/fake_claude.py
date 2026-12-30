"""A ``claude`` that replies what the test says, and what a model may reply."""

import itertools
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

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
        "signals": ["door position"], "check": "A request arrives.",
        "coverage": [], "from": list(cites), **fields,
    }  # fmt: skip


def faithful(*ids: str) -> dict:
    settled = {"answer": "the door", "settled_by": "p1-1"}
    return {"requirements": [{"id": i, "by_when": settled, "who": settled, "faithful": True, "findings": []} for i in ids]}


def repair(*changed: dict, accept: bool = True, **fields) -> dict:
    return {
        "decisions": [{"finding": 1, "accept": accept, "reason": "Because."}],
        "changed": list(changed), "removed": [], "new_questions": [], **fields,
    }  # fmt: skip


def _outside() -> dict[str, str]:
    """The environment without what the agent that runs the tests, or the user, has set."""
    ours = ("BVP_", "CLAUDE", "OPENCODE", "ANTIGRAVITY", "GEMINI")
    return {name: value for name, value in os.environ.items() if not name.startswith(ours)}


class FakeClaude:
    """Runs a module with a ``claude`` that never calls a model."""

    def __init__(self, root: Path):
        self.root = root
        self.env: dict[str, str] = {}
        (root / "bin").mkdir()
        claude = root / "bin/claude"
        claude.write_text(CLAUDE.format(python=sys.executable, root=str(root)))
        claude.chmod(0o755)

    def run_module(self, name: str, *arguments: str, replies: Sequence[dict]) -> subprocess.CompletedProcess[str]:
        """``replies`` are all the model ever gives, from the first call on."""
        (self.root / "replies.json").write_text(json.dumps(replies))
        return subprocess.run(
            [sys.executable, "-m", name, *arguments],
            env=_outside() | {"PATH": f"{self.root / 'bin'}:{os.environ['PATH']}", "BVP_HARNESS": "claude"} | self.env,
            capture_output=True, text=True, check=False,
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
