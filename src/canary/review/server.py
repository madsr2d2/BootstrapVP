"""A development server for the Figure review page, so it can be reviewed from a phone.

It serves the generated page and saves each verdict as it is made. It exists only
because the maintainer reviews remotely: the real tool is the static page opened from
disk. Bind it to a private address (localhost or a Tailscale address), never a public
one, because the page shows the licensed Specification (ADR 0001).
"""

from __future__ import annotations

import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pydantic import ValidationError

from canary.conversion.figure_registry import RegisteredFigure
from canary.conversion.figure_review import (
    Verdict,
    fingerprint,
    load_verdicts,
    pairing_fingerprint,
    record_verdict,
)

_API = "/api/verdicts"
_MAX_BODY = 64 * 1024


class _ReviewHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, verdicts: Path, figures: dict[int, RegisteredFigure], **kwargs):
        self.verdicts = verdicts
        self.figures = figures
        super().__init__(*args, **kwargs)

    def _reply(self, status: int, body: str, content_type: str = "text/plain") -> None:
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == _API:
            listed = [v.model_dump() for _, v in sorted(load_verdicts(self.verdicts).items())]
            self._reply(200, json.dumps(listed), "application/json")
        else:
            super().do_GET()

    def do_POST(self) -> None:
        if self.path != _API:
            self._reply(404, "not found")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= _MAX_BODY:
            self._reply(400, "missing or oversized body")
            return
        try:
            verdict = Verdict.model_validate_json(self.rfile.read(length))
        except ValidationError as error:
            self._reply(400, f"not a verdict: {error.error_count()} problem(s)")
            return
        figure = self.figures.get(verdict.number)
        expected = None
        if figure is not None:
            expected = pairing_fingerprint(figure) if verdict.region else fingerprint(figure)
        if verdict.fingerprint != expected:
            self._reply(409, f"Figure {verdict.number} changed since this page was made; reload")
            return
        record_verdict(self.verdicts, verdict)
        self._reply(200, "saved")


def make_server(
    root: Path, verdicts: Path, *, figures: dict[int, RegisteredFigure], host: str, port: int
) -> ThreadingHTTPServer:
    """A server for ``root`` that records verdicts on the current registry ``figures``."""
    handler = partial(_ReviewHandler, directory=str(root), verdicts=verdicts, figures=figures)
    return ThreadingHTTPServer((host, port), handler)
