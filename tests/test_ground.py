"""``canary-ground``: mined Requirements in, ``requirements.toml`` out, on synthetic bundles."""

import json
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Literal

import pytest

from canary.mining.bundles import BundleBlock, BundleClause, ClauseBundle
from canary.mining.ground_cli import main
from canary.mining.render import write_bundles


def block(
    markdown: str, page: int = 1, kind: Literal["text", "table"] = "text", informative: bool = False
) -> BundleBlock:
    return BundleBlock(kind=kind, markdown=markdown, page=page, informative=informative)


def bundle_clause(clause_id: str, *blocks: BundleBlock | str) -> BundleClause:
    return BundleClause(
        clause_id=clause_id, title="", page_start=1, page_end=9, figures=[], subclauses=[],
        blocks=[block(b) if isinstance(b, str) else b for b in blocks],
    )  # fmt: skip


def mined(clause_id: str, quote: str, text: str = "The node ripens.", **fields) -> dict:
    return {
        "clause_id": clause_id, "normative_level": "SHALL", "form": "modal",
        "verbatim_quote": quote, "requirement_text": text, **fields,
    }  # fmt: skip


class Mining:
    def __init__(self, root: Path):
        self.root = root
        self.requirements = root / "requirements.toml"
        self.rejected = root / "rejected.jsonl"
        self.metrics = root / "metrics.json"
        self.held_back = root / "held-back.toml"
        self.hold_back()

    def hold_back(self, *clause_ids: str) -> None:
        self.held_back.write_text(f"clauses = {json.dumps(clause_ids)}\n")

    def bundle(self, *clauses: BundleClause, context: tuple[BundleClause, ...] = ()) -> None:
        write_bundles(
            {i: ClauseBundle(clause=c, clauses=list(context)) for i, c in enumerate(clauses)},
            self.root / "bundles",
        )

    def ground(self, *batch: object, retry: bool = False) -> int:
        path = self.root / "batch.json"
        path.write_text(json.dumps(batch))
        return main([*self.arguments(path), *(["--retry"] if retry else [])])

    def arguments(self, batch: Path) -> list[str]:
        return [
            str(batch),
            "--bundles", str(self.root / "bundles"),
            "--requirements", str(self.requirements),
            "--rejected", str(self.rejected),
            "--metrics", str(self.metrics),
            "--held-back", str(self.held_back),
        ]  # fmt: skip

    def kept(self) -> list[dict]:
        return tomllib.loads(self.requirements.read_text()).get("requirement", [])

    def ids(self) -> list[str]:
        return [r["id"] for r in self.kept()]

    def log(self) -> list[dict]:
        if not self.rejected.exists():
            return []
        return [json.loads(line) for line in self.rejected.read_text().splitlines()]

    def edit(self, old: str, new: str) -> None:
        text = self.requirements.read_text()
        assert old in text
        self.requirements.write_text(text.replace(old, new, 1))


@pytest.fixture
def mining(tmp_path) -> Mining:
    return Mining(tmp_path)


# -- Grounding ----------------------------------------------------------------------


def test_a_grounded_requirement_enters_the_file_with_an_id_and_the_page_of_its_quote(mining):
    mining.bundle(bundle_clause("6.2", "Intro.", block("A node shall not send 8 bits.", page=4)))

    assert mining.ground(mined("6.2", "A node shall not send 8 bits.", "It never sends 8 bits.")) == 0

    assert mining.kept() == [
        {
            "id": "6.2/R1", "clause_id": "6.2", "page": 4, "normative_level": "SHALL",
            "form": "modal", "verbatim_quote": "A node shall not send 8 bits.",
            "requirement_text": "It never sends 8 bits.", "out_of_scope": False,
            "source": "miner", "status": "needs_review", "rejection_reason": "", "critic_notes": [],
        }
    ]  # fmt: skip


@pytest.mark.parametrize(
    "quote",
    [
        "A node shall send 8 bits.",  # dropped "not"
        "A node shall not send 9 bits.",  # changed digit
        "A node shall not ... bits.",
        "a node shall not send 8 bits.",
        " ",
    ],
)
def test_a_quote_that_does_not_occur_exactly_is_returned_not_kept(mining, capsys, quote):
    mining.bundle(bundle_clause("6.2", "A node shall not send 8 bits."))

    mining.ground(mined("6.2", quote))

    assert mining.kept() == [] and mining.log() == []
    assert "Returned: item 1 (6.2)" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("printed", "quote"),
    [
        ("The **SOF** shall\nbe “one” bit – long.", 'The SOF shall be "one" bit - long.'),
        ("A trans- mitter shall\xa0stop.", "A transmitter shall stop."),
        ("It shall last 2 t<sub>q</sub>, no more.", "It shall last 2 t<sub>q</sub>"),
        ("The delay shall be 15. Then 1.", "The delay shall be 15"),
    ],
)
def test_typography_is_no_difference(mining, printed, quote):
    mining.bundle(bundle_clause("6.2", printed))
    mining.ground(mined("6.2", quote))
    assert mining.ids() == ["6.2/R1"]


@pytest.mark.parametrize(
    ("printed", "quote"),
    [
        ("The delay shall be 15 units.", "The delay shall be 1"),
        ("The delay shall be 1,5 units.", "The delay shall be 1"),
        ("The delay shall be 1,5 units.", "The delay shall be 1,"),
        ("The delay shall be 2<sup>4</sup>.", "The delay shall be 2"),
        ("The length shall be −5.", "5."),
        ("The length shall be +5.", "5."),
        ("The delay shall be 1 000 units.", "The delay shall be 1"),
        ("The delay shall be 1 000 units.", "000 units."),
        ("The delay shall be 1/2 unit.", "The delay shall be 1"),
        ("All non-recessive bits shall end.", "recessive bits shall end."),
    ],
)
def test_a_quote_cut_inside_a_word_or_number_is_returned(mining, capsys, printed, quote):
    mining.bundle(bundle_clause("6.2", printed))
    mining.ground(mined("6.2", quote))
    assert mining.kept() == []
    assert "starts or ends inside a word or number" in capsys.readouterr().out


def test_a_quote_may_run_over_neighbouring_blocks(mining):
    mining.bundle(
        bundle_clause("6.2", "Intro.", block("A node shall:", page=2), block("- stop;", page=3), "- go.")
    )
    mining.ground(mined("6.2", "A node shall:\n\n- stop;"))
    assert [r["page"] for r in mining.kept()] == [2]


def test_only_the_clauses_own_normative_prose_grounds_a_quote(mining, capsys):
    mining.bundle(
        bundle_clause(
            "6.2", "It shall", block("NOTE Pears shall rot.", informative=True), "stop.",
            block("| Plums shall dry | 1 |", kind="table"),
        ),
        context=(bundle_clause("7", "Figs shall fall."),),
    )  # fmt: skip

    mining.ground(
        mined("6.2", "Pears shall rot."),
        mined("6.2", "Plums shall dry"),
        mined("6.2", "Figs shall fall."),
        mined("6.2", "It shall stop."),  # printed with the NOTE in between
        mined("9.9", "It shall"),
    )

    assert mining.kept() == []
    printed = capsys.readouterr().out
    assert "only in an Informative block" in printed
    assert "only in a Table" in printed
    assert "in Clause 7, not in 6.2" in printed
    assert "item 4 (6.2): the quote does not occur" in printed
    assert "no Clause bundle for 9.9" in printed


# -- Returned once, then logged -------------------------------------------------------


def test_a_second_failure_goes_to_the_rejected_log_once(mining):
    mining.bundle(bundle_clause("6.2", "It shall stop."))
    wrong = mined("6.2", "It shall go.")

    mining.ground(wrong, retry=True)
    mining.ground(wrong, mined("6.2", "It shall stop."), retry=True)

    assert mining.ids() == ["6.2/R1"]
    [entry] = mining.log()
    assert entry["mined"] == wrong
    assert entry["failure"] == "not grounded" and "does not occur" in entry["reason"]


@pytest.mark.parametrize(
    ("fields", "named"),
    [
        ({"normative_level": "CAN"}, "normative_level"),
        ({"form": "declarative", "normative_level": "MAY"}, "declarative"),
        ({"requirement_text": " "}, "requirement_text"),
        ({"status": "accepted"}, "status"),  # for a human to say
    ],
)
def test_an_invalid_requirement_is_returned_with_what_is_wrong(mining, capsys, fields, named):
    mining.bundle(bundle_clause("6.2", "It shall stop."))

    mining.ground(mined("6.2", "It shall stop.") | fields, mined("6.2", "It shall stop."), retry=True)

    assert mining.ids() == ["6.2/R1"]
    assert named in capsys.readouterr().out
    assert [entry["failure"] for entry in mining.log()] == ["invalid"]


# -- Stable IDs -----------------------------------------------------------------------


def test_requirements_sharing_a_quote_each_have_their_own_id(mining):
    mining.bundle(bundle_clause("6.2", "It shall stop and wait."))
    stop = mined("6.2", "It shall stop and wait.", "It stops.")
    wait = mined("6.2", "It shall stop and wait.", "It waits.")

    mining.ground(stop, wait)
    before = mining.requirements.read_bytes()
    mining.ground(wait, stop, wait)

    assert [(r["id"], r["requirement_text"]) for r in mining.kept()] == [
        ("6.2/R1", "It stops."),
        ("6.2/R2", "It waits."),
    ]
    assert mining.requirements.read_bytes() == before


def test_mining_again_keeps_ids_and_reviews_and_gives_new_ones_the_next_number(mining):
    mining.bundle(bundle_clause("6.2", "It shall stop. It shall wait. It shall go."))
    mining.ground(mined("6.2", "It shall stop."), mined("6.2", "It shall wait."))
    mining.edit('status = "needs_review"', 'status = "accepted"')
    mining.edit('status = "needs_review"\nrejection_reason = ""', 'status = "rejected"\nrejection_reason = "No."')

    mining.ground(mined("6.2", "It shall go."), mined("6.2", "It  shall wait."), mined("6.2", "It shall stop."))

    assert [(r["id"], r["verbatim_quote"], r["status"]) for r in mining.kept()] == [
        ("6.2/R1", "It shall stop.", "accepted"),
        ("6.2/R2", "It shall wait.", "rejected"),
        ("6.2/R3", "It shall go.", "needs_review"),
    ]


def test_what_is_not_mined_again_is_kept(mining):
    mining.bundle(bundle_clause("6.2", "It shall stop. It shall wait."))
    mining.ground(mined("6.2", "It shall stop."))
    mining.ground(mined("6.2", "It shall wait."))
    assert mining.ids() == ["6.2/R1", "6.2/R2"]


def test_the_number_of_a_deleted_requirement_is_not_reused(mining):
    mining.bundle(bundle_clause("6.2", "It shall stop. It shall wait."))
    mining.ground(mined("6.2", "It shall stop."), mined("6.2", "It shall wait."))
    text = mining.requirements.read_text()
    start, end = text.index('[[requirement]]\nid = "6.2/R2"'), text.index("[last_number]")
    mining.requirements.write_text(text[:start] + text[end:])

    mining.ground(mined("6.2", "It shall wait."))

    assert mining.ids() == ["6.2/R1", "6.2/R3"]


def test_a_different_reading_of_a_kept_requirement_is_reported_not_applied(mining, capsys):
    mining.bundle(bundle_clause("6.2", "It shall stop."))
    mining.ground(mined("6.2", "It shall stop."))

    mining.ground(
        mined("6.2", "It shall stop.", normative_level="SHOULD"),
        mined("6.2", "It shall stop.", "It halts."),
    )

    assert [(r["id"], r["normative_level"]) for r in mining.kept()] == [("6.2/R1", "SHALL"), ("6.2/R2", "SHALL")]
    printed = capsys.readouterr().out
    assert "6.2/R1: mined again with normative_level SHOULD, kept as SHALL" in printed
    assert "6.2/R2: same quote as 6.2/R1" in printed


def test_a_critic_note_puts_an_accepted_requirement_back_to_review_once(mining):
    mining.bundle(bundle_clause("6.2", "It shall not stop."))
    mining.ground(mined("6.2", "It shall not stop."))
    mining.edit('"needs_review"', '"accepted"')
    flagged = mined("6.2", "It shall not stop.", critic_notes=['Drops the "not".'])

    mining.ground(flagged)
    [requirement] = mining.kept()
    assert (requirement["status"], requirement["critic_notes"]) == ("needs_review", ['Drops the "not".'])
    assert requirement["source"] == "miner"

    mining.edit('"needs_review"', '"accepted"')
    mining.ground(flagged)
    assert mining.kept()[0]["status"] == "accepted"


def test_the_critic_flags_a_requirement_by_its_id_and_changes_nothing_else(mining):
    mining.bundle(bundle_clause("6.2", "It shall not stop."))
    mining.ground(mined("6.2", "It shall not stop."))
    mining.edit('"needs_review"', '"accepted"')
    [before] = mining.kept()

    mining.ground({"flag": "6.2/R1", "note": 'Drops the "not".'})

    assert mining.kept() == [
        before | {"status": "needs_review", "critic_notes": ['Drops the "not".']}
    ]


@pytest.mark.parametrize(
    ("flag", "named"),
    [
        ({"flag": "6.2/R9", "note": "Wrong."}, "no Requirement 6.2/R9"),
        ({"flag": "6.2/R1", "note": " "}, "note"),
        ({"flag": "6.2/R1", "note": "Wrong.", "normative_level": "MAY"}, "normative_level"),
    ],
)
def test_a_flag_that_does_not_fit_is_returned(mining, capsys, flag, named):
    mining.bundle(bundle_clause("6.2", "It shall stop."))
    mining.ground(mined("6.2", "It shall stop."))
    before = mining.kept()

    mining.ground(flag)

    printed = capsys.readouterr().out
    assert "Returned: item 1" in printed and named in printed
    assert mining.kept() == before


# -- Held-back Clauses ------------------------------------------------------------------


@pytest.mark.parametrize("clause_id", ["6.2", " 6.2 "])
def test_a_batch_that_mines_a_held_back_clause_is_refused_whole(mining, capsys, clause_id):
    mining.bundle(bundle_clause("6.2", "It shall stop."), bundle_clause("6.3", "It shall go."))
    mining.hold_back("6.2")

    batch = mined("6.3", "It shall go."), mined(clause_id, "It shall stop.")
    assert mining.ground(*batch, retry=True) == 2

    assert "held back from Mining: 6.2" in capsys.readouterr().err
    assert not mining.requirements.exists() and mining.log() == []


def test_without_the_list_of_held_back_clauses_nothing_is_mined(mining, capsys):
    mining.bundle(bundle_clause("6.2", "It shall stop."))
    mining.held_back.unlink()
    assert mining.ground(mined("6.2", "It shall stop.")) == 2
    assert "held-back.toml" in capsys.readouterr().err
    assert not mining.requirements.exists()


def test_batches_grounded_at_the_same_time_are_all_kept(mining):
    ids = [f"6.{n}" for n in range(1, 9)]
    mining.bundle(*(bundle_clause(i, "It shall stop.") for i in ids))
    runs = []
    for clause_id in ids:
        batch = mining.root / f"{clause_id}.json"
        batch.write_text(json.dumps([mined(clause_id, "It shall stop.")]))
        runs.append(subprocess.Popen([sys.executable, "-m", "canary.mining.ground_cli", *mining.arguments(batch)]))
    assert [run.wait() for run in runs] == [0] * 8
    assert [r["clause_id"] for r in mining.kept()] == ids


def test_kept_requirements_are_grounded_again_after_a_new_conversion(mining, capsys):
    mining.bundle(bundle_clause("6.2", block("It shall stop.", page=3), "It shall wait."))
    mining.ground(mined("6.2", "It shall stop."), mined("6.2", "It shall wait."))
    mining.bundle(bundle_clause("6.2", block("It shall stop.", page=5), "It shall not wait."))

    mining.ground()

    assert [(r["id"], r["page"]) for r in mining.kept()] == [("6.2/R1", 5), ("6.2/R2", 1)]
    printed = capsys.readouterr().out
    assert "6.2/R2: no longer grounded: the quote does not occur" in printed
    assert "6.2/R1" not in printed


# -- The files --------------------------------------------------------------------------


def test_requirements_are_written_in_the_specifications_clause_order(mining):
    ids = ["Annex A", "A.2", "10.1", "6.10", "6", "6.9", "B.1", "A.10"]
    mining.bundle(*(bundle_clause(i, "It shall stop.") for i in ids))
    mining.ground(*(mined(i, "It shall stop.") for i in ids))
    assert [r["clause_id"] for r in mining.kept()] == [
        "6", "6.9", "6.10", "10.1", "Annex A", "A.2", "A.10", "B.1"
    ]  # fmt: skip


def test_any_text_survives_the_file(mining):
    text = 'A "q" \\ back\ttab\nline \x7f − t<sub>q</sub> é'
    mining.bundle(bundle_clause("6.2", "It shall stop."))
    mining.ground(mined("6.2", "It shall stop.", text, critic_notes=[text]))
    [requirement] = mining.kept()
    assert requirement["requirement_text"] == text and requirement["critic_notes"] == [text]


@pytest.mark.parametrize(
    ("old", "new", "named"),
    [
        ('status = "needs_review"', 'status = "rejected"', "needs a reason"),
        ('id = "6.2/R1"', 'id = "6.3/R1"', "6.3/R1"),
        ("id = ", "id ", "requirements.toml"),
    ],
)
def test_a_broken_edit_of_the_file_is_refused_and_left_alone(mining, capsys, old, new, named):
    mining.bundle(bundle_clause("6.2", "It shall stop."))
    mining.ground(mined("6.2", "It shall stop."))
    mining.edit(old, new)
    before = mining.requirements.read_bytes()

    assert mining.ground(mined("6.2", "It shall stop.", "Other.")) == 2

    assert named in capsys.readouterr().err
    assert mining.requirements.read_bytes() == before


def test_the_same_id_twice_is_refused(mining, capsys):
    mining.bundle(bundle_clause("6.2", "It shall stop and wait."))
    quote = "It shall stop and wait."
    mining.ground(mined("6.2", quote, "Stops."), mined("6.2", quote, "Waits."))
    mining.edit('"6.2/R2"', '"6.2/R1"')
    assert mining.ground() == 2
    assert "6.2/R1 is used twice" in capsys.readouterr().err


def test_metrics_hold_counts_only(mining):
    mining.bundle(bundle_clause("6.2", "It stops. It may wait."))
    mining.ground(
        mined("6.2", "It stops.", form="declarative"),
        mined("6.2", "It may wait.", normative_level="MAY"),
        mined("6.2", "It goes."),
        {"clause_id": "6.2"},
        retry=True,
    )
    assert json.loads(mining.metrics.read_text()) == {
        "requirements": 2,
        "by_level": {"SHALL": 1, "SHOULD": 0, "MAY": 1},
        "by_form": {"modal": 1, "declarative": 1},
        "by_status": {"needs_review": 2, "accepted": 0, "rejected": 0},
        "critic": {"flagged": 0, "added": 0},
        "rejected_log": {"not grounded": 1, "invalid": 1},
    }


def test_metrics_count_what_the_critic_flagged_and_added(mining):
    mining.bundle(bundle_clause("6.2", "It shall stop. It shall wait. It shall go."))
    mining.ground(mined("6.2", "It shall stop."), mined("6.2", "It shall wait."))
    mining.ground(
        {"flag": "6.2/R1", "note": "Softened."},
        {"flag": "6.2/R1", "note": "Misread."},
        mined("6.2", "It shall go.", source="critic", critic_notes=["Missed."]),
    )
    assert json.loads(mining.metrics.read_text())["critic"] == {"flagged": 1, "added": 1}


def test_without_bundles_or_a_readable_batch_nothing_is_written(mining, capsys):
    assert mining.ground() == 2
    assert "canary-bundle" in capsys.readouterr().err

    mining.bundle(bundle_clause("6.2", "It shall stop."))
    (mining.root / "batch.json").write_text('{"clause_id": "6.2"}')
    assert main([str(mining.root / "batch.json"), "--bundles", str(mining.root / "bundles")]) == 2
    assert "JSON list" in capsys.readouterr().err
    assert not mining.requirements.exists()


def test_a_batch_with_broken_characters_is_refused_and_blocks_no_later_run(mining):
    mining.bundle(bundle_clause("6.2", "It shall stop."))
    assert mining.ground(mined("6.2", "It shall \ud835."), retry=True) == 2
    assert mining.log() == []
    assert mining.ground(mined("6.2", "It shall stop."), retry=True) == 0
