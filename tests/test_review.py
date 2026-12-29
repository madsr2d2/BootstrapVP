"""The review server: what it serves, the verdicts it takes, and what the agent is shown of it."""

import json
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import ask_elsewhere

from bvp.lines import Lines
from bvp.requirements import read_requirements
from bvp.review.cli import _print_addresses, _serve_near, addresses
from bvp.review.cli import main as review_main
from bvp.review.server import make_server
from bvp.review.update import update_question, update_requirement


class Page:
    """An open review page."""

    def __init__(self, port: int) -> None:
        self.port, self.url = port, f"http://127.0.0.1:{port}"

    def get(self, path: str) -> bytes:
        with urllib.request.urlopen(f"{self.url}/{path}", timeout=10) as response:
            return response.read()

    def cards(self) -> dict[str, list[dict]]:
        return json.loads(self.get("api/cards"))["cards"]

    def post(self, path: str, body: dict, **headers: str) -> tuple[int, str]:
        request = urllib.request.Request(f"{self.url}/{path}", data=json.dumps(body).encode(), headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    def judge(self, requirement_id: str, **said) -> tuple[int, str]:
        [card] = [c for c in self.cards()["requirements"] if c["id"] == requirement_id]
        return self.post("api/verdicts/requirements", {"id": card["id"], "fingerprint": card["fingerprint"], **said})


@pytest.fixture
def page(asked):
    source = read_requirements(asked).source
    assert source
    server = make_server(asked, Lines(source), "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield Page(server.server_address[1])
    server.shutdown()
    server.server_close()


def test_it_serves_the_page_the_cards_the_pdf_and_the_finder(page):
    assert b"<title>BootstrapVP</title>" in page.get("")
    assert json.loads(page.get("api/cards"))["pages"] == 2
    assert json.loads(page.get("api/cards"))["pdf"] == "doors.pdf"  # named in the tab
    first = page.cards()["requirements"][0]
    assert first["citations"][0]["text"] == "The door shall close in 5 s." and first["citations"][0]["boxes"]
    assert [q["index"] for q in first["questions"]] == [1]
    assert page.get("api/page/2.png").startswith(b"\x89PNG")
    assert [hit["id"] for hit in json.loads(page.get("api/find?q=lamp"))] == ["p2-1"]
    for missing in ("api/page/3.png", "api/verdicts/requirements", "nothing"):
        with pytest.raises(urllib.error.HTTPError, match="404"):
            page.get(missing)


def test_a_verdict_is_written_to_the_file(page, asked):
    assert page.judge("R1", accepted=True) == (409, "R1 rests on questions you have not accepted yet: Q1. Accept them first.")
    ask_elsewhere(asked)
    assert page.judge("R1", accepted=True) == (200, "saved")
    assert page.judge("R1", scope="out_of_scope")[0] == 200
    first = read_requirements(asked).requirement[0]
    assert (first.status, first.scope) == ("accepted", "out_of_scope")
    assert page.judge("R1", accepted=False)[0] == page.judge("R1", scope="in_scope")[0] == 200
    first = read_requirements(asked).requirement[0]
    assert (first.status, first.scope) == ("needs_review", "in_scope")


def test_a_verdict_does_not_land_on_text_the_reviewer_did_not_see(page, asked):
    ask_elsewhere(asked)
    seen = page.cards()["requirements"][0]
    update_requirement(asked, "R1", patch={"rule": "The door closes in 9 s."})
    status, why = page.post("api/verdicts/requirements", {"id": "R1", "fingerprint": seen["fingerprint"], "accepted": True})
    assert status == 409 and "changed" in why
    update_question(asked, index=1, answer="Only on fault.")
    status, why = page.post("api/verdicts/questions", {"question": "Does it beep?", "answer": "Never.", "accepted": True})
    assert status == 409 and "changed" in why
    file = read_requirements(asked)
    assert file.requirement[0].status == "needs_review" and file.question[0].answer == "Only on fault."


def test_verdicts_given_at_the_same_time_lose_nothing(page, asked):
    ask_elsewhere(asked)
    update_question(asked, index=1, answer="No.", not_affected={}, search=["beep"])
    with ThreadPoolExecutor(3) as pool:
        saved = [
            pool.submit(page.judge, "R1", accepted=True),
            pool.submit(page.judge, "R2", scope="out_of_scope"),
            pool.submit(page.post, "api/verdicts/questions", {"question": "Does it beep?", "answer": "No.", "accepted": True}),
        ]
    assert [each.result() for each in saved] == [(200, "saved")] * 3
    file = read_requirements(asked)
    assert [(r.status, r.scope) for r in file.requirement] == [("accepted", "in_scope"), ("accepted", "out_of_scope")]
    assert file.question[0].accepted


def test_what_is_no_verdict_is_refused(page, asked):
    before = asked.read_text()
    assert page.post("api/verdicts/requirements", {"id": "R1"})[0] == 400
    assert page.post("api/verdicts/figures", {"id": "R1"})[0] == 404
    assert page.post("api/view", {}, **{"Content-Length": "abc"})[0] == 400
    assert page.post("api/view", {}, Origin="http://evil.example")[0] == 403  # another web site
    assert page.post("api/view", {}, Origin=page.url)[0] == 200
    assert asked.read_text() == before


def test_the_page_opens_only_under_a_name_of_its_own(page):
    for host in ("BootstrapVP:8765", "bootstrapvp.local", "bootstrapvp.localhost:8765", "localhost:1", "192.168.8.100:8765", "[::1]:8765"):
        assert page.post("api/view", {}, Host=host)[0] == 200
    for host in ("evil.example:8765", "bootstrapvp.evil.example", "[", ""):  # a web site that points its name here
        assert page.post("api/view", {}, Host=host, Origin=f"http://{host}")[0] == 403
        with pytest.raises(urllib.error.HTTPError, match="403"):
            urllib.request.urlopen(urllib.request.Request(f"{page.url}/api/cards", headers={"Host": host}), timeout=10)


def test_the_agent_sees_what_is_on_screen(page, asked, capsys):
    def shown() -> str:
        assert review_main(["show", "--port", str(page.port)]) == 0
        return capsys.readouterr().out

    assert "Nothing is on screen" in shown()
    page.post("api/view", {"tab": "requirements", "key": "R1", "citation": "p1-2", "find": "lamp", "found": "[p2-1]: red"})
    said = shown()
    assert "rule: The door closes in 5 s." in said and "[p1-2] (p.1): The door shall close in 5 s." in said
    assert "Open beside it: [p1-2]" in said and "Searched the PDF for 'lamp', stopped at [p2-1]: red" in said
    update_requirement(asked, "R1", patch={"rule": "The door closes in 4 s."})
    assert "in 4 s." in shown()
    page.post("api/view", {"tab": "questions", "key": "Does it beep?"})
    assert "index: 1" in shown()


def test_the_agent_is_shown_what_is_still_to_check(page, asked, capsys):
    def shown() -> str:
        assert review_main(["show", "--port", str(page.port)]) == 0
        return capsys.readouterr().out

    assert "Still to do" not in shown()  # nothing answered
    update_question(asked, index=1, answer="No.")
    assert "Q1: R1" in shown()
    update_question(asked, index=1, not_affected={"R1": "Only about closing."})
    assert "Q1: topic search" in shown()
    update_question(asked, index=1, search=["beep"])
    assert "Still to do" not in shown()


def test_an_open_page_is_told_when_the_file_changes(page, asked):
    with urllib.request.urlopen(f"{page.url}/api/events", timeout=10) as events:
        first = [events.readline(), events.readline()][0]
        update_requirement(asked, "R1", patch={"rule": "The door closes in 4 s."})
        assert first.startswith(b"data: ") and events.readline().startswith(b"data: ") and events.readline() == b"\n"


def test_a_closed_page_leaves_no_thread_behind(page):
    before = threading.active_count()
    for _ in range(3):
        with urllib.request.urlopen(f"{page.url}/api/events", timeout=10) as events:
            events.readline()
    until = time.monotonic() + 5
    while threading.active_count() > before and time.monotonic() < until:
        time.sleep(0.05)
    assert threading.active_count() <= before


def test_by_default_the_page_opens_at_this_machine_and_from_outside():
    found = addresses("0.0.0.0")
    assert found[:2] == addresses("127.0.0.1") == ["bootstrapvp.localhost", "127.0.0.1"] and len(found) == len(set(found)) and "0.0.0.0" not in found
    assert addresses("192.168.8.100") == ["192.168.8.100"]


def test_a_review_needs_a_drafted_set_and_its_pdf(path, tmp_path, capsys):
    assert review_main(["--requirements", str(tmp_path / "none.toml")]) == 2
    assert "No Requirements from bvp draft" in capsys.readouterr().err
    (path.parent / "doors.pdf").write_bytes(b"another")
    assert review_main(["--requirements", str(path)]) == 2
    assert "is not the PDF" in capsys.readouterr().err


def test_a_review_that_is_open_already_is_named_and_not_served_twice(page, asked, capsys):
    assert review_main(["--requirements", str(asked), "--host", "127.0.0.1", "--port", str(page.port)]) == 0
    said = capsys.readouterr().out
    assert "is open already" in said and f"http://bootstrapvp.localhost:{page.port}/" in said


def test_a_port_that_another_has_is_passed_over(page, asked, tmp_path, capsys):
    (tmp_path / "other.toml").write_text(asked.read_text())
    source = read_requirements(asked).source
    assert source
    server = _serve_near(tmp_path / "other.toml", Lines(source), "127.0.0.1", page.port)
    assert not isinstance(server, tuple)
    server.server_close()
    assert page.port < server.server_address[1] < page.port + 10
    assert f"Port {page.port} is taken by the review of {asked.resolve()}." in capsys.readouterr().out


def test_port_80_is_left_out_of_the_address(capsys):
    _print_addresses("127.0.0.1", 80)
    assert "http://bootstrapvp.localhost/\n" in capsys.readouterr().out


def test_a_file_broken_by_hand_is_named_on_the_page(page, asked):
    asked.write_text(asked.read_text().replace('strength = "SHALL"', 'strength = "WILL"'))
    with pytest.raises(urllib.error.HTTPError) as refused:
        page.cards()
    assert refused.value.code == 500 and b"requirement.0.strength" in refused.value.read()
