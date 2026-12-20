"""``bvp-bundle``: write the Clause bundle Mining reads for each Clause.

Reads what ``bvp-convert`` wrote and the human reviews, and writes ``out/bundles/``: for
each Clause that passes the Clause gate, a JSON bundle and the same as Markdown for the
mining agent. A Clause the gate refuses gets no bundle, and is reported with the reasons.
The bundles derive from the licensed Specification and stay under ``out/`` (ADR 0001).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

from bvp.conversion.clause_gate import (
    CLAUSES_JSON,
    NUMBERING_JSON,
    TRACEABILITY_JSON,
    RefusedClauses,
    open_gate,
)
from bvp.conversion.cli import (
    DEFAULT_EXPLANATIONS,
    DEFAULT_FORMULA_VERDICTS,
    DEFAULT_TABLE_VERDICTS,
    DEFAULT_VERDICTS,
    FIGURE_CROPS_JSON,
    FORMULAS_JSON,
    TABLES_JSON,
)
from bvp.conversion.cli import DEFAULT_OUT as DEFAULT_CONVERSION
from bvp.conversion.figure_crops import FigureCrop, load_verified_crops
from bvp.conversion.specification_profile import recorded_specification_profile
from bvp.mining.bundles import build_bundles
from bvp.mining.render import clear_bundles, write_bundles
from bvp.paths import resolve_workspace

DEFAULT_OUT = Path("out/bundles")


def main(argv: list[str] | None = None) -> int:
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--conversion", type=Path, default=ws.conversion)
    parser.add_argument("--verdicts", type=Path, default=ws.figure_verdicts)
    parser.add_argument("--table-verdicts", type=Path, default=ws.table_verdicts)
    parser.add_argument("--formula-verdicts", type=Path, default=ws.formula_verdicts)
    parser.add_argument("--explanations", type=Path, default=ws.text_explanations)
    parser.add_argument("--out", type=Path, default=ws.bundles)
    args = parser.parse_args(argv)

    records_dir = args.conversion / "records"
    if not (records_dir / CLAUSES_JSON).exists():
        print(f"No conversion in {args.conversion}: run bvp-convert first", file=sys.stderr)
        return 2

    ws.ensure_gitignore_for(args.out)
    clear_bundles(args.out)  # first, so that none outlives what let it through the gate
    profile = recorded_specification_profile(args.conversion)
    if profile is None:
        print(
            f"No Specification profile in {args.conversion}: run bvp-convert again",
            file=sys.stderr,
        )
        return 2
    try:
        gate = open_gate(
            records_dir,
            args.conversion / TRACEABILITY_JSON,
            args.explanations,
            args.conversion / TABLES_JSON,
            args.table_verdicts,
            args.conversion / FORMULAS_JSON,
            args.formula_verdicts,
            args.conversion / NUMBERING_JSON,
        )
    except RefusedClauses as refusal:
        print(f"No bundles written: {refusal}", file=sys.stderr)
        return 1
    verified, unverified = load_verified_crops(args.conversion / FIGURE_CROPS_JSON, args.verdicts)
    bundles, refused = build_bundles(
        gate, _relative_to(args.out, verified), _relative_to(args.out, unverified), profile
    )
    write_bundles(bundles, args.out)

    print(f"{len(bundles)} of {len(bundles) + len(refused)} Clauses bundled.")
    for clause in refused:
        print(f"Refused, no bundle: {clause.clause_id}")
        for reason in clause.reasons:
            print(f"  {reason}")
    context = Counter(
        kind
        for bundle in bundles.values()
        for kind in ("clauses", "tables", "figures", "omitted")
        for _ in getattr(bundle, kind)
    )
    print(
        f"Context: {context['clauses']} Clauses, {context['tables']} Tables and "
        f"{context['figures']} Figures referred to; {context['omitted']} items omitted."
    )
    for bundle in bundles.values():
        for omission in bundle.omitted:
            print(f"  {bundle.clause.clause_id}: {omission.reference}: {omission.reason}")
    print(f"Wrote {args.out}")
    return 0


def _relative_to(directory: Path, crops: list[FigureCrop]) -> list[FigureCrop]:
    """The crops with their files, verified or provisional, relative to ``directory``."""

    def relative(file: str | None) -> str | None:
        return file and Path(os.path.relpath(file, directory)).as_posix()

    return [
        crop.model_copy(
            update={
                "crop_path": relative(crop.crop_path),
                "provisional_path": relative(crop.provisional_path),
            }
        )
        for crop in crops
    ]
