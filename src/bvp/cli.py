"""``bvp``: unified CLI entry point and pipeline status check.

Run ``bvp --help`` for the full pipeline map (useful both for agent-free CLI usage and for
coding agents discovering commands), ``bvp status`` to inspect the current workspace, or
``bvp <command> [args...]`` to invoke any stage directly.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from collections import Counter
from pathlib import Path

from bvp.conversion.specification_profile import recorded_specification_profile
from bvp.mining.requirements import read_requirements

_SUBCOMMANDS: dict[str, tuple[str, str]] = {
    "profile": ("bvp.conversion.profile_tools", "Draft or check a Specification profile against a PDF"),
    "convert": ("bvp.conversion.cli", "Convert a Specification PDF with deterministic checks"),
    "review": ("bvp.review.cli", "Build or serve the unified browser review UI"),
    "bundle": ("bvp.mining.cli", "Bundle verified Clauses with cross-referenced context"),
    "chunks": ("bvp.mining.chunks_cli", "Assemble Clause bundles into derivation Chunks"),
    "ground": ("bvp.mining.ground_cli", "Ground derived/joined Requirements into requirements.toml"),
    "score": ("bvp.evaluation.cli", "Score Conversion fidelity against hand-checked gold"),
    "bench": ("bvp.evaluation.rebuild_bench", "Benchmark Table and formula rebuild rules against rivals"),
}

_HELP_EPILOG = """\
Pipeline order (agent-free or agent-driven):
  1. bvp profile draft <pdf> --out specs/profiles/<name>.toml
  2. bvp convert --pdf <pdf> --specification-profile specs/profiles/<name>.toml
  3. bvp review --serve              # Stage 1 visual review (figures, tables, formulas, misses)
  4. bvp bundle && bvp chunks     # Prepare verified Clauses for extraction
  5. LLM derivation & join (via skills/bvp-derive/, harness-agnostic):
       uv run python skills/bvp-derive/derive.py <chunk> --cap <tokens> --harness <claude|agy|gemini>
       uv run python skills/bvp-derive/join.py all --cap <tokens> --harness <claude|agy|gemini>
  6. bvp ground out/join/answer.json --of <chunks>
  7. bvp review --serve              # Stage 2 visual review (Requirements + PDF + model notes)
  8. uv run python skills/bvp-derive/revise.py --cap <tokens> --harness <claude|agy|gemini>

Run ``bvp <command> --help`` for options on any subcommand.
"""


def status_command(argv: list[str] | None = None) -> int:
    """Inspect local workspace state and report the next recommended pipeline step."""
    parser = argparse.ArgumentParser(prog="bvp status", description="Show pipeline progress in this workspace.")
    parser.add_argument("--conversion", type=Path, default=Path("out/conversion"))
    parser.add_argument("--chunks", type=Path, default=Path("out/chunks"))
    parser.add_argument("--requirements", type=Path, default=Path("specs/local/requirements.toml"))
    args = parser.parse_args(argv)

    profile = recorded_specification_profile(args.conversion)
    if profile is None:
        print("Conversion:   not run yet (no out/conversion/specification-profile.json)")
        print("Next step:    uv run bvp profile draft <spec.pdf>  # then: uv run bvp convert")
        return 0

    clauses_path = args.conversion / "records/clauses.json"
    n_clauses = len(json.loads(clauses_path.read_text())) if clauses_path.exists() else 0
    print(f"Specification: {profile.name} ({n_clauses} clauses converted in {args.conversion})")

    chunk_files = sorted(args.chunks.glob("*.json")) if args.chunks.exists() else []
    print(f"Chunks:        {len(chunk_files)} in {args.chunks}")

    if not args.requirements.exists():
        print(f"Requirements:  none yet ({args.requirements} not found)")
        if not chunk_files:
            print("Next step:     uv run bvp review --serve  # verify conversion, then: bvp bundle && bvp chunks")
        else:
            print("Next step:     derive chunks with skills/bvp-derive/derive.py, then join.py and bvp ground")
        return 0

    req_file = read_requirements(args.requirements)
    counts = Counter(r.status for r in req_file.requirement)
    out_of_scope = sum(r.scope == "out_of_scope" for r in req_file.requirement)
    answered = sum(bool(q.answer.strip()) for q in req_file.question)
    frozen = "frozen" if req_file.frozen else "unfrozen"
    scope_note = f", {out_of_scope} out_of_scope" if out_of_scope else ""
    print(
        f"Requirements:  {len(req_file.requirement)} ({frozen}) — "
        f"{counts['accepted']} accepted, {counts['needs_revision']} needs_revision, "
        f"{counts['rejected']} rejected, {counts['needs_review']} needs_review{scope_note}"
    )
    print(
        f"Context:       {len(req_file.permission)} Permissions; "
        f"{answered}/{len(req_file.question)} open questions answered"
    )

    if counts["needs_revision"] > 0:
        print(
            f"Next step:     uv run python skills/bvp-derive/revise.py --cap 120000 "
            f"({counts['needs_revision']} Requirement(s) have review notes for the model)"
        )
    elif counts["needs_review"] > 0:
        print(
            f"Next step:     uv run bvp review --serve  "
            f"(open http://127.0.0.1:8765/#requirements to review {counts['needs_review']} remaining)"
        )
    elif not req_file.frozen:
        print("Next step:     all Requirements reviewed — freeze IDs when ready with `bvp ground --freeze`")
    else:
        print("Next step:     Requirements are frozen and ready for testbench tagging/auditing (ADR 0013)")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "status":
        return status_command(args[1:])
    if args and args[0] in _SUBCOMMANDS:
        module_name, _ = _SUBCOMMANDS[args[0]]
        module = importlib.import_module(module_name)
        return int(module.main(args[1:]))

    parser = argparse.ArgumentParser(
        prog="bvp",
        description="Turn technical Specifications into audited, checker-sized Requirements.",
        epilog=_HELP_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(title="commands", metavar="<command>")
    sub.add_parser("status", help="Show pipeline progress in this workspace and the next step")
    for name, (_, help_text) in _SUBCOMMANDS.items():
        sub.add_parser(name, help=help_text)
    parser.parse_args(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
