"""The Clause gate for Mining: no Clause with an unexplained miss gets through."""

import pytest

from canary.conversion.clause_gate import (
    UntracedClauses,
    explain,
    load_mining_clauses,
    write_traceability,
)
from canary.conversion.export import write_records
from canary.conversion.records import ClauseRecord
from canary.conversion.traceability import Miss, TraceabilityReport, miss_fingerprint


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
    """Write records and their traceability report as ``canary-convert`` does."""

    def write(*misses: Miss, records=RECORDS):
        write_records(records, tmp_path / "records")
        write_traceability(report(*misses), tmp_path / "traceability.json", tmp_path / "records")
        return tmp_path

    return write


def load(out, ids=None):
    return load_mining_clauses(
        out / "records", out / "traceability.json", out / "text-explanations.json", clause_ids=ids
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

    explain(out / "text-explanations.json", lost, "running title on a cover page")

    assert [r.clause_id for r in load(out)] == ["1", "2"]


def test_an_explanation_lapses_when_its_miss_changes(converted):
    out = converted(miss("2"))
    explain(out / "text-explanations.json", miss("2"), "a stray line")

    converted(miss("2", text="A different line dropped after a rerun."))

    with pytest.raises(UntracedClauses):
        load(out)


def test_a_report_written_for_other_records_is_refused(converted):
    out = converted()
    write_records([*RECORDS, ClauseRecord(clause_id="3", title="Bits", page_start=4, page_end=4)], out / "records")

    with pytest.raises(UntracedClauses, match="stale"):
        load(out)
