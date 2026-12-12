"""``canary-score``: convert the Specification under each profile, score it, write metrics.

Raw docling output is cached under ``--out``; delete a profile's directory there to
reconvert it. Only the metrics file is meant to be committed (ADR 0001).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from canary.evaluation.gold import (
    Gold,
    GoldTable,
    load_or_create_gold,
    table_gold,
    write_checklist,
)
from canary.evaluation.reference import FigureRegion, Reference, load_figure_regions, load_reference
from canary.evaluation.scoring import (
    FigureLabels,
    best_table_accuracy,
    clause_structure,
    figure_crop_alignment,
    figure_gaps,
    figure_scores,
    figure_text_leakage,
    informative_recall,
    word_ratio,
)
from canary.conversion.adapters import docling
from canary.conversion.runner import (
    CONVERSION_CACHE,
    recorded_profiling,
    recorded_wall_seconds,
    run_docling,
)
from canary.conversion.clause_gate import converted_misses
from canary.conversion.export import write_records
from canary.conversion.figure_registry import build_registry
from canary.conversion.clause_headings import printed_headings
from canary.conversion.clause_numbering import check_numbering
from canary.conversion.figure_review import load_verdicts, review_status, verified_regions
from canary.conversion.formula_review import (
    build_formula_registry,
    formula_status,
    load_formula_verdicts,
)
from canary.conversion.profiles import DEFAULT_PROFILE, PROFILES, NamedProfile, lever
from canary.conversion.rebuild import rebuild_counts, rebuilt_records
from canary.conversion.records import FRONT_MATTER, ClauseRecord, Element, Span
from canary.conversion.scripts import traced_records
from canary.conversion.specification_profile import (
    DEFAULT_SPECIFICATION_PROFILE,
    FigureNumber,
    SpecificationProfile,
    load_specification_profile,
)
from canary.conversion.table_registry import RegisteredTable, build_table_registry
from canary.conversion.table_review import load_table_verdicts, table_status
from canary.conversion.text_layer import TextLayer, load_text_layer
from canary.conversion.text_review import load_miss_verdicts, miss_status
from canary.conversion.traceability import check_traceability, printed_captions

DEFAULT_PDF = Path("specs/local/ISO_11898_1_CAN_bus_link.pdf")
DEFAULT_OUT = CONVERSION_CACHE
DEFAULT_GOLD = Path("specs/local/gold/scoring-gold.json")
DEFAULT_METRICS = Path("metrics/conversion-scores.json")
DEFAULT_VERDICTS = Path("specs/local/gold/figure-review.json")
DEFAULT_TABLE_VERDICTS = Path("specs/local/gold/table-review.json")
DEFAULT_FORMULA_VERDICTS = Path("specs/local/gold/formula-review.json")
DEFAULT_EXPLANATIONS = Path("specs/local/gold/text-explanations.json")
DEFAULT_CONVERSION = Path("out/conversion")


@dataclass(frozen=True)
class Candidate:
    name: str
    settings: dict
    run: Callable[[Path, Path], object]
    load: Callable[[Path, SpecificationProfile], list[Element]]


def _docling_candidate(named: NamedProfile) -> Candidate:
    return Candidate(
        named.name,
        {"base": named.base, "lever": lever(named), "profile": named.profile.model_dump()},
        lambda pdf, work: run_docling(pdf, work, named.profile),
        docling.load_elements,
    )


CANDIDATES = [_docling_candidate(named) for named in PROFILES]


def traceability_scores(
    records: list[ClauseRecord],
    layer: TextLayer,
    regions: dict[FigureNumber, FigureRegion],
    verified_regions: list[Span],
    profile: SpecificationProfile,
) -> dict:
    """Nothing invented, nothing lost: misses before and after exclusions, and coverage."""
    counts = check_traceability(
        records,
        layer,
        profile,
        figure_captions=printed_captions(regions),
        figure_regions=verified_regions,
    ).counts()
    keep = ("misses_found", "misses", "coverage", "by_kind", "by_category", "substitutions")
    return {key: counts[key] for key in keep}


def table_scores(records: list[ClauseRecord], gold: list[GoldTable]) -> dict:
    """Cell accuracy on each Table part with gold, and its mean over those."""
    accuracy = {
        f"{t.name}, p. {t.page}": (
            round(best_table_accuracy(records, t.cells, page=t.page), 4) if t.cells else None
        )
        for t in gold
    }
    scored = [v for v in accuracy.values() if v is not None]
    return {
        "cell_accuracy": accuracy,
        "mean_cell_accuracy": round(sum(scored) / len(scored), 4) if scored else None,
    }


def score_candidate(
    records: list[ClauseRecord],
    reference: Reference,
    regions: dict[FigureNumber, FigureRegion],
    gold: Gold,
    tables: list[GoldTable],
    name: str,
    traceability: dict | None = None,
) -> dict:
    labels = {
        n: FigureLabels(page=r.page, words=r.label_words)
        for n, r in regions.items()
        if r.label_words
    }
    verdicts = [c.verdicts.get(name) for c in gold.crops]
    return {
        "clauses": clause_structure(records, reference.toc).model_dump(),
        "word_ratio": round(word_ratio(records, pdf_words=reference.body_words), 4),
        "informative_recall": round(informative_recall(records, reference.informative_per_page), 4),
        "figures": figure_scores(
            records, reference.figures, contents_ids={e.clause_id for e in reference.toc}
        ).model_dump(),
        "figure_gaps": figure_gaps(records, reference.figures).model_dump(),
        # Against the Figures located from their captions (``load_figure_regions``).
        "figure_crop_alignment": figure_crop_alignment(
            records, {n: (r.page, r.bbox) for n, r in regions.items() if r.bbox}
        ),
        # Not measurable when no Figure has label text in the PDF's text layer.
        "figure_text_leakage": figure_text_leakage(records, labels) if labels else None,
        "tables": table_scores(records, tables),
        "figure_crops": {
            "checked": sum(v is not None for v in verdicts),
            "complete": sum(v is True for v in verdicts),
            "of": len(verdicts),
        },
        "traceability": traceability,
    }


def _crop_for_checklist(records: list[ClauseRecord], number: FigureNumber, page: int) -> str | None:
    """The crop paired with this Figure's caption, else any uncaptioned crops on its page."""
    figures = [f for r in records for f in r.figures if f.crop_path]
    for f in figures:
        if f.number == number:
            return f.crop_path
    loose = [f.crop_path for f in figures if f.number is None and f.page == page]
    return f"uncaptioned crops on this page: {', '.join(map(str, loose))}" if loose else None


def _figure_review(regions: dict[FigureNumber, FigureRegion], verdicts_path: Path) -> dict:
    """How many Figures a human has verified (``canary-review``), out of all of them."""
    verdicts = load_verdicts(verdicts_path)
    statuses = {f.number: review_status(f, verdicts) for f in build_registry(regions, [])}
    counts = list(statuses.values())
    return {
        "verified": counts.count("verified"),
        "drawn_by_hand": sum(
            status == "verified" and verdicts[n].region is not None
            for n, status in statuses.items()
        ),
        "wrong": counts.count("wrong"),
        "stale": counts.count("stale"),
        "of": len(counts),
    }


def _default_records(
    workdir: Path, layer: TextLayer, profile: SpecificationProfile
) -> list[ClauseRecord]:
    """The default profile's records, whose Tables and formulas go to review, once converted."""
    if recorded_wall_seconds(workdir) is None:
        return []
    return rebuilt_records(docling.load_elements(workdir, profile), layer, profile)


def clause_numbering_counts(records: list[ClauseRecord], layer: TextLayer) -> dict:
    """The Clauses Conversion gives a record, the headings printed, and the faults between them."""
    return {
        "clause_records": sum(r.clause_id != FRONT_MATTER for r in records),
        "printed_headings": len(printed_headings(layer)),
        "faults": len(check_numbering(records, layer)) if records else None,
    }


def _table_review(registry: list[RegisteredTable], verdicts_path: Path) -> dict:
    """How many Table parts a human has verified (``canary-review``), out of all of them."""
    verdicts = load_table_verdicts(verdicts_path)
    statuses = {t.key: table_status(t, verdicts) for t in registry}
    counts = list(statuses.values())
    return {
        "verified": counts.count("verified"),
        "written_by_hand": sum(
            status == "verified" and verdicts[key].cells is not None
            for key, status in statuses.items()
        ),
        "wrong": counts.count("wrong"),
        "stale": counts.count("stale"),
        "of": len(counts),
    }


def formula_review_counts(
    records: list[ClauseRecord], layer: TextLayer, verdicts_path: Path
) -> dict:
    """How many formulas a human has verified (``canary-review``), out of all of them."""
    verdicts = load_formula_verdicts(verdicts_path)
    registry = build_formula_registry(records, layer)
    statuses = {f.key: formula_status(f, verdicts) for f in registry}
    counts = list(statuses.values())
    return {
        "verified": counts.count("verified"),
        "corrected": sum(
            status == "verified" and verdicts[key].latex is not None
            for key, status in statuses.items()
        ),
        "wrong": counts.count("wrong"),
        "stale": counts.count("stale"),
        "of": len(counts),
    }


def text_review_counts(conversion_dir: Path, explanations_path: Path) -> dict | None:
    """How many misses of the converted Specification a human has explained, out of all.

    ``must_fix`` counts those among the unexplained that were marked for repair. None
    without a current ``canary-convert`` run: only its misses go to Text review.
    """
    misses = converted_misses(conversion_dir)
    if misses is None:
        return None
    verdicts = load_miss_verdicts(explanations_path)
    statuses = [miss_status(m, verdicts) for m in misses]
    explained = statuses.count("explained")
    return {
        "explained": explained,
        "unexplained": len(statuses) - explained,
        "must_fix": statuses.count("must fix"),
        "of": len(statuses),
    }


def _round(value):
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {k: _round(v) for k, v in value.items()}
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, default=DEFAULT_PDF)
    parser.add_argument(
        "--specification-profile", type=Path, default=DEFAULT_SPECIFICATION_PROFILE,
        help="the Specification's house style",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--metrics", type=Path, default=DEFAULT_METRICS)
    parser.add_argument("--verdicts", type=Path, default=DEFAULT_VERDICTS)
    parser.add_argument("--table-verdicts", type=Path, default=DEFAULT_TABLE_VERDICTS)
    parser.add_argument("--formula-verdicts", type=Path, default=DEFAULT_FORMULA_VERDICTS)
    parser.add_argument("--explanations", type=Path, default=DEFAULT_EXPLANATIONS)
    parser.add_argument(
        "--conversion", type=Path, default=DEFAULT_CONVERSION, help="what canary-convert wrote"
    )
    parser.add_argument(
        "--only", nargs="+", choices=[c.name for c in CANDIDATES], help="run only these"
    )
    args = parser.parse_args(argv)

    if not args.pdf.exists():
        print(f"Specification PDF not found: {args.pdf} (see ADR 0001)", file=sys.stderr)
        return 2

    candidates = [c for c in CANDIDATES if not args.only or c.name in args.only]
    profile = load_specification_profile(args.specification_profile)
    reference = load_reference(args.pdf, profile)
    regions = load_figure_regions(args.pdf, profile)
    layer = load_text_layer(args.pdf)
    figure_regions = verified_regions(build_registry(regions, []), load_verdicts(args.verdicts))
    gold = load_or_create_gold(args.gold, [c.name for c in CANDIDATES])

    previous = json.loads(args.metrics.read_text()) if args.metrics.exists() else {}
    names = {c.name for c in CANDIDATES}
    results: dict = {k: v for k, v in previous.get("candidates", {}).items() if k in names}
    crop_paths: dict[str, dict[FigureNumber, str | None]] = {}
    for candidate in candidates:
        print(f"[{candidate.name}] converting (cached if already done)...", flush=True)
        candidate.run(args.pdf, args.out / candidate.name)
    # Table gold is the default profile's grids as reviewed, so it waits for that conversion.
    default_records = _default_records(args.out / DEFAULT_PROFILE, layer, profile)
    tables = build_table_registry(default_records, layer, profile)
    gold_tables = table_gold(tables, load_table_verdicts(args.table_verdicts))
    for candidate in CANDIDATES:
        workdir = args.out / candidate.name
        if candidate not in candidates and recorded_wall_seconds(workdir) is None:
            continue  # not selected and never finished converting
        records = traced_records(candidate.load(workdir, profile), layer, profile)
        write_records(records, workdir / "records")
        crop_paths[candidate.name] = {
            crop.figure: _crop_for_checklist(records, crop.figure, crop.page) for crop in gold.crops
        }
        results[candidate.name] = {
            "settings": candidate.settings,
            "wall_seconds": _round(recorded_wall_seconds(workdir)),
            "profiling": _round(recorded_profiling(workdir)),
            **score_candidate(
                records,
                reference,
                regions,
                gold,
                gold_tables,
                candidate.name,
                traceability_scores(records, layer, regions, figure_regions, profile),
            ),
        }

    write_checklist(args.gold.with_name("CHECKLIST.md"), gold, args.gold, regions, crop_paths)
    metrics = {
        "specification": {
            "source": args.pdf.name,
            "contents_clauses": len(reference.toc),
            "figure_captions": len(reference.figures),
            "informative_blocks": reference.informative_total,
            "figure_label_words_in_text_layer": sum(len(r.label_words) for r in regions.values()),
        },
        "figure_review": _figure_review(regions, args.verdicts),
        "table_review": _table_review(tables, args.table_verdicts),
        "rebuilt_from_pdf": rebuild_counts(default_records),
        "clause_numbering": clause_numbering_counts(default_records, layer),
        "formula_review": formula_review_counts(default_records, layer, args.formula_verdicts),
        "text_review": text_review_counts(args.conversion, args.explanations),
        "candidates": _round(results),
    }
    args.metrics.parent.mkdir(parents=True, exist_ok=True)
    args.metrics.write_text(json.dumps(metrics, indent=2) + "\n")
    print(f"Wrote {args.metrics}; gold checklist at {args.gold.with_name('CHECKLIST.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
