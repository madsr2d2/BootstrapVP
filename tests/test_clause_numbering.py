"""Clause headings read off the PDF, and Clause numbering checked against it (synthetic PDFs)."""

import pymupdf
import pytest

from canary.conversion.clause_numbering import check_numbering
from canary.conversion.rebuild import rebuilt_records
from canary.conversion.records import Element, ElementKind, Span
from canary.conversion.text_layer import load_text_layer
from specification_profiles import ISO

LEFT, RIGHT = 72.0, 523.0


class Page:
    """Prints lines on a page, and reads each as a parser would: an element with its box."""

    def __init__(self, page: pymupdf.Page):
        self.page = page
        self.number = (page.number or 0) + 1

    def line(self, top: float, text: str, *, bold=False, x=LEFT, kind: ElementKind = "text", read=None) -> Element:
        self.page.insert_text((x, top + 10), text, fontsize=10, fontname="hebo" if bold else "helv")
        return self.read(top, text if read is None else read, kind=kind, x=x)

    def read(self, top: float, text: str, *, kind: ElementKind = "text", x=LEFT, lines=1) -> Element:
        box = (x - 1, top, RIGHT, top + 14 * lines)
        return Element(
            kind=kind, text=text, page=self.number, provenance=[Span(page=self.number, bbox=box)]
        )

    def rule(self, x0, y0, x1, y1) -> None:
        self.page.draw_line((x0, y0), (x1, y1))


@pytest.fixture
def document(tmp_path):
    """A PDF to print on, and the records Conversion makes of what the parser read."""

    class Document:
        def __init__(self):
            self.pdf = pymupdf.open()

        def new_page(self) -> Page:
            return Page(self.pdf.new_page(width=595, height=842))

        def layer(self):
            self.pdf.save(tmp_path / "s.pdf")
            return load_text_layer(tmp_path / "s.pdf")

        def records(self, *elements: Element):
            return rebuilt_records(list(elements), self.layer(), ISO)

    return Document()


def ids(records) -> list[str]:
    return [r.clause_id for r in records]


# -- Headings ---------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["heading", "text"])  # whatever the parser labels the number
def test_a_bare_number_printed_as_a_heading_opens_its_clause(document, kind):
    page = document.new_page()
    records = document.records(
        page.line(100, "3 Terms", bold=True, kind="heading"),
        page.line(120, "Terms used here."),
        page.line(140, "3.1", bold=True, kind=kind),
        page.line(154, "idle state", bold=True, kind="heading"),
        page.line(168, "IS", bold=True, kind="heading"),
        page.line(182, "no traffic on the bus"),
        page.line(200, "3.2", bold=True, kind=kind),
        page.line(214, "node", bold=True, kind="heading"),
        page.line(228, "what sends and receives"),
    )

    assert [(r.clause_id, r.title) for r in records] == [
        ("3", "Terms"), ("3.1", "idle state"), ("3.2", "node"),
    ]
    assert [r.markdown for r in records] == [
        "Terms used here.", "IS\n\nno traffic on the bus", "what sends and receives",
    ]
    # Its heading is the number as printed, then the term.
    assert [s.bbox[1] for s in records[1].heading_provenance] == [140, 154]


def test_a_number_not_printed_as_a_heading_opens_no_clause(document):
    page = document.new_page()
    for x in (60, 120):
        page.rule(x, 176, x, 196)
    records = document.records(
        page.line(100, "3 Terms", bold=True, kind="heading"),
        page.line(140, "3.1", kind="heading"),  # running text: not bold
        page.line(160, "3.2", bold=True, x=200, kind="heading"),  # bold, but not at the margin
        page.line(180, "3.3", bold=True, kind="heading"),  # in a ruled Table
        page.line(200, "3.4", bold=True, kind="heading"),  # opens a line that goes on in roman
        page.line(200, "applies here", x=100),
    )

    assert ids(records) == ["3"]
    assert records[0].markdown.split("\n\n")[:4] == ["3.1", "3.2", "3.3", "3.4"]


def test_a_page_number_opens_no_clause(document):
    page = document.new_page()
    records = document.records(
        page.line(100, "1 Scope", bold=True, kind="heading"),
        page.line(120, "Plain text."),
        page.line(815, "2", bold=True, kind="heading"),
    )

    assert ids(records) == ["1"]


def test_a_heading_the_parser_reads_as_text_opens_its_clause(document):
    page = document.new_page()
    records = document.records(
        page.line(100, "1 Scope", bold=True, kind="heading"),
        page.line(120, "1.1 General", bold=True, read="- 1.1 General"),
        page.line(140, "Plain text."),
    )

    assert [(r.clause_id, r.title) for r in records] == [("1", "Scope"), ("1.1", "General")]


# -- The numbering check ------------------------------------------------------------


def faults(document, *elements: Element) -> list[tuple[str, str]]:
    layer = document.layer()
    found = check_numbering(rebuilt_records(list(elements), layer, ISO), layer)
    return [(f.clause_id, f.reason) for f in found]


def test_numbering_that_is_complete_and_as_printed_has_no_fault(document):
    contents = document.new_page()
    for i, entry in enumerate(["1 Scope", "2 Bits", "Annex A (normative) Hints"]):
        contents.line(100 + 20 * i, f"{entry} {'.' * 30} {i + 1}")
    page = document.new_page()
    assert faults(
        document,
        page.line(100, "1 Scope", bold=True, kind="heading"),
        page.line(120, "2 Bits", bold=True, kind="heading"),
        page.line(140, "2.1 Rate", bold=True, kind="heading"),
        page.line(160, "2.1.1 Nominal", bold=True, kind="heading"),
        page.line(180, "2.2 Time", bold=True, kind="heading"),
        page.line(200, "Annex A", bold=True, x=280, kind="heading"),
        page.line(220, "A.1 Clocks", bold=True, kind="heading"),
        page.line(240, "A.2 Edges", bold=True, kind="heading"),
    ) == []


def test_a_missing_last_sub_clause_is_charged_to_the_record_holding_its_text(document):
    page = document.new_page()
    page.line(140, "1.2 Last", bold=True)
    page.line(154, "The last one shall hold.")
    assert faults(
        document,
        page.line(100, "1 Scope", bold=True, kind="heading"),
        page.line(120, "1.1 First", bold=True, kind="heading"),
        # The parser runs the heading into the paragraph below it.
        page.read(140, "1.2 Last The last one shall hold.", lines=2),
        page.line(180, "2 Bits", bold=True, kind="heading"),
    ) == [("1.1", "holds the text of 1.2, whose heading is printed on p. 1 but opens no record")]


def test_a_contents_entry_with_no_record_is_charged_to_the_record_before_it(document):
    contents = document.new_page()
    for i, entry in enumerate(["1 Scope", "1.1 First", "2 Bits", "2.1 Rate"]):
        contents.line(100 + 20 * i, f"{entry} {'.' * 30} {i + 1}")
    page = document.new_page()
    assert faults(
        document,
        page.line(100, "1 Scope", bold=True, kind="heading"),
        page.line(120, "1.1 First", bold=True, kind="heading"),
        page.line(140, "2 Bits", bold=True, kind="heading"),
        page.line(160, "2.1 Rate"),  # printed in roman, so not known as a heading
    ) == [("2", "may hold the text of 2.1, which is in the contents list but has no record")]


def test_a_gap_is_charged_to_the_record_before_it(document):
    page = document.new_page()
    assert faults(
        document,
        page.line(100, "1 Scope", bold=True, kind="heading"),
        page.line(120, "1.1 First", bold=True, kind="heading"),
        page.line(140, "1.1.1 Deeper", bold=True, kind="heading"),
        page.line(160, "1.5 Fifth", bold=True, kind="heading"),
        page.line(180, "3.1 Orphan", bold=True, kind="heading"),
    ) == [
        ("1.1.1", "may hold the text of 1.2 to 1.4, which the numbering skips"),
        ("1.5", "may hold the text of 2 to 3, which the numbering skips"),
    ]


def test_a_record_whose_heading_is_not_printed_as_one_is_at_fault(document):
    page = document.new_page()
    assert faults(
        document,
        page.line(100, "1 Scope", bold=True, kind="heading"),
        page.line(120, "2 of these bits are sent.", kind="heading"),
        page.line(140, "2 Bits", bold=True, kind="heading"),
    ) == [
        ("1", "may lack text: what follows on p. 1 is in record 2"),
        ("2", "has a heading on p. 1 that is not printed as one"),
        ("2", "holds the text of 2, whose heading is printed on p. 1 but opens no record"),
    ]


def test_duplicates_and_ids_out_of_order_are_at_fault(document):
    page = document.new_page()
    found = faults(
        document,
        page.line(100, "1 Scope", bold=True, kind="heading"),
        page.line(120, "3 Frames", bold=True, kind="heading"),
        page.line(140, "2 Bits", bold=True, kind="heading"),
        page.line(160, "4 Errors", bold=True, kind="heading"),
        page.line(180, "4.1 Flags", bold=True, kind="heading"),
        page.line(200, "4 Errors", bold=True, kind="heading"),
    )

    assert found == [
        ("3", "is out of order: 2 comes after it"),
        ("2", "is out of order: it comes after 3"),
        ("4", "is out of order: it comes after 4.1"),
        ("4", "has 2 records"),
        ("4.1", "is out of order: 4 comes after it"),
    ]


def test_text_in_the_record_of_another_clause_than_it_is_printed_under_is_a_fault(document):
    page = document.new_page()
    scope, first = page.line(100, "1 Scope", bold=True), page.line(120, "1.1 First", bold=True)
    text = page.line(140, "The first one shall hold.")
    second = page.line(160, "1.2 Second", bold=True)
    assert faults(document, scope, first, second, text) == [
        ("1.1", "lacks text printed on p. 1 that is in record 1.2"),
        ("1.2", "holds text printed on p. 1 under 1.1"),
    ]


def test_a_title_the_parser_ran_into_the_text_below_is_a_fault(document):
    page = document.new_page()
    page.line(120, "1.1 First", bold=True)
    page.line(134, "The first one shall hold.")
    assert faults(
        document,
        page.line(100, "1 Scope", bold=True, kind="heading"),
        page.read(120, "1.1 First The first one shall hold.", kind="heading", lines=2),
    ) == [("1.1", "has a title that takes in text printed on p. 1 that is no heading")]


def test_a_clause_the_contents_list_leaves_out_beside_those_it_lists_is_a_fault(document):
    contents = document.new_page()
    for i, entry in enumerate(["1 Scope", "2 Bits", "2.1 Rate"]):
        contents.line(100 + 20 * i, f"{entry} {'.' * 30} {i + 1}")
    page = document.new_page()
    assert faults(
        document,
        page.line(100, "1 Scope", bold=True, kind="heading"),
        page.line(120, "1.1 A level not listed", bold=True, kind="heading"),
        page.line(140, "2 Bits", bold=True, kind="heading"),
        page.line(160, "2.1 Rate", bold=True, kind="heading"),
        page.line(180, "3 bits are sent", bold=True),
    ) == [
        ("2.1", "may lack text: what follows on p. 2 is in record 3"),
        ("3", "is not in the contents list, which lists the Clauses beside it"),
    ]


@pytest.mark.parametrize("x", [LEFT, LEFT + 4])
def test_a_number_that_is_almost_a_heading_is_a_fault_where_it_would_be_the_next_clause(document, x):
    page = document.new_page()
    number = page.line(140, "1.2", bold=True, x=x)
    if x == LEFT:
        page.line(140, "in roman", x=100)
    assert faults(
        document,
        page.line(100, "1 Scope", bold=True, kind="heading"),
        page.line(120, "1.1 First", bold=True, kind="heading"),
        number,
        page.line(160, "1.9", bold=True, x=200),  # a value: no Clause would come next here
        page.line(180, "1.1", bold=True, x=200),  # a reference: that Clause has its record
        page.line(200, "Plain text."),
    ) == [("1.1", "may hold the text of 1.2, printed much like a heading on p. 1")]
