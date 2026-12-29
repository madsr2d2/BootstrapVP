"""A development server for the review page, so it can be reviewed locally or from a phone.

It serves the generated page, saves each verdict as it is made, knows what the reviewer has on
screen (``/api/view``), and pushes live-refresh events over SSE when the agent updates
underlying files. It has no login: what can reach it is up to the network.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from functools import lru_cache, partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from pydantic import ValidationError

from bvp.review.tabs import CHANGED, RefusedVerdict, ReviewTab

_API = "/api/verdicts/"  # followed by the tab's id
_PAGE_API = re.compile(r"^/api/page/([1-9]\d*)\.png$")
_MAX_BODY = 256 * 1024
_PDF_PAGE_DPI = 130
_PDF_LOCK = threading.Lock()


@lru_cache(maxsize=64)
def _render_pdf_page(pdf_path: str, page_number: int) -> bytes | None:
    """Render 1-based ``page_number`` of ``pdf_path`` as PNG bytes; None if out of range."""
    import pymupdf

    with _PDF_LOCK, pymupdf.open(pdf_path) as document:
        if not 1 <= page_number <= len(document):
            return None
        return bytes(document[page_number - 1].get_pixmap(dpi=_PDF_PAGE_DPI).tobytes("png"))


class _LiveState:
    """What the reviewer has on screen, and a version that counts the changes the page has to show."""

    def __init__(self, watch_paths: list[Path] | None = None) -> None:
        self.cond = threading.Condition()
        self.view: dict[str, str] = {}
        """The tab and key of the card last looked at, the citation open beside it, and what was searched for."""
        self.version: int = 0
        self.closed: bool = False
        self._watch_paths = list(watch_paths or [])
        self._mtimes = self._snapshot_mtimes()

    def _snapshot_mtimes(self) -> dict[Path, int]:
        out: dict[Path, int] = {}
        for path in self._watch_paths:
            try:
                out[path] = path.stat().st_mtime_ns
            except OSError:
                out[path] = -1
        return out

    def check_files_changed(self) -> bool:
        """Bump version if any watched file on disk changed since the last check."""
        now = self._snapshot_mtimes()
        with self.cond:
            if now != self._mtimes:
                self._mtimes = now
                self.version += 1
                self.cond.notify_all()
                return True
            return False

    def acknowledge_own_write(self) -> None:
        """Update watched mtimes after the server's own browser-initiated write."""
        with self.cond:
            self._mtimes = self._snapshot_mtimes()

    def bump_refresh(self) -> int:
        with self.cond:
            self._mtimes = self._snapshot_mtimes()
            self.version += 1
            self.cond.notify_all()
            return self.version

    def close(self) -> None:
        with self.cond:
            self.closed = True
            self.cond.notify_all()


class _ReviewServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, server_address, handler_class, *, state: _LiveState) -> None:
        self.live_state = state
        super().__init__(server_address, handler_class)

    def shutdown(self) -> None:
        self.live_state.close()
        super().shutdown()


class _ReviewHandler(SimpleHTTPRequestHandler):
    def __init__(
        self,
        *args,
        tabs: dict[str, ReviewTab],
        lock: threading.Lock,
        state: _LiveState,
        pdf: Path | None = None,
        reload_cards: Callable[[], dict[str, list[dict]]] | None = None,
        find: Callable[[str], list[dict]] | None = None,
        **kwargs,
    ):
        self.tabs = tabs
        self.lock = lock
        self.state = state
        self.pdf = pdf
        self.reload_cards = reload_cards
        self.find = find
        super().__init__(*args, **kwargs)

    def _tab(self) -> ReviewTab | None:
        """The tab whose verdicts this request is about, if any."""
        path = self.path.split("?", 1)[0]
        return self.tabs.get(path.removeprefix(_API)) if path.startswith(_API) else None

    def _reply(self, status: int, body: str, content_type: str = "text/plain") -> None:
        self._reply_bytes(status, body.encode(), f"{content_type}; charset=utf-8")

    def _reply_bytes(
        self, status: int, data: bytes, content_type: str, *, cache: str = "no-store"
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(data)

    def _serve_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        seen = self.state.version
        try:
            self.wfile.write(f"data: {json.dumps({'version': seen})}\n\n".encode())
            self.wfile.flush()
            while not self.state.closed:
                self.state.check_files_changed()
                with self.state.cond:
                    if self.state.version == seen and not self.state.closed:
                        self.state.cond.wait(timeout=1.0)
                    current = self.state.version
                if self.state.closed:
                    break
                if current != seen:
                    seen = current
                    self.wfile.write(f"data: {json.dumps({'version': seen})}\n\n".encode())
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if tab := self._tab():
            with self.lock:
                verdicts = [v.model_dump() for v in tab.load()]
            self._reply(200, json.dumps(verdicts), "application/json")
        elif path == "/api/cards":
            with self.lock:
                cards = self.reload_cards() if self.reload_cards else {}
                verdicts = {tid: [v.model_dump() for v in t.load()] for tid, t in self.tabs.items()}
            self._reply(200, json.dumps({"cards": cards, "verdicts": verdicts}), "application/json")
        elif path == "/api/events":
            self._serve_sse()
        elif path == "/api/view":
            self._reply(200, json.dumps(self.state.view), "application/json")
        elif path == "/api/find" and self.find is not None:
            query = parse_qs(parsed.query).get("q", [""])[0]
            self._reply(200, json.dumps(self.find(query)), "application/json")
        elif path == "/spec.pdf" and self.pdf is not None and self.pdf.exists():
            self._reply_bytes(200, self.pdf.read_bytes(), "application/pdf", cache="private, max-age=300")
        elif (match := _PAGE_API.match(path)) and self.pdf is not None and self.pdf.exists():
            png = _render_pdf_page(str(self.pdf.resolve()), int(match.group(1)))
            if png is None:
                self._reply(404, "page out of range")
            else:
                self._reply_bytes(200, png, "image/png", cache="private, max-age=300")
        else:
            super().do_GET()

    def _read_body(self) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._reply(400, "invalid Content-Length")
            return None
        if not 0 < length <= _MAX_BODY:
            self._reply(400, "missing or oversized body")
            return None
        return self.rfile.read(length)

    def _read_json_body(self) -> dict | None:
        raw = self._read_body()
        if raw is None:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as error:
            self._reply(400, f"invalid json: {error}")
            return None
        if not isinstance(data, dict):
            self._reply(400, "expected json object")
            return None
        return data

    def do_POST(self) -> None:
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            self._reply(403, "only the review page itself may post here")  # another web site
            return
        path = self.path.split("?", 1)[0]
        if path == "/api/refresh":
            version = self.state.bump_refresh()
            self._reply(200, json.dumps({"version": version}), "application/json")
            return
        if path == "/api/view":
            view = self._read_json_body()
            if view is not None:
                self.state.view = {name: str(value) for name, value in view.items() if value}
                self._reply(200, "seen")
            return
        tab = self._tab()
        if tab is None:
            self._reply(404, "not found")
            return
        raw = self._read_body()
        if raw is None:
            return
        try:
            verdict = tab.parse(raw)
        except ValidationError as error:
            problems = "; ".join(e["msg"] for e in error.errors())
            self._reply(400, f"not a verdict: {problems}")
            return
        with self.lock:
            if not tab.is_current(verdict):
                self._reply(409, CHANGED)
                return
            try:
                tab.record(verdict)
            except RefusedVerdict as refusal:
                self._reply(409, str(refusal))
                return
            self.state.acknowledge_own_write()
        self._reply(200, "saved")


def make_server(
    root: Path,
    *,
    tabs: list[ReviewTab],
    host: str,
    port: int,
    pdf: Path | None = None,
    reload_cards: Callable[[], dict[str, list[dict]]] | None = None,
    watch_paths: list[Path] | None = None,
    find: Callable[[str], list[dict]] | None = None,
) -> ThreadingHTTPServer:
    """A server for ``root`` that records verdicts and coordinates live agent review."""
    state = _LiveState(watch_paths=watch_paths)
    handler = partial(
        _ReviewHandler,
        directory=str(root),
        tabs={t.id: t for t in tabs},
        lock=threading.Lock(),
        state=state,
        pdf=pdf,
        reload_cards=reload_cards,
        find=find,
    )
    return _ReviewServer((host, port), handler, state=state)
