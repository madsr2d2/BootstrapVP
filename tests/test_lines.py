"""The lines a set cites: their text, their place on the page, and finding text in the PDF."""

import pymupdf
import pytest
from conftest import write_pdf

from bvp.lines import Lines, source_of
from bvp.requirements import read_requirements
from bvp.review.update import update_requirement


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


def test_a_search_tells_which_line_explains_the_word(tmp_path):
    pages = (["ACK acknowledgement ........ 2", "The ACK follows."], ["1.2 ACK acknowledgement", "DAT_O() data output"], ["ACK again"])
    pdf = write_pdf(tmp_path / "terms.pdf", pages)
    lines = Lines(source_of(pdf, [3]))
    assert [(hit["id"], hit["explains"]) for hit in lines.find("ACK")] == [
        ("p1-1", False), ("p1-2", False), ("p2-1", True), ("p3-1", True),
    ]  # fmt: skip
    assert [(hit["id"], hit["explains"]) for hit in lines.find("DAT_O")] == [("p2-2", True)]


def test_text_is_found_as_it_is_written(tmp_path):
    pdf = write_pdf(tmp_path / "find.pdf", (["The node is bus-off."], ["Bus-off again, bus-off."], ["You can use CAN."]))
    lines = Lines(source_of(pdf, [1]))
    pages = {query: [hit["page"] for hit in lines.find(query)] for query in ("bus-off", "Bus-off", "bus off", "node is bus", " ")}
    assert pages == {"bus-off": [1, 2], "Bus-off": [2], "bus off": [], "node is bus": [1], " ": []}
    assert [len(lines.find(query)[0]["boxes"]) for query in ("can", "CAN")] == [2, 1]
    ((x0, _, x1, _),) = lines.find("bus-off")[0]["boxes"]  # only the words, near where the font puts them
    begin = 72 + pymupdf.get_text_length("The node is ", fontsize=11)
    assert abs(x0 * 595 - begin) < 2 and abs(x1 * 595 - begin - pymupdf.get_text_length("bus-off", fontsize=11)) < 2


def test_another_pdf_is_refused(path):
    source = read_requirements(path).source
    assert source
    (path.parent / "doors.pdf").write_bytes(b"another")
    with pytest.raises(ValueError, match="is not the PDF"):
        Lines(source)
    (path.parent / "doors.pdf").unlink()
    with pytest.raises(ValueError, match="is not at"):
        Lines(source)
