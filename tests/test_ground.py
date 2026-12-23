"""``bvp-ground``: derived Requirements in, ``requirements.toml`` and findings out, on synthetic
Chunks of a Specification about doors."""

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from bvp.conversion.specification_profile import record_specification_profile
from bvp.mining.bundles import BundleBlock, BundleClause, BundleFigure, ClauseBundle
from bvp.mining.chunks_cli import main as write_chunks
from bvp.mining.ground_cli import main
from bvp.mining.render import write_bundles
from specification_profiles import ISO, WISHBONE


def block(markdown: str, page: int = 1, kind: str = "text", informative: bool = False) -> BundleBlock:
    return BundleBlock(kind=kind, markdown=markdown, page=page, informative=informative)  # type: ignore[arg-type]


def clause(clause_id: str, *blocks: BundleBlock | str, figures: tuple[str, ...] = ()) -> BundleClause:
    return BundleClause(
        clause_id=clause_id, title="Doors", page_start=1, page_end=9, subclauses=[],
        blocks=[block(b) if isinstance(b, str) else b for b in blocks],
        figures=[
            BundleFigure(number=n, caption=f"Figure {n} — {title}", page=3, crop_path=f"{n}.png")
            for n, title in enumerate(figures, start=1)
        ],
    )  # fmt: skip


def requirement(*cites: str, **fields) -> dict:
    return {
        "name": "Door closes", "rule": "The door closes in time.", "strength": "SHALL",
        "monitor": ["door position", "elapsed time"], "white_box_signals": [], "trigger": "A request arrives.",
        "passes": "The door is closed.", "parameters": ["floor (all)"], "from": list(cites), **fields,
    }  # fmt: skip


def permission(*cites: str, **fields) -> dict:
    return {
        "permission": "The lamp may stay lit.", "applies_to": "the lamp", "requirements": [],
        "from": list(cites), **fields,
    }  # fmt: skip


class Deriving:
    def __init__(self, root: Path):
        self.root = root
        self.requirements = root / "requirements.toml"
        self.metrics = root / "metrics.json"
        self.held_back: list[str] = []
        self.profile = ISO

    def chunks(
        self, *clauses: BundleClause, context: tuple[BundleClause, ...] = (), characters: int = 9999
    ) -> None:
        bundles = [ClauseBundle(clause=c, clauses=list(context)) for c in clauses]
        write_bundles(dict(enumerate(bundles)), self.root / "bundles")
        record_specification_profile(self.profile, self.root)
        (self.root / "held-back.toml").write_text(f"clauses = {json.dumps(self.held_back)}\n")
        code = write_chunks(
            [
                "--bundles", str(self.root / "bundles"), "--conversion", str(self.root),
                "--held-back", str(self.root / "held-back.toml"), "--out", str(self.root / "chunks"),
                "--characters", str(characters),
            ]
        )  # fmt: skip
        assert code == 0

    def ground(self, *requirements: object, of: str = "all", check: bool = False, freeze: bool = False, **lists) -> int:
        path = self.root / "answer.json"
        path.write_text(json.dumps({"requirements": requirements, **lists}))
        return main([*self.arguments(path, of), *(["--check"] if check else []), *(["--freeze"] if freeze else [])])

    def arguments(self, answer: Path, of: str = "all") -> list[str]:
        return [
            str(answer), "--of", of,
            "--chunks", str(self.root / "chunks"), "--conversion", str(self.root),
            "--requirements", str(self.requirements), "--metrics", str(self.metrics),
            "--findings", str(self.root / "findings.json"),
        ]  # fmt: skip

    def file(self) -> dict:
        return tomllib.loads(self.requirements.read_text())

    def kept(self) -> list[dict]:
        return self.file().get("requirement", [])

    def ids(self) -> list[str]:
        return [r["id"] for r in self.kept()]

    def findings(self, *kinds: str) -> list[tuple[str, str, str]]:
        found = json.loads((self.root / "findings.json").read_text())
        return [(f["kind"], f["about"], f["message"]) for f in found if not kinds or f["kind"] in kinds]

    def edit(self, old: str, new: str) -> None:
        text = self.requirements.read_text()
        assert text.count(old) == 1
        self.requirements.write_text(text.replace(old, new))


@pytest.fixture
def deriving(tmp_path) -> Deriving:
    return Deriving(tmp_path)


# -- What can be cited ------------------------------------------------------------------


def test_a_requirement_is_kept_with_the_clause_and_pages_of_what_it_cites(deriving):
    deriving.chunks(
        clause("6.1", "Doors are fitted."),
        clause("6.2", block("The door shall close.", 4), block("It shall lock.", 5), figures=("Lock",)),
        context=(clause("4.7", "Faults."),),
    )
    assert deriving.ground(requirement("6.1-1", "6.2-1", "6.2-2", "Figure 1", "Clause 4.7")) == 0

    [kept] = deriving.kept()
    assert kept["id"] == "R1" and "clause" not in kept
    assert kept["pages"] == [1, 3, 4, 5]
    assert kept["from"] == ["6.1-1", "6.2-1", "6.2-2", "Figure 1", "Clause 4.7"]
    assert (kept["status"], kept["rejection_reason"]) == ("needs_review", "")


def test_a_clause_is_not_cited_beside_its_own_sentences(deriving):
    deriving.chunks(
        clause("6.1", "The door shall close."), clause("4.7", "Faults shall be flagged."),
        context=(clause("4.7", "Faults shall be flagged."),), characters=30,
    )  # fmt: skip
    deriving.ground(requirement("6.1-1", "4.7-1", "Clause 4.7"), requirement("6.1-1", "Clause 4.7"))

    assert [r["from"] for r in deriving.kept()] == [["6.1-1", "4.7-1"], ["6.1-1", "Clause 4.7"]]


@pytest.mark.parametrize(
    ("written", "kept"),
    [("R1 Door closes", "Door closes"), ("R2 Door closes", "R2 Door closes"), ("R1", "R1")],
)
def test_the_id_a_model_writes_into_a_name_is_taken_out(deriving, written, kept):
    deriving.chunks(clause("6.1", "The door shall close."))
    deriving.ground(requirement("6.1-1", name=written))

    assert deriving.kept()[0]["name"] == kept


@pytest.mark.parametrize(
    ("cited", "reason"),
    [
        ("6.2-9", "no such sentence"),
        ("6.2-N1", "Informative"),
        ("6.2-N1 informative", "Informative"),
        ("Clause 6.4", "held back"),
        ("Table 8", "no such"),
    ],
)
def test_what_cannot_be_cited_is_taken_off_and_the_rest_is_kept(deriving, cited, reason):
    deriving.held_back = ["6.4"]
    note = block("NOTE Doors creak.", informative=True)
    deriving.chunks(
        clause("6.2", "The door shall close.", note), clause("6.4", "Secret."), clause("6.5", "Hinges."),
        context=(clause("6.4", "Secret."),),
    )  # fmt: skip
    deriving.ground(requirement("6.2-1", cited, "6.2-1"))

    assert deriving.kept()[0]["from"] == ["6.2-1"]
    [(_, about, message)] = deriving.findings("citation")
    assert about == "R1" and cited in message and reason in message


def test_a_requirement_needs_something_that_binds(deriving):
    deriving.chunks(
        clause("6.2", "The door shall close.", figures=("Example of a door", "Door")),
        context=(clause("4.7", "Faults."),),
    )
    deriving.ground(
        requirement("6.2-8"),
        requirement("Clause 4.7"),
        requirement("Figure 1"),
        requirement("Figure 1", "6.2-1"),
        requirement("Figure 2"),
    )
    assert [r["from"] for r in deriving.kept()] == [["Figure 1", "6.2-1"], ["Figure 2"]]
    refused = {about: message for _, about, message in deriving.findings("refused")}
    assert list(refused) == ["R1", "R2", "R3"]
    assert "nothing that binds" in refused["R1"] and "nothing that binds" in refused["R2"]
    assert "example alone" in refused["R3"]


def test_an_invalid_requirement_is_refused_and_the_others_are_kept(deriving):
    deriving.chunks(clause("6.2", "The door shall close. It shall lock."))
    deriving.ground(
        requirement("6.2-1", trigger=" "),
        requirement("6.2-1", strength="MUST"),
        {"name": "Half"},
        requirement("6.2-2", id="R9"),
        requirement("6.2-2", id="R9"),
    )
    assert deriving.ids() == ["R1"]
    refused = deriving.findings("refused")
    assert [about for _, about, _ in refused] == ["R1", "R2", "R3", "R9"]
    for (_, _, message), named in zip(refused, ["trigger", "strength", "rule", "used twice"], strict=True):
        assert named in message


# -- Findings ---------------------------------------------------------------------------


def test_a_sentence_nobody_cites_is_reported_if_it_binds_or_has_no_reason(deriving):
    deriving.chunks(
        clause("6.2", "The door shall close. It shall lock. Doors are old. Doors are red. It may creak.")
    )
    deriving.ground(
        requirement("6.2-1"),
        permissions=[permission("6.2-5")],
        uncited=[
            {"sentence": "6.2-2", "why": "for the user"},
            {"sentence": "6.2-3", "why": "history"},
            {"sentence": "6.2-1", "why": "cited after all"},
        ],
    )
    [(_, binds, why)] = deriving.findings("binding")
    assert binds == "6.2-2" and "for the user" in why
    assert [about for _, about, _ in deriving.findings("unexplained")] == ["6.2-4"]
    assert [u["sentence"] for u in deriving.file()["uncited"]] == ["6.2-2", "6.2-3"]


@pytest.mark.parametrize(
    ("strength", "cites", "reported"),
    [
        ("SHALL", ["6.2-1"], False),
        ("SHALL", ["6.2-1", "6.2-2"], False),  # a permission can be the condition of a rule
        ("MAY", ["6.2-2"], False),
        ("MAY", ["6.2-1", "6.2-2"], True),
        ("SHALL", ["6.2-2"], True),
        ("SHALL", ["6.2-3"], False),  # a plain statement binds in ISO
        ("SHOULD", ["6.2-3"], True),
        ("MAY", ["Figure 1"], False),  # a Figure tells no level
    ],
)
def test_a_strength_its_sentences_do_not_give_is_reported(deriving, strength, cites, reported):
    deriving.chunks(
        clause("6.2", "It shall close. It may creak. The door is red.", figures=("Door",))
    )
    deriving.ground(requirement(*cites, strength=strength))
    assert bool(deriving.findings("strength")) == reported


def test_where_labels_bind_the_label_gives_the_text_below_it_its_level(deriving):
    deriving.profile = WISHBONE
    deriving.chunks(
        clause(
            "3.1", "Doors are nice.", "RULE 3.05", "The door MUST close.",
            block("OBSERVATION 3.10", informative=True), block("Doors creak.", informative=True),
            "PERMISSION 3.15", "The door MAY creak.",
        )
    )  # fmt: skip
    deriving.ground(requirement("3.1-3", strength="MAY"), requirement("3.1-5", strength="MAY"))
    [(_, about, message)] = deriving.findings("strength")
    assert about == "R1" and "SHALL" in message
    assert [about for _, about, _ in deriving.findings("binding")] == ["3.1-2", "3.1-4"]
    assert [about for _, about, _ in deriving.findings("unexplained")] == ["3.1-1"]


def test_a_value_no_requirement_holds_is_reported(deriving):
    deriving.chunks(
        clause("6.2", "It shall close in 13,5 s or 8 s, after five beeps, see 6.2, Table 4 and ISO 26262-2.")
    )
    deriving.ground(
        requirement("6.2-1", rule="It closes in 13,5 s."),
        requirement("6.2-1", name="Beeps", parameters=["beeps (5)"]),
    )
    values = deriving.findings("value")
    assert {about for _, about, _ in values} == {"R1", "R2"}
    assert all("6.2-1 has 8, which" in message for _, _, message in values)


@pytest.mark.parametrize(
    ("printed", "said", "reported"),
    [
        ("each 10th beep", "each 12th beep", True),
        ("each 10th beep", "every 10 beeps", False),
        ("each fourth beep", "each 4th beep", False),
        ("each fourth beep", "each fifth beep", True),
        ("a 13-bit code", "a code of 13 bits", False),
        ("the lamp AH2 (bit 7)", "the lamp, bit(7)", False),
        ("a lamp (see 6.2 d), Exception 3)", "a lamp", False),
        ("a vector (0,0, ,1) per ISO 11898-2:2016", "vector with 0 and 1", False),
    ],
)
def test_a_value_is_found_however_it_is_written(deriving, printed, said, reported):
    deriving.chunks(clause("6.2", f"It shall have {printed}."))
    deriving.ground(requirement("6.2-1", rule=said))
    assert bool(deriving.findings("value")) == reported


def test_binding_label_numbers_are_not_flagged_as_missing_values(deriving):
    deriving.profile = WISHBONE
    deriving.chunks(clause("3.1", "RULE 3.05", "The door MUST close."))
    deriving.ground(requirement("3.1-1", "3.1-2", rule="The door closes."))
    assert deriving.findings("value") == []


def test_uncited_list_lead_in_is_not_flagged_when_all_items_have_reasons(deriving):
    deriving.chunks(
        clause(
            "6.2",
            "The door shall provide:",
            "- latching;",
            "- locking.",
            "The door shall close.",
        )
    )
    deriving.ground(
        requirement("6.2-4"),
        uncited=[
            {"sentence": "6.2-1", "why": "lead-in to overview list"},
            {"sentence": "6.2-2", "why": "specified in 6.3"},
            {"sentence": "6.2-3", "why": "specified in 6.4"},
        ],
    )
    assert deriving.findings("binding", "unexplained") == []


def test_uncited_list_lead_in_is_still_flagged_when_any_item_is_cited_or_unexplained(deriving):
    deriving.chunks(
        clause(
            "6.2",
            "The door shall provide:",
            "- latching;",
            "- locking.",
        )
    )
    # One item cited, lead-in uncited -> lead-in still flagged
    deriving.ground(
        requirement("6.2-2"),
        uncited=[
            {"sentence": "6.2-1", "why": "lead-in"},
            {"sentence": "6.2-3", "why": "specified elsewhere"},
        ],
    )
    assert [about for _, about, _ in deriving.findings("binding")] == ["6.2-1"]

    # One item lacks a reason -> lead-in still flagged
    deriving.ground(
        uncited=[
            {"sentence": "6.2-1", "why": "lead-in"},
            {"sentence": "6.2-2", "why": "specified elsewhere"},
        ],
    )
    assert [about for _, about, _ in deriving.findings("binding")] == ["6.2-1"]
    assert [about for _, about, _ in deriving.findings("unexplained")] == ["6.2-3"]


# -- Permissions and questions ----------------------------------------------------------


def test_a_permission_names_the_requirements_whose_checkers_must_allow_it(deriving):
    deriving.chunks(clause("6.2", "The door shall close. It may creak."))
    deriving.ground(
        requirement("6.2-1", id="M4"),
        permissions=[
            permission("6.2-2", requirements=["M4"]),
            permission("6.2-2", requirements=["M5"]),
            permission("6.2-7"),
        ],
    )
    [kept] = deriving.file()["permission"]
    assert kept["requirements"] == ["R1"] and kept["from"] == ["6.2-2"]
    refused = {about: message for _, about, message in deriving.findings("refused")}
    assert "M5, which is not kept" in refused["permission 2"]
    assert "nothing in these Chunks" in refused["permission 3"]


def test_open_questions_are_kept_and_may_cite_an_informative_passage(deriving):
    deriving.chunks(clause("6.2", "It shall close.", block("NOTE Slowly.", informative=True)))
    deriving.ground(requirement("6.2-1"), questions=[{"question": "How slowly?", "from": ["6.2-N1"]}])
    assert deriving.file()["question"] == [{"question": "How slowly?", "context": "", "from": ["6.2-N1"], "answer": "", "accepted": False}]


# -- Deriving again ---------------------------------------------------------------------

TWO = (
    requirement("6.2-1", name="Closing", rule="The door is closed within 5 s."),
    requirement("6.2-1", "6.2-2", name="Lamp", rule="The lamp is lit while the door is open."),
)


def test_derived_again_a_requirement_keeps_its_id_whatever_the_order(deriving, capsys):
    deriving.chunks(clause("6.2", "The door shall close in 5 s. The lamp shall be lit."))
    deriving.ground(*TWO)
    assert [(r["id"], r["name"]) for r in deriving.kept()] == [("R1", "Closing"), ("R2", "Lamp")]

    # Cited the other way round, and both reworded: the wording tells them apart.
    closing = requirement("6.2-1", "6.2-2", name="Closing in time", rule="The door is closed within 5 s.")
    lamp = requirement("6.2-1", name="Lamp signal", rule="The lamp is lit while the door is open.")
    deriving.ground(lamp, closing)
    assert [(r["id"], r["name"]) for r in deriving.kept()] == [
        ("R1", "Closing in time"), ("R2", "Lamp signal")
    ]  # fmt: skip


LOCK = requirement("6.2-3", name="Lock", rule="The bolt is out.")


def test_the_place_is_the_clause_most_sentences_stand_in_or_that_of_the_figure(deriving):
    deriving.chunks(
        clause("6.1", "Doors shall be."),
        clause("6.2", "It shall close. It shall lock.", figures=("Door",)),
        clause("6.3", "It shall open."),
    )
    deriving.ground(
        requirement("6.3-1", name="Opens"),
        requirement("Figure 1", name="Drawn"),
        requirement("6.1-1", "6.2-2", "6.2-1", name="Closes"),
        requirement("6.1-1", name="Is"),
    )
    assert [r["name"] for r in deriving.kept()] == ["Is", "Closes", "Drawn", "Opens"]


def test_once_frozen_an_id_is_neither_changed_nor_reused(deriving, capsys):
    deriving.chunks(clause("6.2", "The door shall close in 5 s. The lamp shall be lit. It shall lock."))
    deriving.ground(*TWO, freeze=True)
    deriving.ground(TWO[0], LOCK)
    assert deriving.ids() == ["R1", "R3"]
    assert "R2: not derived any more, removed" in capsys.readouterr().out


def test_until_frozen_the_ids_follow_the_printed_order(deriving):
    deriving.chunks(clause("6.2", "The door shall close in 5 s. The lamp shall be lit. It shall lock. It may creak."))
    may = permission("6.2-4", requirements=["R1"])
    deriving.ground(LOCK, permissions=[may])
    deriving.edit('"needs_review"', '"accepted"')

    deriving.ground(LOCK, TWO[0], permissions=[may])
    assert [(r["id"], r["name"], r["status"]) for r in deriving.kept()] == [
        ("R1", "Closing", "needs_review"), ("R2", "Lock", "accepted")
    ]  # fmt: skip
    assert deriving.file()["permission"][0]["requirements"] == ["R2"]


def test_a_review_holds_while_the_text_is_the_same_and_outlives_the_requirement(deriving, capsys):
    deriving.chunks(clause("6.2", "The door shall close in 5 s. The lamp shall be lit."))
    deriving.ground(*TWO)
    text = deriving.requirements.read_text().replace('"needs_review"', '"accepted"')
    deriving.requirements.write_text(text)

    deriving.ground(*TWO)
    assert [r["status"] for r in deriving.kept()] == ["accepted", "accepted"]

    deriving.ground(TWO[0] | {"rule": "It closes in 5 s, always."})
    assert [(r["id"], r["status"]) for r in deriving.kept()] == [
        ("R1", "needs_review"), ("R2", "accepted")
    ]  # fmt: skip
    printed = capsys.readouterr().out
    assert "R1: its text changed" in printed and "R2: not derived any more, kept" in printed


def test_only_what_comes_from_the_same_chunks_is_replaced(deriving):
    deriving.chunks(
        clause("6", "Doors shall be."), clause("7", "Lamps shall be. Lamps may blink."), characters=1
    )
    deriving.ground(requirement("6-1"), of="1", questions=[{"question": "Why?", "from": ["6-1"]}])
    deriving.ground(
        requirement("7-1"), of="2",
        permissions=[permission("7-2", requirements=["R1"])],
        questions=[{"question": "When?", "from": ["7-1"]}],
    )  # fmt: skip
    deriving.ground(requirement("6-1", name="Other"), of="1")
    file = deriving.file()
    assert [(r["id"], r["name"]) for r in file["requirement"]] == [("R1", "Other"), ("R2", "Door closes")]
    assert [q["question"] for q in file["question"]] == ["When?"]
    assert file["permission"][0]["requirements"] == ["R2"]


def test_a_requirement_belongs_to_the_chunks_it_cites(deriving):
    deriving.chunks(clause("6", "Doors shall be."), clause("7", "Lamps shall be."), characters=1)
    deriving.ground(requirement("7-1"), of="1")
    assert deriving.ids() == [] and deriving.findings("citation", "refused")


def test_checking_keeps_nothing(deriving, capsys):
    deriving.chunks(clause("6.2", "The door shall close. It shall lock."))
    assert deriving.ground(requirement("6.2-1"), check=True) == 0
    assert not deriving.requirements.exists() and not deriving.metrics.exists()
    assert [about for _, about, _ in deriving.findings("binding")] == ["6.2-2"]
    assert "1 Requirements grounded, 1 of them black box" in capsys.readouterr().out


# -- The files --------------------------------------------------------------------------


def test_requirements_are_numbered_in_printed_order(deriving):
    ids = ["Annex A", "A.2", "10.1", "6.10", "6", "6.9", "B.1", "A.10"]
    deriving.chunks(*(clause(i, "It shall stop.") for i in ids))
    deriving.ground(*(requirement(f"{i}-1") for i in ids))
    printed = ["6", "6.9", "6.10", "10.1", "Annex A", "A.2", "A.10", "B.1"]
    assert [r["from"] for r in deriving.kept()] == [[f"{i}-1"] for i in printed]
    assert deriving.ids() == [f"R{n}" for n in range(1, 9)]


def test_any_text_survives_the_file(deriving):
    text = 'A "q" \\ \\n back\ttab\n"""three"""\n\nline \x7f − t<sub>q</sub> é\\'
    deriving.chunks(clause("6.2", "It shall stop."))
    deriving.ground(requirement("6.2-1", rule=text, white_box_signals=[text]))
    [kept] = deriving.kept()
    assert kept["rule"] == text and kept["white_box_signals"] == [text]
    assert '\n"""' not in deriving.requirements.read_text()  # no line is added at the end


def test_a_requirement_records_the_fingerprints_of_what_it_cites(deriving):
    deriving.chunks(
        clause("6.2", "The door shall close.", figures=("Door",)),
        clause("4.7", "Faults."),
    )
    deriving.ground(requirement("6.2-1", "Figure 1", "Clause 4.7"))

    [kept] = deriving.kept()
    chunks = [json.loads(p.read_text()) for p in sorted((deriving.root / "chunks").glob("*.json"))]
    evidence = {e["id"]: e["fingerprint"] for chunk in chunks for e in chunk["evidence"]}
    clause_labels = {
        c["clause_id"]: c["source_fingerprint"]
        for chunk in chunks
        for c in chunk["clauses"] + chunk["context"]
    }
    assert kept["source_fingerprints"]["6.2-1"] == evidence["6.2-1"]
    assert kept["source_fingerprints"]["Figure 1"] == evidence["Figure 1"]
    assert kept["source_fingerprints"]["Clause 4.7"] == clause_labels["4.7"]
    assert kept["stale_sources"] == []


def test_a_changed_source_reopens_an_accepted_requirement_and_names_the_chunk(deriving, capsys):
    from bvp.mining.requirements import read_requirements, write_requirements

    deriving.chunks(clause("6.2", "The door shall close."), clause("7.1", "The lamp shall light."), characters=1)
    deriving.ground(requirement("6.2-1"), requirement("7.1-1", name="Lamp", rule="The lamp lights."))
    file = read_requirements(deriving.requirements)
    for item in file.requirement:
        item.status = "accepted"
    write_requirements(deriving.requirements, file)

    deriving.chunks(
        clause("6.2", "The door shall close within 5 s."), clause("7.1", "The lamp shall light."), characters=1
    )
    deriving.ground(requirement("7.1-1", name="Lamp", rule="The lamp lights."), of="2")

    first, second = read_requirements(deriving.requirements).requirement
    assert (first.status, first.stale_sources) == ("needs_review", ["6.2-1"])
    assert (second.status, second.stale_sources) == ("accepted", [])
    printed = capsys.readouterr().out
    assert "source changed (6.2-1)" in printed
    assert "Affected Chunks: 001" in printed


def test_a_deleted_cited_source_stays_marked_and_names_the_old_clause_chunk(deriving, capsys):
    from bvp.mining.requirements import read_requirements, write_requirements

    deriving.chunks(clause("6.2", "It shall close. It shall lock."))
    deriving.ground(requirement("6.2-2", name="Lock", rule="It locks."))
    file = read_requirements(deriving.requirements)
    file.requirement[0].status = "accepted"
    write_requirements(deriving.requirements, file)

    deriving.chunks(clause("6.2", "It shall close."))
    deriving.ground(requirement("6.2-1", name="Close", rule="It closes."))

    old = next(r for r in deriving.kept() if r["from"] == ["6.2-2"])
    assert (old["status"], old["stale_sources"]) == ("needs_review", ["6.2-2"])
    assert old["source_fingerprints"] == {"6.2-2": ""}
    printed = capsys.readouterr().out
    assert "source changed (6.2-2)" in printed
    assert "Affected Chunks: 001" in printed


def test_a_legacy_rejected_requirement_is_not_marked_stale():
    from bvp.mining.requirements import Requirement, RequirementsFile
    from bvp.mining.sources import sync_sources

    req = Requirement(
        id="R1", name="Closing", rule="The door closes in 5 s.", strength="SHALL",
        monitor=["door position"], white_box_signals=[], trigger="A request arrives.",
        coverage=[], cites=["6.2-1"], pages=[1], status="rejected", rejection_reason="Duplicate",
    )  # fmt: skip
    file = RequirementsFile(last_number=1, requirement=[req])

    assert sync_sources(file, {}) == {}
    assert file.requirement[0].stale_sources == []
    assert file.requirement[0].source_fingerprints == {"6.2-1": ""}


@pytest.mark.parametrize(
    ("old", "new", "named"),
    [
        ('status = "needs_review"', 'status = "rejected"', "needs a reason"),
        ('id = "R1"', 'id = "6.2-1"', "no Requirement ID"),
        ('id = "R2"', 'id = "R1"', "R1 is used twice"),
        ('requirements = ["R1"]', 'requirements = ["R5"]', "unknown Requirement R5"),
        ("frozen = false", "frozen = no", "requirements.toml"),
    ],
)
def test_a_broken_edit_of_the_file_is_refused_and_left_alone(deriving, capsys, old, new, named):
    deriving.chunks(clause("6.2", "It shall stop. It shall go. It may wait."))
    both = (requirement("6.2-1"), requirement("6.2-2", name="Goes", passes="It is gone."))
    deriving.ground(*both, permissions=[permission("6.2-3", requirements=["R1"])])
    if old.startswith("status"):
        deriving.requirements.write_text(deriving.requirements.read_text().replace(old, new, 1))
    else:
        deriving.edit(old, new)
    before = deriving.requirements.read_bytes()

    assert deriving.ground(*both) == 2

    assert named in capsys.readouterr().err
    assert deriving.requirements.read_bytes() == before


def test_metrics_hold_counts_only(deriving):
    deriving.chunks(clause("6.2", "It shall stop. It may wait. It should rest. It shall go."))
    deriving.ground(
        requirement("6.2-1"),
        requirement("6.2-3", strength="SHOULD", white_box_signals=["counter"]),
        permissions=[permission("6.2-2")],
        questions=[{"question": "When?", "from": ["6.2-1"]}],
    )
    assert json.loads(deriving.metrics.read_text()) == {
        "requirements": 2,
        "black_box": 1,
        "by_level": {"SHALL": 1, "SHOULD": 1, "MAY": 0},
        "by_status": {"needs_review": 2, "accepted": 0, "needs_revision": 0, "rejected": 0},
        "permissions": 1,
        "open_questions": 1,
        "binding_sentences": {"all": 4, "cited": 3},
    }


def test_without_chunks_or_a_readable_answer_nothing_is_written(deriving, capsys):
    assert deriving.ground() == 2
    assert "bvp-chunks" in capsys.readouterr().err

    deriving.chunks(clause("6.2", "It shall stop."))
    assert deriving.ground(of="7") == 2
    assert "no Chunk 7" in capsys.readouterr().err
    answer = deriving.root / "answer.json"
    for broken in ("[]", "{", '{"requirements": {}}', '{"requirements": [], "x": "\\ud800"}'):
        answer.write_text(broken)
        assert main(deriving.arguments(answer)) == 2
        assert "Nothing written" in capsys.readouterr().err
    assert not deriving.requirements.exists()


def test_runs_at_the_same_time_lose_nothing(deriving):
    numbers = range(1, 7)
    deriving.chunks(*(clause(str(n), "It shall stop.") for n in numbers), characters=1)
    runs = []
    for n in numbers:
        answer = deriving.root / f"{n}.json"
        answer.write_text(json.dumps({"requirements": [requirement(f"{n}-1")]}))
        arguments = deriving.arguments(answer, str(n))
        runs.append(subprocess.Popen([sys.executable, "-m", "bvp.mining.ground_cli", *arguments]))
    assert [run.wait() for run in runs] == [0] * len(runs)
    assert deriving.ids() == [f"R{n}" for n in numbers]


def test_regrounding_preserves_human_answers_to_open_questions(deriving):
    deriving.chunks(clause("6.2", "The door shall close."))
    question = {"question": "How fast?", "context": "Clause 6.2 omits the limit.", "from": ["6.2-1"]}
    deriving.ground(requirement("6.2-1"), questions=[question])

    from bvp.mining.requirements import read_requirements, write_requirements

    req_file = read_requirements(deriving.requirements)
    assert req_file.question[0].context == "Clause 6.2 omits the limit."
    req_file.question[0] = req_file.question[0].model_copy(update={"answer": "Within 5 s.", "accepted": True})
    write_requirements(deriving.requirements, req_file)

    deriving.ground(requirement("6.2-1"), questions=[question])
    kept = read_requirements(deriving.requirements).question[0]
    assert kept.answer == "Within 5 s." and kept.accepted and kept.context == "Clause 6.2 omits the limit."


def test_freeze_flag_alone_freezes_existing_requirements_file(deriving):
    deriving.chunks(clause("6.2", "The door shall close."))
    deriving.ground(requirement("6.2-1"))
    assert deriving.file()["frozen"] is False

    assert main(["--freeze", "--requirements", str(deriving.requirements)]) == 0
    assert deriving.file()["frozen"] is True
