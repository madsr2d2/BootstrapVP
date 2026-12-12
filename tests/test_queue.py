"""``canary-queue``: which Clauses the mining agent gets, in which batch, on synthetic bundles."""

import json
import tomllib
from pathlib import Path

import pytest

from canary.mining import ground_cli
from canary.mining.bundles import BundleBlock, BundleClause, ClauseBundle
from canary.mining.queue_cli import main
from canary.mining.render import write_bundles


def clause(clause_id: str, *blocks: BundleBlock | str) -> BundleClause:
    return BundleClause(
        clause_id=clause_id, title="", page_start=1, page_end=1, figures=[], subclauses=[],
        blocks=[
            BundleBlock(kind="text", markdown=b, page=1, informative=False) if isinstance(b, str) else b
            for b in blocks
        ],
    )  # fmt: skip


class Queue:
    def __init__(self, root: Path):
        self.root = root
        self.out = root / "mining"
        self.held_back = root / "held-back.toml"
        self.held_back.write_text("clauses = []\n")

    def bundle(self, *clauses: BundleClause) -> None:
        write_bundles({i: ClauseBundle(clause=c) for i, c in enumerate(clauses)}, self.root / "bundles")

    def run(self, *options: str) -> int:
        return main(
            [
                "--bundles", str(self.root / "bundles"), "--out", str(self.out),
                "--held-back", str(self.held_back),
                "--requirements", str(self.root / "requirements.toml"), *options,
            ]
        )  # fmt: skip

    def batches(self) -> list[list[str]]:
        """The Clause each listed bundle is for, batch by batch."""
        return [
            [Path(line).read_text().split()[3] for line in path.read_text().splitlines()]
            for path in sorted(self.out.glob("batch-*.txt"))
        ]


@pytest.fixture
def queue(tmp_path) -> Queue:
    return Queue(tmp_path)


def test_clauses_are_queued_in_order_in_batches_of_limited_length(queue):
    queue.bundle(
        clause("6.1", "x" * 40), clause("6.2", "x" * 40), clause("6.3", "x" * 40), clause("6.4", "x" * 200),
        clause("6.5", "x"),
    )  # fmt: skip
    assert queue.run("--characters", "100") == 0
    assert queue.batches() == [["6.1", "6.2"], ["6.3"], ["6.4"], ["6.5"]]


def test_a_held_back_clause_is_never_queued(queue, capsys):
    queue.bundle(clause("6.2", "It shall stop."), clause("6.2.1", "It shall go."))
    queue.held_back.write_text('clauses = ["6.2"]\n')
    queue.run()
    assert queue.batches() == [["6.2.1"]]
    assert "Held back from Mining: 6.2" in capsys.readouterr().out


def test_the_repository_s_own_list_is_held_back_by_default(tmp_path):
    listed = tomllib.loads(Path("specs/held-back.toml").read_text())["clauses"]
    queue = Queue(tmp_path)
    queue.bundle(*(clause(i, "It shall stop.") for i in [*listed, "99.1"]))
    assert main(["--bundles", str(tmp_path / "bundles"), "--out", str(queue.out)]) == 0
    assert queue.batches() == [["99.1"]]


def test_without_the_list_of_held_back_clauses_nothing_is_queued(queue, capsys):
    queue.bundle(clause("6.2", "It shall stop."))
    queue.held_back.unlink()
    assert queue.run() == 2
    assert queue.batches() == []
    assert "held-back.toml" in capsys.readouterr().err


def test_a_clause_without_normative_prose_is_not_queued(queue):
    queue.bundle(
        clause("6.1"),
        clause("6.2", BundleBlock(kind="text", markdown="NOTE It stops.", page=1, informative=True)),
        clause("6.3", BundleBlock(kind="table", markdown="| It stops |", page=1, informative=False)),
        clause("6.4", "It stops."),
    )
    queue.run()
    assert queue.batches() == [["6.4"]]


def test_a_queue_that_was_started_is_not_overwritten(queue, capsys):
    queue.bundle(clause("6.1", "It stops."))
    queue.run()
    (queue.out / "batch-01.mined.json").write_text("[]")
    queue.bundle(clause("6.2", "It goes."))

    assert queue.run() == 2
    assert "--restart" in capsys.readouterr().err
    assert queue.batches() == [["6.1"]] and (queue.out / "batch-01.mined.json").exists()

    (queue.out / "other.txt").write_text("")
    assert queue.run("--restart") == 0
    assert not (queue.out / "batch-01.mined.json").exists() and (queue.out / "other.txt").exists()


def test_without_bundles_nothing_is_queued(queue, capsys):
    assert queue.run() == 2
    assert "canary-bundle" in capsys.readouterr().err


def test_the_critic_gets_what_is_kept_for_its_batch_and_no_review_of_it(queue):
    queue.bundle(clause("6.1", "x" * 90 + " It shall stop."), clause("6.2", "It shall go."))
    queue.run("--characters", "100")
    batch = queue.root / "batch.json"
    common = {"normative_level": "SHALL", "form": "modal", "requirement_text": "It does."}
    batch.write_text(
        json.dumps(
            [
                {"clause_id": "6.1", "verbatim_quote": "It shall stop.", **common},
                {"clause_id": "6.2", "verbatim_quote": "It shall go.", **common},
                {"flag": "6.2/R1", "note": "Vague."},
            ]
        )
    )
    ground_cli.main(
        [
            str(batch), "--bundles", str(queue.root / "bundles"), "--held-back", str(queue.held_back),
            "--requirements", str(queue.root / "requirements.toml"),
            "--rejected", str(queue.root / "rejected.jsonl"), "--metrics", str(queue.root / "metrics.json"),
        ]
    )  # fmt: skip

    assert queue.run("--critic", "2") == 0

    assert json.loads((queue.out / "batch-02.kept.json").read_text()) == [
        {"id": "6.2/R1", "clause_id": "6.2", "verbatim_quote": "It shall go.", "out_of_scope": False, **common}
    ]
    assert queue.run("--critic", "3") == 2
