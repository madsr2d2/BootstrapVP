"""Formula review: only LaTeX a human confirmed or wrote goes on to Mining."""

import pytest
from pydantic import ValidationError

from bvp.conversion.clause_gate import (
    UnverifiedFormulas,
    load_mining_clauses,
    open_gate,
    write_formula_review,
    write_numbering,
    write_table_review,
    write_traceability,
)
from bvp.conversion.export import write_records
from bvp.conversion.formula_review import (
    FormulaProposal,
    FormulaVerdict,
    apply_formula_review,
    build_formula_registry,
    fingerprint,
    import_formula_verdicts,
    load_formula_verdicts,
    record_formula_verdict,
)
from bvp.conversion.records import Block, Span
from bvp.conversion.text_layer import load_text_layer
from bvp.conversion.traceability import check_traceability
from bvp.evaluation.cli import formula_review_counts
from bvp.review.page import formula_cards, write_review_page
from table_fixtures import box, clause, make_pdf, text
from specification_profiles import ISO

PAGE: dict[float, str] = {100: "1 Scope", 120: "a < b", 134: "(3)", 160: "c = d", 300: "2 Terms", 320: "Plain."}


def formula(latex: str, top: float, lines: int = 1, agreed: bool = False) -> Block:
    return Block(
        kind="formula", markdown=f"$${latex}$$", page=1, machine_transcribed=True,
        provenance=[Span(page=1, bbox=box(top, lines))], agreed=agreed,
    )


@pytest.fixture
def convert(tmp_path):
    """Convert a page with two formulas as ``bvp-convert`` does, under the verdicts so far."""
    layer = load_text_layer(make_pdf(tmp_path / "s.pdf", [PAGE]))

    def run(latex="a \\prec b", place=True, agreed=False):
        records = [
            # The parser also reads the first formula's number as loose text.
            clause(
                "1", 100, formula(latex, 120, 2), text("(3)", 134), formula("c = d", 160, agreed=agreed)
            ),
            clause("2", 300, text("Plain.", 320)),
        ]
        if not place:
            records[1].blocks.append(Block(kind="formula", markdown="$$x$$", page=1))
        registry = build_formula_registry(records, layer)
        verdicts = load_formula_verdicts(tmp_path / "formula-review.json")
        records = apply_formula_review(records, registry, verdicts)
        write_records(records, tmp_path / "records")
        found = check_traceability(records, layer, ISO)
        write_traceability(found, tmp_path / "traceability.json", tmp_path / "records")
        write_table_review([], {}, tmp_path / "tables.json", tmp_path / "records")
        write_formula_review(registry, verdicts, tmp_path / "formulas.json", tmp_path / "records")
        write_numbering([], tmp_path / "numbering.json", tmp_path / "records")
        return registry

    return run


def load(out, *ids: str):
    return load_mining_clauses(
        out / "records", out / "traceability.json", out / "text-explanations.json",
        out / "tables.json", out / "table-review.json",
        out / "formulas.json", out / "formula-review.json",
        out / "numbering.json", clause_ids=list(ids),
    )


def unverified(out) -> list[str]:
    """The formulas the gate counts as not verified (still to review on Requirement cards)."""
    gate = open_gate(
        out / "records", out / "traceability.json", out / "text-explanations.json",
        out / "tables.json", out / "table-review.json",
        out / "formulas.json", out / "formula-review.json", out / "numbering.json",
    )  # fmt: skip
    return [label.split(" (Clause")[0] for _, label in gate.unverified_formulas]


def judge(out, judged, correct=False, latex: str | None = None, note="") -> FormulaVerdict:
    verdict = FormulaVerdict(
        key=judged.key, fingerprint=fingerprint(judged), correct=correct, latex=latex, note=note,
        reviewed_at="2026-12-12T10:00:00Z",
    )
    record_formula_verdict(out / "formula-review.json", verdict)
    return verdict


def test_a_formula_is_known_by_its_printed_number_or_by_its_clause_and_order(convert):
    assert [f.key for f in convert()] == ["Formula (3)", "1 #2"]


def test_a_clause_with_an_unverified_formula_goes_to_mining_and_is_counted(tmp_path, convert):
    first, second = convert()
    assert [r.clause_id for r in load(tmp_path, "1")] == ["1"]  # ADR 0017
    assert unverified(tmp_path) == ["Formula (3)", "1 #2"]

    judge(tmp_path, first, note="< is read wrong")  # wrong, with no LaTeX written yet
    judge(tmp_path, second, correct=True)
    convert()
    assert unverified(tmp_path) == ["Formula (3)"]


def test_reviewed_formulas_go_to_mining_with_the_right_latex_and_no_loose_text(tmp_path, convert):
    first, second = convert()
    judge(tmp_path, first, latex="a < b \\tag{3}")
    judge(tmp_path, second, correct=True)
    convert()

    [scope] = load(tmp_path, "1")

    corrected, confirmed = scope.blocks
    assert (corrected.markdown, corrected.source) == ("$$a < b \\tag{3}$$", "reviewer")
    assert (confirmed.markdown, confirmed.source) == ("$$c = d$$", "parser")
    assert all(b.verified and not b.machine_transcribed for b in scope.blocks)


def test_a_verdict_lapses_when_the_converted_latex_changes(tmp_path, convert):
    first, second = convert()
    judge(tmp_path, first, latex="a < b")
    judge(tmp_path, second, correct=True)
    convert(latex="a \\succ b")

    assert unverified(tmp_path) == ["Formula (3)"]


def test_a_verdict_changed_after_the_conversion_is_not_in_its_records(tmp_path, convert):
    first, second = convert()
    judge(tmp_path, first, latex="a < b")
    judge(tmp_path, second, correct=True)
    convert()
    judge(tmp_path, first, latex="a \\leq b")

    assert unverified(tmp_path) == ["Formula (3)"]


def test_a_formula_with_no_place_on_a_page_is_refused(tmp_path, convert):
    convert(place=False)

    with pytest.raises(UnverifiedFormulas, match="no place"):
        load(tmp_path, "2")


def test_a_formula_review_written_for_other_records_refuses_every_clause(tmp_path, convert):
    first, _ = convert()
    stale = (tmp_path / "formulas.json").read_text()
    judge(tmp_path, first, latex="a < b")
    convert()
    (tmp_path / "formulas.json").write_text(stale)

    with pytest.raises(UnverifiedFormulas, match="stale"):
        load(tmp_path, "2")


@pytest.mark.parametrize("wrong", [{"correct": True, "latex": "x"}, {"latex": " "}, {"latex": "$x$"}])
def test_a_verdict_either_confirms_the_latex_or_holds_the_right_one(wrong):
    with pytest.raises(ValidationError):
        FormulaVerdict.model_validate(
            {"key": "Formula (3)", "fingerprint": "f", "correct": False, "reviewed_at": "now", **wrong}
        )


def test_saved_verdicts_on_changed_formulas_are_skipped(tmp_path, convert):
    first, second = convert()
    kept = judge(tmp_path, first, latex="a < b").model_dump()
    lapsed = judge(tmp_path, second, correct=True).model_dump() | {"fingerprint": "old"}

    imported = import_formula_verdicts(tmp_path / "other.json", [kept, lapsed], [first, second])

    assert imported == (["Formula (3)"], ["1 #2"])
    assert list(load_formula_verdicts(tmp_path / "other.json")) == ["Formula (3)"]


def test_the_page_shows_a_proposal_only_for_the_formula_it_was_made_for(tmp_path, convert):
    first, second = registry = convert()
    proposals = {
        f.key: FormulaProposal(key=f.key, fingerprint=mark, latex="a < b", note="clean")
        for f, mark in ((first, fingerprint(first)), (second, "old"))
    }
    verdicts = {first.key: judge(tmp_path, first, correct=True)}

    cards = formula_cards(tmp_path / "s.pdf", registry, verdicts, tmp_path / "review", proposals)
    index = write_review_page(tmp_path / "review", {"formulas": cards})

    assert [(c["key"], c["status"], bool(c["proposal"])) for c in cards] == [
        ("1 #2", "unreviewed", False), ("Formula (3)", "verified", True),
    ]
    assert all((index.parent / c["crop_image"]).exists() for c in cards)
    assert (index.parent / "katex" / "katex.min.js").exists()


def test_conversion_scoring_counts_the_reviewed_formulas(tmp_path, convert):
    first, second = convert()
    judge(tmp_path, first, latex="a < b")
    layer = load_text_layer(tmp_path / "s.pdf")
    records = [clause("1", 100, formula("a \\prec b", 120, 2), formula("c = d", 160))]

    assert formula_review_counts(records, layer, tmp_path / "formula-review.json") == {
        "verified": 1, "corrected": 1, "wrong": 0, "stale": 0, "of": 2,
    }


def test_a_formula_two_readings_agree_on_goes_to_mining_trusted_until_judged_wrong(tmp_path, convert):
    _, second = convert(agreed=True)
    assert unverified(tmp_path) == ["Formula (3)"]
    [scope] = load(tmp_path, "1")
    assert scope.blocks[-1].verified and not scope.blocks[-1].machine_transcribed

    judge(tmp_path, second, correct=True)  # a human agreeing changes nothing
    assert unverified(tmp_path) == ["Formula (3)"]
    judge(tmp_path, second, note="d is c")  # judged wrong: the records no longer stand
    assert unverified(tmp_path) == ["Formula (3)", "1 #2"]
    convert(agreed=True)
    assert unverified(tmp_path) == ["Formula (3)", "1 #2"]
