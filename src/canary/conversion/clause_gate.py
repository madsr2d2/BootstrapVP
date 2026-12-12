"""The Clause gate for Mining: only Clauses fully traced, with Tables and formulas verified.

``canary-convert`` writes every traceability miss to ``traceability.json`` beside the
clause records. A human explains a miss in Text review, or marks it Must fix and so leaves
it unexplained (``text_review``). ``canary-convert`` also writes ``tables.json``: every Table part and
the verdict its grid was converted under, and ``formulas.json``, the same for formulas.
Mining loads Clauses only through ``load_mining_clauses``, which refuses any Clause with an
unexplained miss, or a Table (ADR 0008) or formula (ADR 0006) not verified, mirroring
``load_vision_crops``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel

from canary.conversion.formula_review import (
    FormulaVerdict,
    RegisteredFormula,
    formula_status,
    load_formula_verdicts,
)
from canary.conversion.formula_review import fingerprint as formula_fingerprint
from canary.conversion.records import ClauseRecord
from canary.conversion.grid import Grid
from canary.conversion.table_registry import RegisteredTable
from canary.conversion.table_review import (
    TableVerdict,
    fingerprint,
    load_table_verdicts,
    table_status,
)
from canary.conversion.text_review import MissVerdict, load_miss_verdicts, unexplained
from canary.conversion.traceability import Miss, TraceabilityReport

CLAUSES_JSON = "clauses.json"
TRACEABILITY_JSON = "traceability.json"


class UntracedClauses(Exception):
    """Clauses Mining must not see: they have unexplained misses, or the report is stale."""


class UnverifiedTables(Exception):
    """Clauses Mining must not see: they hold a Table not verified, or re-reviewed since."""


class UnverifiedFormulas(Exception):
    """Clauses Mining must not see: they hold a formula not verified, or re-reviewed since."""


class ConvertedFormula(BaseModel):
    """A formula as the clause records hold it."""

    key: str
    clause_id: str
    page: int
    verified: bool
    fingerprint: str
    latex: str | None
    """The reviewer's LaTeX the records hold; None for the model's."""

    def still_verified(self, verdict: FormulaVerdict | None) -> bool:
        """Whether ``verdict`` is still the one these records were written under."""
        return (
            self.verified
            and verdict is not None
            and verdict.fingerprint == self.fingerprint
            and (verdict.correct or verdict.latex is not None)
            and verdict.latex == self.latex
        )


class ConvertedTable(BaseModel):
    """A Table part as the clause records hold it."""

    key: str
    clause_id: str
    page: int
    verified: bool
    fingerprint: str
    cells: Grid | None
    """The reviewer's cells the records hold; None for the parser's grid."""

    def still_verified(self, verdict: TableVerdict | None) -> bool:
        """Whether ``verdict`` is still the one these records were written under."""
        return (
            self.verified
            and verdict is not None
            and verdict.fingerprint == self.fingerprint
            and (verdict.correct or verdict.cells is not None)
            and verdict.cells == self.cells
        )


def _records_digest(records_dir: Path) -> str:
    return hashlib.sha256((records_dir / CLAUSES_JSON).read_bytes()).hexdigest()[:16]


def write_traceability(
    report: TraceabilityReport,
    path: Path,
    records_dir: Path,
    verdicts: dict[str, MissVerdict] | None = None,
) -> None:
    """Write every miss with its location, kind, category and Clause, plus the counts.

    The report is tied to the clause records it checked, so a gate reading it after the
    records change refuses them. Each miss shows what was decided on it, if anything.
    """
    verdicts = verdicts or {}
    misses = []
    for miss in report.misses:
        verdict = verdicts.get(miss.fingerprint)
        misses.append(
            miss.model_dump()
            | {
                "explanation": verdict.explanation if verdict else None,
                "must_fix": verdict is not None and verdict.must_fix,
            }
        )
    document = {
        "records_digest": _records_digest(records_dir),
        "counts": report.counts(),
        "misses": misses,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n")


def write_table_review(
    registry: list[RegisteredTable],
    verdicts: dict[str, TableVerdict],
    path: Path,
    records_dir: Path,
) -> None:
    """Write each Table part with the verdict the clause records were written under."""
    tables = []
    for table in registry:
        verified = table_status(table, verdicts) == "verified"
        tables.append(
            ConvertedTable(
                key=table.key,
                clause_id=table.clause_id,
                page=table.page,
                verified=verified,
                # The verdict's own, which may have been given on an earlier grid.
                fingerprint=verdicts[table.key].fingerprint if verified else fingerprint(table),
                cells=verdicts[table.key].cells if verified else None,
            ).model_dump()
        )
    document = {"records_digest": _records_digest(records_dir), "tables": tables}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n")


def write_formula_review(
    registry: list[RegisteredFormula],
    verdicts: dict[str, FormulaVerdict],
    path: Path,
    records_dir: Path,
) -> None:
    """Write each formula with the verdict the clause records were written under."""
    formulas = []
    for formula in registry:
        verified = formula_status(formula, verdicts) == "verified"
        formulas.append(
            ConvertedFormula(
                key=formula.key,
                clause_id=formula.clause_id,
                page=formula.page,
                verified=verified,
                fingerprint=formula_fingerprint(formula),
                latex=verdicts[formula.key].latex if verified else None,
            ).model_dump()
        )
    document = {"records_digest": _records_digest(records_dir), "formulas": formulas}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n")


def load_misses(records_dir: Path, traceability_path: Path) -> list[Miss]:
    """Every miss in the report; refuses one written for other clause records."""
    report = json.loads(traceability_path.read_text())
    if report["records_digest"] != _records_digest(records_dir):
        raise UntracedClauses("traceability report is stale: rerun canary-convert")
    return [Miss.model_validate(m) for m in report["misses"]]


def converted_misses(conversion_dir: Path) -> list[Miss] | None:
    """The misses ``canary-convert`` found; None if it has not run on the records there."""
    traceability_path = conversion_dir / TRACEABILITY_JSON
    if not traceability_path.exists():
        return None
    try:
        return load_misses(conversion_dir / "records", traceability_path)
    except UntracedClauses:
        return None


def load_mining_clauses(
    records_dir: Path,
    traceability_path: Path,
    explanations_path: Path,
    tables_path: Path,
    table_verdicts_path: Path,
    formulas_path: Path,
    formula_verdicts_path: Path,
    *,
    clause_ids: list[str] | None = None,
) -> list[ClauseRecord]:
    """The Clauses asked for (all by default); refuses unless every one is fit for Mining.

    A Clause is refused when any miss attributed to it lacks a current explanation, or
    when it holds a Table or formula that is not verified or was re-reviewed since the
    records were written. All are refused when the traceability report, the Table review or
    the Formula review was written for other clause records.
    """
    misses = load_misses(records_dir, traceability_path)
    review = json.loads(tables_path.read_text())
    if review["records_digest"] != _records_digest(records_dir):
        raise UnverifiedTables("Table review is stale: rerun canary-convert")
    formula_review = json.loads(formulas_path.read_text())
    if formula_review["records_digest"] != _records_digest(records_dir):
        raise UnverifiedFormulas("Formula review is stale: rerun canary-convert")
    records = [
        ClauseRecord.model_validate(r) for r in json.loads((records_dir / CLAUSES_JSON).read_text())
    ]
    if clause_ids is not None:
        wanted = set(clause_ids)
        records = [r for r in records if r.clause_id in wanted]
    asked = {r.clause_id for r in records}
    verdicts = load_table_verdicts(table_verdicts_path)
    unverified = [
        f"{table.key} (Clause {table.clause_id}, p. {table.page})"
        for table in map(ConvertedTable.model_validate, review["tables"])
        if table.clause_id in asked and not table.still_verified(verdicts.get(table.key))
    ]
    if unverified:
        raise UnverifiedTables(f"Tables not verified, or re-reviewed since converted: {unverified}")
    formula_verdicts = load_formula_verdicts(formula_verdicts_path)
    unverified = [
        f"{formula.key} (Clause {formula.clause_id}, p. {formula.page})"
        for formula in map(ConvertedFormula.model_validate, formula_review["formulas"])
        if formula.clause_id in asked
        and not formula.still_verified(formula_verdicts.get(formula.key))
    ]
    # One the parser gave no place on a page cannot be reviewed, so it is in no list.
    unverified += [
        f"a formula with no place on a page (Clause {record.clause_id})"
        for record in records
        for block in record.blocks
        if block.kind == "formula" and not block.provenance
    ]
    if unverified:
        raise UnverifiedFormulas(f"Formulas not verified, or re-reviewed since converted: {unverified}")
    open_misses = unexplained(misses, load_miss_verdicts(explanations_path))
    refused = sorted({m.clause_id for m in open_misses if m.clause_id in asked})
    if refused:
        raise UntracedClauses(f"Clauses with unexplained traceability misses: {refused}")
    return records
