"""Derive the Requirements of one or more Chunks, check them and repair them, for the
bvp-derive skill.

    uv run python skills/bvp-derive/derive.py 010 --cap 90000
    uv run bvp derive 001 002 003 --jobs 3 --cap 160000

Each model call is a fresh ``claude -p`` without tools, settings or memory, so it sees the prompt and
what it is given and nothing else. A reply is kept under a fingerprint of what was asked: running
again pays only for what has not been asked yet. No call is made that could pass ``--cap``.
Everything written is licensed text and stays under ``out/`` (ADR 0001); only counts are printed.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from bvp.derive.steps import (
    HARNESS,
    Model,
    RequirementSet,
    Stopped,
    as_written,
    default_model,
    line,
    parse_step_models,
    say,
)

from bvp.conversion.specification_profile import recorded_specification_profile
from bvp.mining.chunks import Chunk
from bvp.mining.grounding import Citable
from bvp.mining.requirements import GroundedSet
from bvp.paths import resolve_workspace


@dataclass(kw_only=True)
class Derivation(RequirementSet):
    """One Chunk's Requirements, from the first read on."""

    markdown: str
    """The Chunk as a model reads it."""
    read_whole: bool = False
    """Whether a Comparison has seen the whole Chunk."""

    def run(self) -> None:
        [chunk] = self.chunks
        self.answer = self.model.ask("derive", self.markdown, chunk.figures, self.crops, needs="requirements")
        for place, requirement in enumerate(self.answer["requirements"], start=1):
            requirement["id"] = f"R{place}"
        self.unchecked = {r["id"] for r in self.answer["requirements"]}
        self.settle()

    def compare(self, grounded: GroundedSet) -> list[dict]:
        """First on everything, with the whole Chunk, then only on what a repair changed."""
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


def _resolve_chunks(directory: Path, requested: list[str]) -> list[tuple[str, Path]]:
    """The Chunk entries in requested order, deduplicated; 'all' means every Chunk file."""
    if "all" in requested:
        if len(requested) > 1:
            raise ValueError("Use either 'all' or Chunk numbers, not both.")
        entries = [
            (path.name.partition("-")[0], path)
            for path in sorted(directory.glob("*.json"))
        ]
        if not entries:
            raise ValueError(f"No Chunks in {directory}: run bvp-chunks first")
        return entries
    entries: list[tuple[str, Path]] = []
    seen: set[Path] = set()
    for value in requested:
        matches = sorted(directory.glob(f"{value.zfill(3)}-*.json"))
        if len(matches) != 1:
            raise ValueError(f"No Chunk {value} in {directory}: run bvp-chunks first")
        path = matches[0]
        if path not in seen:
            seen.add(path)
            entries.append((path.name.partition("-")[0], path))
    return entries


def _derive_one(
    path: Path,
    args: argparse.Namespace,
    profile,
    label: str = "",
) -> int:
    chunk = Chunk.model_validate_json(path.read_text())
    if not chunk.evidence:
        say(f"{label}{chunk.name}: nothing in it binds, so there is nothing to derive.")
        return 0
    out = args.out / path.stem
    out.mkdir(parents=True, exist_ok=True)
    derivation = Derivation(
        chunks=[chunk],
        markdown=path.with_suffix(".md").read_text(),
        crops=args.chunks,
        citable=Citable([chunk], profile.normative_vocabulary),
        model=Model(
            out,
            args.cap,
            args.model or default_model(args.harness),
            harness=args.harness,
            step_models=parse_step_models(args.step_model),
            label=label,
        ),
    )
    try:
        derivation.run()
    except Stopped as stopped:
        say(f"{label}Stopped: {stopped}", error=True)
        if derivation.answer:
            derivation.unfinished = True
            derivation.report(chunk.name, out)
        return 3
    derivation.report(chunk.name, out)
    return 0


def main(argv: list[str] | None = None) -> int:
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(
        prog="bvp derive",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "requested_chunks",
        nargs="+",
        metavar="CHUNK",
        help="Chunk number(s), as files in chunks/ are named, or 'all'",
    )
    parser.add_argument("--cap", type=int, required=True, help="tokens each Chunk may take in all")
    parser.add_argument(
        "--jobs",
        type=int,
        default=1,
        metavar="N",
        help="Chunks to derive at once (default: %(default)s)",
    )
    parser.add_argument(
        "--harness", default=HARNESS,
        help="agent harness: claude, agy, gemini, opencode, or a custom shell command (default: %(default)s)",
    )
    parser.add_argument("--model", default=None, help="model ID (defaults to the harness's default)")
    parser.add_argument(
        "--step-model", action="append", metavar="STEP=MODEL",
        help="override the model for one step, e.g. compare=gemini-4-neon-low (repeatable)",
    )
    parser.add_argument("--chunks", type=Path, default=ws.chunks)
    parser.add_argument("--conversion", type=Path, default=ws.conversion)
    parser.add_argument("--out", type=Path, default=ws.derive)
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    if args.cap < 1:
        parser.error("--cap must be at least 1")

    profile = recorded_specification_profile(args.conversion)
    if profile is None:
        say(f"No Specification profile in {args.conversion}: run bvp-convert first", error=True)
        return 2
    try:
        entries = _resolve_chunks(args.chunks, args.requested_chunks)
    except ValueError as error:
        say(str(error), error=True)
        return 2
    for _, path in entries:
        ws.ensure_gitignore_for(args.out / path.stem)

    if len(entries) == 1:
        return _derive_one(entries[0][1], args, profile)

    codes: list[int] = []
    with ThreadPoolExecutor(max_workers=min(args.jobs, len(entries))) as pool:
        futures = [
            pool.submit(_derive_one, path, args, profile, f"[{chunk_id}] ")
            for chunk_id, path in entries
        ]
        for future in as_completed(futures):
            codes.append(future.result())
    return 3 if any(code != 0 for code in codes) else 0


if __name__ == "__main__":
    raise SystemExit(main())
