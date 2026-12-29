"""``requirements.toml``: any text survives it, a broken edit is refused, and writers take turns."""

import subprocess
import sys
from pathlib import Path

import pytest

from bvp.requirements import Permission, read_requirements, write_requirements


def test_any_text_survives_the_file(path):
    text = 'A "q" \\ \\n back\ttab\n"""three"""\n\nline \x7f − t<sub>q</sub> é\\'
    file = read_requirements(path)
    file.requirement[0].rule, file.requirement[0].signals = text, [text]
    write_requirements(path, file)
    kept = read_requirements(path).requirement[0]
    assert kept.rule == text and kept.signals == [text]
    assert '\n"""' not in path.read_text()  # no line is added at the end


@pytest.mark.parametrize(
    ("old", "new", "named"),
    [
        ('status = "needs_review"', 'status = "rejected"', "needs a reason"),
        ('id = "R1"', 'id = "4.2"', "no Requirement ID"),
        ('id = "R2"', 'id = "R1"', "R1 is used twice"),
        ('requirements = ["R1"]', 'requirements = ["R5"]', "unknown Requirement R5"),
        ("frozen = false", "frozen = no", "requirements.toml"),
    ],
)
def test_a_broken_edit_of_the_file_is_refused(path, old, new, named):
    file = read_requirements(path)
    file.permission = [Permission(permission="It may creak.", applies_to="a door", requirements=["R1"], cites=["p1-2"])]
    write_requirements(path, file)
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))
    with pytest.raises(ValueError, match=named):
        read_requirements(path)


def test_a_file_from_before_2027_is_read(path):
    file = read_requirements(path)
    old = path.read_text().replace("scope = ", 'review_note = ""\nstale_sources = []\nscope = ')
    old = old.replace("signals = ", 'white_box_signals = ["the lock"]\nmonitor = ').replace("check = ", "trigger = ")
    path.write_text(old)
    for requirement in file.requirement:
        requirement.signals.append("the lock")
    assert read_requirements(path) == file


def test_runs_at_the_same_time_lose_nothing(path):
    command = [sys.executable, "-m", "bvp.cli", "review", "update", "question", "--requirements", str(path), "--json"]
    asked = [f'{{"question": "Number {n}?", "from": ["p1-2"]}}' for n in range(6)]
    runs = [subprocess.Popen([*command, each], stdout=subprocess.DEVNULL) for each in asked]
    assert [run.wait() for run in runs] == [0] * 6
    assert len(read_requirements(path).question) == 6


def test_the_public_example_is_in_the_present_form(tmp_path):
    example = Path(__file__).resolve().parents[1] / "examples/wishbone-b4/requirements.toml"
    file = read_requirements(example)
    write_requirements(tmp_path / "again.toml", file)
    assert len(file.requirement) == 44
    assert (tmp_path / "again.toml").read_text() == example.read_text()
