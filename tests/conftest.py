"""A Specification of two pages, and two sets of Requirements that cite its lines."""

import json
import subprocess
from pathlib import Path

import pymupdf
import pytest
from fake_claude import FakeClaude, requirement

from bvp.draft import to_review
from bvp.lines import source_of
from bvp.requirements import KeptQuestion, Requirement, RequirementsFile, read_requirements, write_requirements

DOORS = (["4.2 Doors", "The door shall close in 5 s.", "It shall lock."], ["The lamp shall be red."])


def write_pdf(path: Path, pages) -> Path:
    document = pymupdf.open()
    for lines in pages:
        page = document.new_page()
        for n, line in enumerate(lines):
            page.insert_text((72, 100 + 20 * n), line)
    document.save(path)
    return path


TEXT = {1: ["4.2 Doors", "The door shall close in 5 s.", "It shall lock."], 2: ["The lamp may be red.", "It is lit."]}


class Drafting(FakeClaude):
    """Runs ``bvp draft`` on ``TEXT``."""

    def __init__(self, root: Path):
        super().__init__(root)
        write_pdf(root / "doors.pdf", TEXT.values())
        self.requirements = root / "requirements.toml"

    def run(self, *replies: dict, more: tuple[str, ...] = ("--cap", "900000")) -> subprocess.CompletedProcess[str]:
        command = [str(self.root / "doors.pdf"), "--out", str(self.root / "out"), "--policies", str(self.root / "none"),
                   "--requirements", str(self.requirements)]  # fmt: skip
        return self.run_module("bvp.draft", *command, *more, replies=replies)

    def answer(self, name: str = "answer.json") -> dict:
        return json.loads((self.root / "out" / name).read_text())


@pytest.fixture
def drafting(tmp_path) -> Drafting:
    return Drafting(tmp_path)


@pytest.fixture
def doors(tmp_path, monkeypatch) -> Path:
    monkeypatch.delenv("BVP_WORKSPACE", raising=False)
    monkeypatch.chdir(tmp_path)
    return write_pdf(tmp_path / "doors.pdf", DOORS)


@pytest.fixture
def path(doors) -> Path:
    """R1 on page 1 and R2 on page 2, as ``bvp draft`` writes them, with nothing reviewed."""
    made = [requirement("p1-2:3", id="R1"), requirement("p2-1", id="R2", name="Lamp", rule="It is red.")]
    empty = {name: [] for name in ("permissions", "assumptions", "uncited", "questions")}
    file, left_out, _ = to_review(empty | {"requirements": made}, source_of(doors, [1, 2]))
    assert not left_out
    write_requirements(doors.with_name("requirements.toml"), file)
    return doors.with_name("requirements.toml")


@pytest.fixture
def asked(doors) -> Path:
    """R1 to review and R2 accepted, and Q1, which is open and cites the line that R1 does."""
    fields = {"strength": "SHALL", "white_box_signals": [], "coverage": []}
    file = RequirementsFile(source=source_of(doors, [1, 2]))
    file.requirement = [
        Requirement(
            id="R1", name="Closing", rule="The door closes in 5 s.", monitor=["door position"],
            trigger="A request arrives.", cites=["p1-2"], pages=[1], **fields,
        ),
        Requirement(
            id="R2", name="Locking", rule="It locks.", monitor=["lock state"],
            trigger="Door closed.", cites=["p1-3"], pages=[1], status="accepted", **fields,
        ),
    ]  # fmt: skip
    file.question = [KeptQuestion(question="Does it beep?", cites=["p1-2"])]
    write_requirements(doors.with_name("asked.toml"), file)
    return doors.with_name("asked.toml")


def ask_elsewhere(path: Path) -> None:
    """Have Q1 cite another line, so that no Requirement waits for its answer."""
    file = read_requirements(path)
    file.question[0].cites = ["p2-1"]
    write_requirements(path, file)
