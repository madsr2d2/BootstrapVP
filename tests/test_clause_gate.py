"""The Clause gate for Mining: no Clause with an unexplained miss gets through."""

import json

import pymupdf
import pytest
from pydantic import ValidationError

from bvp.conversion.clause_gate import (
    MisnumberedClauses,
    UntracedClauses,
    UnverifiedTables,
    open_gate,
    write_formula_review,
    write_numbering,
    write_table_review,
    write_traceability,
)
from bvp.conversion.clause_numbering import NumberingFault, check_numbering
from bvp.conversion.export import write_records
from bvp.conversion.records import ClauseRecord
from bvp.conversion.table_registry import build_table_registry
from bvp.conversion.table_review import (
    TableVerdict,
    apply_table_review,
    fingerprint,
    load_table_verdicts,
    record_table_verdict,
    table_grid_regions,
)
from bvp.conversion.text_layer import load_text_layer
from bvp.conversion.text_review import MissVerdict, Reason, load_miss_verdicts, record_miss_verdict
from bvp.conversion.traceability import (
    Miss,
    TraceabilityReport,
    check_traceability,
    miss_fingerprint,
)
from table_fixtures import clause, make_pdf, table
from table_fixtures import text as table_text
from specification_profiles import ISO


def miss(clause_id: str, text: str = "Dropped by the parser.") -> Miss:
    box = (72.0, 240.0, 300.0, 252.0)
    return Miss(
        page=3, box=box, kind="lost", category="genuinely lost", clause_id=clause_id, text=text,
        fingerprint=miss_fingerprint(3, box, "lost", text),
    )


def report(*misses: Miss) -> TraceabilityReport:
    return TraceabilityReport(
        misses=list(misses), misses_found=len(misses), lines=10, excluded={}, covered=10 - len(misses),
        checked={}, unchecked={}, substitutions={},
    )


RECORDS = [
    ClauseRecord(clause_id="1", title="Scope", page_start=3, page_end=3),
    ClauseRecord(clause_id="2", title="Terms", page_start=3, page_end=3),
]


@pytest.fixture
def converted(tmp_path):
    """Write records and their traceability report as ``bvp-convert`` does."""

    def write(*misses: Miss, records=RECORDS, faults=()):
        write_records(records, tmp_path / "records")
        write_traceability(report(*misses), tmp_path / "traceability.json", tmp_path / "records")
        write_table_review([], {}, tmp_path / "tables.json", tmp_path / "records")
        write_formula_review([], {}, tmp_path / "formulas.json", tmp_path / "records")
        write_numbering(list(faults), tmp_path / "numbering.json", tmp_path / "records")
        return tmp_path

    return write


def load(out, ids=None):
    gate = open_gate(
        out / "records",
        out / "traceability.json",
        out / "text-explanations.json",
        out / "tables.json",
        out / "table-review.json",
        out / "formulas.json",
        out / "formula-review.json",
        out / "numbering.json",
    )
    records = [r for r in gate.records if ids is None or r.clause_id in ids]
    if refusals := gate.refusals({r.clause_id for r in records}):
        raise refusals[0]
    return records


def unverified_tables(out) -> list[str]:
    """The Table parts the gate counts as not verified (still to review on Requirement cards)."""
    gate = open_gate(
        out / "records", out / "traceability.json", out / "text-explanations.json",
        out / "tables.json", out / "table-review.json", out / "formulas.json",
        out / "formula-review.json", out / "numbering.json",
    )  # fmt: skip
    return [t.key for t in gate.unverified_tables]


def decide(out, miss: Miss, reason: Reason | None, note: str = "") -> None:
    """Explain a miss, or mark it Must fix with no reason."""
    record_miss_verdict(
        out / "text-explanations.json",
        MissVerdict(
            page=miss.page, box=miss.box, kind=miss.kind, fingerprint=miss.fingerprint,
            must_fix=reason is None, reason=reason, note=note, reviewed_at="2026-12-12T10:00:00Z",
        ),
    )


def test_clauses_with_no_miss_go_to_mining(converted):
    assert [r.clause_id for r in load(converted())] == ["1", "2"]


def test_a_clause_with_an_unexplained_miss_is_refused(converted):
    out = converted(miss("2"))

    with pytest.raises(UntracedClauses, match="'2'"):
        load(out)
    assert [r.clause_id for r in load(out, ids=["1"])] == ["1"]


def test_an_explained_miss_no_longer_blocks_its_clause(converted):
    lost = miss("2")
    out = converted(lost)

    decide(out, lost, "header or footer")

    assert [r.clause_id for r in load(out)] == ["1", "2"]


def test_an_explanation_lapses_when_its_miss_changes(converted):
    out = converted(miss("2"))
    decide(out, miss("2"), "artefact")

    converted(miss("2", text="A different line dropped after a rerun."))

    with pytest.raises(UntracedClauses):
        load(out)


def test_a_miss_marked_must_fix_still_blocks_its_clause(converted):
    lost = miss("2")
    out = converted(lost)
    decide(out, lost, "artefact")

    decide(out, lost, None)

    with pytest.raises(UntracedClauses, match="'2'"):
        load(out)


def test_the_traceability_report_shows_what_was_decided_on_each_miss(converted):
    explained, broken, undecided = miss("1", "A"), miss("2", "B"), miss("2", "C")
    out = converted()
    decide(out, explained, "other", "a stamp on the cover")
    decide(out, broken, None)

    write_traceability(
        report(explained, broken, undecided), out / "traceability.json", out / "records",
        load_miss_verdicts(out / "text-explanations.json"),
    )

    listed = json.loads((out / "traceability.json").read_text())["misses"]
    assert [(m["text"], m["explanation"], m["must_fix"]) for m in listed] == [
        ("A", "other: a stamp on the cover", False), ("B", None, True), ("C", None, False),
    ]


@pytest.mark.parametrize(
    "decision",
    [
        dict(must_fix=False, reason=None),  # neither explained nor to be fixed
        dict(must_fix=True, reason="artefact"),  # both
        dict(must_fix=False, reason="other", note=" "),  # "other" says nothing by itself
        dict(must_fix=False, reason="looks fine"),
    ],
)
def test_a_decision_is_either_must_fix_or_a_listed_reason(decision):
    lost = miss("2")
    located = dict(page=3, box=lost.box, kind="lost", fingerprint=lost.fingerprint)

    with pytest.raises(ValidationError):
        MissVerdict.model_validate({**located, "reviewed_at": "2026-12-12T10:00:00Z", **decision})


def test_a_report_written_for_other_records_is_refused(converted):
    out = converted()
    write_records([*RECORDS, ClauseRecord(clause_id="3", title="Bits", page_start=4, page_end=4)], out / "records")

    with pytest.raises(UntracedClauses, match="stale"):
        load(out)


# -- Numbering ------------------------------------------------------------------

FAULT = NumberingFault(clause_id="2", reason="holds the text of 2.1, which has no record")


def test_a_clause_that_fails_the_numbering_check_is_refused_with_the_reason(converted):
    out = converted(faults=[FAULT])

    with pytest.raises(MisnumberedClauses, match="2 holds the text of 2.1, which has no record"):
        load(out)
    assert [r.clause_id for r in load(out, ids=["1"])] == ["1"]


def test_a_clause_holding_a_sub_clause_the_parser_missed_is_refused(tmp_path):
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    for top, line in {100: "1 Scope", 120: "1.1 First", 160: "2 Bits"}.items():
        page.insert_text((72, top + 10), line, fontsize=10, fontname="hebo")
    document.save(tmp_path / "s.pdf")
    records = [clause("1", 100, table_text("1.1 First", 120)), clause("2", 160)]
    write_records(records, tmp_path / "records")
    write_traceability(report(), tmp_path / "traceability.json", tmp_path / "records")
    write_table_review([], {}, tmp_path / "tables.json", tmp_path / "records")
    write_formula_review([], {}, tmp_path / "formulas.json", tmp_path / "records")
    faults = check_numbering(records, load_text_layer(tmp_path / "s.pdf"))
    write_numbering(faults, tmp_path / "numbering.json", tmp_path / "records")

    with pytest.raises(MisnumberedClauses, match="1 holds the text of 1.1"):
        load(tmp_path)
    assert [r.clause_id for r in load(tmp_path, ids=["2"])] == ["2"]


def test_a_numbering_check_missing_or_made_for_other_records_refuses_every_clause(converted):
    out = converted()
    earlier = (out / "numbering.json").read_text()
    converted(records=RECORDS[:1])
    (out / "numbering.json").write_text(earlier)
    with pytest.raises(MisnumberedClauses, match="rerun bvp-convert"):
        load(out)

    (out / "numbering.json").unlink()
    with pytest.raises(MisnumberedClauses, match="rerun bvp-convert"):
        load(out)


# -- Tables ---------------------------------------------------------------------

BROKEN = [["SOF 1"], [""]]
RIGHT = [["SOF", "1"], ["ACK", "2"]]
PAGE: dict[float, str] = {100: "1 Scope", 120: "Table 1 — Bits", 140: "SOF 1", 154: "ACK 2", 300: "2 Terms", 320: "Plain."}


@pytest.fixture
def convert(tmp_path):
    """Convert a page with one Table as ``bvp-convert`` does, under the verdicts so far."""
    layer = load_text_layer(make_pdf(tmp_path / "s.pdf", [PAGE]))
    verdicts_path = tmp_path / "table-review.json"

    def run(grid=BROKEN):
        # The parser splits no columns, and reads the second row again as loose text.
        records = [
            clause("1", 100, table(grid, 140, caption=("Table 1 - Bits", 120)), table_text("ACK 2", 154)),
            clause("2", 300, table_text("Plain.", 320)),
        ]
        registry = build_table_registry(records, layer, ISO)
        verdicts = load_table_verdicts(verdicts_path)
        records = apply_table_review(records, registry, verdicts, ISO)
        found = check_traceability(
            records, layer, ISO, table_regions=table_grid_regions(registry, verdicts)
        )
        write_records(records, tmp_path / "records")
        write_traceability(found, tmp_path / "traceability.json", tmp_path / "records")
        write_table_review(registry, verdicts, tmp_path / "tables.json", tmp_path / "records")
        write_formula_review([], {}, tmp_path / "formulas.json", tmp_path / "records")
        write_numbering([], tmp_path / "numbering.json", tmp_path / "records")
        return registry[0]

    return run


def judge(out, judged, correct=False, cells: list[list[str]] | None = None):
    record_table_verdict(
        out / "table-review.json",
        TableVerdict(
            key=judged.key, fingerprint=fingerprint(judged), correct=correct, cells=cells,
            reviewed_at="2026-12-12T10:00:00Z",
        ),
    )


def test_a_clause_with_an_unverified_table_goes_to_mining_with_the_table_marked(tmp_path, convert):
    unreviewed = convert()
    assert [r.clause_id for r in load(tmp_path, ids=["1"])] == ["1"]  # ADR 0017
    assert unverified_tables(tmp_path) == ["Table 1"]

    judge(tmp_path, unreviewed)  # wrong, with no cells written yet
    convert()
    assert unverified_tables(tmp_path) == ["Table 1"]


def test_a_clause_whose_table_the_reviewer_corrected_goes_to_mining_with_no_text_twice(tmp_path, convert):
    judge(tmp_path, convert(), cells=RIGHT)
    convert()

    [scope, _] = load(tmp_path)

    assert scope.markdown == "Table 1 - Bits\n\n| SOF | 1 |\n| --- | --- |\n| ACK | 2 |"


def test_a_verdict_made_or_changed_after_the_conversion_is_not_in_its_records(tmp_path, convert):
    registered = convert()
    judge(tmp_path, registered, cells=RIGHT)
    assert unverified_tables(tmp_path) == ["Table 1"]

    convert()
    assert unverified_tables(tmp_path) == []
    judge(tmp_path, registered, cells=[["SOF", "1"], ["ACK", "3"]])
    assert unverified_tables(tmp_path) == ["Table 1"]


def test_a_verdict_lapses_at_the_gate_when_the_grid_changes(tmp_path, convert):
    judge(tmp_path, convert(), cells=RIGHT)
    convert(grid=[["SOF", "1"], ["", ""]])

    assert unverified_tables(tmp_path) == ["Table 1"]


def test_a_table_review_written_for_other_records_refuses_every_clause(tmp_path, convert):
    judge(tmp_path, convert(), cells=RIGHT)
    convert()
    stale = (tmp_path / "tables.json").read_text()
    convert(grid=[["SOF", "1"], ["", ""]])
    (tmp_path / "tables.json").write_text(stale)

    with pytest.raises(UnverifiedTables, match="stale"):
        load(tmp_path, ids=["2"])
