"""The Clause gate for Mining: only Clauses fully traced and numbered as printed.

``bvp-convert`` writes every traceability miss to ``traceability.json`` beside the
clause records. A human explains a miss in Text review, or marks it Must fix and so leaves
it unexplained (``text_review``). ``bvp-convert`` also writes ``tables.json``: every Table part and
the verdict its grid was converted under, ``formulas.json``, the same for formulas, and
``numbering.json``: every fault in the Clause numbering (``clause_numbering``).
Mining loads Clauses only through the gate (``open_gate``, or ``load_mining_clauses`` for all
or nothing), which refuses any Clause with an unexplained miss, a numbering fault (ADR 0011),
or a formula with no place on a page, which no one could review. Tables and formulas not
verified yet pass: they are reviewed on the cards of the Requirements that cite them, which
cannot be accepted before (ADR 0017, revising ADR 0008).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from bvp.conversion.clause_numbering import NumberingFault
from bvp.conversion.figure_review import TRUSTED
from bvp.conversion.formula_review import (
    FormulaVerdict,
    RegisteredFormula,
    formula_status,
    load_formula_verdicts,
)
from bvp.conversion.formula_review import fingerprint as formula_fingerprint
from bvp.conversion.records import ClauseRecord
from bvp.conversion.grid import Grid
from bvp.conversion.table_registry import RegisteredTable
from bvp.conversion.table_review import (
    TableVerdict,
    fingerprint,
    load_table_verdicts,
    table_status,
)
from bvp.conversion.text_review import MissVerdict, load_miss_verdicts, unexplained
from bvp.conversion.traceability import Miss, TraceabilityReport

CLAUSES_JSON = "clauses.json"
TRACEABILITY_JSON = "traceability.json"
NUMBERING_JSON = "numbering.json"


class RefusedClauses(Exception):
    """Clauses Mining must not see."""


class UntracedClauses(RefusedClauses):
    """Clauses Mining must not see: they have unexplained misses, or the report is stale."""


class UnverifiedTables(RefusedClauses):
    """Clauses Mining must not see: they hold a Table not verified, or re-reviewed since."""


class UnverifiedFormulas(RefusedClauses):
    """Clauses Mining must not see: they hold a formula not verified, or re-reviewed since."""


class MisnumberedClauses(RefusedClauses):
    """Clauses Mining must not see: their Clause IDs or extents are not as the PDF prints them."""


class ConvertedFormula(BaseModel):
    """A formula as the clause records hold it."""

    key: str
    clause_id: str
    page: int
    verified: bool
    agreed: bool = False
    """Verified by agreement of two readings, with no human verdict (ADR 0017)."""
    fingerprint: str
    latex: str | None
    """The reviewer's LaTeX the records hold; None for the model's."""

    def still_verified(self, verdict: FormulaVerdict | None) -> bool:
        """Whether ``verdict`` is still the one these records were written under.

        Records written on agreement hold unless a human has since judged this formula
        wrong or corrected it.
        """
        if self.agreed:
            return (
                verdict is None
                or verdict.fingerprint != self.fingerprint
                or (verdict.correct and verdict.latex is None)
            )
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
    agreed: bool = False
    """Verified by agreement of two readings, with no human verdict (ADR 0017)."""
    fingerprint: str
    cells: Grid | None
    """The reviewer's cells the records hold; None for the parser's grid."""

    def still_verified(self, verdict: TableVerdict | None) -> bool:
        """Whether ``verdict`` is still the one these records were written under.

        Records written on agreement hold unless a human has since judged this grid
        wrong or corrected it.
        """
        if self.agreed:
            return (
                verdict is None
                or verdict.fingerprint != self.fingerprint
                or (verdict.correct and verdict.cells is None)
            )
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
        status = table_status(table, verdicts)
        verified = status == "verified"
        tables.append(
            ConvertedTable(
                key=table.key,
                clause_id=table.clause_id,
                page=table.page,
                verified=status in TRUSTED,
                agreed=status == "agreed",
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
        status = formula_status(formula, verdicts)
        verified = status == "verified"
        formulas.append(
            ConvertedFormula(
                key=formula.key,
                clause_id=formula.clause_id,
                page=formula.page,
                verified=status in TRUSTED,
                agreed=status == "agreed",
                fingerprint=formula_fingerprint(formula),
                latex=verdicts[formula.key].latex if verified else None,
            ).model_dump()
        )
    document = {"records_digest": _records_digest(records_dir), "formulas": formulas}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n")


def write_numbering(faults: list[NumberingFault], path: Path, records_dir: Path) -> None:
    """Write every fault the numbering check found in these clause records."""
    document = {
        "records_digest": _records_digest(records_dir),
        "faults": [fault.model_dump() for fault in faults],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n")


def _load_numbering(records_dir: Path, path: Path) -> list[NumberingFault]:
    """The faults; refuses a check never made, or made for other clause records."""
    check = json.loads(path.read_text()) if path.exists() else {}
    if check.get("records_digest") != _records_digest(records_dir):
        raise MisnumberedClauses("Clause numbering not checked on these records: rerun bvp-convert")
    return [NumberingFault.model_validate(fault) for fault in check["faults"]]


def load_misses(records_dir: Path, traceability_path: Path) -> list[Miss]:
    """Every miss in the report; refuses one written for other clause records."""
    report = json.loads(traceability_path.read_text())
    if report["records_digest"] != _records_digest(records_dir):
        raise UntracedClauses("traceability report is stale: rerun bvp-convert")
    return [Miss.model_validate(m) for m in report["misses"]]


def converted_misses(conversion_dir: Path) -> list[Miss] | None:
    """The misses ``bvp-convert`` found; None if it has not run on the records there."""
    traceability_path = conversion_dir / TRACEABILITY_JSON
    if not traceability_path.exists():
        return None
    try:
        return load_misses(conversion_dir / "records", traceability_path)
    except UntracedClauses:
        return None


@dataclass(frozen=True)
class ClauseGate:
    """The converted Clauses, and what keeps any of them from Mining."""

    records: list[ClauseRecord]
    """Every record, refused or not: hand on only those ``refusals`` passes."""
    tables: list[ConvertedTable]
    unverified_tables: list[ConvertedTable]
    """Those of ``tables`` not verified, or re-reviewed since the records were written."""
    unverified_formulas: list[tuple[str, str]]
    """(Clause ID, which formula): not verified yet, so still to review on Requirement cards."""
    unplaced_formulas: list[tuple[str, str]]
    """(Clause ID, which formula): with no place on a page, so they cannot be reviewed."""
    open_misses: list[Miss]
    numbering_faults: list[NumberingFault]

    def refusals(self, clause_ids: set[str]) -> list[RefusedClauses]:
        """Every reason to refuse these Clauses; empty when all of them are fit for Mining."""
        reasons: list[RefusedClauses] = []
        misnumbered = [
            f"{fault.clause_id} {fault.reason}"
            for fault in self.numbering_faults
            if fault.clause_id in clause_ids
        ]
        if misnumbered:
            reasons.append(
                MisnumberedClauses(f"Clause numbering not as printed: {'; '.join(misnumbered)}")
            )
        formulas = [label for clause_id, label in self.unplaced_formulas if clause_id in clause_ids]
        if formulas:
            reasons.append(UnverifiedFormulas(f"Formulas that cannot be reviewed: {formulas}"))
        untraced = sorted({m.clause_id for m in self.open_misses if m.clause_id in clause_ids})
        if untraced:
            reasons.append(
                UntracedClauses(f"Clauses with unexplained traceability misses: {untraced}")
            )
        return reasons


def open_gate(
    records_dir: Path,
    traceability_path: Path,
    explanations_path: Path,
    tables_path: Path,
    table_verdicts_path: Path,
    formulas_path: Path,
    formula_verdicts_path: Path,
    numbering_path: Path,
) -> ClauseGate:
    """The gate on the clause records as converted, under the verdicts as they stand now.

    Raises ``RefusedClauses`` when the traceability report, the Table review, the Formula
    review or the numbering check was written for other clause records: then no Clause can
    be judged.
    """
    misses = load_misses(records_dir, traceability_path)
    review = json.loads(tables_path.read_text())
    if review["records_digest"] != _records_digest(records_dir):
        raise UnverifiedTables("Table review is stale: rerun bvp-convert")
    formula_review = json.loads(formulas_path.read_text())
    if formula_review["records_digest"] != _records_digest(records_dir):
        raise UnverifiedFormulas("Formula review is stale: rerun bvp-convert")
    numbering_faults = _load_numbering(records_dir, numbering_path)
    records = [
        ClauseRecord.model_validate(r) for r in json.loads((records_dir / CLAUSES_JSON).read_text())
    ]
    tables = [ConvertedTable.model_validate(t) for t in review["tables"]]
    table_verdicts = load_table_verdicts(table_verdicts_path)
    formula_verdicts = load_formula_verdicts(formula_verdicts_path)
    unverified_formulas = [
        (formula.clause_id, f"{formula.key} (Clause {formula.clause_id}, p. {formula.page})")
        for formula in map(ConvertedFormula.model_validate, formula_review["formulas"])
        if not formula.still_verified(formula_verdicts.get(formula.key))
    ]
    # One the parser gave no place on a page cannot be reviewed, so it is in no list.
    unplaced_formulas = [
        (record.clause_id, f"a formula with no place on a page (Clause {record.clause_id})")
        for record in records
        for block in record.blocks
        if block.kind == "formula" and not block.provenance
    ]
    return ClauseGate(
        records=records,
        tables=tables,
        unverified_tables=[t for t in tables if not t.still_verified(table_verdicts.get(t.key))],
        unverified_formulas=unverified_formulas,
        unplaced_formulas=unplaced_formulas,
        open_misses=unexplained(misses, load_miss_verdicts(explanations_path)),
        numbering_faults=numbering_faults,
    )


def load_mining_clauses(
    records_dir: Path,
    traceability_path: Path,
    explanations_path: Path,
    tables_path: Path,
    table_verdicts_path: Path,
    formulas_path: Path,
    formula_verdicts_path: Path,
    numbering_path: Path,
    *,
    clause_ids: list[str] | None = None,
) -> list[ClauseRecord]:
    """The Clauses asked for (all by default); refuses unless every one is fit for Mining.

    A Clause is refused when any miss attributed to it lacks a current explanation, when
    it fails the numbering check, or when it holds a formula with no place on a page. All
    are refused when a review is stale (``open_gate``).
    """
    gate = open_gate(
        records_dir,
        traceability_path,
        explanations_path,
        tables_path,
        table_verdicts_path,
        formulas_path,
        formula_verdicts_path,
        numbering_path,
    )
    records = [r for r in gate.records if clause_ids is None or r.clause_id in clause_ids]
    if refusals := gate.refusals({r.clause_id for r in records}):
        raise refusals[0]
    return records
