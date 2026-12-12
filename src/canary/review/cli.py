"""``canary-review``: build the Figure registry and write the Figure review page.

Open ``out/review/index.html`` in a browser to review; press Save there, then load
the downloaded verdicts with ``--import``. For remote review during development,
``--serve`` serves the page on a private address and saves verdicts as they are made.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from canary.conversion.adapters import docling
from canary.conversion.runner import CONVERSION_CACHE
from canary.conversion.clauses import build_clause_records
from canary.conversion.figure_registry import RegisteredFigure, build_registry
from canary.conversion.figure_regions import load_figure_regions
from canary.conversion.figure_review import (
    import_verdicts,
    load_verdicts,
    review_status,
)
from canary.conversion.profiles import DEFAULT_PROFILE
from canary.review.page import write_review_page

DEFAULT_PDF = Path("specs/local/ISO_11898_1_CAN_bus_link.pdf")
DEFAULT_DOCLING = CONVERSION_CACHE / DEFAULT_PROFILE
DEFAULT_OUT = Path("out/review")
DEFAULT_VERDICTS = Path("specs/local/gold/figure-review.json")


def registry_for(pdf: Path, docling_workdir: Path) -> list[RegisteredFigure]:
    """The registry, with docling's agreement if its conversion is cached."""
    records = (
        build_clause_records(docling.load_elements(docling_workdir))
        if (docling_workdir / docling.DOCLING_JSON).exists()
        else []
    )
    return build_registry(load_figure_regions(pdf), records)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, default=DEFAULT_PDF)
    parser.add_argument("--docling", type=Path, default=DEFAULT_DOCLING)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--verdicts", type=Path, default=DEFAULT_VERDICTS)
    parser.add_argument("--import", dest="imported", type=Path, help="verdicts saved by the page")
    parser.add_argument("--serve", action="store_true", help="serve for remote review (dev only)")
    parser.add_argument("--host", default="127.0.0.1", help="a private address, never public")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)

    if not args.pdf.exists():
        print(f"Specification PDF not found: {args.pdf} (see ADR 0001)", file=sys.stderr)
        return 2

    registry = registry_for(args.pdf, args.docling)
    if args.imported:
        imported, skipped = import_verdicts(
            args.verdicts, json.loads(args.imported.read_text()), registry
        )
        print(f"Imported {len(imported)} verdicts.")
        if skipped:
            print(f"Skipped verdicts on changed Figures, review them again: {skipped}")
    (args.out).mkdir(parents=True, exist_ok=True)
    (args.out / "registry.json").write_text(
        json.dumps([f.model_dump() for f in registry], indent=1) + "\n"
    )
    verdicts = load_verdicts(args.verdicts)
    index = write_review_page(args.pdf, registry, verdicts, args.out)
    statuses = [review_status(f, verdicts) for f in registry]
    print(
        f"{len(registry)} Figures: {statuses.count('verified')} verified, "
        f"{statuses.count('wrong')} wrong, {statuses.count('stale')} to recheck, "
        f"{statuses.count('unreviewed')} unreviewed; "
        f"{sum(not f.docling_agrees for f in registry)} flagged by docling disagreement."
    )
    print(f"Review page: {index.resolve()}")

    if args.serve:
        from canary.review.server import make_server

        server = make_server(
            args.out,
            args.verdicts,
            figures={f.number: f for f in registry},
            host=args.host,
            port=args.port,
        )
        print(f"Serving on http://{args.host}:{args.port}/ (Ctrl-C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
