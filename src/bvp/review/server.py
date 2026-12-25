"""A development server for the review page, so it can be reviewed locally or from a phone.

It serves the generated page, saves each verdict as it is made, wakes a waiting agent on
``POST /api/reject`` or ``POST /api/done``, and pushes live-refresh events over SSE when
the agent updates underlying files. Bind it to a private address (localhost or a Tailscale
address), never a public one, because the page shows the licensed Specification (ADR 0001).
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import threading
import time
from collections import deque
from collections.abc import Callable
from functools import lru_cache, partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from pydantic import ValidationError

from bvp.review.tabs import RefusedVerdict, ReviewTab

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
    """Thread-safe coordination between browser actions, watched files, and a waiting agent."""

    def __init__(self, watch_paths: list[Path] | None = None) -> None:
        self.cond = threading.Condition()
        self.agent_events: deque[dict] = deque()
        self.discussing: dict[str, str] | None = None
        self.applying: list[str] = []
        """Questions whose answer the agent was asked to carry through and has not finished."""
        self._handed: str | None = None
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

    def push_reject(
        self, tab_id: str, key: str, card: dict | None = None, *, action: str = "discuss"
    ) -> None:
        with self.cond:
            if action == "apply_answer":
                if key in self.applying:
                    return
                self.applying.append(key)
            else:
                self.discussing = {"tab": tab_id, "key": key, "action": action}
            self.agent_events.append(
                {"event": "reject", "tab": tab_id, "key": key, "action": action, "card": card or {}}
            )
            self.version += 1
            self.cond.notify_all()

    def push_done(self, *, paused: bool = False) -> None:
        with self.cond:
            self.discussing = None
            self.agent_events.append({"event": "done", "paused": paused})
            self.version += 1
            self.cond.notify_all()

    def acknowledge_own_write(self) -> None:
        """Update watched mtimes after the server's own browser-initiated write."""
        with self.cond:
            self._mtimes = self._snapshot_mtimes()

    def clear_discussing_if(self, tab_id: str, key: str) -> None:
        with self.cond:
            if self.discussing and self.discussing["tab"] == tab_id and str(self.discussing["key"]) == key:
                self.discussing = None
                self.version += 1
                self.cond.notify_all()

    def bump_refresh(self) -> int:
        with self.cond:
            self.discussing = None
            self._mtimes = self._snapshot_mtimes()
            self.version += 1
            self.cond.notify_all()
            return self.version

    def next_agent_event(self, timeout: float | None = None) -> dict | None:
        deadline = None if timeout is None else time.monotonic() + timeout
        with self.cond:
            if self._handed in self.applying:  # an agent that asks for more is done with the last one
                self.applying.remove(self._handed)
                self.version += 1
                self.cond.notify_all()
            self._handed = None
            while not self.agent_events and not self.closed:
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return None
                self.cond.wait(timeout=remaining)
            if self.agent_events:
                event = self.agent_events.popleft()
                self._handed = event["key"] if event.get("action") == "apply_answer" else None
                return event
            return None

    def requeue_agent_event(self, event: dict) -> None:
        """Put an undelivered event back at the front when a stale waiter disconnects."""
        with self.cond:
            self.agent_events.appendleft(event)
            self._handed = None
            self.cond.notify_all()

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
        host: str,
        pdf: Path | None = None,
        reload_cards: Callable[[], dict[str, list[dict]]] | None = None,
        **kwargs,
    ):
        self.tabs = tabs
        self.lock = lock
        self.state = state
        self.host = host
        self.pdf = pdf
        self.reload_cards = reload_cards
        super().__init__(*args, **kwargs)

    def parse_request(self) -> bool:
        """Refuse a public name in ``Host``: another web site may point its own name here (DNS
        rebinding) and would then read the licensed Specification as if it were this page."""
        if not super().parse_request():
            return False
        if _is_own_name(self.headers.get("Host", ""), self.host):
            return True
        self._reply(403, "unknown host name: open the page by its address, or start it with --host NAME")
        return False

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
                discussing, applying = self.state.discussing, list(self.state.applying)
            self._reply(
                200,
                json.dumps({"cards": cards, "verdicts": verdicts, "discussing": discussing, "applying": applying}),
                "application/json",
            )
        elif path == "/api/events":
            self._serve_sse()
        elif path == "/api/next-event":
            qs = parse_qs(parsed.query)
            timeout_str = qs.get("timeout", [None])[0]
            try:
                timeout = float(timeout_str) if timeout_str is not None else None
            except ValueError:
                self._reply(400, "invalid timeout")
                return
            if timeout is not None and timeout < 0:
                self._reply(400, "timeout must be non-negative")
                return
            event = self.state.next_agent_event(timeout=timeout)
            if event is None:
                self._reply(204, "")
            else:
                try:
                    self._reply(200, json.dumps(event), "application/json")
                except (BrokenPipeError, ConnectionResetError):
                    self.state.requeue_agent_event(event)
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
        if path == "/api/done":
            paused = False
            raw_len = self.headers.get("Content-Length")
            if raw_len and raw_len != "0":
                payload = self._read_json_body()
                if payload is None:
                    return
                paused = bool(payload.get("paused", False))
            self.state.push_done(paused=paused)
            self._reply(200, "done")
            def _stop() -> None:
                time.sleep(0.05)
                self.server.shutdown()
            threading.Thread(target=_stop, daemon=True).start()
            return
        if path == "/api/refresh":
            version = self.state.bump_refresh()
            self._reply(200, json.dumps({"version": version}), "application/json")
            return
        if path == "/api/reject":
            payload = self._read_json_body()
            if payload is None:
                return
            tab_id = str(payload.get("tab") or "").strip()
            key = str(payload.get("key") or "").strip()
            if not tab_id or not key or tab_id not in self.tabs:
                self._reply(400, "reject requires a valid tab and key")
                return
            card = payload.get("card") if isinstance(payload.get("card"), dict) else {}
            action = str(payload.get("action") or "discuss").strip() or "discuss"
            self.state.push_reject(tab_id, key, card, action=action)
            self._reply(200, "queued")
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
                self._reply(409, "it changed since this page was made; reload")
                return
            try:
                tab.record(verdict)
            except RefusedVerdict as refusal:
                self._reply(409, str(refusal))
                return
            self.state.acknowledge_own_write()
        if getattr(verdict, "status", "settled") is not None:
            verdict_key = next(
                (str(getattr(verdict, attr)) for attr in ("id", "key", "number", "fingerprint", "question") if hasattr(verdict, attr)),
                "",
            )
            self.state.clear_discussing_if(tab.id, verdict_key)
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


def _is_own_name(host_header: str, served_as: str) -> bool:
    """Whether a ``Host`` header names this server in a way no other web site can.

    That is an address, a name without a dot, a Tailscale or mDNS name, or the ``--host`` given.
    """
    try:
        name = (urlparse(f"//{host_header}").hostname or "").rstrip(".")
    except ValueError:
        return False
    if "." not in name or name == served_as.lower() or name.endswith((".ts.net", ".local")):
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def make_server(
    root: Path,
    *,
    tabs: list[ReviewTab],
    host: str,
    port: int,
    pdf: Path | None = None,
    reload_cards: Callable[[], dict[str, list[dict]]] | None = None,
    watch_paths: list[Path] | None = None,
) -> ThreadingHTTPServer:
    """A server for ``root`` that records verdicts and coordinates live agent review.

    Refuses any address that is not private: the page shows the licensed Specification.
    """
    if not is_private_host(host):
        raise ValueError(f"{host} is not a private address (loopback, LAN or Tailscale)")
    state = _LiveState(watch_paths=watch_paths)
    handler = partial(
        _ReviewHandler,
        directory=str(root),
        tabs={t.id: t for t in tabs},
        lock=threading.Lock(),
        state=state,
        host=host,
        pdf=pdf,
        reload_cards=reload_cards,
    )
    return _ReviewServer((host, port), handler, state=state)
