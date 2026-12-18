"""``bvp-ground``: check derived Requirements against the Chunks they come from, and keep them.

The answer is a JSON object with the lists ``requirements``, ``permissions``, ``questions`` and
``uncited``, as a model hands it in. What is grounded takes the place of all that was derived from
the same Chunks before, in ``requirements.toml``, where a Requirement derived again keeps its ID.
With ``--check`` nothing is kept, as for a Chunk that is still to be joined with the others. The IDs
follow the printed order and may change with every run until ``--freeze`` makes them final. Every
finding is printed and written as JSON, for the next model call or a reviewer. Both files hold
licensed text and stay local (ADR 0001); the metrics are counts only.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import get_args

from bvp.conversion.cli import DEFAULT_OUT as DEFAULT_CONVERSION
from bvp.conversion.specification_profile import NormativeLevel, recorded_specification_profile
from bvp.mining.chunks import Chunk
from bvp.mining.chunks_cli import DEFAULT_OUT as DEFAULT_CHUNKS
from bvp.mining.grounding import Citable, Finding, FindingKind, ground
from bvp.mining.requirements import (
    GroundedSet,
    RequirementsFile,
    Status,
    read_requirements,
    write_requirements,
)
from bvp.mining.sources import (
    CHUNK_DEPENDENCIES_JSON,
    chunks_for_sources,
    load_source_map,
    sync_sources,
)
from bvp.paths import resolve_workspace

DEFAULT_REQUIREMENTS = Path("specs/local/requirements.toml")
DEFAULT_FINDINGS = Path("out/ground/findings.json")
DEFAULT_METRICS = Path("metrics/requirements.json")
ALL = "all"


def main(argv: list[str] | None = None) -> int:
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("answer", nargs="?", type=Path, help="the JSON object a model handed in")
    parser.add_argument(
        "--of",
        nargs="+",
        metavar="CHUNK",
        help=f"the numbers of the Chunks it was derived from, or '{ALL}'",
    )
    parser.add_argument("--check", action="store_true", help="only write the findings")
    parser.add_argument(
        "--freeze", action="store_true", help="make the IDs final, once the whole Specification is joined"
    )
    parser.add_argument("--chunks", type=Path, default=ws.chunks)
    parser.add_argument("--conversion", type=Path, default=ws.conversion)
    parser.add_argument("--requirements", type=Path, default=ws.requirements)
    parser.add_argument("--findings", type=Path, default=ws.ground_findings)
    parser.add_argument("--metrics", type=Path, default=ws.metrics)
    args = parser.parse_args(argv)

    if args.answer is None:
        if args.freeze and not args.check and not args.of:
            try:
                with _alone(args.requirements.parent):
                    if not args.requirements.exists():
                        raise ValueError(f"no requirements file at {args.requirements}")
                    requirements = read_requirements(args.requirements)
                    requirements.frozen = True
                    write_requirements(args.requirements, requirements)
            except (OSError, ValueError) as error:
                print(f"Nothing written: {error}", file=sys.stderr)
                return 2
            print(f"Froze {args.requirements}, {len(requirements.requirement)} Requirements")
            return 0
        parser.error("answer and --of are required unless freezing an existing requirements file with --freeze")
    if not args.of:
        parser.error("the following arguments are required: --of")

    stale: dict[str, list[str]] = {}
    affected: list[str] = []
    unmapped_stale = False
    try:
        chunks = _read_chunks(args.chunks)
        profile = recorded_specification_profile(args.conversion)
        if profile is None:
            raise ValueError(f"no Specification profile in {args.conversion}: run bvp-convert")
        vocabulary = profile.normative_vocabulary
        citable = Citable(_chosen(chunks, args.of), vocabulary)
        grounded, findings = ground(_read_answer(args.answer), citable)
        if args.check:
            ws.ensure_gitignore_for(args.findings)
            _report(grounded, findings, args.findings)
            return 0
        ws.ensure_gitignore_for(args.requirements, args.findings, args.metrics)
        with _alone(args.requirements.parent):
            requirements = read_requirements(args.requirements)
            everything = Citable(list(chunks.values()), vocabulary)
            ids, notes = requirements.replace(
                grounded, citable.clause_ids, citable.holds, everything.clause_of
            )
            stale = sync_sources(requirements, everything.fingerprints)
            for req_id, cites in stale.items():
                notes.append(f"{req_id}: source changed ({', '.join(cites)}), to review again")
            for finding in findings:
                if finding.kind != "refused":  # what is refused got no ID
                    finding.about = ids.get(finding.about, finding.about)
            stale_cites = {
                cited
                for requirement in requirements.requirement
                for cited in requirement.stale_sources
            }
            if stale_cites:
                source_map = load_source_map(args.conversion / CHUNK_DEPENDENCIES_JSON)
                found = set(chunks_for_sources(source_map, stale_cites))
                missing = stale_cites - set(source_map.get("sources", {}))
                if missing:
                    for requirement in requirements.requirement:
                        if not set(requirement.stale_sources) & missing:
                            continue
                        try:
                            clause_id = requirement.clause(everything.clause_of)
                        except ValueError:
                            continue
                        found.update(source_map.get("clauses", {}).get(clause_id, []))
                affected = sorted(found)
                unmapped_stale = not affected
            requirements.frozen |= args.freeze
            write_requirements(args.requirements, requirements)
            args.metrics.parent.mkdir(parents=True, exist_ok=True)
            args.metrics.write_text(json.dumps(_metrics(requirements, everything), indent=2) + "\n")
    except (OSError, ValueError) as error:
        print(f"Nothing written: {error}", file=sys.stderr)
        return 2
    _report(grounded, findings, args.findings)
    for note in notes:
        print(f"  {note}")
    if affected:
        print(f"  Affected Chunks: {', '.join(affected)}")
    elif unmapped_stale:
        print("  Affected Chunks: none found (a cited source disappeared)")
    print(f"Wrote {args.requirements}, {len(requirements.requirement)} Requirements")
    return 0


def _read_chunks(directory: Path) -> dict[str, Chunk]:
    """Each Chunk ``bvp-chunks`` wrote, by its number as its file is named."""
    chunks = {
        path.name.partition("-")[0]: Chunk.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    }
    if not chunks:
        raise ValueError(f"no Chunks in {directory}: run bvp-chunks first")
    return chunks


def _chosen(chunks: dict[str, Chunk], numbers: list[str]) -> list[Chunk]:
    if numbers == [ALL]:
        return list(chunks.values())
    if unknown := [n for n in numbers if n.zfill(3) not in chunks]:
        raise ValueError(f"there is no Chunk {unknown[0]}")
    return [chunks[n.zfill(3)] for n in numbers]


def _read_answer(path: Path) -> dict[str, object]:
    answer = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(answer, dict) or "requirements" not in answer:
        raise ValueError(f"{path} is not a JSON object with requirements")
    json.dumps(answer, ensure_ascii=False).encode()  # half a surrogate pair fits no file
    return answer


@contextmanager
def _alone(directory: Path) -> Iterator[None]:
    """Wait for any other run on the files in ``directory``: each run rewrites them whole."""
    directory.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _report(grounded: GroundedSet, findings: list[Finding], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    listed = [finding.model_dump() for finding in findings]
    path.write_text(json.dumps(listed, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    black_box = sum(r.requirement.black_box for r in grounded.requirements)
    print(
        f"{len(grounded.requirements)} Requirements grounded, {black_box} of them black box; "
        f"{len(grounded.permissions)} Permissions, {len(grounded.questions)} open questions."
    )
    counts = _count((f.kind for f in findings), get_args(FindingKind))
    print("Findings: " + (", ".join(f"{n} {kind}" for kind, n in counts.items() if n) or "none"))
    for finding in findings:
        print(f"  {finding.kind}: {finding.about}: {finding.message}")


def _metrics(requirements: RequirementsFile, citable: Citable) -> dict[str, object]:
    kept = requirements.requirement
    cited = {i for item in [*kept, *requirements.permission] for i in item.cites}
    binding = [s.id for s in citable.sentences() if citable.levels[s.id]]
    return {
        "requirements": len(kept),
        "black_box": sum(r.black_box for r in kept),
        "by_level": _count((r.strength for r in kept), get_args(NormativeLevel)),
        "by_status": _count((r.status for r in kept), get_args(Status)),
        "permissions": len(requirements.permission),
        "open_questions": len(requirements.question),
        "binding_sentences": {"all": len(binding), "cited": sum(i in cited for i in binding)},
    }


def _count(values: Iterable[str], names: Iterable[str]) -> dict[str, int]:
    """How often each of ``names`` is among ``values``, zeros included."""
    listed = list(values)
    return {name: listed.count(name) for name in names}


if __name__ == "__main__":
    raise SystemExit(main())
