"""The tabs of the review page: what each one reviews, and where its verdicts are kept.

The page, the server and ``--import`` handle every tab the same way through
``ReviewTab``; only the cards (``page``) and how the page draws them differ.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from canary.conversion import figure_review, formula_review, table_review, text_review
from canary.conversion.figure_registry import RegisteredFigure
from canary.conversion.formula_review import RegisteredFormula
from canary.conversion.specification_profile import figure_order
from canary.conversion.table_registry import RegisteredTable
from canary.conversion.traceability import Miss


@dataclass(frozen=True)
class ReviewTab[V: BaseModel]:
    id: str
    """Names the tab in the page and its verdicts in the server's API."""
    parse: Callable[[bytes | str], V]
    """Reads one verdict as JSON; raises pydantic's ``ValidationError``."""
    is_current: Callable[[V], bool]
    """Whether the verdict was made on the item as it stands now."""
    load: Callable[[], list[V]]
    record: Callable[[V], None]
    import_saved: Callable[[list[dict]], tuple[list, list]]
    """Stores verdicts saved by the page; returns the items imported and skipped."""
    own_field: str
    """A field only this tab's verdicts have: tells which tab a saved file came from."""


def figure_tab(path: Path, registry: list[RegisteredFigure]) -> ReviewTab[figure_review.Verdict]:
    figures = {f.number: f for f in registry}
    return ReviewTab(
        id="figures",
        parse=figure_review.Verdict.model_validate_json,
        is_current=lambda v: v.number in figures
        and figure_review.is_current(v, figures[v.number]),
        load=lambda: sorted(
            figure_review.load_verdicts(path).values(), key=lambda v: figure_order(v.number)
        ),
        record=lambda v: figure_review.record_verdict(path, v),
        import_saved=lambda entries: figure_review.import_verdicts(path, entries, registry),
        own_field="number",
    )


def table_tab(path: Path, registry: list[RegisteredTable]) -> ReviewTab[table_review.TableVerdict]:
    tables = {t.key: t for t in registry}
    return ReviewTab(
        id="tables",
        parse=table_review.TableVerdict.model_validate_json,
        is_current=lambda v: v.key in tables and table_review.is_current(v, tables[v.key]),
        load=lambda: [v for _, v in sorted(table_review.load_table_verdicts(path).items())],
        record=lambda v: table_review.record_table_verdict(path, v),
        import_saved=lambda entries: table_review.import_table_verdicts(path, entries, registry),
        own_field="cells",
    )


def formula_tab(
    path: Path, registry: list[RegisteredFormula]
) -> ReviewTab[formula_review.FormulaVerdict]:
    formulas = {f.key: f for f in registry}
    return ReviewTab(
        id="formulas",
        parse=formula_review.FormulaVerdict.model_validate_json,
        is_current=lambda v: v.key in formulas
        and formula_review.is_current(v, formulas[v.key]),
        load=lambda: list(formula_review.load_formula_verdicts(path).values()),
        record=lambda v: formula_review.record_formula_verdict(path, v),
        import_saved=lambda entries: formula_review.import_formula_verdicts(path, entries, registry),
        own_field="latex",
    )


def miss_tab(path: Path, misses: list[Miss]) -> ReviewTab[text_review.MissVerdict]:
    current = {m.fingerprint for m in misses}
    return ReviewTab(
        id="texts",
        parse=text_review.MissVerdict.model_validate_json,
        is_current=lambda v: v.fingerprint in current,
        load=lambda: list(text_review.load_miss_verdicts(path).values()),
        record=lambda v: text_review.record_miss_verdict(path, v),
        import_saved=lambda entries: text_review.import_miss_verdicts(path, entries, misses),
        own_field="must_fix",
    )
