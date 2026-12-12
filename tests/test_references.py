"""Finding the Clauses, Tables and Figures a text refers to, in ISO's house style."""

import pytest

from canary.mining.references import find_references


def labels(text: str) -> list[str]:
    return [r.label for r in find_references(text)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("apples follow Clause 8, pears", ["Clause 8"]),
        ("Subclause 7.5 covers pears", ["Clause 7.5"]),
        ("an apple (see 6.6.21). Pears", ["Clause 6.6.21"]),
        ("pears in 6.6.10.5, 6.6.11.5, and in 6.6.12.5.", ["Clause 6.6.10.5", "Clause 6.6.11.5", "Clause 6.6.12.5"]),
        ("Annex A lists pears", ["Annex A"]),
        ("peeled (see Clause A.5).", ["Clause A.5"]),
        ("an apple (see Table\xa04) falls", ["Table 4"]),
        ("apples of Table A.1.", ["Table A.1"]),
        ("**Figure 2** draws apples", ["Figure 2"]),
        ("| Apple | 6.5.3 |\n| Pear | 6.6.19 |", ["Clause 6.5.3", "Clause 6.6.19"]),
    ],
)
def test_a_reference_is_found_in_each_form_iso_prints(text, expected):
    assert labels(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("pears of Figures 20 and 21.", ["Figure 20", "Figure 21"]),
        ("from Table 11 to Table 13, pears", ["Table 11", "Table 12", "Table 13"]),
        ("see Clauses 5 to 7", ["Clause 5", "Clause 6", "Clause 7"]),
        ("see 7.3.1 to 7.3.3", ["Clause 7.3.1", "Clause 7.3.2", "Clause 7.3.3"]),
        ("Annexes B and C", ["Annex B", "Annex C"]),
        ("Tables 4–6", ["Table 4", "Table 5", "Table 6"]),
        ("Figure 2 to 4", ["Figure 2", "Figure 3", "Figure 4"]),
        ("see 6.5.1–6.5.3", ["Clause 6.5.1", "Clause 6.5.2", "Clause 6.5.3"]),
        ("see 5.1/5.2", ["Clause 5.1", "Clause 5.2"]),
    ],
)
def test_a_list_or_range_names_each_item_in_it(text, expected):
    assert labels(text) == expected


def test_a_number_after_a_single_reference_is_not_another_one():
    assert labels("In Table 5 and 3 bits later, Figure 10, 4 bits") == ["Table 5", "Figure 10"]


def test_each_item_is_listed_once():
    assert labels("Table 4 specifies it. See Table 4 and 6.5.1, then 6.5.1.") == ["Table 4", "Clause 6.5.1"]


@pytest.mark.parametrize("text", ["ICS 43.040.15", "pears by Formula (1)", "Formula (A.1)", "9999-3.1"])
def test_other_numbers_are_no_references(text):
    assert find_references(text) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("pears as in ISO 99999-2:2024, Table 12, ripen", ["Table 12"]),
        ("pears as in ISO 99999-2:2024 Table 12 ripen", ["Table 12"]),
        ("Table 12 of ISO 99999-2:2024 lists pears", ["Table 12"]),
        ("ISO 99999-2:2024, Table 12 and Table 13", ["Table 12", "Table 13"]),
        ("ISO 99999-2:2024, 5.1 and 5.2", ["Clause 5.1", "Clause 5.2"]),
        ("pears of 5.3.1 and 5.3.2 of ISO 99999-2:2024", ["Clause 5.3.1", "Clause 5.3.2"]),
    ],
)
def test_references_into_another_document_name_it(text, expected):
    found = find_references(text)

    assert [r.label for r in found] == expected
    assert {r.document for r in found} == {"ISO 99999-2:2024"}


def test_another_documents_own_number_is_no_clause():
    [reference] = find_references("pears as in IEEE Std 999.3, 5.3.1")

    assert (reference.label, reference.document) == ("Clause 5.3.1", "IEEE Std 999.3")


def test_a_sentence_ending_in_a_standard_does_not_claim_the_next_reference():
    [reference] = find_references("pears follow ISO/IEC/IEEE 9999-3. Figure 5 draws")

    assert reference.document is None


def test_a_bare_decimal_is_only_possibly_a_reference():
    [value] = find_references("a delay of 3.5 units")
    [introduced] = find_references("apples ripen (see 3.34)")

    assert not value.certain and introduced.certain


def test_a_bare_number_listed_beside_a_certain_reference_is_certain_too():
    assert all(r.certain for r in find_references("see 5.1, 5.2 and 9.9"))
