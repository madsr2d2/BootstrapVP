"""``canary-ground``: validate and ground a batch of mined Requirements, and merge them.

The batch is a JSON list of Requirements, without ID, page or status: those are given
here. What is valid and grounded goes into ``requirements.toml``; the rest is returned,
printed with the reason, for the miner to correct once. The corrected batch is run with
``--retry``, and what fails then goes to the rejected log. Both files quote the licensed
Specification and stay under ``specs/local/`` (ADR 0001); the metrics are counts only.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, ValidationError

from canary.mining.bundles import ClauseBundle
from canary.mining.cli import DEFAULT_OUT as DEFAULT_BUNDLES
from canary.mining.grounding import NotGrounded, ground, load_bundles
from canary.mining.requirements import (
    Form,
    MinedRequirement,
    NormativeLevel,
    RequirementsFile,
    Status,
    describe,
    read_requirements,
    write_requirements,
)

DEFAULT_REQUIREMENTS = Path("specs/local/requirements.toml")
DEFAULT_REJECTED = Path("specs/local/rejected-requirements.jsonl")
DEFAULT_METRICS = Path("metrics/requirements.json")

FailureKind = Literal["not grounded", "invalid"]


class Failure(BaseModel):
    """A line of the rejected log."""

    failure: FailureKind
    reason: str
    mined: object
    """As it was handed in."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path, help="a JSON list of mined Requirements")
    parser.add_argument(
        "--retry", action="store_true", help="log what fails as rejected: it was returned once"
    )
    parser.add_argument("--bundles", type=Path, default=DEFAULT_BUNDLES)
    parser.add_argument("--requirements", type=Path, default=DEFAULT_REQUIREMENTS)
    parser.add_argument("--rejected", type=Path, default=DEFAULT_REJECTED)
    parser.add_argument("--metrics", type=Path, default=DEFAULT_METRICS)
    args = parser.parse_args(argv)

    bundles = load_bundles(args.bundles)
    if not bundles:
        print(f"No Clause bundles in {args.bundles}: run canary-bundle first", file=sys.stderr)
        return 2
    try:
        batch = _read_batch(args.batch)
        requirements = read_requirements(args.requirements)
        logged = _read_log(args.rejected)
    except (OSError, ValueError) as error:
        print(f"Nothing written: {error}", file=sys.stderr)
        return 2

    before = len(requirements.requirement)
    failures: list[tuple[int, Failure]] = []
    notes = _ground_again(requirements, bundles)
    for position, item in enumerate(batch, start=1):
        try:
            mined = MinedRequirement.model_validate(item)
            page = ground(mined.verbatim_quote, mined.clause_id, bundles)
        except ValidationError as error:
            failures.append((position, Failure(failure="invalid", reason=describe(error), mined=item)))
        except NotGrounded as error:
            failures.append((position, Failure(failure="not grounded", reason=str(error), mined=item)))
        else:
            notes += requirements.merge(mined, page)

    write_requirements(args.requirements, requirements)
    if args.retry:
        logged += [f for _, f in failures if f not in logged]
        _write_log(args.rejected, logged)
    args.metrics.parent.mkdir(parents=True, exist_ok=True)
    args.metrics.write_text(json.dumps(_metrics(requirements, logged), indent=2) + "\n")

    new = len(requirements.requirement) - before
    print(
        f"{len(batch)} mined: {new} new, {len(batch) - len(failures) - new} already kept, "
        f"{len(failures)} {'rejected' if args.retry else 'returned'}."
    )
    for note in notes:
        print(f"  {note}")
    for position, failure in failures:
        clause_id = failure.mined.get("clause_id") if isinstance(failure.mined, dict) else None
        print(
            f"{'Rejected' if args.retry else 'Returned'}: item {position} ({clause_id}): "
            f"{failure.reason}"
        )
    print(f"Wrote {args.requirements}, {len(requirements.requirement)} Requirements")
    return 0


def _ground_again(requirements: RequirementsFile, bundles: dict[str, ClauseBundle]) -> list[str]:
    """Bring each page up to date with the bundles, and name what is no longer grounded.

    A Clause without a bundle is left alone: the Clause gate may refuse it only for now.
    """
    notes = []
    for requirement in requirements.requirement:
        if requirement.clause_id in bundles:
            try:
                requirement.page = ground(requirement.verbatim_quote, requirement.clause_id, bundles)
            except NotGrounded as error:
                notes.append(f"{requirement.id}: no longer grounded: {error}")
    return notes


def _read_batch(path: Path) -> list[object]:
    batch = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(batch, list):
        raise ValueError(f"{path} is not a JSON list of Requirements")
    json.dumps(batch, ensure_ascii=False).encode()  # half a surrogate pair fits no file
    return batch


def _read_log(path: Path) -> list[Failure]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Failure.model_validate_json(line) for line in lines]


def _write_log(path: Path, failures: list[Failure]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(f.model_dump()) + "\n" for f in failures), encoding="utf-8")


def _metrics(requirements: RequirementsFile, logged: list[Failure]) -> dict[str, object]:
    kept = requirements.requirement
    return {
        "requirements": len(kept),
        "by_level": _count((r.normative_level for r in kept), get_args(NormativeLevel)),
        "by_form": _count((r.form for r in kept), get_args(Form)),
        "by_status": _count((r.status for r in kept), get_args(Status)),
        "rejected_log": _count((f.failure for f in logged), get_args(FailureKind)),
    }


def _count(values: Iterable[str], names: Iterable[str]) -> dict[str, int]:
    """How often each of ``names`` is among ``values``, zeros included."""
    listed = list(values)
    return {name: listed.count(name) for name in names}


if __name__ == "__main__":
    raise SystemExit(main())
