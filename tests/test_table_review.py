"""Table review verdicts: what a human verified, when that lapses, and what it changes."""

import pytest
from pydantic import ValidationError

from bvp.conversion.records import Span
from bvp.conversion.table_registry import RegisteredTable, build_table_registry
from bvp.conversion.table_review import (
    TableVerdict,
    apply_table_review,
    fingerprint,
    import_table_verdicts,
    is_current,
    load_table_verdicts,
    record_table_verdict,
    table_status,
    table_grid_regions,
)
from bvp.conversion.text_layer import load_text_layer
from bvp.conversion.traceability import check_traceability
from table_fixtures import box, clause, make_pdf, table, text
from specification_profiles import ISO


def entry(**changes) -> RegisteredTable:
    fields = dict(
        key="Table 1", caption="Table 1 — Bits", clause_id="1", page=1, box=box(140, 2),
        caption_box=box(120), grid=[["Field", "Bits"], ["SOF", "1"]],
    )
    return RegisteredTable(**{**fields, **changes})


def verdict(of: RegisteredTable, correct: bool = True, cells=None) -> TableVerdict:
    return TableVerdict(
        key=of.key, fingerprint=fingerprint(of), correct=correct, cells=cells,
        reviewed_at="2026-12-12T10:00:00Z",
    )


def status(of: RegisteredTable, *verdicts: TableVerdict) -> str:
    return table_status(of, {v.key: v for v in verdicts})


def test_a_grid_two_readings_agree_on_is_trusted_until_a_human_says_otherwise():
    agreed = entry(agreed=True)
    assert status(agreed) == "agreed"
    assert status(agreed, verdict(agreed, correct=False)) == "wrong"
    assert status(entry(agreed=True, grid=[])) == "unreviewed"  # nothing to agree on


def test_a_table_is_verified_by_confirming_its_grid_or_writing_its_cells():
    assert status(entry()) == "unreviewed"
    assert status(entry(), verdict(entry())) == "verified"
    assert status(entry(), verdict(entry(), correct=False, cells=[["SOF", "1"]])) == "verified"
    assert status(entry(), verdict(entry(), correct=False)) == "wrong"


def test_verdicts_round_trip_and_a_later_one_replaces_the_earlier(tmp_path):
    path = tmp_path / "gold" / "table-review.json"
    record_table_verdict(path, verdict(entry()))
    corrected = verdict(entry(), correct=False, cells=[["Field", "<"], ["^", "1"]])
    record_table_verdict(path, corrected)

    assert load_table_verdicts(path) == {"Table 1": corrected}


@pytest.mark.parametrize(
    "changes",
    [
        {"grid": [["Field", "Bits"], ["SOF", "2"]]},
        {"grid": [["Field", "Bits"], ["SOF", "<"]]},
        {"box": box(141, 2)},
        {"page": 2},
    ],
)
def test_a_verdict_lapses_when_the_grid_its_box_or_its_page_changes(changes):
    for judged in (verdict(entry()), verdict(entry(), correct=False, cells=[["SOF", "1"]])):
        assert status(entry(**changes), judged) == "stale"


def test_a_verdict_survives_box_noise_and_spacing_in_the_cells():
    x0, y0, x1, y1 = box(140, 2)
    rerun = entry(box=(x0 + 0.01, y0, x1, y1), grid=[["Field ", "Bits"], ["SOF", " 1"]])

    assert status(rerun, verdict(entry())) == "verified"


def test_a_table_with_no_grid_is_verified_only_by_writing_its_cells():
    missing = entry(box=None, grid=[])

    assert not is_current(verdict(missing), missing)
    assert status(missing, verdict(missing, correct=False, cells=[["SOF", "1"]])) == "verified"
    moved = entry(box=None, grid=[], caption_box=box(121))
    assert status(moved, verdict(missing, correct=False, cells=[["SOF", "1"]])) == "stale"


@pytest.mark.parametrize(
    "cells", [[], [["a", "b"], ["c"]], [["^", "a"]], [["<", "a"]], [["", " "]]]
)
def test_malformed_cells_are_refused(cells):
    with pytest.raises(ValidationError):
        verdict(entry(), correct=False, cells=cells)


def test_a_verdict_is_either_correct_or_carries_cells_not_both():
    with pytest.raises(ValidationError):
        verdict(entry(), correct=True, cells=[["SOF", "1"]])


def test_importing_saved_verdicts_skips_those_on_changed_tables(tmp_path):
    path = tmp_path / "table-review.json"
    other = entry(key="Table 2")
    outdated = verdict(entry(key="Table 2", page=9))

    imported, skipped = import_table_verdicts(
        path, [verdict(entry()).model_dump(), outdated.model_dump()], [entry(), other]
    )

    assert (imported, skipped) == (["Table 1"], ["Table 2"])
    assert list(load_table_verdicts(path)) == ["Table 1"]


def reviewed(tmp_path, page, record, cells=None, correct=False, key="Table 1"):
    """(records after Table review, traceability report) for one page with one verdict."""
    layer = load_text_layer(make_pdf(tmp_path / "s.pdf", [page]))
    registry = build_table_registry([record], layer, ISO)
    [judged] = [t for t in registry if t.key == key]
    verdicts = {key: verdict(judged, correct=correct, cells=cells)}
    records = apply_table_review([record], registry, verdicts, ISO)
    report = check_traceability(
        records, layer, ISO, table_regions=table_grid_regions(registry, verdicts)
    )
    return records, report


PRINTED = {100: "1 Scope", 120: "Table 1 — Bits", 140: "SOF 1", 154: "ACK 2", 180: "After."}


def test_the_reviewers_cells_replace_the_grid_and_the_loose_text_inside_its_box(tmp_path):
    broken = table([["SOF 1"], [""]], 140, caption=("Table 1 - Bits", 120))
    record = clause("1", 100, broken, text("ACK 2", 154), text("After.", 180))

    [after], report = reviewed(tmp_path, PRINTED, record, cells=[["SOF", "1"], ["ACK", "2"]])

    grid, prose = after.blocks
    assert grid.markdown == "Table 1 - Bits\n\n| SOF | 1 |\n| --- | --- |\n| ACK | 2 |"
    assert (grid.source, grid.verified) == ("reviewer", True)
    assert prose.markdown == "After."
    assert report.misses == []
    assert report.unchecked == {"inside Verified Table": 4}
    assert report.excluded == {"inside Verified Table": 2}


def test_a_confirmed_grid_keeps_the_parsers_cells(tmp_path):
    good = table([["SOF", "1"], ["ACK", "2"]], 140, caption=("Table 1 - Bits", 120))

    [after], report = reviewed(
        tmp_path, PRINTED, clause("1", 100, good, text("After.", 180)), correct=True
    )

    assert after.blocks[0] == good.model_copy(update={"verified": True})
    assert report.misses == []


def test_a_caption_not_attached_to_its_verified_table_is_still_a_miss(tmp_path):
    # The parser's box swallows the caption, and nothing ties the caption to the table.
    swallowing = table([["Table 1 — Bits", ""], ["SOF", "1"], ["ACK", "2"]], 118)
    record = clause("1", 100, swallowing)

    _, report = reviewed(
        tmp_path, {100: "1 Scope", 126: "Table 1 — Bits", 140: "SOF 1", 154: "ACK 2"}, record,
        correct=True,
    )

    assert [(m.kind, m.text) for m in report.misses] == [("lost", "Table 1 — Bits")]


def test_cells_written_for_a_table_with_no_grid_take_its_captions_place(tmp_path):
    record = clause("1", 100, text("Table 1 - Bits", 120), text("SOF 1", 140), text("After.", 180))

    [after], report = reviewed(tmp_path, PRINTED, record, cells=[["SOF", "1"], ["ACK", "2"]])

    assert [b.kind for b in after.blocks] == ["table", "text", "text"]
    assert after.blocks[0].markdown.startswith("Table 1 - Bits\n\n| SOF | 1 |")
    # It has no box, so it excludes no lines: the one no block holds stays a miss.
    assert [(m.category, m.text) for m in report.misses] == [("genuinely lost", "ACK 2")]
    assert report.excluded == {}


def test_cells_written_for_a_table_whose_caption_the_parser_lost_go_where_it_is_printed(tmp_path):
    record = clause("1", 100, text("Before.", 110), text("After.", 180))
    page = {100: "1 Scope", 110: "Before.", 130: "Table 1 — Bits", 180: "After."}

    [after], report = reviewed(tmp_path, page, record, cells=[["SOF", "1"]])

    assert [b.kind for b in after.blocks] == ["text", "table", "text"]
    assert after.blocks[1].caption == "Table 1 — Bits"
    assert report.misses == []


def test_tables_written_for_two_lost_captions_keep_their_printed_order(tmp_path):
    layer = load_text_layer(
        make_pdf(tmp_path / "s.pdf", [{100: "1 Scope", 120: "Table 1 — Bits", 160: "Table 2 — Modes"}])
    )
    records = [clause("1", 100)]
    registry = build_table_registry(records, layer, ISO)
    verdicts = {t.key: verdict(t, correct=False, cells=[[t.key]]) for t in registry}

    [after] = apply_table_review(records, registry, verdicts, ISO)

    assert [b.caption for b in after.blocks] == ["Table 1 — Bits", "Table 2 — Modes"]


def test_a_loose_block_reaching_out_of_the_table_is_reported_not_read_twice(tmp_path):
    straddling = text("ACK 2 After.", 154).model_copy(
        update={"provenance": [Span(page=1, bbox=box(154)), Span(page=1, bbox=box(180))]}
    )
    broken = table([["SOF 1"], [""]], 140, caption=("Table 1 - Bits", 120))

    [after], report = reviewed(
        tmp_path, PRINTED, clause("1", 100, broken, straddling), cells=[["SOF", "1"], ["ACK", "2"]]
    )

    assert after.markdown.count("ACK") == 1
    assert [(m.kind, m.text) for m in report.misses] == [("lost", "After.")]


def test_mining_gets_the_cells_text_exactly_as_confirmed(tmp_path):
    printed = [["a__b**2", "c\\d"]]
    page = {100: "1 Scope", 120: "Table 1 — Bits", 140: "x"}
    record = clause("1", 100, table([["x", ""]], 140, caption=("Table 1 - Bits", 120)))

    [after], _ = reviewed(tmp_path, page, record, cells=printed)

    assert "| a__b**2 | c\\d |" in after.markdown
    assert status(entry(grid=[["ab"]]), verdict(entry(grid=[["a__b"]]))) == "stale"


def test_a_wrong_or_lapsed_verdict_changes_nothing():
    record = clause("1", 100, table(entry().grid, 140))
    registry = [entry()]
    lapsed = verdict(entry(page=2), correct=False, cells=[["SOF", "1"]])

    for judged in (lapsed, verdict(entry(), correct=False)):
        assert apply_table_review([record], registry, {judged.key: judged}, ISO) == [record]
        # Its grid still answers for the lines in its box, while it waits for review (ADR 0017).
        box = entry().box
        assert box is not None
        assert table_grid_regions(registry, {judged.key: judged}) == [
            Span(page=entry().page, bbox=box)
        ]
