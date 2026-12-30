"""Which agent harness ``bvp`` was started from, and the model that session uses."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

_MARKS = {"opencode": "OPENCODE", "agy": "ANTIGRAVITY_AGENT", "gemini": "GEMINI_CLI", "claude": "CLAUDECODE"}
"""The variable each harness sets for the commands it runs. Claude Code comes last: another harness
started from its shell inherits its variable. ``--harness`` settles what this gets wrong."""


def session_harness() -> str | None:
    """The harness whose agent runs this command; None in a plain terminal."""
    return next((harness for harness, mark in _MARKS.items() if os.environ.get(mark)), None)


def session_model(harness: str) -> str | None:
    """The model of the session this command runs in, as ``harness`` takes it; None if it does not say."""
    try:
        if harness == "opencode":
            return _opencode(os.environ["OPENCODE_SESSION_ID"])
        if harness == "agy":
            log = Path(os.environ["ANTIGRAVITY_APP_DATA_DIR"], "brain", os.environ["ANTIGRAVITY_CONVERSATION_ID"])
            return _last_model(log / ".system_generated/logs/transcript_full.jsonl")
        if harness == "claude":
            home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
            return _last_model(next(home.glob(f"projects/*/{os.environ['CLAUDE_CODE_SESSION_ID']}.jsonl")))
    except (KeyError, TypeError, StopIteration, OSError, ValueError, subprocess.SubprocessError):
        pass  # a harness may change what it keeps, and where: then the user names the model
    return None


def _opencode(session: str) -> str:
    done = subprocess.run(
        ["opencode", "api", "get", f"/api/session/{session}"],
        capture_output=True, text=True, check=True, timeout=30,
    )  # fmt: skip
    model = json.loads(done.stdout)["data"]["model"]
    variant = model.get("variant") or "default"
    return f"{model['providerID']}/{model['id']}" + (f"#{variant}" if variant != "default" else "")


def _last_model(log: Path) -> str | None:
    """The model of the last reply in a log with one JSON object on each line."""
    last = None
    with log.open(encoding="utf-8") as lines:
        for line in lines:
            if '"model"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:  # the line being written
                continue
            message = entry.get("message")
            model = entry.get("model") or (message.get("model") if isinstance(message, dict) else None)
            if isinstance(model, str) and not model.startswith("<"):  # Claude Code's own notes are "<synthetic>"
                last = model
    return last
