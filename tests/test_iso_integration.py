"""Integration checks against the licensed ISO 11898-1 PDF.

Skipped when the PDF is absent (ADR 0001): CI never has it. Assertions use counts
and Clause IDs only, never ISO text.
"""

from pathlib import Path

import pytest

from bvp.conversion.adapters import pymupdf as pymupdf_adapter
from bvp.conversion.cli import DEFAULT_PDF
from bvp.conversion.figure_crops import cut_figure_crops
from bvp.conversion.figure_registry import build_registry
from bvp.conversion.figure_review import load_verdicts, verified_region
from bvp.conversion.rebuild import rebuild_counts, rebuilt_records
from bvp.conversion.table_registry import attach_table_captions, build_table_registry
from bvp.conversion.text_layer import load_text_layer
from bvp.evaluation.reference import load_figure_regions, load_reference
from specification_profiles import ISO

REPO = Path(__file__).resolve().parents[1]
PDF = REPO / DEFAULT_PDF

pytestmark = pytest.mark.skipif(not PDF.exists(), reason="licensed ISO PDF not present")


def test_reference_reads_the_contents_captions_and_informative_blocks():
    reference = load_reference(PDF, ISO)

    assert len(reference.toc) == 97
    assert [f.number for f in reference.figures] == list(range(1, 44))
    assert reference.informative_total == 66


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


def test_every_table_and_formula_is_rebuilt_from_the_pdf():
    from bvp.conversion.formula_review import build_formula_registry
    from bvp.conversion.rebuild_formulas import rebuilt_latex
    from bvp.conversion.rebuild_tables import rebuilt_grid

    layer = load_text_layer(PDF)
    records = attach_table_captions(
        rebuilt_records(pymupdf_adapter.load_elements(PDF, layer, ISO), layer, ISO),
        layer,
        ISO,
    )
    registry = build_table_registry(records, layer, ISO)
    assert len(registry) == 27
    for table in registry:
        assert table.box is not None
        found = rebuilt_grid(layer, table.page, table.box)
        assert found is not None and len(found[0]) >= 2

    formulas = build_formula_registry(records, layer)
    assert len(formulas) == 14
    for formula in formulas:
        assert rebuilt_latex(layer, formula.page, formula.box) is not None
    counts = rebuild_counts(records)
    assert (counts["formulas_rebuilt"], counts["formulas"]) == (14, 14)


def test_every_clause_and_term_has_a_record_numbered_as_the_pdf_prints_it():
    from bvp.conversion.clause_headings import printed_headings
    from bvp.conversion.clause_numbering import check_numbering
    from bvp.conversion.contents import contents_clause_ids

    layer = load_text_layer(PDF)
    records = rebuilt_records(pymupdf_adapter.load_elements(PDF, layer, ISO), layer, ISO)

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
