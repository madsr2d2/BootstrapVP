"""Tests for the visible ``bvp/`` workspace layout, state persistence, and CLI subcommands."""

from __future__ import annotations

from pathlib import Path

import pytest

from bvp.cli import main as bvp_main
from bvp.conversion.specification_profile import record_specification_profile
from bvp.mining.bundles import BundleBlock, BundleClause, ClauseBundle
from bvp.mining.chunks_cli import main as chunks_main
from bvp.mining.render import write_bundles
from bvp.paths import GITIGNORE_TEXT, resolve_workspace
from specification_profiles import ISO


def test_user_repo_defaults_to_visible_bvp_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BVP_WORKSPACE", raising=False)
    monkeypatch.chdir(tmp_path)

    ws = resolve_workspace()
    assert not ws.legacy
    assert ws.root == Path("bvp")
    assert ws.profiles_dir == Path("bvp/profiles")
    assert ws.reviews_dir == Path("bvp/local/reviews")
    assert ws.requirements == Path("bvp/local/requirements.toml")
    assert ws.conversion == Path("bvp/out/conversion")
    assert ws.chunks == Path("bvp/out/chunks")
    assert ws.derive == Path("bvp/out/derive")
    assert ws.join == Path("bvp/out/join")
    assert ws.active_pdf() is None
    assert ws.active_profile() is None


def test_legacy_repo_layout_is_preserved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BVP_WORKSPACE", raising=False)
    (tmp_path / "specs" / "profiles").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)

    ws = resolve_workspace()
    assert ws.legacy
    assert ws.profiles_dir == Path("specs/profiles")
    assert ws.reviews_dir == Path("specs/local/gold")
    assert ws.requirements == Path("specs/local/requirements.toml")
    assert ws.conversion == Path("out/conversion")


def test_bvp_workspace_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    custom = tmp_path / "custom-bvp"
    monkeypatch.setenv("BVP_WORKSPACE", str(custom))

    ws = resolve_workspace()
    assert not ws.legacy
    assert ws.root == custom
    assert ws.requirements == custom / "local/requirements.toml"


def test_gitignore_and_state_persistence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BVP_WORKSPACE", raising=False)
    monkeypatch.chdir(tmp_path)

    ws = resolve_workspace()
    ws.save_state(pdf=Path("docs/spec.pdf"), specification_profile=Path("bvp/profiles/spec.toml"))

    assert (tmp_path / "bvp/.gitignore").read_text(encoding="utf-8") == GITIGNORE_TEXT
    assert ws.active_pdf() == Path("docs/spec.pdf")
    assert ws.active_profile() == Path("bvp/profiles/spec.toml")


def test_status_in_user_repo_reports_workspace_and_drafted_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("BVP_WORKSPACE", raising=False)
    monkeypatch.chdir(tmp_path)

    assert bvp_main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Workspace:     bvp" in out
    assert "bvp profile draft <spec.pdf> --out bvp/profiles/<name>.toml" in out

    ws = resolve_workspace()
    ws.save_state(pdf=Path("docs/std.pdf"), specification_profile=Path("bvp/profiles/std.toml"))
    assert bvp_main(["status"]) == 0
    out = capsys.readouterr().out
    assert "PDF:           docs/std.pdf" in out
    assert "Profile:       bvp/profiles/std.toml" in out
    assert "review bvp/profiles/std.toml" in out


def test_chunks_works_without_held_back_file_in_user_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BVP_WORKSPACE", raising=False)
    monkeypatch.chdir(tmp_path)
    ws = resolve_workspace()
    ws.ensure_gitignore()

    clause = BundleClause(
        clause_id="1",
        title="Scope",
        page_start=1,
        page_end=1,
        subclauses=[],
        blocks=[BundleBlock(kind="text", markdown="The bus shall reset.", page=1, informative=False)],
        figures=[],
    )
    write_bundles({0: ClauseBundle(clause=clause)}, ws.bundles)
    ws.conversion.mkdir(parents=True, exist_ok=True)
    record_specification_profile(ISO, ws.conversion)

    assert chunks_main([]) == 0
    assert list(ws.chunks.glob("*.json"))


@pytest.mark.parametrize("cmd", ["derive", "join", "revise"])
def test_derive_subcommands_are_registered_on_bvp_cli(cmd: str) -> None:
    with pytest.raises(SystemExit) as exc:
        bvp_main([cmd, "--help"])
    assert exc.value.code == 0


def test_review_and_convert_fail_cleanly_without_creating_bvp_when_no_pdf_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("BVP_WORKSPACE", raising=False)
    monkeypatch.chdir(tmp_path)

    assert bvp_main(["convert"]) == 2
    assert "No Specification PDF given" in capsys.readouterr().err
    assert not (tmp_path / "bvp").exists()

    assert bvp_main(["review"]) == 2
    assert "No Specification PDF recorded" in capsys.readouterr().err
    assert not (tmp_path / "bvp").exists()


def test_ensure_gitignore_for_ignores_paths_outside_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BVP_WORKSPACE", raising=False)
    monkeypatch.chdir(tmp_path)

    ws = resolve_workspace()
    ws.ensure_gitignore_for(tmp_path / "elsewhere" / "out")
    assert not (tmp_path / "bvp").exists()

    ws.ensure_gitignore_for(ws.conversion)
    assert (tmp_path / "bvp/.gitignore").read_text(encoding="utf-8") == GITIGNORE_TEXT
