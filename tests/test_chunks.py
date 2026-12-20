"""``bvp-chunks``: which Clauses are read together, and what can be cited, on synthetic bundles."""

import json
from pathlib import Path

import pytest

from bvp.conversion.specification_profile import record_specification_profile
from bvp.mining.bundles import (
    BundleBlock, BundleClause, BundleFigure, BundleTable, ClauseBundle, Omission,
)  # fmt: skip
from bvp.mining.chunks import sentences
from bvp.mining.chunks_cli import main
from bvp.mining.render import write_bundles
from specification_profiles import ISO, WISHBONE

GRID = [["Field", "Size"], ["ID", "11"]]


def text(markdown: str, informative: bool = False) -> BundleBlock:
    return BundleBlock(kind="text", markdown=markdown, page=1, informative=informative)


def table(markdown: str) -> BundleBlock:
    return BundleBlock(kind="table", markdown=markdown, page=1, informative=False)


def figure(number: int) -> BundleFigure:
    return BundleFigure(
        number=number, caption=f"Figure {number} — Door", page=2, crop_path=f"../crops/{number}.png"
    )


def clause(clause_id: str, *blocks: BundleBlock | str, **fields) -> BundleClause:
    return BundleClause(
        clause_id=clause_id, title=fields.pop("title", "Doors"), page_start=1, page_end=1,
        figures=fields.pop("figures", []), subclauses=[],
        blocks=[text(b) if isinstance(b, str) else b for b in blocks], **fields,
    )  # fmt: skip


class Chunks:
    def __init__(self, root: Path):
        self.root = root
        self.out = root / "out" / "chunks"
        self.held_back: list[str] = []
        self.profile = ISO

    def run(self, *clauses: BundleClause | ClauseBundle, characters: int = 100) -> int:
        bundles = [c if isinstance(c, ClauseBundle) else ClauseBundle(clause=c) for c in clauses]
        write_bundles(dict(enumerate(bundles)), self.root / "bundles")
        record_specification_profile(self.profile, self.root)
        (self.root / "held-back.toml").write_text(f"clauses = {json.dumps(self.held_back)}\n")
        return self.main(characters)

    def main(self, characters: int = 100) -> int:
        return main(
            [
                "--bundles", str(self.root / "bundles"), "--conversion", str(self.root),
                "--held-back", str(self.root / "held-back.toml"), "--out", str(self.out),
                "--characters", str(characters),
            ]
        )  # fmt: skip

    def read(self) -> list[dict]:
        return [json.loads(path.read_text()) for path in sorted(self.out.glob("*.json"))]

    def cut(self) -> list[list[str]]:
        return [[c["clause_id"] for c in chunk["clauses"]] for chunk in self.read()]

    def markdown(self) -> str:
        return "".join(path.read_text() for path in sorted(self.out.glob("*.md")))


@pytest.fixture
def chunks(tmp_path) -> Chunks:
    return Chunks(tmp_path)


# -- cutting ---------------------------------------------------------------------------


def test_bare_list_enumerators_are_not_citable_evidence(chunks):
    chunks.run(clause("6.2", "1.", "The door shall close.", "2.", "It shall lock."))
    [chunk] = chunks.read()
    assert [e["text"] for e in chunk["evidence"]] == ["The door shall close.", "It shall lock."]
    assert [p["informative"] for p in chunk["clauses"][0]["passages"]] == [True, False, True, False]


def test_a_code_listing_is_one_citable_passage(chunks):
    chunks.run(
        clause(
            "6.4", "The door is driven as follows:", "RG = INIT; //start", "REPEAT",
            "NXT = BIT EXOR RG(3); RG(3:1) = RG(2:0); IF NXT THEN RG = RG EXOR P; ENDIF",
            "UNTIL (end of stream).", "Then the lamp shall light.", "- the bit is set;",
        ),
    )  # fmt: skip
    [chunk] = chunks.read()
    assert [e["text"] for e in chunk["evidence"]] == [
        "The door is driven as follows:",
        "RG = INIT; //start\nREPEAT\nNXT = BIT EXOR RG(3); RG(3:1) = RG(2:0); IF NXT THEN RG = RG EXOR P;"
        " ENDIF\nUNTIL (end of stream).",
        "Then the lamp shall light.",
        "- the bit is set;",
    ]


def test_a_section_that_fits_is_one_chunk_and_main_sections_stay_apart(chunks):
    chunks.run(clause("6", "x" * 10), clause("6.1", "x" * 80), clause("7", "x" * 5))
    assert chunks.cut() == [["6", "6.1"], ["7"]]


def test_a_section_that_is_too_long_is_cut_into_its_sub_sections_with_small_neighbours_together(chunks):
    chunks.run(
        clause("6", "x" * 10), clause("6.1", "x" * 40), clause("6.2", "x" * 40), clause("6.3", "x" * 40),
        clause("6.3.1", "x" * 40),
    )  # fmt: skip
    assert chunks.cut() == [["6", "6.1", "6.2"], ["6.3", "6.3.1"]]
    assert [path.stem[4:] for path in sorted(chunks.out.glob("*.md"))] == ["6-to-6.2", "6.3"]


def test_a_part_of_a_cut_sub_section_is_not_read_with_the_next_one(chunks):
    chunks.run(
        clause("6"), clause("6.1"), clause("6.1.1", "x" * 90), clause("6.1.2", "x" * 20), clause("6.2", "x" * 20),
        clause("6.3", "x" * 20),
    )  # fmt: skip
    assert chunks.cut() == [["6", "6.1", "6.1.1"], ["6.1.2"], ["6.2", "6.3"]]


def test_a_clause_longer_than_the_limit_is_a_chunk_of_its_own(chunks):
    chunks.run(clause("6"), clause("6.1", "x" * 300), clause("6.2", "x"))
    assert chunks.cut() == [["6", "6.1"], ["6.2"]]


def test_an_annex_holds_its_sections_and_a_clause_without_a_bundled_parent_stands_alone(chunks):
    chunks.run(clause("6.1.1", "x"), clause("Annex A", "x"), clause("A.1", "x"), clause("A.1.1", "x"))
    assert chunks.cut() == [["6.1.1"], ["Annex A", "A.1", "A.1.1"]]


# -- evidence --------------------------------------------------------------------------


def test_everything_that_can_bind_has_an_id_and_informative_text_is_numbered_apart(chunks):
    chunks.run(
        clause(
            "6.1", "It shall close. It shall stay shut.", text("NOTE It is a door.", informative=True),
            table("Table 4 - Fields\n\n| ID | 11 |"), table("| Open | 1 |"), "It shall lock.", figures=[figure(3)],
        ),
    )  # fmt: skip
    [chunk] = chunks.read()
    assert [(e["id"], e["kind"]) for e in chunk["evidence"]] == [
        ("6.1-1", "sentence"), ("6.1-2", "sentence"), ("Table 4", "table"), ("6.1-3", "table"),
        ("6.1-4", "sentence"), ("Figure 3", "figure"),
    ]  # fmt: skip
    assert "[6.1-2] It shall stay shut." in chunks.markdown()
    assert "[6.1-N1 informative] NOTE It is a door." in chunks.markdown()
    assert (chunks.out / chunk["figures"][0]["crop_path"]).resolve() == chunks.root / "crops/3.png"


def test_nothing_in_an_informative_annex_can_be_cited(chunks, capsys):
    chunks.run(clause("B.1", text("It closes.", informative=True), figures=[figure(9)], informative=True))
    assert chunks.read()[0]["evidence"] == []
    assert "nothing in it binds" in capsys.readouterr().out


def test_a_source_map_links_each_citable_source_to_its_chunks(chunks):
    other = BundleTable(
        key="Table 7", caption="Table 7 - Parts", clause_id="7.1", page=5, markdown="Table 7 - Parts\n\n| A |",
        grid=GRID,
    )  # fmt: skip
    chunks.run(
        ClauseBundle(clause=clause("6.1", "See Table 7 and Figure 3."), tables=[other], figures=[figure(3)]),
        clause("7.1", table("Table 7 - Parts\n\n| A |"), figures=[figure(3)]),
    )

    source_map = json.loads((chunks.root / "chunk-dependencies.json").read_text())

    assert source_map["sources"]["6.1-1"]["kind"] == "sentence"
    assert source_map["sources"]["6.1-1"]["chunks"] == ["001"]
    assert source_map["sources"]["Table 7"]["chunks"] == ["001", "002"]
    assert source_map["sources"]["Figure 3"]["chunks"] == ["001", "002"]
    assert source_map["sources"]["Clause 6.1"]["fingerprint"]
    assert source_map["clauses"]["7.1"] == ["002"]
    assert source_map["chunks"]["001"]["sources"] == ["6.1-1", "Table 7", "Figure 3", "Clause 6.1"]


def test_glossary_is_attached_only_as_context_and_not_as_evidence(chunks):
    body = clause("6.1", "The door shall close.", title="Rules")
    chunks.run(
        clause("3", "Introduction.", title="Terms and definitions"),
        clause("3.1", "A movable barrier.", title="door"),
        clause("4", table("| ACK | acknowledgement |"), title="Symbols and abbreviated terms"),
        body,
    )

    assert (chunks.out / "glossary.md").read_text().count("A movable barrier.") == 1
    body_chunk = None
    for path in sorted(chunks.out.glob("*.json")):
        chunk = json.loads(path.read_text())
        ids = [clause["clause_id"] for clause in chunk["clauses"]]
        markdown = path.with_suffix(".md").read_text()
        if "6.1" in ids:
            body_chunk = chunk
            assert "# Glossary (context only, never cite)" in markdown
            assert "A movable barrier." in markdown
        else:
            assert chunk["glossary_fingerprint"] == ""
            assert "# Glossary (context only, never cite)" not in markdown
    assert body_chunk and body_chunk["glossary_fingerprint"]
    assert [e["id"] for e in body_chunk["evidence"]] == ["6.1-1"]


def test_a_glossary_change_changes_the_chunk_fingerprint_and_removing_it_removes_the_file(chunks):
    body = clause("6.1", "The door shall close.", title="Rules")

    def body_fingerprints() -> tuple[str, str]:
        glossary_fp = next(
            chunk["glossary_fingerprint"]
            for chunk in chunks.read()
            if any(c["clause_id"] == "6.1" for c in chunk["clauses"])
        )
        dependency_map = json.loads((chunks.root / "chunk-dependencies.json").read_text())
        map_fp = next(
            entry["fingerprint"]
            for entry in dependency_map["chunks"].values()
            if "6.1" in entry["clauses"]
        )
        return glossary_fp, map_fp

    root = clause("3", "Introduction.", title="Terms and definitions")
    chunks.run(root, clause("3.1", "A movable barrier.", title="door"), body)
    first = body_fingerprints()
    assert all(first) and (chunks.out / "glossary.md").exists()

    chunks.run(root, clause("3.1", "A movable barrier with a handle.", title="door"), body)
    assert all(fp for fp in body_fingerprints()) and body_fingerprints()[0] != first[0]
    assert body_fingerprints()[1] != first[1]

    for old in (chunks.root / "bundles").iterdir():
        old.unlink()
    chunks.run(body)
    assert not (chunks.out / "glossary.md").exists()
    assert "# Glossary (context only, never cite)" not in chunks.markdown()


def test_a_held_back_glossary_clause_never_reaches_the_glossary_or_a_chunk(chunks):
    chunks.held_back = ["3.2"]
    chunks.run(
        clause("3", "Introduction.", title="Terms and definitions"),
        clause("3.1", "A movable barrier.", title="door"),
        clause("3.2", "SECRET_DEFINITION.", title="secret"),
        clause("6.1", "The door shall close.", title="Rules"),
    )

    assert "SECRET_DEFINITION" not in (chunks.out / "glossary.md").read_text()
    assert "SECRET_DEFINITION" not in chunks.markdown()


def test_a_figure_crop_fingerprint_is_carried_into_chunk_evidence(chunks):
    fig = figure(3).model_copy(update={"source_fingerprint": "crop-a"})
    chunks.run(clause("6.1", "It shall close.", figures=[fig]))
    before = chunks.read()[0]["evidence"][-1]["fingerprint"]
    fig = fig.model_copy(update={"source_fingerprint": "crop-b"})
    chunks.run(clause("6.1", "It shall close.", figures=[fig]))
    after = chunks.read()[0]["evidence"][-1]["fingerprint"]
    assert (before, after) == ("crop-a", "crop-b")


def test_tables_and_figures_printed_in_another_chunk_can_be_cited(chunks):
    other = BundleTable(
        key="Table 7", caption="Table 7 - Parts", clause_id="7.1", page=5, markdown="Table 7 - Parts\n\n| A |",
        grid=GRID,
    )  # fmt: skip
    chunks.run(
        ClauseBundle(clause=clause("6.1", "See Table 7 and Figure 3."), tables=[other], figures=[figure(3)]),
        clause("7.1", table("Table 7 - Parts\n\n| A |"), figures=[figure(3)]),
    )
    first = chunks.read()[0]
    assert [(e["id"], e["clause_id"]) for e in first["elsewhere"]] == [("Table 7", "7.1"), ("Figure 3", "7.1")]
    assert [f["number"] for f in first["figures"]] == [3]


def test_a_context_clause_comes_once_and_not_if_the_chunk_holds_it(chunks):
    context = [clause("9.1", "It may ring."), clause("6.2", "It shall open.")]
    chunks.run(
        ClauseBundle(clause=clause("6", "See 9.1 and 6.2.")),
        ClauseBundle(clause=clause("6.1", "See 9.1."), clauses=context),
        ClauseBundle(clause=clause("6.2", "It shall open."), clauses=context[:1]),
    )
    assert chunks.markdown().count("It may ring.") == 1
    assert chunks.markdown().count("It shall open.") == 1
    assert "9.1" not in {e["clause_id"] for e in chunks.read()[0]["evidence"]}


def test_what_is_missing_is_named(chunks):
    missing = Omission(reference="Table 12", reason="in another document")
    chunks.run(ClauseBundle(clause=clause("6.1", "See Table 12."), omitted=[missing]))
    assert "- Table 12: in another document" in chunks.markdown()


def test_the_profile_says_what_binds(chunks):
    chunks.run(clause("6.1", "It shall close."))
    assert '"shall" = SHALL' in chunks.markdown() and "A plain statement" in chunks.markdown()
    chunks.profile = WISHBONE
    chunks.run(clause("6.1", "It shall close."))
    assert "RULE" in chunks.markdown() and "A plain statement" not in chunks.markdown()


# -- held back -------------------------------------------------------------------------


def test_nothing_of_a_held_back_clause_gets_into_any_chunk(chunks):
    secret = clause("6.2", "SECRET text.", table("Table 8 - SECRET\n\n| A |"), figures=[figure(8)])
    referred = BundleTable(
        key="Table 8", caption="Table 8 - SECRET", clause_id="6.2", page=5, markdown="Table 8 - SECRET", grid=GRID
    )
    chunks.held_back = ["6.2"]
    chunks.run(
        clause("6"),
        ClauseBundle(
            clause=clause("6.1", "See 6.2, Table 8 and Figure 8."), clauses=[secret], tables=[referred],
            figures=[figure(8)],
        ),
        secret,
        clause("6.2.1", "It shall ring."),
    )  # fmt: skip
    assert chunks.cut() == [["6", "6.1", "6.2.1"]]
    [chunk] = chunks.read()
    assert "SECRET" not in json.dumps(chunk) + chunks.markdown()
    assert chunk["figures"] == []
    held = {o["reference"] for o in chunk["omitted"] if "held back" in o["reason"]}
    assert held == {"Clause 6.2", "Table 8", "Figure 8"}


def test_without_the_list_of_held_back_clauses_nothing_is_written(chunks, capsys):
    chunks.run(clause("6.1", "It shall close."))
    (chunks.root / "held-back.toml").unlink()
    assert chunks.main() == 2
    assert chunks.read() == []
    assert "held-back.toml" in capsys.readouterr().err


# -- sentences -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "printed, cut",
    [
        ("It closes. It locks.", ["It closes.", "It locks."]),
        ("It shall: - close; - lock.", ["It shall:", "- close;", "- lock."]),
        ("It takes 1.5 s at most.", ["It takes 1.5 s at most."]),
        ("A sign, e.g. EXIT, is lit.", ["A sign, e.g. EXIT, is lit."]),
        ("With Door_Mode. Request (Open) it opens.", ["With Door_Mode. Request (Open) it opens."]),
        ("It reads Door_Mode. It opens.", ["It reads Door_Mode.", "It opens."]),
        ("﻿", []),
    ],
)
def test_text_is_cut_into_sentences(printed, cut):
    assert sentences(printed) == cut
