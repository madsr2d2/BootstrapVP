"""bvp review: serve the page on which a human reviews the Requirements, beside the PDF.

bvp review show prints what the reviewer has on screen, and bvp review update changes the
Requirements; both are for the agent.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import urllib.request
from pathlib import Path

from bvp.lines import Lines
from bvp.paths import resolve_workspace
from bvp.requirements import read_requirements
from bvp.review import update
from bvp.review.server import LOCAL_NAME, make_server


def addresses(host: str) -> list[str]:
    """Where a server that listens on ``host`` can be opened: this machine, its network, Tailscale."""
    if host == "127.0.0.1":
        return [LOCAL_NAME, host]
    if host != "0.0.0.0":
        return [host]
    found = [LOCAL_NAME, "127.0.0.1"]
    for towards in ("192.0.2.1", "100.100.100.100"):  # any outside address, and Tailscale's own
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.connect((towards, 9))  # picks the address to send from, and sends nothing
            except OSError:
                continue
            found.append(probe.getsockname()[0])
    return list(dict.fromkeys(found))


def _describe(card: dict) -> list[str]:
    """What a card holds, as lines for the agent."""
    lines = []
    for field in (
        "index", "id", "name", "strength", "status", "scope", "rule", "signals", "check",
        "coverage", "question", "answer", "alternative", "context", "questions",
    ):  # fmt: skip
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
    return lines


def _unfinished(questions: list[dict]) -> list[str]:
    """What the agent still has to check for the answers that were recorded, as lines to print."""
    return [
        f"  Q{card['index']}: {', '.join(left)}"
        for card in questions
        if card.get("answer") and not card.get("accepted")
        and (
            left := [a["id"] for a in card.get("affected") or () if a["outcome"] == "open"]
            + ([] if card.get("searched") or card.get("as_decided") else ["topic search (--search TERM...)"])
        )
    ]


def show(argv: list[str]) -> int:
    """Print what the reviewer has on screen, and what is still to check for the recorded answers."""
    parser = argparse.ArgumentParser(prog="bvp review show", description=show.__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="where the page is served (default: %(default)s)")
    parser.add_argument("--port", type=int, default=8765, help="the port of the page (default: %(default)s)")
    args = parser.parse_args(argv)
    base = f"http://{args.host}:{args.port}"

    def get(path: str) -> dict:
        with urllib.request.urlopen(f"{base}/api/{path}", timeout=60) as resp:
            return json.loads(resp.read().decode())

    try:
        view, cards = get("view"), get("cards")["cards"]
    except (OSError, ValueError) as error:
        print(f"Could not reach review server at {base}/ ({error}). If it was started with --host, give the same here.", file=sys.stderr)
        return 2
    tab, key = view.get("tab", ""), view.get("key")
    card = next(
        (c for c in cards.get(tab, ()) if key in [str(c.get(n)) for n in ("id", "question")]),
        None,
    )
    if card is None:
        print("Nothing is on screen: the page is not open, or its card is gone.")
    else:
        print(f"On screen: {tab}")
        print("\n".join(_describe(card)))
        if citation := view.get("citation"):
            print(f"Open beside it: [{citation}]")
        if found := view.get("found"):
            print(f"Searched the PDF for {view.get('find')!r}, stopped at {found}")
    if unfinished := _unfinished(cards.get("questions") or []):
        print("Still to do for the recorded answers:")
        print("\n".join(unfinished))
        print("Edit each one it affects (--for-question <N>), rule out the rest (--not-affected ID=REASON), search the others (--search TERM...).")
    return 0


def main(argv: list[str]) -> int:
    if argv and argv[0] in ("show", "update"):
        return (show if argv[0] == "show" else update.main)(argv[1:])
    ws = resolve_workspace()
    parser = argparse.ArgumentParser(
        prog="bvp review", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--requirements", type=Path, default=ws.requirements, help="the file to review (default: %(default)s)")
    parser.add_argument("--host", default="0.0.0.0", help="the address to listen on (default: all of them)")
    parser.add_argument("--port", type=int, default=8765, help="the port of the page (default: %(default)s)")
    args = parser.parse_args(argv)
    try:
        file = read_requirements(args.requirements)
        if not file.source:
            raise ValueError(f"No Requirements from bvp draft in {args.requirements}.")
        lines = Lines(file.source)
        lines.cards(file)  # read the PDF now, not when the page is opened
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    try:
        server = make_server(args.requirements, lines, args.host, args.port)
    except OSError as error:
        print(f"Cannot serve on {args.host}, port {args.port}: {error.strerror}. Give another --port or --host.", file=sys.stderr)
        return 2
    print(f"{len(file.requirement)} Requirements and {len(file.question)} questions from {args.requirements}. Open one of:")
    for address in addresses(args.host):
        print(f"  http://{address}:{args.port}/")
    print("There is no login: whoever can reach the port can read the text and change the review. Ctrl-C stops it.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
