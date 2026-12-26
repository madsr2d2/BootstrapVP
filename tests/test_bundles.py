"""``bvp-bundle``: what Mining reads for each Clause, on synthetic conversions."""

import json
from pathlib import Path

import pytest

from bvp.conversion.clause_gate import (
    write_formula_review,
    write_numbering,
    write_table_review,
    write_traceability,
)
from bvp.conversion.clause_numbering import NumberingFault
from bvp.conversion.export import write_records
from bvp.conversion.figure_crops import FigureCrop, write_figure_crops
from bvp.conversion.figure_review import Verdict, record_verdict
from bvp.conversion.records import Block, ClauseRecord, FigureEntry
from bvp.conversion.specification_profile import (
    SPECIFICATION_PROFILE_JSON,
    record_specification_profile,
)
from bvp.conversion.table_registry import RegisteredTable
from bvp.conversion.table_review import TableVerdict, fingerprint, record_table_verdict
from bvp.conversion.traceability import Miss, TraceabilityReport
from bvp.mining.cli import main
from specification_profiles import ISO
from table_fixtures import clause, table, text

BITS = [["SOF", "1"], ["ACK", "2"]]


class Conversion:
    """What ``bvp-convert`` and the human reviews leave on disk."""

    def __init__(self, root: Path):
        self.root = root
        self.out = root / "bundles"
        self.conversion = root / "conversion"

    def write(
        self,
        *records: ClauseRecord,
        unverified_tables: tuple[str, ...] = (),
        figures: dict[int, bool | None] | None = None,
        untraced: tuple[str, ...] = (),
        misnumbered: tuple[str, ...] = (),
    ) -> None:
        write_records(list(records), self.conversion / "records")
        misses = [
            Miss(
                page=1, box=(0, 0, 1, 1), kind="lost", category="genuinely lost",
                clause_id=clause_id, text="x", fingerprint=clause_id,
            )
            for clause_id in untraced
        ]  # fmt: skip
        report = TraceabilityReport(
            misses=misses, misses_found=len(misses), lines=9, excluded={}, covered=9,
            checked={}, unchecked={}, substitutions={},
        )  # fmt: skip
        write_traceability(report, self.conversion / "traceability.json", self.conversion / "records")
        registry = [
            RegisteredTable(
                key=block.caption.split(" - ")[0] or f"{record.clause_id} #1", caption=block.caption,
                clause_id=record.clause_id, page=block.page, box=block.provenance[0].bbox,
                caption_box=None, grid=block.grid,
            )
            for record in records for block in record.blocks if block.kind == "table"
        ]  # fmt: skip
        verdicts = {
            t.key: TableVerdict(
                key=t.key, fingerprint=fingerprint(t), correct=True, reviewed_at="2026-12-12T10:00:00Z"
            )
            for t in registry if t.key not in unverified_tables
        }  # fmt: skip
        for verdict in verdicts.values():
            record_table_verdict(self.root / "table-review.json", verdict)
        write_table_review(
            registry, verdicts, self.conversion / "tables.json", self.conversion / "records"
        )
        write_formula_review([], {}, self.conversion / "formulas.json", self.conversion / "records")
        faults = [NumberingFault(clause_id=c, reason="has 2 records") for c in misnumbered]
        write_numbering(faults, self.conversion / "numbering.json", self.conversion / "records")
        self.write_figures(figures or {})
        record_specification_profile(ISO, self.conversion)

    def write_figures(self, figures: dict[int, bool | None]) -> None:
        """True: verified; False: not verified, cropped provisionally; None: no region found."""
        crops = []
        for number, verified in figures.items():
            name = f"figure-{number}.png" if verified else f"figure-{number}.provisional.png"
            path = self.conversion / "figure-crops" / name
            path.parent.mkdir(exist_ok=True)
            if verified is not None:
                path.write_bytes(b"png")
            crops.append(
                FigureCrop(
                    number=number, caption=f"Figure {number} — Drawing", page=1,
                    region=(0, 0, 9, 9) if verified else None,
                    region_source="heuristic" if verified else None, verified=bool(verified),
                    verdict_fingerprint="seen" if verified else None, docling_iou=None,
                    crop_path=str(path) if verified else None,
                    provisional_region=(0, 0, 9, 9) if verified is False else None,
                    provisional_path=str(path) if verified is False else None,
                )  # fmt: skip
            )
            if verified:
                record_verdict(
                    self.root / "figure-review.json",
                    Verdict(number=number, fingerprint="seen", correct=True, reviewed_at="2026-12-12"),
                )
        write_figure_crops(crops, self.conversion / "figure-crops.json")

    def bundle(self) -> int:
        return main(
            [
                "--conversion", str(self.conversion),
                "--out", str(self.out),
                "--verdicts", str(self.root / "figure-review.json"),
                "--table-verdicts", str(self.root / "table-review.json"),
                "--formula-verdicts", str(self.root / "formula-review.json"),
                "--explanations", str(self.root / "text-explanations.json"),
            ]
        )  # fmt: skip

    def read(self, clause_id: str) -> dict:
        return next(b for b in self.bundles() if b["clause"]["clause_id"] == clause_id)

    def markdown(self, clause_id: str) -> str:
        [path] = self.out.glob(f"*-{clause_id}.md")
        return path.read_text()

    def bundles(self) -> list[dict]:
        return [json.loads(p.read_text()) for p in sorted(self.out.glob("*.json"))]

    def ids(self) -> list[str]:
        return [b["clause"]["clause_id"] for b in self.bundles()]


@pytest.fixture
def spec(tmp_path) -> Conversion:
    return Conversion(tmp_path)


def omitted(bundle: dict) -> dict[str, str]:
    return {o["reference"]: o["reason"] for o in bundle["omitted"]}


def table_1(top: float = 140, page: int = 1) -> Block:
    return table(BITS, top, page=page, caption=("Table 1 - Bits", top - 20))


# -- Which Clauses get a bundle ---------------------------------------------------


def test_each_clause_gets_a_bundle_but_the_front_matter_is_no_clause(spec):
    spec.write(
        ClauseRecord(clause_id="front-matter", title="", page_start=1, page_end=1),
        clause("1", 100, text("Apples shall ripen.", 120)),
        clause("2", 200),
    )

    assert spec.bundle() == 0

    assert spec.ids() == ["1", "2"]
    assert [b["markdown"] for b in spec.read("1")["clause"]["blocks"]] == ["Apples shall ripen."]


def test_a_refused_clause_gets_no_bundle_and_every_reason_is_reported(spec, capsys):
    records = [clause("1", 100, text("Fine.", 120)), clause("2", 200, table_1(240))]
    spec.write(*records)
    spec.bundle()
    assert spec.ids() == ["1", "2"]

    spec.root.joinpath("table-review.json").unlink()
    spec.write(*records, unverified_tables=("Table 1",), untraced=("2",))
    spec.bundle()

    assert spec.ids() == ["1"]  # and the earlier bundle is gone
    printed = capsys.readouterr().out
    assert "unexplained traceability misses" in printed
    assert "Tables not verified" not in printed  # an unverified Table refuses nothing (ADR 0017)


def test_a_stale_conversion_leaves_no_bundles(spec, capsys):
    spec.write(clause("1", 100, text("Fine.", 120)))
    spec.bundle()
    write_records([clause("1", 100, text("Changed.", 120))], spec.conversion / "records")

    assert spec.bundle() == 1

    assert spec.bundles() == []
    assert "stale" in capsys.readouterr().err


def test_without_a_conversion_the_command_says_what_to_run(spec, capsys):
    assert spec.bundle() == 2
    assert "bvp convert" in capsys.readouterr().err


def test_a_conversion_with_no_recorded_specification_profile_has_to_be_redone(spec, capsys):
    spec.write(clause("1", 100, text("It shall start.", 120)))
    (spec.conversion / SPECIFICATION_PROFILE_JSON).unlink()

    assert spec.bundle() == 2
    assert "run bvp convert again" in capsys.readouterr().err


# -- Resolving references ---------------------------------------------------------


def test_a_clause_referred_to_is_context_one_level_deep(spec):
    spec.write(
        clause("1", 100, text("As in 2.1 (see 2.1).", 120)),
        clause("2.1", 200, text("Follow 2.2 and Table 1.", 220)),
        clause("2.2", 300, table_1(340)),
    )
    spec.bundle()

    bundle = spec.read("1")

    [context] = bundle["clauses"]
    assert (context["clause_id"], context["blocks"][0]["markdown"]) == ("2.1", "Follow 2.2 and Table 1.")
    assert bundle["tables"] == [] and bundle["omitted"] == []


def test_a_clause_referred_to_lists_its_sub_clauses_instead_of_holding_their_text(spec):
    spec.write(
        clause("1", 100, text("See Clause 2.", 120)),
        clause("2", 200),
        clause("2.1", 220, text("Detail.", 240)).model_copy(update={"title": "Errors"}),
        clause("2.1.1", 260, text("More detail.", 280)),
    )
    spec.bundle()

    [context] = spec.read("1")["clauses"]

    assert context["subclauses"] == ["2.1 Errors"]
    assert "2.1 Errors" in spec.markdown("1")


def test_a_clause_that_fails_the_numbering_check_gets_no_bundle(spec, capsys):
    spec.write(
        clause("1", 100, text("See 2.1.", 120)), clause("2.1", 200, text("Detail.", 220)),
        misnumbered=("2.1",),
    )  # fmt: skip

    assert spec.bundle() == 0

    assert spec.ids() == ["1"]
    assert "2.1 has 2 records" in capsys.readouterr().out
    assert "2.1 has 2 records" in omitted(spec.read("1"))["Clause 2.1"]


def test_a_verified_table_referred_to_comes_as_its_grid_in_every_part(spec):
    continued = table([["EOF", "3"]], 140, page=2, caption=("Table 1 (continued)", 120))
    spec.write(
        clause("1", 100, text("The bits are in Table 1.", 120)),
        clause("2", 200, table_1(240), continued),
    )
    spec.bundle()

    first, second = spec.read("1")["tables"]

    assert (first["key"], first["clause_id"], first["grid"]) == ("Table 1", "2", BITS)
    assert (second["key"], second["page"], second["grid"]) == ("Table 1 (continued)", 2, [["EOF", "3"]])
    assert "| ACK | 2 |" in spec.markdown("1")


def test_a_verified_figure_referred_to_comes_as_a_crop_path_relative_to_the_bundle(spec):
    spec.write(clause("1", 100, text("Figure 2 shows it.", 120)), figures={2: True})
    spec.bundle()

    [figure] = spec.read("1")["figures"]

    assert figure["number"] == 2
    assert (spec.out / figure["crop_path"]).read_bytes() == b"png"
    assert f"({figure['crop_path']})" in spec.markdown("1")


def test_a_figure_bundle_fingerprint_changes_when_its_crop_region_changes(spec):
    spec.write(clause("1", 100, text("Figure 2 shows it.", 120)), figures={2: True})
    spec.bundle()
    before = spec.read("1")["figures"][0]["source_fingerprint"]
    crops_path = spec.conversion / "figure-crops.json"
    crops = json.loads(crops_path.read_text())
    crops[0]["region"] = [0, 0, 12, 12]
    crops_path.write_text(json.dumps(crops))
    spec.bundle()
    after = spec.read("1")["figures"][0]["source_fingerprint"]
    assert len(before) == 16 and after != before


def test_what_the_clause_itself_holds_is_not_repeated_as_context(spec):
    own = clause("1", 100, text("Table 1 and Figure 2 are in Clause 1.", 120), table_1())
    own.figures.append(FigureEntry(number=2, caption="Figure 2 — Drawing", page=1))
    spec.write(own, figures={2: True})
    spec.bundle()

    bundle = spec.read("1")

    assert bundle["clauses"] == bundle["tables"] == bundle["figures"] == bundle["omitted"] == []
    assert bundle["clause"]["blocks"][1]["grid"] == BITS
    assert [f["number"] for f in bundle["clause"]["figures"]] == [2]


# -- Omissions --------------------------------------------------------------------


def test_a_reference_to_nothing_converted_is_omitted_with_a_note(spec):
    spec.write(clause("1", 100, text("See 9.9, Table 8, Figure 7 and a delay of 2.5 units.", 120)))
    spec.bundle()

    notes = omitted(spec.read("1"))

    assert list(notes) == ["Clause 9.9", "Table 8", "Figure 7"]  # 2.5 is a value
    assert all("not found" in reason for reason in notes.values())
    assert "Table 8: not found" in spec.markdown("1")


def test_a_reference_into_another_document_is_omitted_not_resolved_here(spec):
    spec.write(
        clause("1", 100, text("As in ISO 99999-2:2024, Table 1, it is.", 120)), clause("2", 200, table_1(240))
    )
    spec.bundle()

    bundle = spec.read("1")

    assert bundle["tables"] == []
    assert omitted(bundle) == {"Table 1": "in another document (ISO 99999-2:2024)"}


def test_an_unverified_table_or_figure_is_context_marked_unverified(spec):
    spec.write(
        clause("1", 100, text("See Table 1 and Figure 2.", 120)),
        clause("2", 200, table_1(240)),
        unverified_tables=("Table 1",),
        figures={2: False},
    )
    spec.bundle()

    bundle = spec.read("1")

    [table] = bundle["tables"]
    [figure] = bundle["figures"]
    assert (table["key"], table["verified"]) == ("Table 1", False)
    assert (figure["verified"], figure["crop_path"].endswith("figure-2.provisional.png")) == (False, True)
    assert omitted(bundle) == {}


def test_verifying_a_provisional_figure_as_found_keeps_its_fingerprint(spec):
    spec.write(clause("1", 100, text("See Figure 2.", 120)), figures={2: False})
    spec.bundle()
    [provisional] = spec.read("1")["figures"]

    spec.write(clause("1", 100, text("See Figure 2.", 120)), figures={2: True})
    spec.bundle()
    [verified] = spec.read("1")["figures"]

    assert (provisional["verified"], verified["verified"]) == (False, True)
    assert provisional["source_fingerprint"] == verified["source_fingerprint"]


def test_a_figure_with_no_region_found_is_omitted_with_a_note(spec):
    spec.write(clause("1", 100, text("See Figure 2.", 120)), figures={2: None})
    spec.bundle()

    assert omitted(spec.read("1")) == {
        "Figure 2": "no region found for it: draw its box in Figure review"
    }


def test_a_figure_the_clause_itself_holds_is_carried_unverified_while_unreviewed(spec):
    own = clause("1", 100, text("Figure 2 shows it.", 120))
    own.figures += [
        FigureEntry(number=2, caption="Figure 2 — Drawing", page=1, crop_path="parser.png"),
        FigureEntry(number=None, caption="", page=1, crop_path="loose.png"),
    ]
    spec.write(own, figures={2: False})
    spec.bundle()

    bundle = spec.read("1")

    [figure] = bundle["clause"]["figures"]
    assert (figure["number"], figure["verified"]) == (2, False)
    assert omitted(bundle) == {"Uncaptioned picture, p. 1": "not a Verified Figure"}


def test_a_refused_clause_is_not_context_for_another(spec):
    spec.write(
        clause("1", 100, text("See 2.1.", 120)), clause("2.1", 200, text("Wrong.", 220)), untraced=("2.1",)
    )
    spec.bundle()

    bundle = spec.read("1")

    assert bundle["clauses"] == []
    assert "refused by the Clause gate" in omitted(bundle)["Clause 2.1"]


# -- Informative blocks and the rendering -------------------------------------------


def test_informative_blocks_are_marked_as_context(spec):
    note = text("NOTE It may be late.", 140).model_copy(update={"informative": True})
    spec.write(clause("1", 100, text("It shall be sent.", 120), note))
    spec.bundle()

    assert [b["informative"] for b in spec.read("1")["clause"]["blocks"]] == [False, True]
    mined, context = spec.markdown("1").split("NOTE It may be late.")[0].rsplit("\n\n", 1)
    assert "It shall be sent." in mined
    assert context.startswith("> ") and "never mined" in context


def test_everything_in_an_informative_annex_is_informative(spec):
    annex = clause("Annex C", 100, text("Intro.", 120)).model_copy(update={"title": "(informative) More"})
    normative = clause("Annex D", 100, text("It shall.", 120)).model_copy(update={"title": "(normative) Nodes"})
    spec.write(annex, clause("C.1", 200, text("It should.", 220)), normative)
    spec.bundle()

    marks = {b["clause"]["clause_id"]: b["clause"]["blocks"][0]["informative"] for b in spec.bundles()}

    assert marks == {"Annex C": True, "C.1": True, "Annex D": False}


def test_informative_clauses_in_profile_mark_clause_and_subclauses_informative(spec):
    spec.write(
        clause("5", 100, text("Overview.", 120)),
        clause("5.1", 100, text("More overview.", 140)),
        clause("6", 200, text("It shall work.", 220)),
    )
    record_specification_profile(
        ISO.model_copy(update={"informative_clauses": ["5"], "binding_clauses": []}), spec.conversion
    )
    spec.bundle()

    marks = {b["clause"]["clause_id"]: b["clause"]["informative"] for b in spec.bundles()}
    block_marks = {b["clause"]["clause_id"]: b["clause"]["blocks"][0]["informative"] for b in spec.bundles()}

    assert marks == {"5": True, "5.1": True, "6": False}
    assert block_marks == {"5": True, "5.1": True, "6": False}
