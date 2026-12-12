"""The Clause gate for Mining: only Clauses whose text is fully traced go downstream.

``canary-convert`` writes every traceability miss to ``traceability.json`` beside the
clause records. A human may explain a miss (e.g. "cover-page title, not Specification
text"); explanations live in ``specs/local/gold/text-explanations.json``, gitignored
because they locate licensed text (ADR 0001). Each holds the fingerprint of the miss it
explains: page, box to 0.1 pt, kind and a hash of the normalised text. When a rerun
changes the miss, the fingerprint no longer matches and the explanation lapses, as a
Figure verdict does. Mining loads Clauses only through ``load_mining_clauses``, which
refuses any Clause with an unexplained miss, mirroring ``load_vision_crops``.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from canary.conversion.records import BBox, ClauseRecord
from canary.conversion.traceability import Miss, MissKind, TraceabilityReport

CLAUSES_JSON = "clauses.json"


class TextExplanation(BaseModel):
    """A human's reason why a miss is acceptable."""

    page: int
    box: BBox
    kind: MissKind
    reason: str
    fingerprint: str
    explained_at: str
    """ISO 8601 time of the explanation."""


class UntracedClauses(Exception):
    """Clauses Mining must not see: they have unexplained misses, or the report is stale."""


def _records_digest(records_dir: Path) -> str:
    return hashlib.sha256((records_dir / CLAUSES_JSON).read_bytes()).hexdigest()[:16]


def load_explanations(path: Path) -> dict[str, TextExplanation]:
    if not path.exists():
        return {}
    return {
        e.fingerprint: e for e in (TextExplanation.model_validate(d) for d in json.loads(path.read_text()))
    }


def explain(path: Path, miss: Miss, reason: str) -> None:
    """Record why ``miss`` is acceptable, replacing any earlier reason for it."""
    explanations = load_explanations(path)
    explanations[miss.fingerprint] = TextExplanation(
        page=miss.page,
        box=miss.box,
        kind=miss.kind,
        reason=reason,
        fingerprint=miss.fingerprint,
        explained_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(explanations.values(), key=lambda e: (e.page, e.box[1], e.fingerprint))
    path.write_text(json.dumps([e.model_dump() for e in ordered], indent=1) + "\n")


def write_traceability(
    report: TraceabilityReport,
    path: Path,
    records_dir: Path,
    explanations: dict[str, TextExplanation] | None = None,
) -> None:
    """Write every miss with its location, kind, category and Clause, plus the counts.

    The report is tied to the clause records it checked, so a gate reading it after the
    records change refuses them. Each miss shows the explanation it has now, if any.
    """
    explanations = explanations or {}
    document = {
        "records_digest": _records_digest(records_dir),
        "counts": report.counts(),
        "misses": [
            miss.model_dump()
            | {"explanation": explanations[miss.fingerprint].reason if miss.fingerprint in explanations else None}
            for miss in report.misses
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n")


def unexplained(misses: list[Miss], explanations: dict[str, TextExplanation]) -> list[Miss]:
    return [m for m in misses if m.fingerprint not in explanations]


def load_mining_clauses(
    records_dir: Path,
    traceability_path: Path,
    explanations_path: Path,
    *,
    clause_ids: list[str] | None = None,
) -> list[ClauseRecord]:
    """The Clauses asked for (all by default); refuses unless every one is fully traced.

    A Clause is refused when any miss attributed to it lacks a current explanation. All
    are refused when the traceability report was written for other clause records.
    """
    report = json.loads(traceability_path.read_text())
    if report["records_digest"] != _records_digest(records_dir):
        raise UntracedClauses("traceability report is stale: rerun canary-convert")
    records = [
        ClauseRecord.model_validate(r) for r in json.loads((records_dir / CLAUSES_JSON).read_text())
    ]
    if clause_ids is not None:
        wanted = set(clause_ids)
        records = [r for r in records if r.clause_id in wanted]
    misses = unexplained(
        [Miss.model_validate(m) for m in report["misses"]], load_explanations(explanations_path)
    )
    asked = {r.clause_id for r in records}
    refused = sorted({m.clause_id for m in misses if m.clause_id in asked})
    if refused:
        raise UntracedClauses(f"Clauses with unexplained traceability misses: {refused}")
    return records
