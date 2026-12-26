"""``bvp select``, against a ``claude`` that replies what the test says."""

import json
import shutil
from pathlib import Path

import pytest

from bvp.conversion.export import write_records
from bvp.conversion.records import Block, ClauseRecord
from bvp.conversion.specification_profile import (
    load_specification_profile, record_specification_profile, recorded_specification_profile,
)  # fmt: skip
from bvp.derive.select import check_answer, main
from fake_claude import FakeClaude
from specification_profiles import PROFILES

TEXT = {
    ("5", "Basics"): "Doors are old.",
    ("5.1", "Use"): "Clause 6 shall be followed for lifts.",
    ("5.2", "History"): "The first door may have been wood.",
    ("6", "Doors"): "The door shall close as in [ISO 1].",
}


class Select:
    def __init__(self, root: Path):
        self.root = root
        self.fake = FakeClaude(root)
        self.profile = root / "profile.toml"
        shutil.copy(PROFILES / "iso-11898-1.toml", self.profile)
        record_specification_profile(load_specification_profile(self.profile), root)
        write_records([
            ClauseRecord(clause_id=i, title=title, page_start=1, page_end=1,
                         blocks=[Block(kind="text", markdown=text, page=1)])
            for (i, title), text in TEXT.items()
        ], root / "records")  # fmt: skip

    def __call__(self, *more: str, clauses: tuple[dict, ...] = (), labels: tuple[dict, ...] = ()) -> int:
        (self.root / "replies.json").write_text(json.dumps([{"clauses": clauses, "labels": labels}]))
        return main([
            "--conversion", str(self.root), "--out", str(self.root / "select"),
            "--specification-profile", str(self.profile), "--harness", "claude", *more,
        ])  # fmt: skip


@pytest.fixture
def select(tmp_path, monkeypatch) -> Select:
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    return Select(tmp_path)


def entry(clause_id: str, role: str, quote: str) -> dict:
    return {"id": clause_id, "role": role, "quote": quote, "why": "It says so."}


def test_a_proposal_is_checked_and_changes_nothing_until_it_is_approved(select, capsys):
    before = select.profile.read_text()
    assert select(
        "--cap", "100000",
        clauses=(
            entry("5", "explains", "Doors are old."), entry("5.1", "binds", "Clause 6 ... for lifts"), entry("6", "explains", "Doors never close."),
            entry("9", "explains", "Doors are old."), entry("5.2", "useless", "Doors are old."),
        ),
        labels=({"label": "HINT", "quote": "HINT"}, {"label": "NOTE", "quote": "NOTE"}),
    ) == 0  # fmt: skip

    said = capsys.readouterr().out
    assert "stays in: 6: its quote is not in what the model was given" in said
    assert "stays in: 9: no such Clause" in said and "stays in: 5.2: unknown role" in said
    assert "Look at: 5.2 leaves out: The first door may have been wood." in said
    assert "5.1 leaves out" not in said
    assert "'HINT'" in said and "'NOTE'" not in said
    assert "5.1 Use | 37 characters, 1 binding words | Clause 6 shall" in select.fake.text(1)
    assert select.profile.read_text() == before


def test_the_corrected_selection_goes_into_the_profile_and_the_conversion(select):
    select("--cap", "100000", clauses=(entry("5", "explains", "Basics"),))
    path = select.root / "select/selection.toml"
    path.write_text(path.read_text() + '\n[[clause]]\nid = "5.1"\nrole = "binds"\n')

    assert select("--approve") == 0

    profile = load_specification_profile(select.profile)
    assert (profile.informative_clauses, profile.binding_clauses) == (["5"], ["5.1"])
    assert recorded_specification_profile(select.root) == profile
    text = select.profile.read_text()
    assert "# Matched 43 figure caption(s)." in text and text.count("informative_clauses") == 1
    assert select("--approve") == 0 and select.profile.read_text() == text


def test_a_selection_naming_an_unknown_clause_is_refused(select, capsys):
    (select.root / "select").mkdir()
    (select.root / "select/selection.toml").write_text('[[clause]]\nid = "8"\nrole = "explains"\n')
    assert select("--approve") == 2
    assert "no Clause '8'" in capsys.readouterr().err


def test_a_figure_left_out_is_shown_where_plain_statements_bind(select, capsys):
    path = select.root / "records/clauses.json"
    records = json.loads(path.read_text())
    records[2]["figures"] = [{"number": 1, "caption": "Figure 1", "page": 1}]
    path.write_text(json.dumps(records))
    select("--cap", "100000", clauses=(entry("5.2", "explains", "History"),))
    assert "Look at: 5.2 leaves out 1 Figure" in capsys.readouterr().out
    assert "1 binding words, 1 Figure | The first door" in select.fake.text(1)


def test_an_obligation_in_other_words_is_shown_to_the_model_and_when_left_out(select, capsys):
    path = select.root / "records/clauses.json"
    records = json.loads(path.read_text())
    records[0]["blocks"][0]["markdown"] = "Doors are old. It is a Door Error to lock it twice."
    path.write_text(json.dumps(records))
    select("--cap", "100000", clauses=(entry("5", "explains", "Basics"),))
    assert "Look at: 5 may oblige in other words: It is a Door Error to lock it twice." in capsys.readouterr().out
    assert "| other words: It is a Door Error to lock it twice." in select.fake.text(1)


def test_an_annex_named_by_its_letter_is_the_annex():
    annex = ClauseRecord(clause_id="Annex B", title="Changes", page_start=1, page_end=1, blocks=[])
    kept, refused = check_answer({"clauses": [entry("B", "explains", "Changes")]}, [annex], "Annex B Changes")
    assert [e["id"] for e in kept] == ["Annex B"] and not refused
