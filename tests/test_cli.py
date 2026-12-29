"""``bvp`` itself: its folder, its help and ``bvp status``."""

from pathlib import Path

import pytest

from bvp.cli import main
from bvp.paths import GITIGNORE, resolve_workspace
from bvp.requirements import read_requirements, write_requirements


@pytest.fixture(autouse=True)
def here(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("BVP_WORKSPACE", raising=False)
    monkeypatch.chdir(tmp_path)


def test_its_files_are_in_a_visible_folder(monkeypatch, tmp_path):
    ws = resolve_workspace()
    assert (ws.requirements, ws.draft) == (Path("bvp/local/requirements.toml"), Path("bvp/out/draft"))
    monkeypatch.setenv("BVP_WORKSPACE", str(tmp_path / "other"))
    assert resolve_workspace().policies == tmp_path / "other/policies.md"


def test_licensed_text_is_ignored_before_it_is_written(tmp_path):
    ws = resolve_workspace()
    ws.ignore_licensed(tmp_path / "elsewhere/out")
    assert not ws.root.exists()
    ws.ignore_licensed(ws.draft)
    assert (ws.root / ".gitignore").read_text() == GITIGNORE
    (ws.root / ".gitignore").write_text("mine")
    ws.ignore_licensed(ws.draft)
    assert (ws.root / ".gitignore").read_text() == "mine"


def test_help_names_the_way_from_a_pdf_to_reviewed_requirements(capsys):
    assert main([]) == 0
    said = capsys.readouterr().out
    assert said.index("bvp draft <pdf>") < said.index("bvp review ") < said.index("freeze")
    for arguments in (["draft", "--help"], ["review", "--help"], ["status", "--help"], ["nothing"]):
        with pytest.raises(SystemExit) as left:
            main(arguments)
        assert left.value.code == (2 if arguments == ["nothing"] else 0)


def test_status_says_what_comes_next(asked, capsys):
    def said(path: Path) -> str:
        assert main(["status", "--requirements", str(path)]) == 0
        return capsys.readouterr().out

    assert "Next: bvp draft" in said(asked.with_name("none.toml"))
    now = said(asked)
    assert "2 pages read" in now and "2: 1 accepted, 0 rejected, 1 to review" in now and "the questions first" in now
    file = read_requirements(asked)
    file.question, file.requirement = [], file.requirement[1:]
    write_requirements(asked, file)
    assert "update freeze" in said(asked)
    file.frozen = True
    write_requirements(asked, file)
    assert "the IDs are final" in said(asked)
    asked.write_text("[[requirement]]\n")
    assert main(["status", "--requirements", str(asked)]) == 2
