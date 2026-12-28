"""``bvp-review``: write the review page for Figures, Tables, formulas and text misses.

The text misses are those ``bvp-convert`` found, so run it first. ``--serve`` serves the
page, to other devices too, and saves verdicts as they are made. ``out/review/index.html`` opened
from disk only shows them. ``--import`` loads verdicts from a file.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from bvp.conversion.adapters import pymupdf as pymupdf_adapter
from bvp.conversion.clause_gate import converted_misses
from bvp.conversion.figure_regions import load_figure_regions
from bvp.conversion.figure_registry import build_registry
from bvp.conversion.figure_review import TRUSTED, load_verdicts, review_status
from bvp.conversion.formula_review import (
    build_formula_registry,
    formula_status,
    load_formula_proposals,
    load_formula_verdicts,
)
from bvp.conversion.rebuild import rebuilt_records
from bvp.conversion.records import ClauseRecord
from bvp.conversion.specification_profile import (
    SpecificationProfile,
    load_specification_profile,
)
from bvp.conversion.table_registry import (
    RegisteredTable,
    attach_table_captions,
    build_table_registry,
)
from bvp.conversion.table_review import (
    load_table_proposals,
    load_table_verdicts,
    table_status,
)
from bvp.conversion.text_layer import TextLayer, load_text_layer
from bvp.conversion.text_review import load_miss_verdicts, miss_status
from bvp.lines import Lines
from bvp.mining.requirements import Source, read_requirements
from bvp.paths import resolve_workspace
from bvp.review.page import (
    _citation_index,
    attach_sources,
    figure_cards,
    formula_cards,
    miss_cards,
    question_cards,
    requirement_cards,
    table_cards,
    write_review_page,
)
from bvp.review.tabs import (
    ReviewTab,
    figure_tab,
    formula_tab,
    miss_tab,
    question_tab,
    requirement_tab,
    table_tab,
)

DEFAULT_PDF = Path("specs/local/ISO_11898_1_CAN_bus_link.pdf")
DEFAULT_OUT = Path("out/review")
DEFAULT_VERDICTS = Path("specs/local/gold/figure-review.json")
DEFAULT_TABLE_VERDICTS = Path("specs/local/gold/table-review.json")
DEFAULT_TABLE_PROPOSALS = Path("specs/local/gold/table-proposals.json")
DEFAULT_FORMULA_VERDICTS = Path("specs/local/gold/formula-review.json")
DEFAULT_FORMULA_PROPOSALS = Path("specs/local/gold/formula-proposals.json")
DEFAULT_EXPLANATIONS = Path("specs/local/gold/text-explanations.json")
DEFAULT_CONVERSION = Path("out/conversion")
DEFAULT_REQUIREMENTS = Path("specs/local/requirements.toml")
DEFAULT_CHUNKS = Path("out/chunks")


def cached_records(
    layer: TextLayer,
    profile: SpecificationProfile,
    pdf: Path | None = None,
) -> list[ClauseRecord]:
    """The clause records to review, extracted directly from ``pdf`` via PyMuPDF."""
    if pdf is not None and pdf.exists():
        return attach_table_captions(
            rebuilt_records(pymupdf_adapter.load_elements(pdf, layer, profile), layer, profile),
            layer,
            profile,
        )
    return []


def table_registry_for(
    records: list[ClauseRecord], layer: TextLayer, profile: SpecificationProfile
) -> list[RegisteredTable]:
    """The Table registry; empty until there are converted grids to review."""
    return build_table_registry(records, layer, profile) if records else []


def import_saved(saved: Path, tabs: list[ReviewTab]) -> None:
    """Load verdicts saved by the page into the tab they were made on."""
    entries = json.loads(saved.read_text())
    for tab in tabs:
        imported, skipped = tab.import_saved([e for e in entries if tab.own_field in e])
        if imported:
            print(f"Imported {len(imported)} verdicts on {tab.id}.")
        if skipped:
            print(f"Skipped verdicts on changed {tab.id}, review them again: {skipped}")


def _format_reject_event(event: dict) -> str:
    tab = event.get("tab", "")
    key = event.get("key", "")
    action = str(event.get("action") or "discuss")
    card = event.get("card") or {}
    tag = {"auto_answer": "AUTO-ANSWER", "apply_answer": "APPLY-ANSWER"}.get(action, "DISCUSS")
    lines = [f"{tag} [{tab}] {key}"]
    for field in (
        "index",
        "name",
        "caption",
        "page",
        "clause_id",
        "strength",
        "rule",
        "monitor",
        "trigger",
        "coverage",
        "white_box_signals",
        "latex",
        "question",
        "context",
        "answer",
        "text",
        "stale_sources",
        "alternative",
        "questions",
        "review_note",
    ):
        value = card.get(field)
        if field == "questions":
            value = [f"Q{q.get('index')} {q.get('question')} {q.get('answer') or '(open)'}" for q in value or ()]
        if value not in (None, "", []):
            lines.append(f"  {field}: {value}")
    if cites := [c for c in card.get("citations") or () if isinstance(c, dict)]:
        lines.append("  citations:")
        for c in cites:
            label = f"[{c.get('id')}] (p.{c.get('page')})"
            body = str(c.get("text") or "").strip()
            lines.append(f"    {label}: {body}" if body else f"    {label}")
    if affected := [a for a in card.get("affected") or () if isinstance(a, dict)]:
        lines.append(f"  may affect: {', '.join(f'{a.get("id")} ({a.get("outcome")})' for a in affected)}")
    if action == "auto_answer":
        lines.append(
            "Draft the best grounded answer from the cited passages and apply it immediately with "
            "`bvp review update question --index <N> --answer ...` (leave unaccepted for human review; no confirmation turn needed). "
            "Then at once check every Requirement it lists and edit those the answer affects."
        )
    elif action == "apply_answer":
        done = card.get("searched") and all(a.get("outcome") != "open" for a in card.get("affected") or ())
        again = " --recheck" if done else ""
        lines.append(
            f"The answer is agreed; do not discuss it again. Run `bvp review update question --index <N>{again}` "
            "to list the Requirements still to check, then edit those it affects."
        )
    elif tab == "questions":
        lines.append(
            "Discuss with the user until the answer is agreed. Record it with `bvp review update question "
            "--index <N> --answer ...`, then at once check every Requirement it lists and edit those the answer affects."
        )
    else:
        lines.append("Prompt the user for what is wrong, discuss until aligned, then apply edits with `bvp review update ...`.")
    return "\n".join(lines)


def addresses(host: str) -> list[str]:
    """Where a server that listens on ``host`` can be opened: this machine, its network, Tailscale."""
    if host != "0.0.0.0":
        return [f"[{host}]" if ":" in host else host]
    found = ["127.0.0.1"]
    for towards in ("192.0.2.1", "100.100.100.100"):  # any outside address, and Tailscale's own
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.connect((towards, 9))  # picks the address to send from, and sends nothing
            except OSError:
                continue
            found.append(probe.getsockname()[0])
    return list(dict.fromkeys(found))


def _unfinished(base: str) -> list[str]:
    """What the agent still has to check for the answers it recorded, as lines to print."""
    try:
        with urllib.request.urlopen(f"{base}/api/cards", timeout=60) as resp:
            questions = json.loads(resp.read().decode()).get("cards", {}).get("questions") or []
    except (OSError, ValueError):
        return []  # waiting itself reports a server that cannot be reached
    return [
        f"  Q{card['index']}: {', '.join(left)}"
        for card in questions
        if card.get("answer") and not card.get("accepted")
        and (
            left := [a["id"] for a in card.get("affected") or () if a["outcome"] == "open"]
            + ([] if card.get("searched") or card.get("as_decided") else ["topic search (--search TERM...)"])
        )
    ]


def wait_main(argv: list[str] | None = None) -> int:
    """Block until the reviewer clicks Reject or Finish review in the browser."""
    parser = argparse.ArgumentParser(
        prog="bvp review wait",
        description="Wait for the next Reject or Finish review event from the running review server.",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--timeout", type=float, default=None, help="Optional timeout in seconds")
    args = parser.parse_args(argv)

    base = f"http://{args.host}:{args.port}"
    if unfinished := _unfinished(base):
        print("Not waiting: this is still to do for the recorded answers.")
        print("\n".join(unfinished))
        print("Edit each one it affects (--for-question <N>), rule out the rest (--not-affected ID=REASON), search the others (--search TERM...), then wait again.")
        return 3
    url = f"{base}/api/next-event"
    if args.timeout is not None:
        url += f"?timeout={args.timeout}"
    try:
        with urllib.request.urlopen(url, timeout=None if args.timeout is None else args.timeout + 5) as resp:
            if resp.status == 204:
                print("Timed out waiting for review event.")
                return 1
            event = json.loads(resp.read().decode())
    except urllib.error.URLError as error:
        print(f"Could not reach review server at http://{args.host}:{args.port}/ ({error}). If it was started with --host, give the same here.", file=sys.stderr)
        return 2

    if event.get("event") == "done":
        if event.get("paused"):
            print("Review paused (unreviewed items remain).")
        else:
            print("Review session finished.")
        return 0
    if event.get("event") == "reject":
        print(_format_reject_event(event))
        return 0
    print(json.dumps(event))
    return 0


def _serve(
    args: argparse.Namespace, tabs: list[ReviewTab], build_cards: Callable[[], dict[str, list[dict]]], watch: list[Path]
) -> None:
    from bvp.review.server import make_server

    server = make_server(
        args.out,
        tabs=tabs,
        host=args.host,
        port=args.port,
        pdf=args.pdf,
        reload_cards=build_cards,
        watch_paths=watch,
    )
    print("Serving (Ctrl-C to stop). Open one of:")
    for address in addresses(args.host):
        print(f"  http://{address}:{args.port}/")
    print("There is no login: whoever can reach the port can read the text and change the review.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    if args.requirements.exists():
        reqs = read_requirements(args.requirements)
        counts = {
            s: sum(r.status == s for r in reqs.requirement)
            for s in ("accepted", "needs_revision", "rejected", "needs_review")
        }
        answered = sum(bool(q.answer.strip()) for q in reqs.question)
        print(
            f"Review finished: {counts['accepted']} accepted, "
            f"{counts['needs_revision']} needs_revision, {counts['rejected']} rejected, "
            f"{counts['needs_review']} needs_review; {answered}/{len(reqs.question)} questions answered."
        )


def _review_lines(args: argparse.Namespace, source: Source) -> int:
    """Review a set whose Requirements cite lines of the PDF (``bvp draft``): nothing is converted,
    so there is nothing but the Requirements and their questions to judge."""
    try:
        lines = Lines(source)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    args.pdf = lines.pdf
    tabs = [requirement_tab(args.requirements), question_tab(args.requirements)]
    if args.imported:
        import_saved(args.imported, tabs)

    def build_cards() -> dict[str, list[dict]]:
        given = (args.requirements, args.pdf, args.chunks, args.conversion)
        index = lines.cards(read_requirements(args.requirements))
        return {
            "requirements": requirement_cards(*given, cites_index=index),
            "questions": question_cards(*given, cites_index=index),
        }

    cards = build_cards()
    page = write_review_page(args.out, cards, gate={"total_pages": lines.page_count})
    print(f"{len(cards['requirements'])} Requirements, {len(cards['questions'])} questions from {args.requirements}.")
    print(f"Review page: {page.resolve()}")
    if args.serve:
        _serve(args, tabs, build_cards, [args.requirements])
    return 0


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] == "update":
        from bvp.review.update import main as update_main

        return update_main(args_list[1:])
    if args_list and args_list[0] == "wait":
        return wait_main(args_list[1:])

    ws = resolve_workspace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, default=ws.active_pdf())
    parser.add_argument(
        "--specification-profile", type=Path, default=ws.active_profile(),
        help="the Specification's house style",
    )
    parser.add_argument("--out", type=Path, default=ws.review)
    parser.add_argument("--verdicts", type=Path, default=ws.figure_verdicts)
    parser.add_argument("--table-verdicts", type=Path, default=ws.table_verdicts)
    parser.add_argument(
        "--table-proposals", type=Path, default=ws.table_proposals,
        help="cells prepared for the reviewer to accept",
    )
    parser.add_argument("--formula-verdicts", type=Path, default=ws.formula_verdicts)
    parser.add_argument(
        "--formula-proposals", type=Path, default=ws.formula_proposals,
        help="LaTeX prepared for the reviewer to accept",
    )
    parser.add_argument("--explanations", type=Path, default=ws.text_explanations)
    parser.add_argument(
        "--conversion", type=Path, default=ws.conversion, help="what bvp-convert wrote"
    )
    parser.add_argument(
        "--requirements", type=Path, default=ws.requirements, help="requirements.toml to review"
    )
    parser.add_argument(
        "--chunks", type=Path, default=ws.chunks, help="chunks directory for citation text and boxes"
    )
    parser.add_argument("--import", dest="imported", type=Path, help="verdicts saved by the page")
    parser.add_argument("--serve", action="store_true", help="serve the page, also to a phone or from a remote machine")
    parser.add_argument("--host", default="0.0.0.0", help="the address to listen on (default: all of them)")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(args_list)

    try:
        source = read_requirements(args.requirements).source
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    if source:
        ws.ensure_gitignore_for(args.out, args.requirements)
        return _review_lines(args, source)
    if args.pdf is None:
        print(
            "No Specification PDF recorded. Pass --pdf <spec.pdf> or run `bvp convert` first.",
            file=sys.stderr,
        )
        return 2
    if not args.pdf.exists():
        print(f"Specification PDF not found: {args.pdf} (see ADR 0001)", file=sys.stderr)
        return 2
    if args.specification_profile is None:
        print(
            "No Specification profile recorded. Pass --specification-profile <profile.toml> or run `bvp convert` first.",
            file=sys.stderr,
        )
        return 2
    ws.ensure_gitignore_for(args.out, args.verdicts, args.requirements)

    layer = load_text_layer(args.pdf)
    profile = load_specification_profile(args.specification_profile)
    records = cached_records(layer, profile, args.pdf)
    registry = build_registry(load_figure_regions(args.pdf, profile), records)
    tables = table_registry_for(records, layer, profile)
    formulas = build_formula_registry(records, layer)
    converted = converted_misses(args.conversion)
    misses = converted or []

    cites_index_cache: dict[str, dict] | None = None

    def load_cites_index() -> dict[str, dict]:
        nonlocal cites_index_cache
        if not args.requirements.exists():
            return {}
        if cites_index_cache is None:
            # shortcut: chunks and clauses.json are static during one review session; restart server if reconverted.
            index = _citation_index(args.pdf, args.chunks, args.conversion)
            cites_index_cache = attach_sources(index, registry, tables, formulas)
        return cites_index_cache

    figures_by_number = {str(f.number): f for f in registry}
    tables_by_key = {t.key: t for t in tables}
    formulas_by_key = {f.key: f for f in formulas}

    def unverified_sources(cites: list[str]) -> list[str]:
        """Those of ``cites`` whose Figure, Table or formula is not trusted now: neither
        verified by a human nor agreed on by two readings (ADR 0017)."""
        index = load_cites_index()
        figure_verdicts = load_verdicts(args.verdicts)
        table_verdicts_now = load_table_verdicts(args.table_verdicts)
        formula_verdicts_now = load_formula_verdicts(args.formula_verdicts)

        def verified(tab: str, key: str) -> bool:
            if tab == "figures":
                return review_status(figures_by_number[key], figure_verdicts) in TRUSTED
            if tab == "tables":
                return table_status(tables_by_key[key], table_verdicts_now) in TRUSTED
            return formula_status(formulas_by_key[key], formula_verdicts_now) in TRUSTED

        return [
            cited
            for cited in cites
            if (source := index.get(cited, {}).get("source"))
            and not all(verified(source["tab"], key) for key in source["keys"])
        ]

    def current_fingerprints() -> dict[str, str] | None:
        if not args.chunks.exists() or not any(args.chunks.glob("*.json")):
            return None
        return {
            cited: entry["fingerprint"]
            for cited, entry in load_cites_index().items()
            if entry.get("fingerprint")
        }

    tabs: list[ReviewTab] = [
        figure_tab(args.verdicts, registry),
        table_tab(args.table_verdicts, tables),
        formula_tab(args.formula_verdicts, formulas),
        miss_tab(args.explanations, misses),
        requirement_tab(args.requirements, current_fingerprints, unverified_sources),
        question_tab(args.requirements, unverified_sources),
    ]
    if args.imported:
        import_saved(args.imported, tabs)
    (args.out).mkdir(parents=True, exist_ok=True)
    (args.out / "registry.json").write_text(
        json.dumps([f.model_dump() for f in registry], indent=1) + "\n"
    )
    (args.out / "table-registry.json").write_text(
        json.dumps([t.model_dump() for t in tables], indent=1) + "\n"
    )
    verdicts = load_verdicts(args.verdicts)
    table_verdicts = load_table_verdicts(args.table_verdicts)
    formula_verdicts = load_formula_verdicts(args.formula_verdicts)
    miss_verdicts = load_miss_verdicts(args.explanations)
    statuses = [review_status(f, verdicts) for f in registry]
    found = [table_status(t, table_verdicts) for t in tables]
    judged = [formula_status(f, formula_verdicts) for f in formulas]
    decided = [miss_status(m, miss_verdicts) for m in misses]
    gate = {
        "figures_left": sum(s not in TRUSTED for s in statuses),
        "tables_left": sum(s not in TRUSTED for s in found),
        "formulas_left": sum(s not in TRUSTED for s in judged),
        "misses_left": sum(s == "undecided" for s in decided),
        "total_pages": len(layer.pages),
    }

    def build_cards() -> dict[str, list[dict]]:
        cur_verdicts = load_verdicts(args.verdicts)
        cur_tables = load_table_verdicts(args.table_verdicts)
        cur_formulas = load_formula_verdicts(args.formula_verdicts)
        cur_misses = load_miss_verdicts(args.explanations)
        cites_index = load_cites_index()
        return {
            "figures": figure_cards(args.pdf, registry, cur_verdicts, args.out),
            "tables": table_cards(
                args.pdf, tables, cur_tables, args.out, load_table_proposals(args.table_proposals)
            ),
            "formulas": formula_cards(
                args.pdf, formulas, cur_formulas, args.out,
                load_formula_proposals(args.formula_proposals),
            ),
            "texts": miss_cards(args.pdf, misses, cur_misses, args.out),
            "requirements": requirement_cards(
                args.requirements, args.pdf, args.chunks, args.conversion, cites_index=cites_index
            ),
            "questions": question_cards(
                args.requirements, args.pdf, args.chunks, args.conversion, cites_index=cites_index
            ),
        }

    cards_by_tab = build_cards()
    req_cards = cards_by_tab["requirements"]
    q_cards = cards_by_tab["questions"]
    index = write_review_page(args.out, cards_by_tab, gate=gate)
    print(
        f"{len(registry)} Figures: {statuses.count('verified')} verified, {statuses.count('agreed')} auto-checked, "
        f"{statuses.count('wrong')} wrong, {statuses.count('stale')} to recheck, "
        f"{statuses.count('unreviewed')} unreviewed."
    )
    if tables:
        print(
            f"{len(tables)} Tables: {found.count('verified')} verified, {found.count('agreed')} auto-checked, "
            f"{found.count('wrong')} wrong, {found.count('stale')} to recheck, "
            f"{found.count('unreviewed')} unreviewed; "
            f"{sum(not t.grid for t in tables)} with no converted grid."
        )
    else:
        print("No Tables to review yet: run bvp convert first.")
    print(
        f"{len(formulas)} formulas: {judged.count('verified')} verified, {judged.count('agreed')} auto-checked, "
        f"{judged.count('wrong')} wrong, {judged.count('stale')} to recheck, "
        f"{judged.count('unreviewed')} unreviewed."
    )
    if converted is None:
        print("No text misses to review yet: run bvp convert (again, if its records changed).")
    else:
        print(
            f"{len(misses)} text misses: {decided.count('explained')} explained, "
            f"{decided.count('must fix')} to fix, {decided.count('undecided')} undecided."
        )
    if req_cards:
        print(f"{len(req_cards)} Requirements, {len(q_cards)} questions from {args.requirements}.")
    print(f"Review page: {index.resolve()}")

    if args.serve:
        _serve(args, tabs, build_cards, [
            args.verdicts,
            args.table_verdicts,
            args.table_proposals,
            args.formula_verdicts,
            args.formula_proposals,
            args.explanations,
            args.requirements,
        ])  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
