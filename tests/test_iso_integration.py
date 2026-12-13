"""Integration checks against the licensed ISO 11898-1 PDF.

Skipped when the PDF is absent (ADR 0001): CI never has it. Assertions use counts
and Clause IDs only, never ISO text.
"""

from pathlib import Path

import pytest

from canary.evaluation.cli import CANDIDATES, DEFAULT_OUT, DEFAULT_PDF
from canary.evaluation.reference import load_figure_regions, load_reference
from canary.conversion.runner import recorded_wall_seconds
from canary.evaluation.scoring import clause_structure
from canary.conversion.adapters import docling
from canary.conversion.clauses import build_clause_records
from canary.conversion.figure_crops import cut_figure_crops
from canary.conversion.figure_turn import turn_image
from canary.conversion.figure_registry import build_registry
from canary.conversion.figure_review import load_verdicts, verified_region
from canary.conversion.profiles import DEFAULT_PROFILE
from canary.conversion.scripts import traced_records
from specification_profiles import ISO

REPO = Path(__file__).resolve().parents[1]
PDF = REPO / DEFAULT_PDF

pytestmark = pytest.mark.skipif(not PDF.exists(), reason="licensed ISO PDF not present")


def test_reference_reads_the_contents_captions_and_informative_blocks():
    reference = load_reference(PDF, ISO)

    assert len(reference.toc) == 97
    assert [f.number for f in reference.figures] == list(range(1, 44))
    assert reference.informative_total == 60


def test_reference_contents_agree_with_the_pdf_outline():
    import pymupdf

    with pymupdf.open(PDF) as document:
        outline = {
            " ".join(title.replace("\xa0", " ").split()[:2])
            if title.startswith("Annex")
            else title.split()[0]: page
            for _, title, page in document.get_toc()
        }

    reference = load_reference(PDF, ISO)

    assert {e.clause_id: e.page for e in reference.toc} == {
        e.clause_id: outline[e.clause_id] for e in reference.toc
    }


def test_every_figure_is_located_and_none_has_labels_in_the_text_layer():
    regions = load_figure_regions(PDF, ISO)

    assert sorted(regions) == list(range(1, 44))
    assert sum(len(r.label_words) for r in regions.values()) == 0


@pytest.mark.parametrize(("number", "words"), [(6, 19), (33, 21)])
def test_a_caption_wrapped_onto_a_second_line_is_read_whole(number, words):
    # Centred second lines of three words, in a text block of their own.
    assert len(load_figure_regions(PDF, ISO)[number].caption.split()) == words


def test_every_figure_has_a_region():
    regions = load_figure_regions(PDF, ISO)

    assert [n for n, r in sorted(regions.items()) if r.bbox is None] == []


@pytest.mark.parametrize("number", [1, 43])
def test_a_figure_with_a_key_spans_its_drawing_and_its_key(number):
    region = load_figure_regions(PDF, ISO)[number]
    assert region.bbox is not None
    x0, y0, x1, y1 = region.bbox

    # The drawing starts well above the caption and the key ends just above it.
    assert region.caption_top - y1 < 20
    assert region.caption_top - y0 > 250


# Its layout model emits every page as one table, so no Clause headings survive (ADR 0003).
_NO_CLAUSES = pytest.mark.xfail(reason="experimental layout emits pages as tables", strict=True)


@pytest.mark.parametrize(
    "candidate",
    [
        pytest.param(c, marks=_NO_CLAUSES) if c.name == "docling-table-crops-layout" else c
        for c in CANDIDATES
    ],
    ids=lambda c: c.name,
)
def test_each_cached_conversion_adapts_into_clause_records(candidate):
    workdir = REPO / DEFAULT_OUT / candidate.name
    if recorded_wall_seconds(workdir) is None:
        pytest.skip(f"{candidate.name} not converted yet; run `uv run canary-score`")

    records = build_clause_records(candidate.load(workdir, ISO), ISO)

    # Checks the adapter works end to end; judging parser quality is Conversion scoring's job.
    assert clause_structure(records, load_reference(PDF, ISO).toc).id_recall > 0.5
    assert max(r.page_end for r in records) >= 85


def test_the_figure_registry_holds_every_figure_and_flags_doclings_mispairing():
    workdir = REPO / DEFAULT_OUT / DEFAULT_PROFILE
    if recorded_wall_seconds(workdir) is None:
        pytest.skip(f"{DEFAULT_PROFILE} not converted yet; run `uv run canary-score`")
    records = build_clause_records(docling.load_elements(workdir, ISO), ISO)

    registry = build_registry(load_figure_regions(PDF, ISO), records)

    assert [f.number for f in registry] == list(range(1, 44))
    assert all(f.region is not None for f in registry)
    disagreeing = {f.number for f in registry if not f.docling_agrees}
    assert {10, 11, 12} <= disagreeing  # the mispairing on p. 37 (ADR 0003)


VERDICTS = REPO / "specs/local/gold/figure-review.json"


@pytest.mark.skipif(not VERDICTS.exists(), reason="Figure review not done on this machine")
def test_every_verified_figure_is_cropped_from_its_verified_region(tmp_path):
    import pymupdf

    verdicts = load_verdicts(VERDICTS)
    registry = build_registry(load_figure_regions(PDF, ISO), [])

    crops = cut_figure_crops(PDF, registry, verdicts, tmp_path)

    aligned = 0
    pages: dict[int, pymupdf.Pixmap] = {}
    with pymupdf.open(PDF) as document:
        for crop, figure in zip(crops, registry, strict=True):
            region = verified_region(figure, verdicts)
            assert region is not None and crop.crop_path is not None
            if crop.turned:
                turn_image(Path(crop.crop_path), 360 - crop.turned)
            image = pymupdf.Pixmap(crop.crop_path)
            # The same spot cut from the whole page, rendered on its own at the same dpi.
            if figure.page not in pages:
                pages[figure.page] = document[figure.page - 1].get_pixmap(dpi=crop.dpi)
            scale, pad = crop.dpi / 72, crop.padding
            x0, y0, x1, y1 = region
            spot = (pymupdf.Rect(x0 - pad, y0 - pad, x1 + pad, y1 + pad) * scale).irect
            expected = pymupdf.Pixmap(pymupdf.csRGB, spot, False)
            expected.copy(pages[figure.page], spot)
            aligned += (image.width, image.height) == (spot.width, spot.height) and (
                image.samples == expected.samples
            )
    assert aligned == 43
    assert {c.number: c.turned for c in crops if c.turned} == {2: 90}  # printed sideways


def test_traceability_on_the_default_profile_finds_the_known_gaps():
    from canary.evaluation.cli import DEFAULT_VERDICTS
    from canary.conversion.figure_review import verified_regions
    from canary.conversion.text_layer import load_text_layer
    from canary.conversion.traceability import check_traceability, printed_captions

    workdir = REPO / DEFAULT_OUT / DEFAULT_PROFILE
    if recorded_wall_seconds(workdir) is None:
        pytest.skip("default profile not converted yet: run canary-score")
    regions = load_figure_regions(PDF, ISO)
    layer = load_text_layer(PDF)
    report = check_traceability(
        traced_records(docling.load_elements(workdir, ISO), layer, ISO),
        layer, ISO,
        figure_captions=printed_captions(regions),
        figure_regions=verified_regions(
            build_registry(regions, []), load_verdicts(REPO / DEFAULT_VERDICTS)
        ),
    )

    by_category = {}
    for miss in report.misses:
        by_category.setdefault(miss.category, []).append((miss.page, miss.clause_id))
    # The 4 NOTE blocks #2 could not find are list items docling invented, all on p. 83.
    assert [page for page, _ in by_category["informative block read as list item"]] == [83] * 4
    # The 3 Table captions docling labels as section headings (pp. 61 and 74).
    assert [page for page, _ in by_category["mislabelled caption"]] == [61, 61, 74]
    # Figure 28's caption, which docling drops (ADR 0005).
    assert by_category["figure caption"] == [(53, "6.6.21.3.1")]
    # An abbreviation row (2 lines) docling reads as loose text, 2 characters sticking out of
    # Table 4's cells, a one-character cell of a CRC polynomial, and the subscript docling
    # drops from each of 8 values in Table 8 (ADR 0008).
    assert by_category["dropped table cell"] == [
        (12, "4"), (12, "4"), (22, "6.4.3"), (22, "6.4.3"), (32, "6.6.4.4"), *[(42, "6.6.11.5")] * 8,
    ]
    # Every subscript and superscript docling flattened is restored (ADR 0006).
    assert "flattened script" not in by_category
    # 23 captioned Table parts; "Table 4 (continued)" is printed twice in the same place.
    assert report.checked["table caption lines"] == 24
    assert report.coverage > 0.99


def test_the_table_registry_holds_every_table_part_and_attaches_the_captions_read_as_headings():
    from canary.conversion.table_registry import attach_table_captions, build_table_registry
    from canary.conversion.text_layer import load_text_layer
    from canary.conversion.traceability import check_traceability

    workdir = REPO / DEFAULT_OUT / DEFAULT_PROFILE
    if recorded_wall_seconds(workdir) is None:
        pytest.skip("default profile not converted yet: run canary-score")
    layer = load_text_layer(PDF)
    records = build_clause_records(docling.load_elements(workdir, ISO), ISO)

    registry = build_table_registry(records, layer, ISO)

    uncaptioned = [(t.key, t.page) for t in registry if not t.caption]
    assert uncaptioned == [("4 #1", 12), ("4 #2", 13), ("4 #3", 14), ("6.6.4.4 #1", 32)]
    assert len(registry) - len(uncaptioned) == 23
    assert all(t.grid for t in registry)
    attached = attach_table_captions(records, layer, ISO)
    assert build_table_registry(attached, layer, ISO) == registry
    categories = {m.category for m in check_traceability(attached, layer, ISO).misses}
    assert "mislabelled caption" not in categories


def test_the_repairs_leave_no_note_caption_or_list_marker_miss():
    from canary.conversion.repairs import repair_counts, repair_misses
    from canary.conversion.text_layer import load_text_layer
    from canary.conversion.traceability import check_traceability, printed_captions

    workdir = REPO / DEFAULT_OUT / DEFAULT_PROFILE
    if recorded_wall_seconds(workdir) is None:
        pytest.skip("default profile not converted yet: run canary-score")
    layer, captions = load_text_layer(PDF), printed_captions(load_figure_regions(PDF, ISO))

    records = repair_misses(traced_records(docling.load_elements(workdir, ISO), layer, ISO), layer, captions, ISO)

    assert repair_counts(records) == {
        "list marker removed": 11, "interleaved lines rejoined": 1, "caption restored": 1,
    }
    numbers = [f.number for r in records for f in r.figures if f.number]
    assert sorted(numbers) == list(range(1, 44))
    misses = check_traceability(records, layer, ISO, figure_captions=captions).misses
    assert {m.category for m in misses}.isdisjoint(
        {"informative block read as list item", "list marker", "figure caption"}
    )
    # NOTE and EXAMPLE blocks printed on p. 83, all marked informative.
    assert sum(b.informative for r in records for b in r.blocks if b.page == 83) == 7


TABLE_VERDICTS = REPO / "specs/local/gold/table-review.json"


@pytest.mark.skipif(not TABLE_VERDICTS.exists(), reason="Table review not done on this machine")
def test_every_table_and_formula_is_rebuilt_and_every_table_as_the_human_verified_it():
    from canary.conversion.rebuild import rebuild_counts, rebuilt_records
    from canary.conversion.rebuild_tables import rebuilt_grid, same_grid
    from canary.conversion.table_registry import build_table_registry
    from canary.conversion.table_review import load_table_verdicts, verified_grid
    from canary.conversion.text_layer import load_text_layer

    workdir = REPO / DEFAULT_OUT / DEFAULT_PROFILE
    if recorded_wall_seconds(workdir) is None:
        pytest.skip("default profile not converted yet: run canary-score")
    layer = load_text_layer(PDF)
    records = rebuilt_records(docling.load_elements(workdir, ISO), layer, ISO)
    verdicts = load_table_verdicts(TABLE_VERDICTS)

    same = 0
    for table in build_table_registry(records, layer, ISO):
        gold = verified_grid(table, verdicts)
        assert gold is not None and table.box is not None
        # Rebuilt without looking at the parser's grid, also where the two agree.
        found = rebuilt_grid(layer, table.page, table.box)
        same += found is not None and same_grid(found[0], gold)
    assert same == 27
    counts = rebuild_counts(records)
    assert (counts["formulas_rebuilt"], counts["formulas"], counts["tables_rebuilt"]) == (14, 14, 4)


def test_every_clause_and_term_has_a_record_numbered_as_the_pdf_prints_it():
    from canary.conversion.clause_headings import printed_headings
    from canary.conversion.clause_numbering import check_numbering
    from canary.conversion.contents import contents_clause_ids
    from canary.conversion.rebuild import rebuilt_records
    from canary.conversion.text_layer import load_text_layer

    workdir = REPO / DEFAULT_OUT / DEFAULT_PROFILE
    if recorded_wall_seconds(workdir) is None:
        pytest.skip("default profile not converted yet: run canary-score")
    layer = load_text_layer(PDF)
    records = rebuilt_records(docling.load_elements(workdir, ISO), layer, ISO)

    assert check_numbering(records, layer) == []
    assert (len(printed_headings(layer)), len(contents_clause_ids(layer))) == (311, 97)
    terms = [r for r in records if r.clause_id.startswith("3.")]
    assert [r.clause_id for r in terms] == [f"3.{n}" for n in range(1, 57)]
    assert all(r.title and r.blocks for r in terms)
    assert len({(r.heading_provenance[0].page, r.heading_provenance[0].bbox) for r in terms}) == 56

    # One gone is noticed, the last one too, and charged to the one before.
    for before, gone in (("3", "3.1"), ("3.33", "3.34"), ("3.55", "3.56")):
        rest = [r for r in records if r.clause_id != gone]
        assert [f.clause_id for f in check_numbering(rest, layer)] == [before]
