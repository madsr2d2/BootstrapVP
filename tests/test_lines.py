"""Reviewing a set from ``bvp draft``: its citations are lines of the PDF, and nothing was converted."""

import json
import re
import threading
import urllib.request

import pymupdf
import pytest
from fake_claude import requirement

from bvp.cli import status_command
from bvp.draft import to_review
from bvp.lines import Lines, source_of
from bvp.mining.requirements import read_requirements, write_requirements
from bvp.review import cli as review
from bvp.review.server import make_server
from bvp.review.tabs import question_tab, requirement_tab
from bvp.review.update import (
    add_requirement,
    delete_requirement,
    merge_requirements,
    set_question,
    update_question,
    update_requirement,
)


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    document = pymupdf.open()
    for lines in (["4.2 Doors", "The door shall close in 5 s.", "It shall lock."], ["The lamp shall be red."]):
        page = document.new_page()
        for n, line in enumerate(lines):
            page.insert_text((72, 100 + 20 * n), line)
    document.save("doors.pdf")
    empty = {name: [] for name in ("permissions", "assumptions", "uncited", "questions")}
    made = [requirement("p1-2:3", id="R1"), requirement("p2-1", id="R2", name="Lamp", rule="It is red.")]
    file, left_out, _ = to_review(empty | {"requirements": made}, source_of(tmp_path / "doors.pdf", [1, 2]))
    assert not left_out
    write_requirements(tmp_path / "requirements.toml", file)
    return tmp_path / "requirements.toml"


def test_a_citation_is_shown_where_it_stands(path):
    source = read_requirements(path).source
    assert source
    card = Lines(source).card("p1-2:3")
    assert (card["page"], card["text"]) == (1, "The door shall close in 5 s.\nIt shall lock.")
    [[_, top, _, bottom], [_, next_top, _, next_bottom]] = card["boxes"]  # one on each line
    assert 0 < top < bottom <= next_top < next_bottom < 1


def test_it_stands_on_the_page_it_cites_most_lines_of(path):
    changed, _ = update_requirement(path, "R1", patch={"from": ["p2-1", "p1-2:3"]})
    assert changed.first_line() == (1, 2)


def test_an_edit_may_cite_only_lines_there_are(path):
    changed, _ = update_requirement(path, "R1", patch={"rule": "It closes.", "from": ["p1-2", "p2-1"]})
    assert (changed.pages, changed.status) == ([1, 2], "needs_review")
    with pytest.raises(ValueError, match="p1-9: there is no such line"):
        update_requirement(path, "R1", patch={"from": ["p1-9"]})
    asked: dict[str, object] = {"question": "Which red?", "from": ["p1-9"]}
    with pytest.raises(ValueError, match="no such line"):
        set_question(path, data=asked)
    assert set_question(path, data=asked | {"from": ["p2-1"]}).cites == ["p2-1"]


def test_a_rule_that_cites_keeps_its_citations_with_its_claims(path):
    changed, _ = update_requirement(path, "R1", patch={"rule": "It closes [p1-2] and locks [p1-3, p2-1]."})
    assert (changed.rule, changed.cites) == ("It closes [p1-2] and locks [p1-3] [p2-1].", ["p1-2", "p1-3", "p2-1"])
    assert read_requirements(path).requirement[0].cites == changed.cites
    refused: tuple[tuple[dict[str, object], str], ...] = (
        ({"rule": "It closes."}, "lost its citations"), ({"from": ["p1-2"]}, "change it there"),
        ({"rule": "It closes [p1-9]."}, "no such line"),
    )  # fmt: skip
    for patch, why in refused:
        with pytest.raises(ValueError, match=why):
            update_requirement(path, "R1", patch=patch)
    with pytest.raises(ValueError, match="merged 'rule'"):
        merge_requirements(path, "R1", ["R2"], patch={"name": "Door"})


def test_a_question_cites_in_its_context(path):
    made = set_question(path, data={"question": "Which red?", "context": "It says red [p2-1]."})
    assert made.cites == ["p2-1"]
    assert set_question(path, index=1, data={"context": "Red [p2-1], as the door [p1-2]."}).cites == ["p2-1", "p1-2"]
    for data, why in (({"context": "Red."}, "lost its citations"), ({"from": ["p1-2"]}, "change it there")):
        with pytest.raises(ValueError, match=why):
            set_question(path, index=1, data=dict(data))


def test_the_marks_in_the_rules_say_what_rests_on_a_question(path):
    def answered(name):
        return {"question": f"{name}?", "answer": name, "alternative": "Not.", "context": "Open [p2-1].", "requirements": ["R1"]}

    for name in ("First", "Second"):
        set_question(path, data=answered(name))
    update_requirement(path, "R2", patch={"rule": "It locks [p1-3]. So it is [decided Q2]."})
    file = read_requirements(path)
    assert [q.updated for q in file.question] == [["R1"], ["R1", "R2"]]
    with pytest.raises(ValueError, match="edit the rule first"):
        update_question(path, index=2, not_affected={"R2": "It is not."})
    with pytest.raises(ValueError, match="edit the rule first"):
        set_question(path, index=2, data={"requirements": ["R1"]})
    with pytest.raises(ValueError, match="out of range"):
        update_requirement(path, "R1", patch={"rule": "It closes [p1-2]. So it is [decided Q9]."})
    set_question(path, index=1)  # removes it, and the other is now the first
    assert read_requirements(path).requirement[1].rule == "It locks [p1-3]. So it is [decided Q1]."
    _, warnings = update_requirement(path, "R2", patch={"rule": "It locks [p1-3]."})
    assert "R2 no longer rests on Q1" in warnings[0]
    assert read_requirements(path).question[0].updated == ["R1"]


def test_a_requirement_does_not_stay_accepted_when_its_question_does_not(path):
    data = {"question": "Which?", "answer": "This.", "alternative": "That.", "context": "Open [p2-1].", "requirements": ["R1"]}
    set_question(path, data=data)
    questions, requirements = question_tab(path), requirement_tab(path)

    def take(accepted):
        questions.record(questions.parse(json.dumps({"question": "Which?", "answer": "This.", "accepted": accepted})))

    take(True)
    for card in read_requirements(path).requirement:
        requirements.record(requirements.parse(json.dumps({"id": card.id, "fingerprint": card.fingerprint, "status": "accepted"})))
    assert [r.status for r in read_requirements(path).requirement] == ["accepted", "accepted"]
    take(False)
    assert [r.status for r in read_requirements(path).requirement] == ["needs_review", "accepted"]


def test_requirements_are_added_merged_rejected_and_deleted(path):
    fields = {k: v for k, v in requirement("p1-3", name="Lock", rule="It locks.").items() if k != "passes"}
    added, _ = add_requirement(path, data=fields)
    assert [r.name for r in read_requirements(path).requirement] == ["Closing", "Lock", "Lamp"]
    merged, _ = merge_requirements(path, "R1", [added.id], patch={"rule": "It closes and locks."})
    assert merged.cites == ["p1-2:3", "p1-3"]
    rejected, _ = update_requirement(path, "R2", reject_reason="No lamp.")
    assert rejected.source_fingerprints is None
    assert delete_requirement(path, "R1") == {"R2": "R1"}


def test_the_page_has_the_requirements_with_their_lines(path, capsys):
    assert review.main(["--requirements", str(path), "--out", "review"]) == 0
    assert "2 Requirements, 0 questions" in capsys.readouterr().out
    page = (path.parent / "review/index.html").read_text()
    islands = dict(re.findall(r'<script type="application/json" id="([\w-]+)">(.*?)</script>', page, re.DOTALL))
    assert len(islands) > 5 and all(json.loads(data) is not None for data in islands.values())
    assert "The door shall close in 5 s." in page and '"total_pages": 2' in page and '"stale_sources": []' in page


def test_a_reviewer_accepts_it_on_the_served_page(path, monkeypatch):
    servers = []
    monkeypatch.setattr("bvp.review.server.make_server", lambda *a, **k: servers.append(make_server(*a, **k)) or servers[0])
    arguments = ["--requirements", str(path), "--out", "review", "--serve", "--host", "127.0.0.1", "--port", "0"]
    running = threading.Thread(target=review.main, args=(arguments,))
    running.start()
    try:
        while not servers:
            running.join(0.05)
            assert running.is_alive()
        base = f"http://127.0.0.1:{servers[0].server_address[1]}"
        card = json.loads(urllib.request.urlopen(f"{base}/api/cards").read())["cards"]["requirements"][0]
        assert card["citations"][0]["boxes"]
        assert urllib.request.urlopen(f"{base}/api/page/2.png").read().startswith(b"\x89PNG")
        verdict = {"id": "R1", "fingerprint": card["fingerprint"], "status": "accepted"}
        urllib.request.urlopen(f"{base}/api/verdicts/requirements", data=json.dumps(verdict).encode())
    finally:
        if servers:
            servers[0].shutdown()
        running.join(5)
    accepted = read_requirements(path).requirement[0]
    assert (accepted.status, accepted.stale_sources) == ("accepted", [])


def test_a_search_tells_which_line_explains_the_word(tmp_path):
    with pymupdf.open() as document:
        for lines in (["ACK acknowledgement ........ 2", "The ACK follows."], ["1.2 ACK acknowledgement", "DAT_O() data output"], ["ACK again"]):
            page = document.new_page()
            for i, text in enumerate(lines):
                page.insert_text((72, 100 + 20 * i), text)
        document.save(tmp_path / "terms.pdf")
    lines = Lines(source_of(tmp_path / "terms.pdf", [3]))
    assert [(hit["id"], hit["explains"]) for hit in lines.find("ACK")] == [
        ("p1-1", False), ("p1-2", False), ("p2-1", True), ("p3-1", True),
    ]  # fmt: skip
    assert [(hit["id"], hit["explains"]) for hit in lines.find("DAT_O")] == [("p2-2", True)]


def test_text_is_found_as_it_is_written(tmp_path):
    with pymupdf.open() as document:
        for text in ("The node is bus-off.", "Bus-off again, bus-off.", "You can use CAN."):
            document.new_page().insert_text((72, 100), text)
        document.save(tmp_path / "find.pdf")
    lines = Lines(source_of(tmp_path / "find.pdf", [1]))
    pages = {query: [hit["page"] for hit in lines.find(query)] for query in ("bus-off", "Bus-off", "bus off", "node is bus", " ")}
    assert pages == {"bus-off": [1, 2], "Bus-off": [2], "bus off": [], "node is bus": [1], " ": []}
    assert [len(lines.find(query)[0]["boxes"]) for query in ("can", "CAN")] == [2, 1]
    ((x0, _, x1, _),) = lines.find("bus-off")[0]["boxes"]  # only the words, near where the font puts them
    begin = 72 + pymupdf.get_text_length("The node is ", fontsize=11)
    assert abs(x0 * 595 - begin) < 2 and abs(x1 * 595 - begin - pymupdf.get_text_length("bus-off", fontsize=11)) < 2


def test_another_pdf_is_refused(path, capsys):
    (path.parent / "doors.pdf").write_bytes(b"another")
    assert review.main(["--requirements", str(path)]) == 2
    assert "is not the PDF" in capsys.readouterr().err


def test_status_knows_a_drafted_set(path, capsys):
    assert status_command(["--requirements", str(path)]) == 0
    said = capsys.readouterr().out
    assert "2 pages read by bvp draft" in said and "2 needs_review" in said
