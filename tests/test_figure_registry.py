"""The Figure registry: each Figure's caption, page and region, with docling's agreement."""

from canary.conversion.figure_registry import build_registry
from canary.conversion.figure_regions import FigureRegion
from canary.conversion.records import ClauseRecord, FigureEntry
from canary.conversion.specification_profile import FigureNumber


def region(number: int, page: int, bbox) -> FigureRegion:
    return FigureRegion(
        number=number,
        page=page,
        caption=f"Figure {number} — Layout {number}",
        caption_top=bbox[3] + 10,
        caption_bbox=(bbox[0], bbox[3] + 10, bbox[2], bbox[3] + 20),
        bbox=bbox,
        label_words=set(),
    )


def crop(number: int | None, page: int, bbox) -> FigureEntry:
    return FigureEntry(number=number, caption="", page=page, crop_path="c.png", bbox=bbox)


def test_each_figure_records_how_well_doclings_crop_agrees_with_its_region():
    regions: dict[FigureNumber, FigureRegion] = {
        10: region(10, 37, (179.0, 286.0, 416.0, 337.0)),
        11: region(11, 37, (179.0, 383.0, 416.0, 434.0)),
        12: region(12, 37, (60.0, 480.0, 535.0, 530.0)),
    }
    records = [
        ClauseRecord(
            clause_id="6.6",
            title="Layouts",
            page_start=37,
            page_end=37,
            figures=[
                crop(10, 37, (179.0, 383.0, 416.0, 434.0)),  # the drawing below its own
                crop(11, 37, (179.0, 383.0, 416.0, 434.0)),  # exactly its region
                crop(None, 37, (60.0, 480.0, 535.0, 530.0)),  # uncaptioned: no agreement
            ],
        )
    ]

    registry = build_registry(regions, records)

    assert [(f.number, f.page, f.caption) for f in registry] == [
        (10, 37, "Figure 10 — Layout 10"),
        (11, 37, "Figure 11 — Layout 11"),
        (12, 37, "Figure 12 — Layout 12"),
    ]
    assert [f.docling_iou for f in registry] == [0.0, 1.0, None]
    assert [f.docling_agrees for f in registry] == [False, True, False]
