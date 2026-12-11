"""``canary-convert``: convert a Specification under the default Conversion profile.

Writes ``out/conversion/``: the clause records (Markdown plus ``clauses.json``), each
Figure pinned to its Verified Figure's crop, and ``figure-crops.json`` with every
crop's provenance. Figures must first be verified with ``canary-review``. Everything
written derives from the licensed Specification and stays under ``out/`` (ADR 0001).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from collections import Counter
from pathlib import Path

from canary.bakeoff.runners import PROFILE_JSON, run_docling
from canary.conversion.adapters import docling
from canary.conversion.clauses import build_clause_records
from canary.conversion.export import write_records
from canary.conversion.figure_crops import cut_figure_crops, pin_figure_crops, write_figure_crops
from canary.conversion.figure_registry import build_registry
from canary.conversion.figure_regions import load_figure_regions
from canary.conversion.figure_review import load_verdicts
from canary.conversion.profiles import DEFAULT_PROFILE, profile_named

DEFAULT_PDF = Path("specs/local/ISO_11898_1_CAN_bus_link.pdf")
DEFAULT_DOCLING = Path("out/bakeoff") / DEFAULT_PROFILE
DEFAULT_OUT = Path("out/conversion")
DEFAULT_VERDICTS = Path("specs/local/gold/figure-review.json")
FIGURE_CROPS_JSON = "figure-crops.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, default=DEFAULT_PDF)
    parser.add_argument("--docling", type=Path, default=DEFAULT_DOCLING, help="conversion cache")
    parser.add_argument("--verdicts", type=Path, default=DEFAULT_VERDICTS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    if not args.pdf.exists():
        print(f"Specification PDF not found: {args.pdf} (see ADR 0001)", file=sys.stderr)
        return 2

    run_docling(args.pdf, args.docling, profile_named(DEFAULT_PROFILE).profile)
    records = build_clause_records(docling.load_elements(args.docling))
    registry = build_registry(load_figure_regions(args.pdf), records)
    crops = cut_figure_crops(
        args.pdf, registry, load_verdicts(args.verdicts), args.out / "figure-crops"
    )
    pinned, unplaced = pin_figure_crops(records, crops)

    write_records(pinned, args.out / "records")
    write_figure_crops(crops, args.out / FIGURE_CROPS_JSON)
    shutil.copy(args.docling / PROFILE_JSON, args.out / PROFILE_JSON)

    verified = [c for c in crops if c.verified]
    sources = Counter(c.source for c in verified)
    print(f"{len(verified)} of {len(crops)} Figures verified and cropped ({dict(sources)}).")
    if len(verified) < len(crops):
        print(f"Not verified, no crop: {[c.number for c in crops if not c.verified]}")
    if unplaced:
        print(f"Cropped, but missing from the parser's clause records: {unplaced}")
    print(f"Wrote {args.out}")
    return 0
