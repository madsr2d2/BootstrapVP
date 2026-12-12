"""A development server for the review page, so it can be reviewed from a phone.

It serves the generated page and saves each verdict as it is made. It exists only
because the maintainer reviews remotely: the real tool is the static page opened from
disk. Bind it to a private address (localhost or a Tailscale address), never a public
one, because the page shows the licensed Specification (ADR 0001).
"""

from __future__ import annotations

import ipaddress
import json
import socket
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pydantic import ValidationError

from canary.review.tabs import ReviewTab

_API = "/api/verdicts/"  # followed by the tab's id
_MAX_BODY = 64 * 1024


class _ReviewHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, tabs: dict[str, ReviewTab], **kwargs):
        self.tabs = tabs
        super().__init__(*args, **kwargs)

    def _tab(self) -> ReviewTab | None:
        """The tab whose verdicts this request is about, if any."""
        return self.tabs.get(self.path.removeprefix(_API)) if self.path.startswith(_API) else None

    def _reply(self, status: int, body: str, content_type: str = "text/plain") -> None:
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if tab := self._tab():
            self._reply(200, json.dumps([v.model_dump() for v in tab.load()]), "application/json")
        else:
            super().do_GET()

    def do_POST(self) -> None:
        tab = self._tab()
        if tab is None:
            self._reply(404, "not found")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= _MAX_BODY:
            self._reply(400, "missing or oversized body")
            return
        try:
            verdict = tab.parse(self.rfile.read(length))
        except ValidationError as error:
            problems = "; ".join(e["msg"] for e in error.errors())
            self._reply(400, f"not a verdict: {problems}")
            return
        if not tab.is_current(verdict):
            self._reply(409, "it changed since this page was made; reload")
            return
        tab.record(verdict)
        self._reply(200, "saved")


_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")  # carrier-grade NAT range Tailscale uses


def is_private_host(host: str) -> bool:
    """Whether every address ``host`` resolves to is loopback, LAN or Tailscale."""
    try:
        resolved = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except socket.gaierror:
        return False
    for address in resolved:
        ip = ipaddress.ip_address(address)
        if ip.is_unspecified or not (ip.is_loopback or ip.is_private or ip in _TAILSCALE):
            return False
    return bool(resolved)


def make_server(
    root: Path, *, tabs: list[ReviewTab], host: str, port: int
) -> ThreadingHTTPServer:
    """A server for ``root`` that records the verdicts of each tab.

    Refuses any address that is not private: the page shows the licensed Specification.
    """
    if not is_private_host(host):
        raise ValueError(f"{host} is not a private address (loopback, LAN or Tailscale)")
    handler = partial(_ReviewHandler, directory=str(root), tabs={t.id: t for t in tabs})
    return ThreadingHTTPServer((host, port), handler)
