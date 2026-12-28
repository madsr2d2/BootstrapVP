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
from bvp.paths import resolve_workspace

_SUBCOMMANDS: dict[str, tuple[str, str]] = {
    "draft": ("bvp.draft", "Derive Requirements straight from a PDF's pages, checked and repaired (new, short path)"),
    "profile": ("bvp.conversion.profile_tools", "Draft or check a Specification profile against a PDF"),
    "convert": ("bvp.conversion.cli", "Convert a Specification PDF with deterministic checks"),
    "review": ("bvp.review.cli", "Build or serve the unified browser review UI"),
    "select": ("bvp.derive.select", "Propose and approve which Clauses Requirements are derived from"),
    "bundle": ("bvp.mining.cli", "Bundle Clauses that pass the gate with what they refer to"),
    "chunks": ("bvp.mining.chunks_cli", "Assemble Clause bundles into derivation Chunks"),
    "derive": ("bvp.derive.derive", "Derive, compare, and repair Requirements for one Chunk"),
    "join": ("bvp.derive.join", "Join derived Chunk Requirements into one deduplicated set"),
    "ground": ("bvp.mining.ground_cli", "Ground derived/joined Requirements into requirements.toml"),
    "revise": ("bvp.derive.revise", "Revise Requirements marked needs_revision using review notes"),
    "bench": ("bvp.evaluation.rebuild_bench", "Benchmark Table and formula rebuild rules against PyMuPDF's own"),
}

_HELP_EPILOG = """\
Short path, straight from the PDF's pages:
  1. bvp draft <pdf> --cap <tokens> [--pages 14-85] [--scope "Clauses 5 to 8"]
  2. bvp review --serve

Pipeline order (agent-free or agent-driven):
  1. bvp profile draft <pdf> --out bvp/profiles/<name>.toml
  2. bvp profile check <pdf> bvp/profiles/<name>.toml
  3. bvp convert --pdf <pdf> --specification-profile bvp/profiles/<name>.toml
  4. bvp review --serve              # Stage 1, only if text misses are left to explain
  5. bvp select --cap <tokens>       # Propose which Clauses to derive from; correct it, then
     bvp select --approve
  6. bvp bundle && bvp chunks        # Prepare Clauses for derivation
  7. bvp derive <chunk> [chunk ... | all] [--jobs N] --cap <tokens> --harness <claude|agy|gemini|opencode>
     bvp join all --cap <tokens> --harness <claude|agy|gemini|opencode>
  8. bvp ground bvp/out/join/answer.json --of <chunks>
  9. bvp review --serve              # Stage 2: questions, Requirements and the sources they cite
 10. bvp revise --cap <tokens> --harness <claude|agy|gemini|opencode>

Run ``bvp <command> --help`` for options on any subcommand.
"""


def status_command(argv: list[str] | None = None) -> int:
    """Inspect local workspace state and report the next recommended pipeline step."""
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(prog="bvp status", description="Show pipeline progress in this workspace.")
    parser.add_argument("--conversion", type=Path, default=ws.conversion)
    parser.add_argument("--chunks", type=Path, default=ws.chunks)
    parser.add_argument("--requirements", type=Path, default=ws.requirements)
    args = parser.parse_args(argv)

    state = ws.load_state()
    if not ws.legacy:
        print(f"Workspace:     {ws.root}")
        if state.pdf:
            print(f"PDF:           {state.pdf}")
        if state.specification_profile:
            print(f"Profile:       {state.specification_profile}")

    if drafted := read_requirements(args.requirements).source:
        print(f"Specification: {drafted.pdf}, {len(drafted.pages)} pages read by bvp draft")
        return _review_status(args.requirements)
    profile = recorded_specification_profile(args.conversion)
    if profile is None:
        print(f"Conversion:    not run yet (no {args.conversion / 'specification-profile.json'})")
        if state.pdf and state.specification_profile:
            print(
                f"Next step:     review {state.specification_profile}, then run: "
                f"bvp convert --pdf {state.pdf} --specification-profile {state.specification_profile}"
            )
        else:
            print(
                f"Next step:     bvp profile draft <spec.pdf> --out {ws.profiles_dir}/<name>.toml  "
                f"# review, then: bvp convert"
            )
        return 0

    clauses_path = args.conversion / "records/clauses.json"
    n_clauses = len(json.loads(clauses_path.read_text())) if clauses_path.exists() else 0
    print(f"Specification: {profile.name} ({n_clauses} clauses converted in {args.conversion})")

    chunk_files = sorted(args.chunks.glob("*.json")) if args.chunks.exists() else []
    print(f"Chunks:        {len(chunk_files)} in {args.chunks}")

    if not args.requirements.exists():
        print(f"Requirements:  none yet ({args.requirements} not found)")
        if not chunk_files:
            print("Next step:     bvp select, then bvp bundle && bvp chunks  # bvp review --serve first if text misses are left")
        else:
            print(
                f"Next step:     bvp derive <chunk> --cap <tokens>, then bvp join all --cap <tokens> "
                f"and bvp ground {ws.join}/answer.json --of all"
            )
        return 0

    return _review_status(args.requirements)


def _review_status(path: Path) -> int:
    """How far the review of the Requirements at ``path`` is, and what comes next."""
    req_file = read_requirements(path)
    counts = Counter(r.status for r in req_file.requirement)
    out_of_scope = sum(r.scope == "out_of_scope" for r in req_file.requirement)
    asked = req_file.question_counts()
    frozen = "frozen" if req_file.frozen else "unfrozen"
    scope_note = f", {out_of_scope} out_of_scope" if out_of_scope else ""
    print(
        f"Requirements:  {len(req_file.requirement)} ({frozen}) — "
        f"{counts['accepted']} accepted, {counts['needs_revision']} needs_revision, "
        f"{counts['rejected']} rejected, {counts['needs_review']} needs_review{scope_note}"
    )
    print(
        f"Questions:     {asked['all']} — {asked['accepted']} accepted, {asked['answered_by_model']} answered by the "
        f"model, {asked['answered_with_human']} answered with you, {asked['open']} open"
    )
    print(f"Context:       {len(req_file.permission)} Permissions")

    if counts["needs_revision"] > 0 and req_file.source:
        print(f"Next step:     follow the notes on {counts['needs_revision']} Requirement(s) with bvp review update")
    elif counts["needs_revision"] > 0:
        print(
            f"Next step:     bvp revise --cap 120000 "
            f"({counts['needs_revision']} Requirement(s) have review notes for the model)"
        )
    elif left := asked["all"] - asked["accepted"]:
        print(
            f"Next step:     bvp review --serve  "
            f"(open http://127.0.0.1:8765/#questions to accept {left} answers; the Requirements follow)"
        )
    elif counts["needs_review"] > 0:
        print(
            f"Next step:     bvp review --serve  "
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
