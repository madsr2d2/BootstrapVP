"""``bvp-chunks``: assemble the Chunks a model derives Requirements from (ADR 0012).

Reads the Clause bundles and writes ``out/chunks/``: each Chunk as Markdown for the model,
and as JSON with the text behind every ID a Requirement may cite. Held-back Clauses are in none,
nor are the Tables and Figures printed in them.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from bvp.conversion.cli import DEFAULT_OUT as DEFAULT_CONVERSION
from bvp.conversion.specification_profile import recorded_specification_profile
from bvp.mining.bundles import BundleFigure, load_bundles
from bvp.mining.chunks import build_chunks
from bvp.mining.cli import DEFAULT_OUT as DEFAULT_BUNDLES
from bvp.mining.glossary import build_glossary, uses_glossary
from bvp.mining.grounding import Citable
from bvp.mining.held_back import DEFAULT_HELD_BACK, read_held_back
from bvp.mining.render import clear_bundles, write_chunks
from bvp.mining.sources import CHUNK_DEPENDENCIES_JSON, build_source_map
from bvp.paths import resolve_workspace

DEFAULT_OUT = Path("out/chunks")
DEFAULT_CHARACTERS = 15000


def main(argv: list[str] | None = None) -> int:
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--characters",
        type=int,
        default=DEFAULT_CHARACTERS,
        help="a Chunk's own text, at most; a longer Clause is a Chunk of its own",
    )
    parser.add_argument("--bundles", type=Path, default=ws.bundles)
    parser.add_argument("--conversion", type=Path, default=ws.conversion)
    parser.add_argument("--held-back", type=Path, default=ws.held_back)
    parser.add_argument("--out", type=Path, default=ws.chunks)
    args = parser.parse_args(argv)
    ws.ensure_gitignore_for(args.out)
    clear_bundles(args.out)  # first, so that none outlives the bundles it came from
    (args.out / "glossary.md").unlink(missing_ok=True)
    try:
        if not ws.legacy and args.held_back == ws.held_back and not args.held_back.exists():
            held_back: frozenset[str] = frozenset()
        else:
            held_back = read_held_back(args.held_back)
        bundles = load_bundles(args.bundles)
        profile = recorded_specification_profile(args.conversion)
        if not bundles:
            raise ValueError(f"no Clause bundles in {args.bundles}: run bvp-bundle first")
        if profile is None:
            raise ValueError(f"no Specification profile in {args.conversion}: run bvp-convert")
    except (OSError, ValueError) as error:
        print(f"Nothing written: {error}", file=sys.stderr)
        return 2

    chunks = build_chunks(bundles, held_back, profile, args.characters)
    shown = {clause_id: bundle for clause_id, bundle in bundles.items() if clause_id not in held_back}
    glossary = build_glossary(shown, profile)
    for chunk in chunks:
        chunk.figures = [_relative(f, args.bundles, args.out) for f in chunk.figures]
        for clause in chunk.clauses:
            clause.figures = [_relative(f, args.bundles, args.out) for f in clause.figures]
        for clause in chunk.context:
            clause.figures = [_relative(f, args.bundles, args.out) for f in clause.figures]
        if uses_glossary([c.clause_id for c in chunk.clauses], glossary):
            chunk.glossary_fingerprint = glossary.fingerprint
    paths = write_chunks(chunks, profile.normative_vocabulary, args.out, glossary)
    glossary_path = args.out / "glossary.md"
    if glossary.available:
        glossary_path.write_text(glossary.markdown)
    citable = Citable(chunks, profile.normative_vocabulary)
    source_map = build_source_map(
        chunks, citable.fingerprints, pages={label: page for label, page in citable.context.items()}
    )
    args.conversion.mkdir(parents=True, exist_ok=True)
    (args.conversion / CHUNK_DEPENDENCIES_JSON).write_text(
        json.dumps(source_map, indent=1, ensure_ascii=False) + "\n"
    )

    for path, chunk in zip(paths, chunks, strict=True):
        empty = "" if chunk.evidence else "; nothing in it binds"
        print(
            f"{path.name}: {len(chunk.clauses)} Clauses, {len(chunk.evidence)} citable, "
            f"{len(chunk.figures)} Figures, {len(path.read_text())} characters{empty}"
        )
    held = [i for i in bundles if i in held_back]
    print(f"{sum(len(c.clauses) for c in chunks)} of {len(bundles)} Clauses in {len(chunks)} Chunks.")
    if glossary.available:
        headings = ", ".join(glossary.headings)
        print(
            f"Glossary: {len(glossary.clauses)} clauses ({headings}), "
            f"{len(glossary.markdown)} characters; wrote {glossary_path}"
        )
    print(f"Held back: {', '.join(held) or 'none'}")
    print(f"Wrote {args.out}")
    return 0


def _relative(figure: BundleFigure, bundles: Path, out: Path) -> BundleFigure:
    crop = os.path.relpath(bundles / figure.crop_path, out)
    return figure.model_copy(update={"crop_path": Path(crop).as_posix()})


if __name__ == "__main__":
    raise SystemExit(main())
