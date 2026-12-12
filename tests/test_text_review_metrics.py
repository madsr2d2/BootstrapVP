"""Conversion scoring counts the decisions made in Text review."""

from canary.conversion.clause_gate import write_traceability
from canary.conversion.export import write_records
from canary.conversion.records import ClauseRecord
from canary.conversion.text_review import MissVerdict, record_miss_verdict
from canary.conversion.traceability import Miss, TraceabilityReport
from canary.evaluation.cli import text_review_counts

BOX = (72.0, 240.0, 300.0, 252.0)


def convert(out, *fingerprints: str) -> None:
    misses = [
        Miss(page=3, box=BOX, kind="lost", category="genuinely lost", clause_id="1", text=f, fingerprint=f)
        for f in fingerprints
    ]
    write_records([ClauseRecord(clause_id="1", title="Scope", page_start=3, page_end=3)], out / "records")
    report = TraceabilityReport(
        misses=misses, misses_found=3, lines=10, excluded={}, covered=7, checked={}, unchecked={},
        substitutions={},
    )
    write_traceability(report, out / "traceability.json", out / "records")


def test_explained_and_unexplained_misses_are_counted(tmp_path):
    convert(tmp_path, "a", "b", "c")
    explanations = tmp_path / "text-explanations.json"
    for fingerprint, must_fix in (("a", False), ("b", True), ("lapsed", False)):
        record_miss_verdict(
            explanations,
            MissVerdict(
                page=3, box=BOX, kind="lost", fingerprint=fingerprint, must_fix=must_fix,
                reason=None if must_fix else "artefact", reviewed_at="2026-12-12T10:00:00Z",
            ),
        )

    assert text_review_counts(tmp_path, explanations) == {
        "explained": 1, "unexplained": 2, "must_fix": 1, "of": 3,
    }


def test_there_is_nothing_to_count_without_a_current_conversion(tmp_path):
    assert text_review_counts(tmp_path, tmp_path / "text-explanations.json") is None

    convert(tmp_path, "a")
    (tmp_path / "records" / "clauses.json").write_text("[]")
    assert text_review_counts(tmp_path, tmp_path / "text-explanations.json") is None
