"""Text review: a human's decision on each Traceability miss.

The reviewer either explains a miss (e.g. "header or footer"), and its Clause may go to
Mining, or marks it Must fix: it then stays unexplained, and is left for repair. Decisions
live in ``specs/local/gold/text-explanations.json``, gitignored because they locate
licensed text (ADR 0001). Each holds the fingerprint of the miss it was made on: page, box
to 0.1 pt, kind and a hash of the normalised text. When a rerun changes the miss, the
fingerprint no longer matches and the decision lapses, as a Figure verdict does.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, model_validator

from canary.conversion.records import BBox
from canary.conversion.traceability import Miss, MissKind

Reason = Literal["header or footer", "formula layout", "artefact", "other"]
MissStatus = Literal["undecided", "explained", "must fix"]


class MissVerdict(BaseModel):
    page: int
    box: BBox
    kind: MissKind
    fingerprint: str
    must_fix: bool
    """True: Conversion must be repaired here, and the miss stays unexplained."""
    reason: Reason | None = None
    """Why the miss is acceptable; None when it must be fixed."""
    note: str = ""
    reviewed_at: str
    """ISO 8601 time of the decision."""

    @model_validator(mode="after")
    def _one_decision(self) -> MissVerdict:
        if self.must_fix == (self.reason is not None):
            raise ValueError("a miss is either explained by a reason or marked Must fix")
        if self.reason == "other" and not self.note.strip():
            raise ValueError('the reason "other" needs a note')
        return self

    @property
    def explanation(self) -> str | None:
        """The reason with its note; None when the miss is not explained."""
        if self.reason is None:
            return None
        return f"{self.reason}: {self.note}" if self.note.strip() else self.reason


def load_miss_verdicts(path: Path) -> dict[str, MissVerdict]:
    """Each decision by its miss's fingerprint."""
    if not path.exists():
        return {}
    return {
        v.fingerprint: v
        for v in (MissVerdict.model_validate(d) for d in json.loads(path.read_text()))
    }


def record_miss_verdict(path: Path, verdict: MissVerdict) -> None:
    """Store a decision, replacing any earlier one on the same miss."""
    verdicts = load_miss_verdicts(path)
    verdicts[verdict.fingerprint] = verdict
    ordered = sorted(verdicts.values(), key=lambda v: (v.page, v.box[1], v.fingerprint))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([v.model_dump() for v in ordered], indent=1, ensure_ascii=False) + "\n"
    )


def import_miss_verdicts(
    path: Path, entries: list[dict], misses: list[Miss]
) -> tuple[list[str], list[str]]:
    """Store decisions saved by the review page; skip those on changed or unknown misses.

    Returns the fingerprints imported and skipped.
    """
    current = {m.fingerprint for m in misses}
    imported, skipped = [], []
    for entry in entries:
        verdict = MissVerdict.model_validate(entry)
        if verdict.fingerprint in current:
            record_miss_verdict(path, verdict)
            imported.append(verdict.fingerprint)
        else:
            skipped.append(verdict.fingerprint)
    return imported, skipped


def miss_status(miss: Miss, verdicts: dict[str, MissVerdict]) -> MissStatus:
    verdict = verdicts.get(miss.fingerprint)
    if verdict is None:
        return "undecided"
    return "must fix" if verdict.must_fix else "explained"


def unexplained(misses: Iterable[Miss], verdicts: dict[str, MissVerdict]) -> list[Miss]:
    """The misses that keep their Clauses from Mining, those marked Must fix included."""
    return [m for m in misses if miss_status(m, verdicts) != "explained"]
