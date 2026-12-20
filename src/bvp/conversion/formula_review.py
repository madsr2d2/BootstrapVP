"""Formula review: a human's verdict on the LaTeX converted for each formula.

The LaTeX is rebuilt from the PDF or, where no rule covers a formula, transcribed by a
model (ADR 0010). Neither can be traced like text, as the text layer holds no structure. A formula whose LaTeX carries a "correct" verdict, or
whose LaTeX the reviewer wrote instead, is a Verified Formula, and only those go to
Mining. A verdict holds a fingerprint of what the reviewer judged: page, box and
converted LaTeX. If a rerun changes any of them, the verdict lapses. Verdicts derive from
the licensed Specification, so they live under the gitignored ``specs/local/`` (ADR 0001).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, model_validator

from bvp.conversion.figure_review import TRUSTED, ReviewStatus
from bvp.conversion.rebuild_formulas import FORMULA_NUMBER
from bvp.conversion.records import BBox, Block, ClauseRecord, Source, Span, lies_in
from bvp.conversion.text_layer import TextLayer


class RegisteredFormula(BaseModel):
    """A formula of the Specification, as converted."""

    key: str
    """``Formula (3)`` by its printed number, else its Clause and order there (``7.3.2 #1``)."""
    clause_id: str
    page: int
    box: BBox
    latex: str
    """The converted LaTeX, without its ``$$``."""
    source: Source = "parser"
    replaced: str = ""
    """What the parser's model read, where the LaTeX was rebuilt from the PDF."""
    agreed: bool = False
    """The parser's model and the PDF's rules read the same LaTeX (ADR 0017)."""


class FormulaVerdict(BaseModel):
    key: str
    fingerprint: str
    correct: bool
    """True: the converted LaTeX says what is printed."""
    latex: str | None = None
    """The right LaTeX, written or accepted by the reviewer; None when the converted one is
    correct, or when it was marked wrong and the right one is still to be written."""
    note: str = ""
    """What the reviewer says is wrong, for whoever writes the LaTeX."""
    reviewed_at: str
    """ISO 8601 time of the verdict."""

    @model_validator(mode="after")
    def _well_formed(self) -> FormulaVerdict:
        if self.latex is not None:
            if self.correct:
                raise ValueError("correct LaTeX needs no replacement")
            if not self.latex.strip() or "$" in self.latex:
                raise ValueError("write the formula's LaTeX, without $")
        return self


class FormulaProposal(BaseModel):
    """LaTeX prepared for a formula, for the reviewer to accept. Never used downstream."""

    key: str
    fingerprint: str
    """Of the converted formula it replaces: it lapses with it, as a verdict does."""
    latex: str
    note: str
    """What it changes, and why."""


def build_formula_registry(
    records: list[ClauseRecord], layer: TextLayer
) -> list[RegisteredFormula]:
    """Every converted formula that has a place on a page, in reading order."""
    registry: list[RegisteredFormula] = []
    used: set[str] = set()
    for record in records:
        formulas = [b for b in record.blocks if b.kind == "formula" and b.provenance]
        for order, block in enumerate(formulas, start=1):
            span = block.provenance[0]
            printed = layer.text_in(span.page, span.bbox).splitlines()
            number = next((line for line in reversed(printed) if FORMULA_NUMBER.match(line.strip())), None)
            key = f"Formula {number.strip()}" if number else ""
            if not key or key in used:
                key = f"{record.clause_id} #{order}"
            used.add(key)
            registry.append(
                RegisteredFormula(
                    key=key,
                    clause_id=record.clause_id,
                    page=span.page,
                    box=span.bbox,
                    latex=_bare(block.markdown),
                    source=block.source,
                    replaced=_bare(block.replaced),
                    agreed=block.agreed,
                )
            )
    return registry


def _bare(markdown: str) -> str:
    return markdown.strip().removeprefix("$$").removesuffix("$$").strip()


def fingerprint(formula: RegisteredFormula) -> str:
    """Page, box to 0.1 pt (ignoring rerun noise) and a hash of the converted LaTeX."""
    latex = hashlib.sha256(" ".join(formula.latex.split()).encode()).hexdigest()[:16]
    seen = [formula.page, [round(v, 1) for v in formula.box], latex]
    return hashlib.sha256(json.dumps(seen).encode()).hexdigest()[:16]


def load_formula_proposals(path: Path) -> dict[str, FormulaProposal]:
    if not path.exists():
        return {}
    return {
        p.key: p for p in (FormulaProposal.model_validate(d) for d in json.loads(path.read_text()))
    }


def load_formula_verdicts(path: Path) -> dict[str, FormulaVerdict]:
    if not path.exists():
        return {}
    return {
        v.key: v for v in (FormulaVerdict.model_validate(d) for d in json.loads(path.read_text()))
    }


def record_formula_verdict(path: Path, verdict: FormulaVerdict) -> None:
    """Store a verdict, replacing any earlier one for the same formula."""
    verdicts = load_formula_verdicts(path)
    verdicts[verdict.key] = verdict
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([v.model_dump() for _, v in sorted(verdicts.items())], indent=1, ensure_ascii=False)
        + "\n"
    )


def is_current(verdict: FormulaVerdict, formula: RegisteredFormula) -> bool:
    """Whether the verdict was made on this formula as it stands now."""
    return verdict.key == formula.key and verdict.fingerprint == fingerprint(formula)


def import_formula_verdicts(
    path: Path, entries: list[dict], registry: list[RegisteredFormula]
) -> tuple[list[str], list[str]]:
    """Store verdicts saved by the review page; skip those on changed or unknown formulas.

    Returns the keys imported and skipped.
    """
    formulas = {f.key: f for f in registry}
    imported, skipped = [], []
    for entry in entries:
        verdict = FormulaVerdict.model_validate(entry)
        formula = formulas.get(verdict.key)
        if formula is not None and is_current(verdict, formula):
            record_formula_verdict(path, verdict)
            imported.append(verdict.key)
        else:
            skipped.append(verdict.key)
    return imported, skipped


def formula_status(
    formula: RegisteredFormula, verdicts: dict[str, FormulaVerdict]
) -> ReviewStatus:
    verdict = verdicts.get(formula.key)
    if verdict is not None and is_current(verdict, formula):
        return "verified" if verdict.correct or verdict.latex else "wrong"
    if formula.agreed:
        return "agreed"
    return "unreviewed" if verdict is None else "stale"


def apply_formula_review(
    records: list[ClauseRecord],
    registry: list[RegisteredFormula],
    verdicts: dict[str, FormulaVerdict],
) -> list[ClauseRecord]:
    """The records with each Verified Formula marked, and the reviewer's LaTeX in place.

    Loose text the parser also read inside a Verified Formula's box is dropped: the LaTeX
    holds it, and what is left of it is stray brackets and signs.
    """
    verified = {
        (f.page, f.box): verdicts[f.key] if status == "verified" else None
        for f in registry
        if (status := formula_status(f, verdicts)) in TRUSTED
    }
    boxes = [Span(page=page, bbox=box) for page, box in verified]

    def reviewed(block: Block) -> Block | None:
        if block.kind == "text" and any(lies_in(block.provenance, box) for box in boxes):
            return None
        if block.kind != "formula" or not block.provenance:
            return block
        span = block.provenance[0]
        key = (span.page, span.bbox)
        if key not in verified:
            return block
        changes: dict = {"verified": True, "machine_transcribed": False}
        if (verdict := verified[key]) is not None and verdict.latex:
            changes |= {"markdown": f"$${verdict.latex.strip()}$$", "source": "reviewer"}
        return block.model_copy(update=changes)

    return [
        r.model_copy(update={"blocks": [kept for b in r.blocks if (kept := reviewed(b))]})
        for r in records
    ]
