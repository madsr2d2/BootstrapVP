"""Serves the review page to this machine, a phone or another computer.

It saves each verdict as it is given, knows what the reviewer has on screen (``/api/view``), and
tells open pages when the Requirements changed. It has no login: what can reach it is up to the
network.
"""

from __future__ import annotations

import json
import re
import threading
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from pydantic import ValidationError

from bvp.lines import Lines
from bvp.requirements import describe, read_requirements
from bvp.review.cards import review_cards
from bvp.review.verdicts import QuestionVerdict, Refused, RequirementVerdict, judge_question, judge_requirement

_PAGE = re.compile(r"/api/page/([1-9]\d*)\.png")
_MAX_BODY = 256 * 1024


class _State:
    """What the reviewer has on screen, and whether the server is closing."""

    def __init__(self) -> None:
        self.view: dict[str, str] = {}
        """The tab and key of the card last looked at, the citation open beside it, and what was searched for."""
        self.closed = threading.Event()


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], handler, state: _State) -> None:
        self.state = state
        super().__init__(address, handler)

    def shutdown(self) -> None:
        self.state.closed.set()
        super().shutdown()


class _Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, requirements: Path, lines: Lines, state: _State, **kwargs) -> None:
        self.requirements, self.lines, self.state = requirements, lines, state
        super().__init__(*args, **kwargs)

    def _reply(self, status: int, body: str | bytes, content_type: str = "text/plain", cache: str = "no-store") -> None:
        if isinstance(body, str):
            body, content_type = body.encode(), f"{content_type}; charset=utf-8"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _reply_json(self, value: object) -> None:
        self._reply(200, json.dumps(value), "application/json")

    def _serve_events(self) -> None:
        """Say when the file was written, now and each time it is again."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        said = None
        try:
            while not self.state.closed.is_set():
                if (written := self.requirements.stat().st_mtime_ns) != said:
                    said = written
                    self.wfile.write(f"data: {written}\n\n".encode())
                    self.wfile.flush()
                self.state.closed.wait(0.5)
        except OSError:
            pass  # the page was closed

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path == "/":
            self._reply(200, files("bvp.review").joinpath("review.html").read_text(encoding="utf-8"), "text/html")
        elif url.path == "/api/cards":
            try:
                cards = review_cards(read_requirements(self.requirements), self.lines)
            except ValueError as error:  # an edit by hand broke the file
                self._reply(500, str(error))
                return
            self._reply_json({"cards": cards, "pages": self.lines.page_count})
        elif url.path == "/api/events":
            self._serve_events()
        elif url.path == "/api/view":
            self._reply_json(self.state.view)
        elif url.path == "/api/find":
            self._reply_json(self.lines.find(parse_qs(url.query).get("q", [""])[0]))
        elif (page := _PAGE.fullmatch(url.path)) and (png := self.lines.image(int(page[1]))):
            self._reply(200, png, "image/png", cache="private, max-age=300")
        else:
            self._reply(404, "not found")

    def do_POST(self) -> None:
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            self._reply(403, "only the review page itself may post here")  # another web site
            return
        length = self.headers.get("Content-Length") or ""
        if not length.isdecimal() or not 0 < int(length) <= _MAX_BODY:
            self._reply(400, "missing or oversized body")
            return
        body = self.rfile.read(int(length))
        try:
            if self.path == "/api/view":
                self.state.view = {name: str(value) for name, value in dict(json.loads(body)).items() if value}
            elif self.path == "/api/verdicts/requirements":
                judge_requirement(self.requirements, RequirementVerdict.model_validate_json(body))
            elif self.path == "/api/verdicts/questions":
                judge_question(self.requirements, QuestionVerdict.model_validate_json(body))
            else:
                self._reply(404, "not found")
                return
        except Refused as refusal:
            self._reply(409, str(refusal))
        except ValidationError as error:
            self._reply(400, f"not a verdict: {describe(error)}")
        except (TypeError, ValueError) as error:
            self._reply(400, str(error))
        else:
            self._reply(200, "saved")


def make_server(requirements: Path, lines: Lines, host: str, port: int) -> ThreadingHTTPServer:
    """A server for the review of ``requirements``, whose citations are ``lines``."""
    state = _State()
    return _Server((host, port), partial(_Handler, requirements=requirements, lines=lines, state=state), state)
