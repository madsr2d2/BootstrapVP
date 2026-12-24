"""``bvp-convert``: convert a Specification under the default Conversion profile.

Its house style is read from its Specification profile, ISO 11898-1's unless another is given.

Writes ``out/conversion/``: the clause records (Markdown plus ``clauses.json``), each
Figure pinned to its Verified Figure's crop and each Verified Table's grid in place,
``figure-crops.json`` with every crop's provenance, ``tables.json`` with every Table part
and its review, ``formulas.json`` with the same for formulas, ``numbering.json`` with every
fault in the Clause numbering against the PDF, and ``traceability.json`` listing every Traceability miss (converted text
invented or lost against the PDF's text layer), with its Clause and what was decided on it.
Misses that can be repaired mechanically are, and the repair is recorded (``repairs``).
Figures, Tables and formulas are verified, and misses explained, with ``bvp-review``. Everything
written derives from the licensed Specification and stays under ``out/`` (ADR 0001).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from collections import Counter
from pathlib import Path

from bvp.conversion.runner import CONVERSION_CACHE, PROFILE_JSON, run_docling
from bvp.conversion.adapters import docling, pymupdf as pymupdf_adapter
from bvp.conversion.clause_gate import (
    NUMBERING_JSON,
    TRACEABILITY_JSON,
    write_formula_review,
    write_numbering,
    write_table_review,
    write_traceability,
)
from bvp.conversion.clause_numbering import check_numbering
from bvp.conversion.export import write_records
from bvp.conversion.figure_crops import cut_figure_crops, pin_figure_crops, write_figure_crops
from bvp.conversion.figure_registry import build_registry
from bvp.conversion.figure_regions import load_figure_regions
from bvp.conversion.figure_review import TRUSTED, load_verdicts, verified_regions
from bvp.conversion.formula_review import (
    apply_formula_review,
    build_formula_registry,
    formula_status,
    load_formula_verdicts,
)
from bvp.conversion.profile_tools import check_profile
from bvp.conversion.profiles import DEFAULT_PROFILE, profile_named
from bvp.conversion.rebuild import rebuild_counts, rebuilt_records
from bvp.conversion.records import FRONT_MATTER
from bvp.conversion.repairs import repair_counts, repair_misses, without_running_lines
from bvp.conversion.specification_profile import (
    DEFAULT_SPECIFICATION_PROFILE,
    load_specification_profile,
    record_specification_profile,
)
from bvp.conversion.table_registry import attach_table_captions, build_table_registry
from bvp.conversion.table_review import (
    apply_table_review,
    load_table_verdicts,
    table_status,
    table_grid_regions,
)
from bvp.conversion.text_layer import load_text_layer
from bvp.conversion.text_review import load_miss_verdicts, miss_status
from bvp.conversion.traceability import check_traceability, printed_captions, with_formula_text
from bvp.paths import resolve_workspace

DEFAULT_PDF = Path("specs/local/ISO_11898_1_CAN_bus_link.pdf")
DEFAULT_DOCLING = CONVERSION_CACHE / DEFAULT_PROFILE
DEFAULT_OUT = Path("out/conversion")
DEFAULT_VERDICTS = Path("specs/local/gold/figure-review.json")
DEFAULT_TABLE_VERDICTS = Path("specs/local/gold/table-review.json")
DEFAULT_FORMULA_VERDICTS = Path("specs/local/gold/formula-review.json")
DEFAULT_EXPLANATIONS = Path("specs/local/gold/text-explanations.json")
FIGURE_CROPS_JSON = "figure-crops.json"
TABLES_JSON = "tables.json"
FORMULAS_JSON = "formulas.json"


def main(argv: list[str] | None = None) -> int:
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, default=ws.active_pdf())
    parser.add_argument(
        "--specification-profile", type=Path, default=ws.active_profile(),
        help="the Specification's house style",
    )
    parser.add_argument(
        "--backend",
        choices=("pymupdf", "docling"),
        default="pymupdf",
        help="PDF layout backend: pymupdf (fast, zero-ML default) or docling (requires --extra convert)",
    )
    parser.add_argument("--docling", type=Path, default=ws.docling, help="docling conversion cache")
    parser.add_argument("--verdicts", type=Path, default=ws.figure_verdicts)
    parser.add_argument("--table-verdicts", type=Path, default=ws.table_verdicts)
    parser.add_argument("--formula-verdicts", type=Path, default=ws.formula_verdicts)
    parser.add_argument("--explanations", type=Path, default=ws.text_explanations)
    parser.add_argument("--out", type=Path, default=ws.conversion)
    args = parser.parse_args(argv)

    if args.pdf is None:
        print(
            "No Specification PDF given. Pass --pdf <spec.pdf> or run `bvp profile draft <spec.pdf> --out ...`.",
            file=sys.stderr,
        )
        return 2
    if not args.pdf.exists():
        print(f"Specification PDF not found: {args.pdf} (see ADR 0001)", file=sys.stderr)
        return 2
    if args.specification_profile is None:
        print(
            "No Specification profile given. Pass --specification-profile <profile.toml> "
            "or run `bvp profile draft <spec.pdf> --out ...`.",
            file=sys.stderr,
        )
        return 2

    profile = load_specification_profile(args.specification_profile)
    ws.ensure_gitignore_for(args.out, args.docling)
    if not ws.legacy and ws.contains(args.out):
        ws.save_state(pdf=args.pdf, specification_profile=args.specification_profile)
    layer = load_text_layer(args.pdf)
    for warning in check_profile(layer, profile).warnings:
        print(f"Profile warning: {warning}")
    if args.backend == "docling":
        run_docling(args.pdf, args.docling, profile_named(DEFAULT_PROFILE).profile)
        elements = docling.load_elements(args.docling, profile)
    else:
        elements = pymupdf_adapter.load_elements(args.pdf, layer, profile)
    records = attach_table_captions(
        rebuilt_records(elements, layer, profile),
        layer,
        profile,
    )
    regions = load_figure_regions(args.pdf, profile)
    registry = build_registry(regions, records)
    verdicts = load_verdicts(args.verdicts)
    crops = cut_figure_crops(args.pdf, registry, verdicts, args.out / "figure-crops")
    captions = printed_captions(regions)
    own, running = without_running_lines(records, layer, profile)
    repaired = repair_misses(own, layer, captions, profile)
    pinned, unplaced = pin_figure_crops(repaired, crops)
    tables = build_table_registry(pinned, layer, profile)
    table_verdicts = load_table_verdicts(args.table_verdicts)
    pinned = with_formula_text(
        apply_table_review(pinned, tables, table_verdicts, profile), layer
    )
    formulas = build_formula_registry(pinned, layer)
    formula_verdicts = load_formula_verdicts(args.formula_verdicts)
    pinned = apply_formula_review(pinned, formulas, formula_verdicts)
    report = check_traceability(
        pinned,
        layer,
        profile,
        figure_captions=captions,
        figure_regions=verified_regions(registry, verdicts),
        table_regions=table_grid_regions(tables, table_verdicts),
    )
    faults = check_numbering(pinned, layer)
    miss_verdicts = load_miss_verdicts(args.explanations)

    write_records(pinned, args.out / "records")
    write_traceability(report, args.out / TRACEABILITY_JSON, args.out / "records", miss_verdicts)
    write_table_review(tables, table_verdicts, args.out / TABLES_JSON, args.out / "records")
    write_formula_review(
        formulas, formula_verdicts, args.out / FORMULAS_JSON, args.out / "records"
    )
    write_numbering(faults, args.out / NUMBERING_JSON, args.out / "records")
    write_figure_crops(crops, args.out / FIGURE_CROPS_JSON)
    if args.backend == "docling" and (args.docling / PROFILE_JSON).exists():
        shutil.copy(args.docling / PROFILE_JSON, args.out / PROFILE_JSON)
    record_specification_profile(profile, args.out)

    numbered = sum(r.clause_id != FRONT_MATTER for r in pinned)
    print(f"{numbered} Clause records; {len(faults)} Numbering faults against the PDF.")
    for fault in faults:
        print(f"  Not for Mining: {fault.clause_id} {fault.reason}")
    verified = [c for c in crops if c.verified]
    agreed = sum(c.agreed for c in verified)
    print(
        f"{len(verified)} of {len(crops)} Figures trusted and cropped: "
        f"{len(verified) - agreed} verified, {agreed} agreed on by docling and the caption."
    )
    if len(verified) < len(crops):
        provisional = [c.number for c in crops if not c.verified and c.provisional_path]
        uncut = [c.number for c in crops if not c.verified and not c.provisional_path]
        if provisional:
            print(f"To verify where Requirements cite them, cropped provisionally: {provisional}")
        if uncut:
            print(f"Not verified, no region found, no crop: {uncut}")
    if unplaced:
        print(f"Cropped, but missing from the parser's clause records: {unplaced}")
    statuses = {t.key: table_status(t, table_verdicts) for t in tables}
    unverified = [key for key, status in statuses.items() if status not in TRUSTED]
    agreed = sum(status == "agreed" for status in statuses.values())
    print(
        f"{len(tables) - len(unverified)} of {len(tables)} Tables trusted: "
        f"{len(tables) - len(unverified) - agreed} verified, {agreed} agreed on by docling and the PDF."
    )
    if unverified:
        print(f"To verify where Requirements cite them: {unverified}")
    if missing := [t.key for t in tables if not t.grid]:
        print(f"Tables with no converted grid: {missing}")
    judged = {f.key: formula_status(f, formula_verdicts) for f in formulas}
    unread = [key for key, status in judged.items() if status not in TRUSTED]
    agreed = sum(status == "agreed" for status in judged.values())
    print(
        f"{len(formulas) - len(unread)} of {len(formulas)} formulas trusted: "
        f"{len(formulas) - len(unread) - agreed} verified, {agreed} agreed on by docling and the PDF."
    )
    if unread:
        print(f"To verify where Requirements cite them: {unread}")
    rebuilt = rebuild_counts(records)
    print(
        f"Rebuilt from the PDF: {rebuilt['formulas_rebuilt']} of {rebuilt['formulas']} formulas, "
        f"and {rebuilt['tables_rebuilt']} Tables the parser read differently."
    )
    print(f"Running headers and footers left out of the text: {dict(running)}.")
    print(f"Figures printed sideways, turned upright: {[c.number for c in crops if c.turned]}.")
    print(f"Repaired from the text layer: {dict(repair_counts(pinned))}.")
    counts = report.counts()
    decided = Counter(miss_status(m, miss_verdicts) for m in report.misses)
    lapsed = len(set(miss_verdicts) - {m.fingerprint for m in report.misses})
    print(
        f"Traceability: {counts['misses']} misses ({counts['misses_found']} before exclusions), "
        f"{decided['explained']} explained, {decided['must fix']} to fix, "
        f"{decided['undecided']} undecided, coverage {counts['coverage']:.4f}; "
        f"by category {counts['by_category']}."
    )
    if lapsed:
        print(f"{lapsed} decisions on text misses lapsed: the misses changed or are gone.")
    print(f"Wrote {args.out}")
    return 0
