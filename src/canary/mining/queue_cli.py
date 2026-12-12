"""``canary-queue``: hand the Clause bundles to the mining agent in batches.

Writes ``out/mining/batch-NN.txt``, each the paths of the bundles one miner reads. Held-back
Clauses are never queued, nor are Clauses without normative prose, which hold nothing to mine.
With ``--critic N`` it instead writes ``batch-NN.kept.json``: the Requirements kept for that
batch's Clauses, as the Critic pass reads them.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from canary.mining.bundles import ClauseBundle
from canary.mining.cli import DEFAULT_OUT as DEFAULT_BUNDLES
from canary.mining.ground_cli import DEFAULT_REQUIREMENTS
from canary.mining.grounding import is_mined
from canary.mining.held_back import DEFAULT_HELD_BACK, read_held_back
from canary.mining.requirements import read_requirements

DEFAULT_OUT = Path("out/mining")
DEFAULT_CHARACTERS = 8000

_FOR_THE_CRITIC = {
    "id", "clause_id", "normative_level", "form", "verbatim_quote", "requirement_text", "out_of_scope"
}  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--characters",
        type=int,
        default=DEFAULT_CHARACTERS,
        help="normative prose per batch; a longer Clause is a batch of its own",
    )
    parser.add_argument(
        "--restart", action="store_true", help="delete a started queue's files and begin again"
    )
    parser.add_argument(
        "--critic", type=int, metavar="N", help="write what is kept for batch N, for the Critic pass"
    )
    parser.add_argument("--bundles", type=Path, default=DEFAULT_BUNDLES)
    parser.add_argument("--held-back", type=Path, default=DEFAULT_HELD_BACK)
    parser.add_argument("--requirements", type=Path, default=DEFAULT_REQUIREMENTS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    try:
        if args.critic is not None:
            return _write_kept(args.out, args.critic, args.requirements)
        return _write_queue(args)
    except (OSError, ValueError) as error:
        print(f"Nothing written: {error}", file=sys.stderr)
        return 2


def _write_queue(args: argparse.Namespace) -> int:
    held_back = read_held_back(args.held_back)
    bundles = [(path.with_suffix(".md"), _read(path)) for path in sorted(args.bundles.glob("*.json"))]
    if not bundles:
        raise ValueError(f"no Clause bundles in {args.bundles}: run canary-bundle first")
    old = list(args.out.glob("batch-*"))
    if not args.restart and any(path.suffix == ".json" for path in old):
        raise ValueError(f"{args.out} holds a started queue: carry on with it, or give --restart")

    batches: list[list[Path]] = []
    room = 0
    held, empty = [], 0
    for path, bundle in bundles:
        length = sum(len(block.markdown) for block in bundle.clause.blocks if is_mined(block))
        if bundle.clause.clause_id in held_back:
            held.append(bundle.clause.clause_id)
        elif not length:
            empty += 1
        else:
            if not batches or length > room:
                batches.append([])
                room = args.characters
            batches[-1].append(path)
            room -= length

    for path in old:
        path.unlink()
    args.out.mkdir(parents=True, exist_ok=True)
    for number, batch in enumerate(batches, start=1):
        _batch(args.out, number).write_text("".join(f"{path}\n" for path in batch))
    print(f"{sum(map(len, batches))} of {len(bundles)} Clauses queued in {len(batches)} batches.")
    print(f"Without normative prose: {empty}")
    print(f"Held back from Mining: {', '.join(held) or 'none'}")
    print(f"Wrote {args.out}")
    return 0


def _write_kept(out: Path, number: int, requirements: Path) -> int:
    queued = _batch(out, number).read_text().splitlines()
    clause_ids = {_read(Path(path).with_suffix(".json")).clause.clause_id for path in queued}
    kept = [
        r.model_dump(include=_FOR_THE_CRITIC)
        for r in read_requirements(requirements).requirement
        if r.clause_id in clause_ids
    ]
    path = _batch(out, number).with_suffix(".kept.json")
    path.write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {path}, {len(kept)} Requirements")
    return 0


def _batch(out: Path, number: int) -> Path:
    return out / f"batch-{number:02}.txt"


def _read(path: Path) -> ClauseBundle:
    return ClauseBundle.model_validate_json(path.read_text())


if __name__ == "__main__":
    raise SystemExit(main())
