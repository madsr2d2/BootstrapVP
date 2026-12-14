"""Derive the Requirements of one Chunk, check them and repair them, for the canary-derive skill.

    uv run python skills/canary-derive/derive.py 010 --cap 90000

Each model call is a fresh ``claude -p`` without tools, settings or memory, so it sees the prompt and
what it is given and nothing else. A reply is kept under a fingerprint of what was asked: running
again pays only for what has not been asked yet. No call is made that could pass ``--cap``.
Everything written is licensed text and stays under ``out/`` (ADR 0001); only counts are printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from steps import MODEL, Model, RequirementSet, Stopped, as_written, line

from canary.conversion.cli import DEFAULT_OUT as DEFAULT_CONVERSION
from canary.conversion.specification_profile import recorded_specification_profile
from canary.mining.chunks import Chunk
from canary.mining.chunks_cli import DEFAULT_OUT as DEFAULT_CHUNKS
from canary.mining.grounding import Citable, Finding
from canary.mining.requirements import GroundedSet

DEFAULT_OUT = Path("out/derive")


@dataclass(kw_only=True)
class Derivation(RequirementSet):
    """One Chunk's Requirements, from the first read on."""

    markdown: str
    """The Chunk as a model reads it."""
    with_comparison: bool = True
    """Without, only what code refuses is repaired, and the join compares."""
    read_whole: bool = False
    """Whether a Comparison has seen the whole Chunk."""

    def run(self) -> None:
        [chunk] = self.chunks
        self.answer = self.model.ask("derive", self.markdown, chunk.figures, self.crops)
        for place, requirement in enumerate(self.answer["requirements"], start=1):
            requirement["id"] = f"R{place}"
        self.unchecked = {r["id"] for r in self.answer["requirements"]}
        self.settle()

    def by_code(self, found: Iterable[Finding]) -> list[dict]:
        findings = super().by_code(found)
        return [f for f in findings if self.with_comparison or f["kind"] == "refused"]

    def compare(self, grounded: GroundedSet) -> list[dict]:
        """First on everything, with the whole Chunk, then only on what a repair changed."""
        if not self.with_comparison:
            return []
        if self.read_whole:
            return super().compare(grounded)
        self.read_whole = True
        uncited = {u.sentence: u.why for u in grounded.uncited}
        cited = {i for p in grounded.permissions for i in p.cites}
        cited |= {i for r in grounded.requirements for i in r.requirement.cites}
        left = [s.id for s in self.citable.sentences() if s.id not in cited]
        asked = [
            self.markdown,
            "# Requirements", *(line(key, r) for key, r in as_written(grounded).items()),
            "# Permissions", *(json.dumps(p, ensure_ascii=False) for p in self.answer.get("permissions", [])),
            "# Cited by none", *(f"{i}: {uncited.get(i, 'no reason given')}" for i in left),
        ]  # fmt: skip
        figures = self.chunks[0].figures
        return self.found_in(self.model.ask("compare", "\n\n".join(asked), figures, self.crops))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("chunk", help="the number of the Chunk, as its file in out/chunks is named")
    parser.add_argument("--cap", type=int, required=True, help="tokens this Chunk may take in all")
    parser.add_argument(
        "--no-compare", action="store_true", help="leave it to join.py --compare-last (an experiment, #30)"
    )
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--chunks", type=Path, default=DEFAULT_CHUNKS)
    parser.add_argument("--conversion", type=Path, default=DEFAULT_CONVERSION)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    paths = list(args.chunks.glob(f"{args.chunk.zfill(3)}-*.json"))
    profile = recorded_specification_profile(args.conversion)
    if len(paths) != 1 or profile is None:
        print(f"No Chunk {args.chunk} in {args.chunks}: run canary-chunks first", file=sys.stderr)
        return 2
    chunk = Chunk.model_validate_json(paths[0].read_text())
    if not chunk.evidence:
        print(f"{chunk.name}: nothing in it binds, so there is nothing to derive.")
        return 0
    out = args.out / paths[0].stem
    out.mkdir(parents=True, exist_ok=True)
    derivation = Derivation(
        chunks=[chunk],
        markdown=paths[0].with_suffix(".md").read_text(),
        with_comparison=not args.no_compare,
        crops=args.chunks,
        citable=Citable([chunk], profile.normative_vocabulary),
        model=Model(out, args.cap, args.model),
    )
    try:
        derivation.run()
    except Stopped as stopped:
        print(f"Stopped: {stopped}", file=sys.stderr)
        if derivation.answer:
            derivation.unfinished = True
            derivation.report(chunk.name, out)
        return 3
    derivation.report(chunk.name, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
