"""bvp review: serve the page on which a human reviews the Requirements, beside the PDF.

bvp review show prints what the reviewer has on screen, and bvp review update changes the
Requirements; both are for the agent.
"""

from __future__ import annotations

import argparse
import errno
import http.client
import json
import socket
import sys
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from bvp.lines import Lines
from bvp.paths import resolve_workspace
from bvp.requirements import read_requirements
from bvp.review import update
from bvp.review.server import LOCAL_NAME, make_server

_PORTS = 10
"""How many ports to try, from the one asked for."""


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


def _print_addresses(host: str, port: int) -> None:
    for address in addresses(host):
        print(f"  http://{address}{'' if port == 80 else f':{port}'}/", flush=True)


def _served_at(host: str, port: int) -> tuple[str, str] | None:
    """The file whose review is served there, and the address that server listens on; None if it is none of ours."""
    at = "127.0.0.1" if host == "0.0.0.0" else host
    try:
        with urllib.request.urlopen(f"http://{at}:{port}/api/serves", timeout=3) as resp:
            serves = json.loads(resp.read())
            return serves["requirements"], serves["host"]
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        return None


def _serve_near(requirements: Path, lines: Lines, host: str, port: int) -> ThreadingHTTPServer | tuple[str, int]:
    """A server at ``port``, or at one of the next ones if others have it. Where a review of the same
    file is served already, that server's address and port."""
    last = min(port + _PORTS - 1, 65535)
    for at in range(port, last + 1):
        try:
            return make_server(requirements, lines, host, at)
        except OSError as error:
            if error.errno != errno.EADDRINUSE or at == last:
                raise
            if (found := _served_at(host, at)) and found[0] == str(requirements.resolve()):
                return found[1], at
            print(f"Port {at} is taken by {f'the review of {found[0]}' if found else 'another program'}.", flush=True)
    raise OSError(errno.EINVAL, "there is no such port")


def _describe(card: dict) -> list[str]:
    """What a card holds, as lines for the agent."""
    lines = []
    for field in (
        "index", "id", "name", "strength", "status", "scope", "rule", "signals", "check",
        "coverage", "question", "answer", "overruled", "reason", "alternative", "context", "questions",
    ):  # fmt: skip
        value = card.get(field)
        if field == "questions":
            value = [f"Q{q.get('index')} {q.get('question')} {q.get('answer') or '(open)'}" for q in value or ()]
        if value not in (None, "", [], False):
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
        server = _serve_near(args.requirements, lines, args.host, args.port)
    except PermissionError:
        print(f"Cannot serve on port {args.port}: this machine keeps the low ports, such as 80, for programs with "
              "special rights. Leave out --port.", file=sys.stderr)  # fmt: skip
        return 2
    except OSError as error:
        print(f"Cannot serve on {args.host}, port {args.port}: {error.strerror}. Give another --port or --host.", file=sys.stderr)
        return 2
    if isinstance(server, tuple):
        print(f"The review of {args.requirements} is open already, at:")
        _print_addresses(*server)
        return 0
    port = server.server_address[1]
    print(f"{len(file.requirement)} Requirements and {len(file.question)} questions from {args.requirements}. Open one of:")
    _print_addresses(args.host, port)
    if port != args.port:
        print(f"Give --port {port} to bvp review show.")
    print("There is no login: whoever can reach the port can read the text and change the review. Ctrl-C stops it.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
