"""Table gold comes from Table review: verified grids, or the cells the reviewer wrote."""

import json

import pytest

from canary.conversion.records import ClauseRecord
from canary.conversion.table_registry import RegisteredTable
from canary.conversion.table_review import TableVerdict, fingerprint
from canary.evaluation.cli import table_scores
from canary.evaluation.gold import load_or_create_gold, table_gold
from table_fixtures import table


def part(key: str, page: int, grid) -> RegisteredTable:
    return RegisteredTable(
        key=key, caption="", clause_id="1", page=page, box=(1, 2, 3, 4), caption_box=None, grid=grid
    )


def verdict(of: RegisteredTable, **changes) -> TableVerdict:
    fields = dict(key=of.key, fingerprint=fingerprint(of), correct=True, reviewed_at="2026-12-12T10:00:00Z")
    return TableVerdict(**{**fields, **changes})


REGISTRY = [
    part("Table 1", 1, [["SOF", "1"]]),
    part("Table 2", 2, [["EOF 7", ""]]),
    part("Table 3", 3, [["ACK", "2"]]),
    part("Table 4", 4, [["IFS", "3"]]),
]
VERDICTS = {
    v.key: v
    for v in (
        verdict(REGISTRY[0]),
        verdict(REGISTRY[1], correct=False, cells=[["EOF", "7"]]),
        verdict(REGISTRY[2], fingerprint="lapsed"),
    )
}


def test_gold_is_the_confirmed_grid_or_the_reviewers_cells():
    gold = table_gold(REGISTRY, VERDICTS)

    assert [(g.name, g.page, g.cells) for g in gold] == [
        ("Table 1", 1, [["SOF", "1"]]),
        ("Table 2", 2, [["EOF", "7"]]),
        ("Table 3", 3, None),
        ("Table 4", 4, None),
    ]


def test_cell_accuracy_is_computed_from_the_review_gold():
    # The grids as converted: Table 1 right, Table 2 with its columns joined.
    converted = ClauseRecord(
        clause_id="1", title="", page_start=1, page_end=4,
        blocks=[table(t.grid, 100, page=t.page) for t in REGISTRY],
    )

    scores = table_scores([converted], table_gold(REGISTRY, VERDICTS))

    assert scores == {
        "cell_accuracy": {
            "Table 1, p. 1": 1.0, "Table 2, p. 2": 0.0, "Table 3, p. 3": None, "Table 4, p. 4": None
        },
        "mean_cell_accuracy": 0.5,
    }
    assert table_scores([converted], table_gold(REGISTRY, {}))["mean_cell_accuracy"] is None


def test_the_gold_file_holds_no_tables_and_keeps_the_figure_crop_verdicts(tmp_path):
    path = tmp_path / "scoring-gold.json"
    crop = {"figure": 24, "page": 43, "why": "frame layout", "verdicts": {"docling": True}}
    path.write_text(json.dumps({"tables": [{"name": "Table 4", "page": 22, "why": "", "cells": None}], "crops": [crop]}))

    load_or_create_gold(path, ["docling", "marker"])

    assert json.loads(path.read_text()) == {
        "crops": [{**crop, "verdicts": {"docling": True, "marker": None}}]
    }


def test_hand_filled_table_cells_are_never_dropped_silently(tmp_path):
    path = tmp_path / "scoring-gold.json"
    filled = {"name": "Table 4", "page": 22, "why": "", "cells": [["a"]]}
    path.write_text(json.dumps({"tables": [filled], "crops": []}))

    with pytest.raises(ValueError, match="Table review"):
        load_or_create_gold(path, [])
    assert json.loads(path.read_text())["tables"] == [filled]
