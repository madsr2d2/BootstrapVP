"""``canary-convert``: convert a Specification under the default Conversion profile.

Writes ``out/conversion/``: the clause records (Markdown plus ``clauses.json``), each
Figure pinned to its Verified Figure's crop, ``figure-crops.json`` with every
crop's provenance, and ``traceability.json`` listing every Traceability miss
(converted text invented or lost against the PDF's text layer), with its Clause. Figures must first be verified with ``canary-review``. Everything
written derives from the licensed Specification and stays under ``out/`` (ADR 0001).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from collections import Counter
from pathlib import Path

from canary.conversion.runner import CONVERSION_CACHE, PROFILE_JSON, run_docling
from canary.conversion.adapters import docling
from canary.conversion.clause_gate import load_explanations, unexplained, write_traceability
from canary.conversion.clauses import build_clause_records
from canary.conversion.export import write_records
from canary.conversion.figure_crops import cut_figure_crops, pin_figure_crops, write_figure_crops
from canary.conversion.figure_registry import build_registry
from canary.conversion.figure_regions import load_figure_regions
from canary.conversion.figure_review import load_verdicts, verified_regions
from canary.conversion.profiles import DEFAULT_PROFILE, profile_named
from canary.conversion.text_layer import load_text_layer
from canary.conversion.traceability import check_traceability, printed_captions, with_formula_text

DEFAULT_PDF = Path("specs/local/ISO_11898_1_CAN_bus_link.pdf")
DEFAULT_DOCLING = CONVERSION_CACHE / DEFAULT_PROFILE
DEFAULT_OUT = Path("out/conversion")
DEFAULT_VERDICTS = Path("specs/local/gold/figure-review.json")
DEFAULT_EXPLANATIONS = Path("specs/local/gold/text-explanations.json")
FIGURE_CROPS_JSON = "figure-crops.json"
TRACEABILITY_JSON = "traceability.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, default=DEFAULT_PDF)
    parser.add_argument("--docling", type=Path, default=DEFAULT_DOCLING, help="conversion cache")
    parser.add_argument("--verdicts", type=Path, default=DEFAULT_VERDICTS)
    parser.add_argument("--explanations", type=Path, default=DEFAULT_EXPLANATIONS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    if not args.pdf.exists():
        print(f"Specification PDF not found: {args.pdf} (see ADR 0001)", file=sys.stderr)
        return 2

    run_docling(args.pdf, args.docling, profile_named(DEFAULT_PROFILE).profile)
    records = build_clause_records(docling.load_elements(args.docling))
    regions = load_figure_regions(args.pdf)
    registry = build_registry(regions, records)
    verdicts = load_verdicts(args.verdicts)
    crops = cut_figure_crops(args.pdf, registry, verdicts, args.out / "figure-crops")
    pinned, unplaced = pin_figure_crops(records, crops)
    layer = load_text_layer(args.pdf)
    pinned = with_formula_text(pinned, layer)
    report = check_traceability(
        pinned,
        layer,
        figure_captions=printed_captions(regions),
        figure_regions=verified_regions(registry, verdicts),
    )
    explanations = load_explanations(args.explanations)

    write_records(pinned, args.out / "records")
    write_traceability(report, args.out / TRACEABILITY_JSON, args.out / "records", explanations)
    write_figure_crops(crops, args.out / FIGURE_CROPS_JSON)
    shutil.copy(args.docling / PROFILE_JSON, args.out / PROFILE_JSON)

    verified = [c for c in crops if c.verified]
    sources = Counter(c.source for c in verified)
    print(f"{len(verified)} of {len(crops)} Figures verified and cropped ({dict(sources)}).")
    if len(verified) < len(crops):
        print(f"Not verified, no crop: {[c.number for c in crops if not c.verified]}")
    if unplaced:
        print(f"Cropped, but missing from the parser's clause records: {unplaced}")
    counts = report.counts()
    open_misses = unexplained(report.misses, explanations)
    lapsed = len(set(explanations) - {m.fingerprint for m in report.misses})
    print(
        f"Traceability: {counts['misses']} misses ({counts['misses_found']} before exclusions), "
        f"{len(open_misses)} unexplained, coverage {counts['coverage']:.4f}; "
        f"by category {counts['by_category']}."
    )
    if lapsed:
        print(f"{lapsed} text explanations lapsed: their misses changed or are gone.")
    print(f"Wrote {args.out}")
    return 0
