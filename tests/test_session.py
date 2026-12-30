"""A draft uses the harness and the model of the session it is started from."""

import json
import sys
from pathlib import Path

import pytest

from bvp.session import _MARKS, session_harness, session_model


@pytest.fixture(autouse=True)
def plain_terminal(monkeypatch):
    for mark in _MARKS.values():
        monkeypatch.delenv(mark, raising=False)


def _log(path: Path, *entries: dict) -> None:
    path.parent.mkdir(parents=True)
    path.write_text("".join(json.dumps(entry) + "\n" for entry in entries) + '{"model": "cut sh')


def _opencode(root: Path, model: dict) -> None:
    program = root / "bin/opencode"
    program.parent.mkdir(exist_ok=True)
    program.write_text(
        f"#!{sys.executable}\nimport json, sys\n"
        f"assert sys.argv[1:] == ['api', 'get', '/api/session/ses_1']\nprint(json.dumps({{'data': {{'model': {model!r}}}}}))\n"
    )
    program.chmod(0o755)


def test_a_plain_terminal_is_no_harness():
    assert session_harness() is None


@pytest.mark.parametrize("harness", ["opencode", "agy", "gemini"])
def test_a_harness_started_from_claude_code_is_the_one(monkeypatch, harness):
    monkeypatch.setenv("CLAUDECODE", "1")
    assert session_harness() == "claude"
    monkeypatch.setenv(_MARKS[harness], "1")
    assert session_harness() == harness


@pytest.mark.parametrize(("variant", "named"), [("default", "a/b"), (None, "a/b"), ("high", "a/b#high")])
def test_opencode_is_asked_for_the_model_of_the_session(tmp_path, monkeypatch, variant, named):
    _opencode(tmp_path, {"providerID": "a", "id": "b", "variant": variant})
    monkeypatch.setenv("PATH", str(tmp_path / "bin"), prepend=":")
    monkeypatch.setenv("OPENCODE_SESSION_ID", "ses_1")
    assert session_model("opencode") == named


def test_agy_and_claude_code_log_the_model_of_each_reply(tmp_path, monkeypatch):
    _log(tmp_path / "brain/c1/.system_generated/logs/transcript_full.jsonl", {"model": "old"}, {"model": "new"}, {"type": "x"})
    monkeypatch.setenv("ANTIGRAVITY_APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", "c1")
    assert session_model("agy") == "new"
    replies = [{"message": {"model": name}} for name in ("old", "new", "<synthetic>")]
    _log(tmp_path / "projects/p/s1.jsonl", *replies, {"message": '"model"'})
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    assert session_model("claude") == "new"


def test_a_session_that_does_not_say_has_no_model(tmp_path, monkeypatch):
    for name in ("ANTIGRAVITY_CONVERSATION_ID", "CLAUDE_CODE_SESSION_ID", "OPENCODE_SESSION_ID"):
        monkeypatch.setenv(name, "gone")
    monkeypatch.setenv("ANTIGRAVITY_APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    assert [session_model(harness) for harness in _MARKS] == [None] * 4


def test_a_draft_started_from_opencode_never_calls_claude(drafting):
    _opencode(drafting.root, {"providerID": "a", "id": "b"})
    drafting.env = {"BVP_HARNESS": "", "OPENCODE": "1", "OPENCODE_SESSION_ID": "ses_1", "CLAUDECODE": "1"}
    done = drafting.run()
    assert "Drafting with opencode, model a/b" in done.stdout
    assert done.returncode == 3 and not drafting.asked()  # this opencode answers nothing but the session


def test_a_draft_asks_for_what_it_cannot_tell(drafting):
    drafting.env = {"BVP_HARNESS": ""}
    done = drafting.run()
    assert done.returncode == 2 and "name one with --harness" in done.stderr
    drafting.env |= {"GEMINI_CLI": "1"}
    done = drafting.run()
    assert done.returncode == 2 and "name it with --model" in done.stderr
    assert not drafting.asked()
