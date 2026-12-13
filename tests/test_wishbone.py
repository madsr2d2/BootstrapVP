"""Wishbone B4 under its own Specification profile, on eight pages of the Specification.

The pages are in the public domain, as the first of them says. They are the PDF's pages 3,
13, 38, 40, 41, 42, 58 and 70, here numbered 1 to 8.
"""

# docling_core re-exports these names without declaring them public.
# pyright: reportPrivateImportUsage=false

import json
from pathlib import Path

import pytest
from docling_core.types.doc import (
    BoundingBox,
    DoclingDocument,
    ProvenanceItem,
    Size,
)
from docling_core.types.doc.labels import DocItemLabel

from canary.conversion.adapters.docling import DOCLING_JSON
from canary.conversion.cli import main as convert
from canary.conversion.clauses import build_clause_records
from canary.conversion.figure_registry import build_registry
from canary.conversion.figure_regions import load_figure_regions
from canary.conversion.records import Element, Span
from canary.conversion.repairs import repair_misses
from canary.conversion.profiles import DEFAULT_PROFILE, profile_named
from canary.conversion.runner import PROFILE_JSON
from canary.conversion.specification_profile import recorded_specification_profile
from canary.conversion.table_registry import attach_table_captions, build_table_registry
from canary.conversion.text_layer import TextLayer, load_text_layer, masked
from canary.conversion.traceability import check_traceability
from specification_profiles import ISO, PROFILES, WISHBONE

PDF = Path(__file__).parent / "data/wishbone-b4-pages.pdf"


@pytest.fixture(scope="module")
def layer() -> TextLayer:
    return load_text_layer(PDF)


def element(kind, text: str, page: int, *box: float) -> Element:
    return Element(kind=kind, text=text, page=page, provenance=[Span(page=page, bbox=box)])  # type: ignore[arg-type]


def test_the_figure_registry_finds_wishbones_captions():
    registry = build_registry(load_figure_regions(PDF, WISHBONE), [])

    assert [(f.number, f.page, f.caption) for f in registry] == [
        ("1-1", 2, "Illustration 1-1: Use of timing diagrams"),
        ("3-5", 4, "Illustration 3-5: Classic standard SINGLE READ cycle."),
        ("3-6", 6, "Illustration 3-6: Classic pipelined SINGLE READ cycle."),
    ]


def test_a_caption_repeated_in_the_text_is_located_below_its_drawing():
    # Page 4 opens with the caption printed at its foot; page 5 with the one on page 6.
    regions = load_figure_regions(PDF, WISHBONE)

    assert (regions["3-5"].page, regions["3-5"].caption_top) == (4, pytest.approx(780, abs=1))
    assert (regions["3-6"].page, regions["3-6"].caption_top) == (6, pytest.approx(402, abs=1))


def test_wishbones_running_lines_are_known_and_text_in_the_margin_is_not_one(layer):
    """Told by their place and repetition alone, as ISO's are: the profile lists none."""
    running = layer.running_lines()
    assert running == {"Back to TOC", "Copyright © # OpenCores", "Page # / #", "Wishbone B#"}
    [line] = [o for o in layer.lines(8) if "[BTE_I()] signals." in o.text and layer.in_margin(o)]
    assert masked(line.text) not in running


def test_the_table_registry_finds_wishbones_captions_and_tells_reused_numbers_apart(layer):
    registry = build_table_registry([], layer, WISHBONE)

    # No "Table 3-1 lists all of ...", which is a sentence.
    assert [(t.key, t.page, t.caption) for t in registry] == [
        ("Table 3-1", 3, "Table 3-1.  TAG TYPEs."),
        ("Table 3-1 #2", 7, "Table 3-1.  Data Transfer Nomenclature"),
        ("Table 4-2", 8, "Table 4-2 Burst Type Extension for Incrementing and"),
    ]


def test_a_loose_wishbone_caption_is_attached_to_the_table_below_it(layer):
    records = build_clause_records(
        [
            element("heading", "3.5.1 Nomenclature", 7, 57, 175, 400, 192),
            element("text", "Table 3-1. Data Transfer Nomenclature", 7, 180, 257, 430, 273),
            element("table", "|Nomenclature|", 7, 57, 273, 534, 346),
        ],
        WISHBONE,
    )

    [attached] = attach_table_captions(records, layer, WISHBONE)

    assert [b.caption for b in attached.blocks] == ["Table 3-1. Data Transfer Nomenclature"]


def test_iso_captions_are_not_wishbones():
    assert load_figure_regions(PDF, ISO) == {}


def test_a_label_on_a_line_of_its_own_marks_what_follows_up_to_the_next_binding_label():
    records = build_clause_records(
        [
            element("heading", "4.3 Signal Description", 8, 57, 53, 400, 67),
            element("text", "The signals are described below.", 8, 57, 70, 400, 84),
            element("heading", "OBSERVATION 4.00", 8, 57, 100, 400, 114),
            element("text", "The SLAVE must generate the response.", 8, 57, 120, 400, 134),
            element("text", "It can use the signals.", 8, 57, 140, 400, 154),
            element("heading", "PERMISSION 4.20", 8, 57, 160, 400, 174),
            element("text", "It MAY be asserted.", 8, 57, 180, 400, 194),
            element("heading", "SUGGESTION 4.00", 8, 57, 200, 400, 214),
            element("heading", "4.4 Next", 8, 57, 220, 400, 234),
            element("text", "The next Clause.", 8, 57, 240, 400, 254),
        ],
        WISHBONE,
    )

    assert [[b.informative for b in r.blocks] for r in records] == [
        [False, True, True, True, False, False, True],
        [False],
    ]


def test_wishbones_bullets_are_list_markers(layer):
    # U+E00C opens "CLOCK EDGE 0" and U+25E6 the item below it.
    records = build_clause_records(
        [
            element("heading", "3.2.1 Classic standard SINGLE READ Cycle", 4, 50, 64, 400, 81),
            element("text", "- CLOCK EDGE 0", 4, 70, 124, 400, 140),
            element("text", "- MASTER negates [WE_O] to indicate a READ cycle.", 4, 90, 164, 400, 179),
        ],
        WISHBONE,
    )

    assert repair_misses(records, layer, [], WISHBONE) == records
    report = check_traceability(records, layer, WISHBONE)
    assert [m for m in report.misses if m.kind == "invented"] == []


def test_canary_convert_reads_the_given_profile_and_records_it(tmp_path):
    document = DoclingDocument(name="wishbone")
    document.add_page(page_no=8, size=Size(width=595, height=842))
    for text, top in (("4.3 Signals", 60), ("OBSERVATION 4.00", 80), ("It must respond.", 100)):
        where = BoundingBox(l=57, t=842 - top, r=400, b=842 - top - 14)
        document.add_text(
            label=DocItemLabel.SECTION_HEADER if top < 100 else DocItemLabel.TEXT,
            text=text,
            prov=ProvenanceItem(page_no=8, bbox=where, charspan=(0, len(text))),
        )
    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    document.save_as_json(cache / DOCLING_JSON)
    (cache / PROFILE_JSON).write_text(profile_named(DEFAULT_PROFILE).profile.model_dump_json())
    none = [f"--{kind}" for kind in ("verdicts", "table-verdicts", "formula-verdicts", "explanations")]

    status = convert(
        ["--pdf", str(PDF), "--docling", str(cache), "--out", str(out)]
        + ["--specification-profile", str(PROFILES / "wishbone-b4.toml")]
        + [arg for option in none for arg in (option, str(tmp_path / "none.json"))]
    )

    assert status == 0
    assert recorded_specification_profile(out) == WISHBONE
    [record] = [r for r in json.loads((out / "records/clauses.json").read_text()) if r["clause_id"] == "4.3"]
    assert [b["informative"] for b in record["blocks"]] == [True, True]
    crops = json.loads((out / "figure-crops.json").read_text())
    assert [c["number"] for c in crops] == ["1-1", "3-5", "3-6"]


def test_a_paragraph_that_opens_by_naming_a_drawn_figure_stays_text():
    prose = "Illustration 3-10: Standard BLOCK READ cycle. The cycle is terminated after the fifth."
    records = build_clause_records(
        [
            element("heading", "3.3.1 BLOCK READ Cycle", 5, 57, 65, 400, 80),
            element("text", prose, 5, 57, 86, 540, 168),
            element("picture", "Illustration 3-10: Standard BLOCK READ cycle", 6, 56, 80, 538, 306),
            element("text", "Illustration 3-11: Not drawn", 6, 56, 320, 538, 334),
        ],
        WISHBONE,
    )

    [record] = records
    assert [b.markdown for b in record.blocks] == [prose]
    # A caption with no drawing anywhere still names a Figure.
    assert [f.number for f in record.figures] == ["3-10", "3-11"]
