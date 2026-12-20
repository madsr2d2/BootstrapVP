"""Figure review verdicts: which Figures a human has verified, and when that lapses."""

import pytest

from bvp.conversion.figure_registry import RegisteredFigure
from bvp.conversion.figure_review import (
    Verdict,
    fingerprint,
    import_verdicts,
    load_verdicts,
    pairing_fingerprint,
    record_verdict,
    review_status,
    verified_region,
)


def figure(**changes) -> RegisteredFigure:
    fields = dict(
        number=9,
        page=36,
        caption="Figure 9 — A frame layout",
        region=(60.0, 544.0, 535.0, 657.0),
        docling_iou=0.5,  # docling doubts the region: only a human verdict settles it
    )
    return RegisteredFigure(**{**fields, **changes})


def verdict(of: RegisteredFigure, correct: bool = True) -> Verdict:
    return Verdict(
        number=of.number,
        fingerprint=fingerprint(of),
        correct=correct,
        note="",
        reviewed_at="2026-12-11T20:00:00Z",
    )


def test_a_figure_is_unreviewed_until_a_verdict_is_recorded(tmp_path):
    path = tmp_path / "figure-review.json"

    assert review_status(figure(), load_verdicts(path)) == "unreviewed"

    record_verdict(path, verdict(figure()))
    record_verdict(path, verdict(figure(number=10, caption="Figure 10 — Other"), correct=False))

    verdicts = load_verdicts(path)
    assert review_status(figure(), verdicts) == "verified"
    assert review_status(figure(number=10, caption="Figure 10 — Other"), verdicts) == "wrong"


def test_a_later_verdict_replaces_the_earlier_one(tmp_path):
    path = tmp_path / "figure-review.json"
    record_verdict(path, verdict(figure(), correct=False))
    record_verdict(path, verdict(figure(), correct=True))

    assert review_status(figure(), load_verdicts(path)) == "verified"


def test_a_verdict_lapses_when_the_region_or_caption_changes(tmp_path):
    path = tmp_path / "figure-review.json"
    record_verdict(path, verdict(figure()))
    verdicts = load_verdicts(path)

    assert review_status(figure(region=(60.0, 530.0, 535.0, 657.0)), verdicts) == "stale"
    assert review_status(figure(caption="Figure 9 — Renamed"), verdicts) == "stale"
    assert review_status(figure(page=37), verdicts) == "stale"


def test_a_verdict_survives_rerun_noise_in_the_region_and_doclings_agreement(tmp_path):
    path = tmp_path / "figure-review.json"
    record_verdict(path, verdict(figure()))

    rerun = figure(region=(60.004, 543.998, 535.0, 657.003), docling_iou=0.5)

    assert review_status(rerun, load_verdicts(path)) == "verified"


def drawn(of: RegisteredFigure, region) -> Verdict:
    return Verdict(
        number=of.number,
        fingerprint=pairing_fingerprint(of),
        correct=True,
        region=region,
        reviewed_at="2026-12-11T20:00:00Z",
    )


def test_a_box_drawn_by_the_reviewer_becomes_the_verified_region(tmp_path):
    path = tmp_path / "figure-review.json"
    record_verdict(path, drawn(figure(), (55.0, 540.0, 540.0, 660.0)))
    verdicts = load_verdicts(path)

    assert review_status(figure(), verdicts) == "verified"
    assert verified_region(figure(), verdicts) == (55.0, 540.0, 540.0, 660.0)
    assert verdicts[9].region_source == "human"


def test_a_drawn_box_outlives_heuristic_changes_but_not_a_new_caption_or_page(tmp_path):
    path = tmp_path / "figure-review.json"
    record_verdict(path, drawn(figure(), (55.0, 540.0, 540.0, 660.0)))
    verdicts = load_verdicts(path)

    assert review_status(figure(region=(0.0, 0.0, 10.0, 10.0)), verdicts) == "verified"
    assert review_status(figure(caption="Figure 9 — Renamed"), verdicts) == "stale"
    assert review_status(figure(page=37), verdicts) == "stale"


def test_a_confirmed_heuristic_region_is_the_verified_region(tmp_path):
    path = tmp_path / "figure-review.json"
    record_verdict(path, verdict(figure()))
    verdicts = load_verdicts(path)

    assert verified_region(figure(), verdicts) == figure().region
    assert verdicts[9].region_source == "heuristic"
    assert verified_region(figure(number=10), verdicts) is None  # not reviewed


def test_a_drawn_box_must_be_a_proper_rectangle():
    with pytest.raises(ValueError):
        drawn(figure(), (540.0, 540.0, 55.0, 660.0))


def test_imported_verdicts_on_outdated_figures_are_skipped_and_reported(tmp_path):
    path = tmp_path / "figure-review.json"
    current = figure()
    entries = [
        verdict(current).model_dump(),
        {**verdict(current).model_dump(), "number": 10, "fingerprint": "old"},
    ]

    imported, skipped = import_verdicts(path, entries, [current, figure(number=10, caption="Figure 10 — Other")])

    assert (imported, skipped) == ([9], [10])
    assert list(load_verdicts(path)) == [9]


def test_a_figure_docling_agrees_on_needs_no_verdict(tmp_path):
    agreed = figure(docling_iou=0.93)

    assert review_status(agreed, {}) == "agreed"
    assert verified_region(agreed, {}) == agreed.region
    assert review_status(figure(docling_iou=0.93, region=None), {}) == "unreviewed"


def test_a_human_verdict_outranks_agreement(tmp_path):
    agreed = figure(docling_iou=0.93)
    path = tmp_path / "figure-review.json"
    record_verdict(path, verdict(agreed, correct=False))

    assert review_status(agreed, load_verdicts(path)) == "wrong"
    assert verified_region(agreed, load_verdicts(path)) is None
    # A verdict on an earlier region lapses, and agreement on the new one stands.
    moved = figure(docling_iou=0.93, region=(60.0, 540.0, 535.0, 657.0))
    assert review_status(moved, load_verdicts(path)) == "agreed"
