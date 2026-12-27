"""The development review server: serves the page and saves verdicts as they are made."""

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

import pytest

from bvp.conversion.figure_registry import RegisteredFigure
from bvp.conversion.figure_review import fingerprint, load_verdicts, pairing_fingerprint
from bvp.conversion.table_registry import RegisteredTable
from bvp.conversion.table_review import fingerprint as table_fingerprint
from bvp.conversion.table_review import load_table_verdicts
from bvp.conversion.text_review import load_miss_verdicts
from bvp.conversion.traceability import Miss
from bvp.review.cli import addresses, import_saved
from bvp.review.tabs import figure_tab, miss_tab, table_tab
from bvp.review.server import make_server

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

MISS = Miss(
    page=7, box=(43.0, 364.0, 553.0, 377.0), kind="invented", category="list marker",
    clause_id="1", text="- an item", fingerprint="1149765044ddbc0f",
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
        miss_tab(verdicts.with_name("text-explanations.json"), [MISS]),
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
    with urllib.request.urlopen(f"{url}/api/verdicts/figures?t=1") as response:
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


def test_by_default_the_page_opens_at_this_machine_and_from_outside():
    found = addresses("0.0.0.0")

    assert found[0] == "127.0.0.1" and len(found) == len(set(found))
    assert "0.0.0.0" not in found


def test_a_given_address_is_the_only_one_shown():
    assert addresses("192.168.8.100") == ["192.168.8.100"]


def test_a_server_on_all_addresses_is_found_on_this_machine_under_any_name(tmp_path):
    (tmp_path / "index.html").write_text("the page")
    httpd = make_server(tmp_path, tabs=[], host="0.0.0.0", port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        for name in ("127.0.0.1", "review.example"):  # the second as behind a proxy
            request = urllib.request.Request(
                f"http://127.0.0.1:{httpd.server_address[1]}/", headers={"Host": name}
            )
            with urllib.request.urlopen(request) as response:
                assert response.read() == b"the page"
    finally:
        httpd.shutdown()
        httpd.server_close()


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
    described = {**judged, "cells": None, "note": "the last column is missing"}
    assert post(f"{url}/api/verdicts/tables", described) == 200
    assert load_table_verdicts(path.with_name("table-review.json"))["Table 4"].note == described["note"]
    assert load_verdicts(path) == {}
    with urllib.request.urlopen(f"{url}/api/verdicts/tables") as response:
        assert [v["key"] for v in json.load(response)] == ["Table 4"]


EXPLAINED = {
    "page": 7, "box": [43.0, 364.0, 553.0, 377.0], "kind": "invented",
    "fingerprint": MISS.fingerprint, "must_fix": False, "reason": "artefact", "note": "",
    "reviewed_at": "2026-12-12T10:00:00Z",
}
MUST_FIX = {**EXPLAINED, "must_fix": True, "reason": None}


def test_a_miss_is_explained_then_marked_must_fix(server):
    url, path = server
    explanations = path.with_name("text-explanations.json")

    assert post(f"{url}/api/verdicts/texts", EXPLAINED) == 200
    assert load_miss_verdicts(explanations)[MISS.fingerprint].reason == "artefact"
    assert post(f"{url}/api/verdicts/texts", {**EXPLAINED, "reason": "other"}) == 400
    assert post(f"{url}/api/verdicts/texts", {**EXPLAINED, "fingerprint": "changed"}) == 409
    assert post(f"{url}/api/verdicts/texts", MUST_FIX) == 200

    [kept] = load_miss_verdicts(explanations).values()
    assert kept.must_fix and kept.reason is None


def test_saved_files_are_imported_into_the_tab_they_came_from(tmp_path, capsys):
    tabs = [
        figure_tab(tmp_path / "figures.json", [FIGURE]),
        table_tab(tmp_path / "tables.json", [TABLE]),
        miss_tab(tmp_path / "texts.json", [MISS]),
    ]
    saved = tmp_path / "saved.json"
    saved.write_text(json.dumps([MUST_FIX, {**EXPLAINED, "fingerprint": "changed"}]))

    import_saved(saved, tabs)

    assert list(load_miss_verdicts(tmp_path / "texts.json")) == [MISS.fingerprint]
    assert "changed" in capsys.readouterr().out
    assert not (tmp_path / "figures.json").exists() and not (tmp_path / "tables.json").exists()


def test_malformed_content_length_returns_400(server):
    url, _ = server
    request = urllib.request.Request(
        f"{url}/api/reject", data=b"{}", headers={"Content-Length": "abc"}, method="POST"
    )
    with pytest.raises(urllib.error.HTTPError) as raised:
        urllib.request.urlopen(request)
    assert raised.value.code == 400


def test_a_waiter_that_hung_up_does_not_take_the_next_event(server):
    url, _ = server
    address = urlparse(url)
    dead = socket.create_connection((address.hostname, address.port))
    dead.sendall(b"GET /api/next-event HTTP/1.1\r\nHost: localhost\r\n\r\n")
    time.sleep(0.2)  # it is waiting now
    dead.close()
    assert post(f"{url}/api/reject", {"tab": "figures", "key": "9"}) == 200
    with urllib.request.urlopen(f"{url}/api/next-event?timeout=3") as response:
        assert response.status == 200 and json.loads(response.read())["key"] == "9"


def test_another_web_site_may_not_post(server):
    url, _ = server
    body = json.dumps({"tab": "figures", "key": "9"}).encode()
    for origin, status in (("http://evil.example", 403), (url, 200)):
        request = urllib.request.Request(f"{url}/api/reject", data=body, headers={"Origin": origin})
        try:
            with urllib.request.urlopen(request) as response:
                assert response.status == status
        except urllib.error.HTTPError as error:
            assert error.code == status
