"""The development review server: serves the page and saves verdicts as they are made."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from canary.conversion.figure_registry import RegisteredFigure
from canary.conversion.figure_review import fingerprint, load_verdicts, pairing_fingerprint
from canary.review.server import is_private_host, make_server

FIGURE = RegisteredFigure(
    number=9,
    page=36,
    caption="Figure 9 — A frame layout",
    region=(60.0, 544.0, 535.0, 657.0),
    docling_iou=0.93,
)


@pytest.fixture
def server(tmp_path):
    root = tmp_path / "review"
    root.mkdir()
    (root / "index.html").write_text("<!DOCTYPE html><title>Figure review</title>")
    verdicts = tmp_path / "gold" / "figure-review.json"
    httpd = make_server(root, verdicts, figures={9: FIGURE}, host="127.0.0.1", port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", verdicts
    httpd.shutdown()
    httpd.server_close()


def post(url: str, body: dict) -> int:
    request = urllib.request.Request(
        url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def verdict(fingerprint: str) -> dict:
    return {
        "number": 9,
        "fingerprint": fingerprint,
        "correct": True,
        "note": "",
        "reviewed_at": "2026-12-11T20:00:00Z",
    }


def test_the_server_serves_the_review_page(server):
    url, _ = server

    with urllib.request.urlopen(f"{url}/") as response:
        assert b"Figure review" in response.read()


def test_a_verdict_posted_by_the_page_is_saved_and_listed(server):
    url, path = server

    assert post(f"{url}/api/verdicts", verdict(fingerprint(FIGURE))) == 200

    assert load_verdicts(path)[9].correct is True
    with urllib.request.urlopen(f"{url}/api/verdicts") as response:
        assert [v["number"] for v in json.load(response)] == [9]


def test_a_verdict_on_an_outdated_region_is_refused(server):
    url, path = server

    assert post(f"{url}/api/verdicts", verdict("old-fingerprint")) == 409
    assert post(f"{url}/api/verdicts", {**verdict(fingerprint(FIGURE)), "number": 99}) == 409
    assert load_verdicts(path) == {}


def test_a_drawn_box_is_saved_against_the_figures_page_and_caption(server):
    url, path = server
    box = [55.0, 540.0, 540.0, 660.0]

    assert post(f"{url}/api/verdicts", {**verdict(pairing_fingerprint(FIGURE)), "region": box}) == 200
    assert load_verdicts(path)[9].region == tuple(box)


def test_a_drawn_box_with_the_wrong_fingerprint_or_shape_is_refused(server):
    url, path = server

    drawn = {**verdict(fingerprint(FIGURE)), "region": [55.0, 540.0, 540.0, 660.0]}
    assert post(f"{url}/api/verdicts", drawn) == 409
    upside_down = {**verdict(pairing_fingerprint(FIGURE)), "region": [540.0, 540.0, 55.0, 660.0]}
    assert post(f"{url}/api/verdicts", upside_down) == 400
    assert load_verdicts(path) == {}


@pytest.mark.parametrize("host", ["0.0.0.0", "8.8.8.8", "::"])
def test_the_server_refuses_to_listen_on_an_open_or_public_address(tmp_path, host):
    with pytest.raises(ValueError, match="private"):
        make_server(tmp_path, tmp_path / "v.json", figures={}, host=host, port=0)


@pytest.mark.parametrize("host", ["127.0.0.1", "192.168.8.100", "100.95.207.52"])
def test_loopback_lan_and_tailscale_addresses_count_as_private(host):
    assert is_private_host(host)
