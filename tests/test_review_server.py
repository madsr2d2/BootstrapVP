"""The development review server: serves the page and saves verdicts as they are made."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from canary.conversion.figure_registry import RegisteredFigure
from canary.conversion.figure_review import fingerprint, load_verdicts, pairing_fingerprint
from canary.conversion.table_registry import RegisteredTable
from canary.conversion.table_review import fingerprint as table_fingerprint
from canary.conversion.table_review import load_table_verdicts
from canary.review.tabs import figure_tab, table_tab
from canary.review.server import is_private_host, make_server

FIGURE = RegisteredFigure(
    number=9,
    page=36,
    caption="Figure 9 — A frame layout",
    region=(60.0, 544.0, 535.0, 657.0),
    docling_iou=0.93,
)

TABLE = RegisteredTable(
    key="Table 4",
    caption="Table 4 — Bits",
    clause_id="6.4.3",
    page=22,
    box=(42.0, 393.0, 553.0, 752.0),
    caption_box=(245.0, 372.0, 350.0, 387.0),
    grid=[["SOF", "1"]],
)


@pytest.fixture
def server(tmp_path):
    root = tmp_path / "review"
    root.mkdir()
    (root / "index.html").write_text("<!DOCTYPE html><title>Figure review</title>")
    verdicts = tmp_path / "gold" / "figure-review.json"
    tabs = [
        figure_tab(verdicts, [FIGURE]),
        table_tab(verdicts.with_name("table-review.json"), [TABLE]),
    ]
    httpd = make_server(root, tabs=tabs, host="127.0.0.1", port=0)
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

    assert post(f"{url}/api/verdicts/figures", verdict(fingerprint(FIGURE))) == 200

    assert load_verdicts(path)[9].correct is True
    with urllib.request.urlopen(f"{url}/api/verdicts/figures") as response:
        assert [v["number"] for v in json.load(response)] == [9]


def test_a_verdict_on_an_outdated_region_is_refused(server):
    url, path = server

    assert post(f"{url}/api/verdicts/figures", verdict("old-fingerprint")) == 409
    assert post(f"{url}/api/verdicts/figures", {**verdict(fingerprint(FIGURE)), "number": 99}) == 409
    assert load_verdicts(path) == {}


def test_a_drawn_box_is_saved_against_the_figures_page_and_caption(server):
    url, path = server
    box = [55.0, 540.0, 540.0, 660.0]

    assert post(f"{url}/api/verdicts/figures", {**verdict(pairing_fingerprint(FIGURE)), "region": box}) == 200
    assert load_verdicts(path)[9].region == tuple(box)


def test_a_drawn_box_with_the_wrong_fingerprint_or_shape_is_refused(server):
    url, path = server

    drawn = {**verdict(fingerprint(FIGURE)), "region": [55.0, 540.0, 540.0, 660.0]}
    assert post(f"{url}/api/verdicts/figures", drawn) == 409
    upside_down = {**verdict(pairing_fingerprint(FIGURE)), "region": [540.0, 540.0, 55.0, 660.0]}
    assert post(f"{url}/api/verdicts/figures", upside_down) == 400
    assert load_verdicts(path) == {}


@pytest.mark.parametrize("host", ["0.0.0.0", "8.8.8.8", "::"])
def test_the_server_refuses_to_listen_on_an_open_or_public_address(tmp_path, host):
    with pytest.raises(ValueError, match="private"):
        make_server(tmp_path, tabs=[], host=host, port=0)


@pytest.mark.parametrize("host", ["127.0.0.1", "192.168.8.100", "100.95.207.52"])
def test_loopback_lan_and_tailscale_addresses_count_as_private(host):
    assert is_private_host(host)


def test_a_tables_right_cells_are_saved_and_listed_apart_from_the_figures(server):
    url, path = server
    judged = {
        "key": "Table 4", "fingerprint": table_fingerprint(TABLE), "correct": False,
        "cells": [["SOF", "<"]], "reviewed_at": "2026-12-12T10:00:00Z",
    }

    assert post(f"{url}/api/verdicts/tables", judged) == 200
    assert post(f"{url}/api/verdicts/tables", {**judged, "cells": [["^", "1"]]}) == 400
    assert post(f"{url}/api/verdicts/tables", {**judged, "fingerprint": "lapsed"}) == 409
    assert post(f"{url}/api/verdicts/unknown", judged) == 404

    assert load_table_verdicts(path.with_name("table-review.json"))["Table 4"].cells == [["SOF", "<"]]
    assert load_verdicts(path) == {}
    with urllib.request.urlopen(f"{url}/api/verdicts/tables") as response:
        assert [v["key"] for v in json.load(response)] == ["Table 4"]
