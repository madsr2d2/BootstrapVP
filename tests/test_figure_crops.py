"""Figure crops cut from Verified Figures, with provenance (synthetic PDF, no licensed content)."""

import json
from pathlib import Path

import pymupdf
import pytest

from bvp.conversion.figure_crops import (
    UnverifiedFigures,
    cut_figure_crops,
    load_verified_crops,
    load_vision_crops,
    pin_figure_crops,
    write_figure_crops,
)
from bvp.conversion.records import ClauseRecord, FigureEntry
from bvp.conversion.figure_registry import RegisteredFigure
from bvp.conversion.figure_review import (
    Verdict,
    fingerprint,
    load_verdicts,
    pairing_fingerprint,
    record_verdict,
)

REGION = (100.0, 100.0, 400.0, 300.0)


def make_pdf(path: Path) -> Path:
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.draw_rect(pymupdf.Rect(*REGION), color=(0, 0, 0))
    page.draw_rect(pymupdf.Rect(100, 500, 400, 700), color=(0, 0, 0))
    document.save(path)
    return path


def figure(number: int, region=REGION) -> RegisteredFigure:
    return RegisteredFigure(
        number=number, page=1, caption=f"Figure {number} — Box", region=region, docling_iou=None
    )


def confirmed(entry: RegisteredFigure, region=None) -> Verdict:
    return Verdict(
        number=entry.number,
        fingerprint=pairing_fingerprint(entry) if region else fingerprint(entry),
        correct=True,
        region=region,
        reviewed_at="2026-12-11T00:00:00Z",
    )


def test_a_verified_figure_is_cut_from_its_region_with_padding_and_provenance(tmp_path):
    entry = figure(1)

    [crop] = cut_figure_crops(make_pdf(tmp_path / "s.pdf"), [entry], {1: confirmed(entry)}, tmp_path / "out")

    assert crop.model_dump(exclude={"crop_path", "verdict_fingerprint", "docling_iou"}) == {
        "number": 1,
        "caption": "Figure 1 — Box",
        "page": 1,
        "region": REGION,
        "region_source": "heuristic",
        "source": "pymupdf",
        "padding": 4.0,
        "dpi": 220,
        "turned": 0,
        "verified": True,
        "agreed": False,
        "provisional_region": None,
        "provisional_path": None,
    }
    assert crop.crop_path is not None
    image = pymupdf.Pixmap(crop.crop_path)
    # (300 + 2 * 4) pt by (200 + 2 * 4) pt at 220 dpi
    assert (image.width, image.height) == pytest.approx((941, 636), abs=1)


def test_a_box_drawn_in_review_is_the_region_cut(tmp_path):
    entry = figure(1, region=(100.0, 100.0, 300.0, 300.0))
    drawn = (100.0, 100.0, 400.0, 300.0)

    [crop] = cut_figure_crops(
        make_pdf(tmp_path / "s.pdf"), [entry], {1: confirmed(entry, region=drawn)}, tmp_path / "out"
    )

    assert (crop.region, crop.region_source) == (drawn, "human")


def test_a_figure_not_verified_gets_only_a_provisional_crop_of_its_found_region(tmp_path):
    entry = figure(2, region=(100.0, 500.0, 400.0, 700.0))

    [crop] = cut_figure_crops(make_pdf(tmp_path / "s.pdf"), [entry], {}, tmp_path / "out")

    assert (crop.verified, crop.crop_path, crop.region, crop.verdict_fingerprint) == (
        False, None, None, None
    )
    assert crop.provisional_region == (100.0, 500.0, 400.0, 700.0)
    assert Path(crop.provisional_path or "").name == "figure-2.provisional.png"


def test_a_figure_with_no_region_found_gets_no_crop_at_all(tmp_path):
    entry = figure(2).model_copy(update={"region": None})

    [crop] = cut_figure_crops(make_pdf(tmp_path / "s.pdf"), [entry], {}, tmp_path / "out")

    assert (crop.crop_path, crop.provisional_path) == (None, None)


def cut(tmp_path, verdicts: dict, entries) -> Path:
    crops = cut_figure_crops(make_pdf(tmp_path / "s.pdf"), entries, verdicts, tmp_path / "out")
    path = tmp_path / "out" / "figure-crops.json"
    write_figure_crops(crops, path)
    return path


def test_the_vision_step_gets_every_crop_when_all_figures_are_verified(tmp_path):
    entry = figure(1)
    verdicts_path = tmp_path / "figure-review.json"
    record_verdict(verdicts_path, confirmed(entry))
    crops = cut(tmp_path, load_verdicts(verdicts_path), [entry])

    assert [c.number for c in load_vision_crops(crops, verdicts_path)] == [1]


def test_the_vision_step_refuses_figures_not_verified(tmp_path):
    verified, unchecked = figure(1), figure(2, region=(100.0, 500.0, 400.0, 700.0))
    verdicts_path = tmp_path / "figure-review.json"
    record_verdict(verdicts_path, confirmed(verified))
    crops = cut(tmp_path, load_verdicts(verdicts_path), [verified, unchecked])

    with pytest.raises(UnverifiedFigures, match=r"\[2\]"):
        load_vision_crops(crops, verdicts_path)


def test_the_vision_step_refuses_a_crop_whose_verdict_changed_after_cutting(tmp_path):
    entry = figure(1)
    verdicts_path = tmp_path / "figure-review.json"
    record_verdict(verdicts_path, confirmed(entry))
    crops = cut(tmp_path, load_verdicts(verdicts_path), [entry])
    record_verdict(verdicts_path, confirmed(entry, region=(90.0, 90.0, 410.0, 310.0)))

    with pytest.raises(UnverifiedFigures, match=r"\[1\]"):
        load_vision_crops(crops, verdicts_path)


def test_the_vision_step_refuses_a_missing_crop_file(tmp_path):
    entry = figure(1)
    verdicts_path = tmp_path / "figure-review.json"
    record_verdict(verdicts_path, confirmed(entry))
    crops = cut(tmp_path, load_verdicts(verdicts_path), [entry])
    (tmp_path / "out" / "figure-1.png").unlink()

    with pytest.raises(UnverifiedFigures, match=r"\[1\]"):
        load_vision_crops(crops, verdicts_path)


def test_figures_in_the_clause_records_link_their_verified_crop_and_nothing_else(tmp_path):
    verified, unchecked = figure(1), figure(2, region=(100.0, 500.0, 400.0, 700.0))
    crops = cut_figure_crops(
        make_pdf(tmp_path / "s.pdf"), [verified, unchecked, figure(3)], {1: confirmed(verified)},
        tmp_path / "out",
    )  # fmt: skip
    parser_crop = {"crop_path": "docling/picture.png", "bbox": (0.0, 0.0, 50.0, 50.0)}
    records = [
        ClauseRecord(
            clause_id="5.1", title="Bits", page_start=1, page_end=1,
            figures=[
                FigureEntry(number=1, caption="Figure 1 — Box", page=1, **parser_crop),
                FigureEntry(number=2, caption="Figure 2 — Box", page=1, **parser_crop),
                FigureEntry(number=None, caption="", page=1, **parser_crop),
            ],
        )  # fmt: skip
    ]

    pinned, unplaced = pin_figure_crops(records, crops)

    one, two, loose = pinned[0].figures
    assert (one.crop_path, one.bbox, one.verified) == (crops[0].crop_path, REGION, True)
    assert (two.crop_path, two.bbox, two.verified) == (None, None, False)
    assert loose == records[0].figures[2]
    assert unplaced == [3]


def test_the_vision_step_finds_crops_from_any_working_directory(tmp_path, monkeypatch):
    entry = figure(1)
    verdicts_path = tmp_path / "figure-review.json"
    record_verdict(verdicts_path, confirmed(entry))
    monkeypatch.chdir(tmp_path)
    crops = cut_figure_crops(make_pdf(Path("s.pdf")), [entry], load_verdicts(verdicts_path), Path("out/crops"))
    write_figure_crops(crops, Path("out/figure-crops.json"))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    [crop] = load_vision_crops(tmp_path / "out/figure-crops.json", verdicts_path)

    assert Path(crop.crop_path or "").is_file()


def test_cutting_again_leaves_no_crop_of_a_figure_no_longer_verified(tmp_path):
    entry = figure(1)
    pdf = make_pdf(tmp_path / "s.pdf")
    cut_figure_crops(pdf, [entry], {1: confirmed(entry)}, tmp_path / "out")

    cut_figure_crops(pdf, [entry], {}, tmp_path / "out")

    assert [p.name for p in (tmp_path / "out").glob("*.png")] == ["figure-1.provisional.png"]


def test_each_crop_records_how_far_docling_agreed(tmp_path):
    entry = figure(1).model_copy(update={"docling_iou": 0.93})

    [crop] = cut_figure_crops(make_pdf(tmp_path / "s.pdf"), [entry], {1: confirmed(entry)}, tmp_path / "out")

    assert crop.docling_iou == 0.93


def test_a_figure_docling_agrees_on_is_cut_without_a_verdict_and_holds_until_judged(tmp_path):
    entry = RegisteredFigure(
        number=1, page=1, caption="Figure 1 — Box", region=REGION, docling_iou=0.95
    )

    [crop] = cut_figure_crops(make_pdf(tmp_path / "s.pdf"), [entry], {}, tmp_path / "out")

    assert (crop.verified, crop.agreed, crop.region, crop.region_source) == (True, True, REGION, "heuristic")
    assert crop.verdict_fingerprint is None and crop.provisional_path is None
    crops, verdicts = tmp_path / "out" / "figure-crops.json", tmp_path / "figure-review.json"
    write_figure_crops([crop], crops)
    assert [c.number for c in load_verified_crops(crops, verdicts)[0]] == [1]
    rejected = confirmed(entry).model_copy(update={"correct": False})
    verdicts.write_text(json.dumps([rejected.model_dump()]))
    assert load_verified_crops(crops, verdicts)[0] == []
