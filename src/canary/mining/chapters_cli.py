"""``canary-chapters``: assemble the Chapters a model derives Requirements from (ADR 0012).

Reads the Clause bundles and writes ``out/chapters/``: each Chapter as Markdown for the model,
and as JSON with the text behind every ID a Requirement may cite. Held-back Clauses are in none,
nor are the Tables and Figures printed in them.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from canary.conversion.cli import DEFAULT_OUT as DEFAULT_CONVERSION
from canary.conversion.specification_profile import recorded_specification_profile
from canary.mining.bundles import BundleFigure
from canary.mining.chapters import build_chapters
from canary.mining.cli import DEFAULT_OUT as DEFAULT_BUNDLES
from canary.mining.grounding import load_bundles
from canary.mining.held_back import DEFAULT_HELD_BACK, read_held_back
from canary.mining.render import clear_bundles, write_chapters

DEFAULT_OUT = Path("out/chapters")
DEFAULT_CHARACTERS = 15000


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--characters",
        type=int,
        default=DEFAULT_CHARACTERS,
        help="a Chapter's own text, at most; a longer Clause is a Chapter of its own",
    )
    parser.add_argument("--bundles", type=Path, default=DEFAULT_BUNDLES)
    parser.add_argument("--conversion", type=Path, default=DEFAULT_CONVERSION)
    parser.add_argument("--held-back", type=Path, default=DEFAULT_HELD_BACK)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    clear_bundles(args.out)  # first, so that none outlives the bundles it came from
    try:
        held_back = read_held_back(args.held_back)
        bundles = load_bundles(args.bundles)
        profile = recorded_specification_profile(args.conversion)
        if not bundles:
            raise ValueError(f"no Clause bundles in {args.bundles}: run canary-bundle first")
        if profile is None:
            raise ValueError(f"no Specification profile in {args.conversion}: run canary-convert")
    except (OSError, ValueError) as error:
        print(f"Nothing written: {error}", file=sys.stderr)
        return 2

    chapters = build_chapters(bundles, held_back, profile, args.characters)
    for chapter in chapters:
        chapter.figures = [_relative(f, args.bundles, args.out) for f in chapter.figures]
        for clause in chapter.clauses:
            clause.figures = [_relative(f, args.bundles, args.out) for f in clause.figures]
        for clause in chapter.context:
            clause.figures = [_relative(f, args.bundles, args.out) for f in clause.figures]
    paths = write_chapters(chapters, profile.normative_vocabulary, args.out)

    for path, chapter in zip(paths, chapters, strict=True):
        empty = "" if chapter.evidence else "; nothing in it binds"
        print(
            f"{path.name}: {len(chapter.clauses)} Clauses, {len(chapter.evidence)} citable, "
            f"{len(chapter.figures)} Figures, {len(path.read_text())} characters{empty}"
        )
    held = [i for i in bundles if i in held_back]
    print(f"{sum(len(c.clauses) for c in chapters)} of {len(bundles)} Clauses in {len(chapters)} Chapters.")
    print(f"Held back: {', '.join(held) or 'none'}")
    print(f"Wrote {args.out}")
    return 0


def _relative(figure: BundleFigure, bundles: Path, out: Path) -> BundleFigure:
    crop = os.path.relpath(bundles / figure.crop_path, out)
    return figure.model_copy(update={"crop_path": Path(crop).as_posix()})


if __name__ == "__main__":
    raise SystemExit(main())
