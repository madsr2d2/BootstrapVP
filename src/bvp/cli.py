"""``bvp``: its commands, and ``bvp status``."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from bvp import draft
from bvp.paths import resolve_workspace
from bvp.requirements import read_requirements
from bvp.review import cli as review

_STEPS = """\
From a Specification PDF to reviewed Requirements:
  1. bvp draft <pdf> --cap <tokens> [--pages 14-85] [--scope "Clauses 5 to 8"]
  2. bvp review                    # serves the page to review them on
  3. bvp review update freeze      # makes the IDs final, once all are reviewed

Run bvp <command> --help for its options.
"""


def status(argv: list[str]) -> int:
    """Show how far the review is, and what comes next."""
    parser = argparse.ArgumentParser(prog="bvp status", description=status.__doc__)
    parser.add_argument("--requirements", type=Path, default=resolve_workspace().requirements, help="the file under review (default: %(default)s)")
    path = parser.parse_args(argv).requirements
    try:
        file = read_requirements(path)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    if not file.source:
        print(f"No Requirements in {path} yet.\nNext: bvp draft <pdf> --cap <tokens>")
        return 0
    counts = Counter(r.status for r in file.requirement)
    left = sum(not q.accepted for q in file.question)
    print(f"Specification: {file.source.pdf}, {len(file.source.pages)} pages read")
    print(
        f"Requirements:  {len(file.requirement)}: {counts['accepted']} accepted, {counts['rejected']} rejected, "
        f"{counts['needs_review']} to review; {sum(r.scope == 'out_of_scope' for r in file.requirement)} out of scope"
    )
    print(f"Questions:     {len(file.question)}: {len(file.question) - left} accepted, {left} to accept")
    if left or counts["needs_review"]:
        print("Next: bvp review" + (", the questions first" if left else ""))
    elif not file.frozen:
        print("Next: bvp review update freeze, to make the IDs final")
    else:
        print("All are reviewed, and the IDs are final.")
    return 0


_COMMANDS = {
    "draft": (draft.main, "Derive Requirements from a Specification PDF, checked and repaired"),
    "review": (review.main, "Serve the page to review them on; show and update are for the agent"),
    "status": (status, "Show how far the review is, and what comes next"),
}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in _COMMANDS:
        return _COMMANDS[args[0]][0](args[1:])
    parser = argparse.ArgumentParser(
        prog="bvp", description="Turn technical Specifications into reviewed, checkable Requirements.",
        epilog=_STEPS, formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    commands = parser.add_subparsers(title="commands", metavar="<command>")
    for name, (_, about) in _COMMANDS.items():
        commands.add_parser(name, help=about)
    parser.parse_args(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
