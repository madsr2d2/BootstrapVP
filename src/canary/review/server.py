"""A development server for the review page, so it can be reviewed from a phone.

It serves the generated page and saves each verdict as it is made. It exists only
because the maintainer reviews remotely: the real tool is the static page opened from
disk. Bind it to a private address (localhost or a Tailscale address), never a public
one, because the page shows the licensed Specification (ADR 0001).
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import threading
from functools import lru_cache, partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pydantic import ValidationError

from canary.review.tabs import ReviewTab

_API = "/api/verdicts/"  # followed by the tab's id
_PAGE_API = re.compile(r"^/api/page/([1-9]\d*)\.png$")
_MAX_BODY = 64 * 1024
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


class _ReviewHandler(SimpleHTTPRequestHandler):
    def __init__(
        self,
        *args,
        tabs: dict[str, ReviewTab],
        lock: threading.Lock,
        pdf: Path | None = None,
        **kwargs,
    ):
        self.tabs = tabs
        self.lock = lock
        self.pdf = pdf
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

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if tab := self._tab():
            with self.lock:
                verdicts = [v.model_dump() for v in tab.load()]
            self._reply(200, json.dumps(verdicts), "application/json")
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

    def do_POST(self) -> None:
        if self.path.split("?", 1)[0] == "/api/done":
            self._reply(200, "done")
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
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
        with self.lock:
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
    root: Path, *, tabs: list[ReviewTab], host: str, port: int, pdf: Path | None = None
) -> ThreadingHTTPServer:
    """A server for ``root`` that records the verdicts of each tab.

    Refuses any address that is not private: the page shows the licensed Specification.
    """
    if not is_private_host(host):
        raise ValueError(f"{host} is not a private address (loopback, LAN or Tailscale)")
    handler = partial(
        _ReviewHandler,
        directory=str(root),
        tabs={t.id: t for t in tabs},
        lock=threading.Lock(),
        pdf=pdf,
    )
    return ThreadingHTTPServer((host, port), handler)
