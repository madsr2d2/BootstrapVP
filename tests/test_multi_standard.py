"""Multi-standard regression harness: OASIS MQTT 5.0 and IETF RFC 9110 alongside Wishbone B4.

Tests conversion primitives (profiles, text layer, figure/table registries, clause headings)
across genuinely different specification house styles so parser fixes stay general and do not
overfit to a single standard.
"""

from pathlib import Path

import pytest

from canary.conversion.clause_headings import printed_headings
from canary.conversion.clauses import build_clause_records
from canary.conversion.figure_regions import load_figure_regions
from canary.conversion.figure_registry import build_registry
from canary.conversion.records import Element, Span
from canary.conversion.repairs import without_running_lines
from canary.conversion.table_registry import attach_table_captions, build_table_registry
from canary.conversion.text_layer import TextLayer, TextLine, load_text_layer
from specification_profiles import MQTT, RFC, WISHBONE

DATA = Path(__file__).parent / "data"
MQTT_PDF = DATA / "mqtt-v5-pages.pdf"
RFC_PDF = DATA / "rfc9110-pages.pdf"


@pytest.fixture(scope="module")
def mqtt_layer() -> TextLayer:
    return load_text_layer(MQTT_PDF)


@pytest.fixture(scope="module")
def rfc_layer() -> TextLayer:
    return load_text_layer(RFC_PDF)


def _element(kind: str, text: str, page: int, *box: float) -> Element:
    return Element(kind=kind, text=text, page=page, provenance=[Span(page=page, bbox=box)])  # type: ignore[arg-type]


# -- OASIS MQTT 5.0 --------------------------------------------------------------------


def test_mqtt_figures_and_tables_are_discovered(mqtt_layer):
    figures = build_registry(load_figure_regions(MQTT_PDF, MQTT), [])
    assert [f.number for f in figures] == ["1-1", "1-2", "2-1", "2-2", "3-1", "3-2"]

    tables = build_table_registry([], mqtt_layer, MQTT)
    assert [t.key for t in tables] == ["Table 1-1", "Table 2-1", "Table 2-2", "Table 2-3"]


def test_mqtt_non_normative_blocks_are_marked_informative():
    records = build_clause_records(
        [
            _element("heading", "1.5.4 UTF-8 Encoded String", 1, 70, 60, 400, 74),
            _element("text", "A UTF-8 Encoded String MUST NOT include U+0000.", 1, 70, 80, 400, 94),
            _element("text", "Non-normative comment: this explains why.", 1, 70, 100, 400, 114),
            _element("text", "Non-normative example: see Figure 1-2.", 1, 70, 120, 400, 134),
        ],
        MQTT,
    )
    assert [[b.informative for b in r.blocks] for r in records] == [[False, True, True]]


def test_mqtt_clause_headings_ignore_margin_line_numbers(mqtt_layer):
    headings = printed_headings(mqtt_layer)
    ids = {h.clause_id for h in headings}
    assert {"1.5.5", "2.1.3", "2.1.4", "3.1.1"} <= ids


# -- IETF RFC 9110 ---------------------------------------------------------------------


def test_rfc_figures_and_tables_are_discovered(rfc_layer):
    figures = build_registry(load_figure_regions(RFC_PDF, RFC), [])
    assert [f.number for f in figures] == [1, 2]

    tables = build_table_registry([], rfc_layer, RFC)
    assert [t.key for t in tables] == ["Table 1", "Table 2"]


def test_rfc_note_blocks_are_marked_informative():
    records = build_clause_records(
        [
            _element("heading", "5.3 Field Order", 6, 70, 60, 400, 74),
            _element("text", "A sender MUST NOT generate multiple header fields.", 6, 70, 80, 400, 94),
            _element("text", "Note: Set-Cookie is an exception.", 6, 70, 100, 400, 114),
        ],
        RFC,
    )
    assert [[b.informative for b in r.blocks] for r in records] == [[False, True]]


def test_rfc_clause_headings_accept_trailing_dot_numbers(rfc_layer):
    headings = printed_headings(rfc_layer)
    ids = {h.clause_id for h in headings}
    assert {"1.3", "1.4", "3.5", "4.2.4", "5.3", "5.6.1"} <= ids


def test_rfc_clause_records_accept_trailing_dot_headings():
    records = build_clause_records(
        [
            _element("heading", "1.3. Core Semantics", 1, 70, 60, 400, 74),
            _element("text", "HTTP provides a uniform interface.", 1, 70, 80, 400, 94),
            _element("heading", "1.4. Specifications Obsoleted by This Document", 1, 70, 100, 400, 114),
            _element("text", "This document obsoletes RFC 7230.", 1, 70, 120, 400, 134),
        ],
        RFC,
    )
    assert [r.clause_id for r in records] == ["1.3", "1.4"]


def test_rfc_table_caption_below_table_attaches_to_table_above(rfc_layer):
    [cap] = [line for line in rfc_layer.lines(1) if line.text == "Table 1"]
    x0, y0, x1, y1 = cap.bbox
    records = build_clause_records(
        [
            _element("heading", "1.4 Specifications Obsoleted", 1, 70, 60, 400, 74),
            _element("table", "|RFC|Title|", 1, 70, y0 - 150, 500, y0 - 10),
            _element("text", "Table 1", 1, x0, y0, x1, y1),
        ],
        RFC,
    )
    [attached] = attach_table_captions(records, rfc_layer, RFC)
    assert [b.caption for b in attached.blocks if b.kind == "table"] == ["Table 1"]


def test_running_lines_never_strip_binding_or_informative_labels():
    # Simulate three pages where "RULE X.00" and "Wishbone B4" both appear in the top margin band.
    def _line(page: int, text: str, bbox: tuple[float, float, float, float]) -> TextLine:
        chars = tuple((c, bbox) for c in text)
        return TextLine(page=page, text=text, bbox=bbox, chars=chars, scripts=("",) * len(text), prints=((10.0, 0.0),) * len(text))

    pages = {
        p: [
            _line(p, "Wishbone B4", (50, 20, 150, 34)),
            _line(p, f"RULE {p}.00", (50, 40, 150, 54)),
        ]
        for p in (1, 2, 3)
    }
    layer = TextLayer(pages=pages, sizes={p: (595.0, 842.0) for p in (1, 2, 3)})
    records = build_clause_records(
        [
            _element("heading", "3.1 General", 1, 50, 100, 400, 114),
            _element("text", "Wishbone B4", 1, 50, 20, 150, 34),
            _element("text", "RULE 1.00", 1, 50, 40, 150, 54),
        ],
        WISHBONE,
    )
    cleaned, dropped = without_running_lines(records, layer, WISHBONE)
    assert [b.markdown for b in cleaned[0].blocks] == ["RULE 1.00"]
    assert dropped == {"Wishbone B#": 1}


# -- canary-profile draft & check across standards -------------------------------------


def test_profile_check_and_draft_across_standards(mqtt_layer, rfc_layer):
    from canary.conversion.profile_tools import check_profile, draft_profile, render_profile_toml
    from canary.conversion.specification_profile import SpecificationProfile
    import tomllib

    wishbone_layer = load_text_layer(DATA / "wishbone-b4-pages.pdf")

    # 1. Existing profiles pass check with zero warnings on their own PDFs.
    assert check_profile(mqtt_layer, MQTT).warnings == []
    assert check_profile(rfc_layer, RFC).warnings == []
    assert check_profile(wishbone_layer, WISHBONE).warnings == []

    # 2. Wrong profile against a PDF produces actionable warnings (e.g. ISO on Wishbone).
    from specification_profiles import ISO

    bad = check_profile(wishbone_layer, ISO)
    assert any("figure_caption matched 0 lines" in w for w in bad.warnings)

    # 3. draft_profile reproduces the right house style on all three public standards and round-trips TOML.
    for name, layer, expected_marked, expected_fig_stem in (
        ("MQTT", mqtt_layer, "verbal form", "Figure"),
        ("RFC", rfc_layer, "verbal form", "Figure"),
        ("Wishbone", wishbone_layer, "label", "Illustration"),
    ):
        drafted, report = draft_profile(layer, name)
        assert drafted.normative_vocabulary.marked_by == expected_marked
        assert drafted.figure_caption.pattern.startswith(f"^{expected_fig_stem}")
        assert report.figures > 0 and report.tables > 0
        # Rendered TOML parses back into a valid SpecificationProfile.
        parsed = SpecificationProfile.model_validate(tomllib.loads(render_profile_toml(drafted, report)))
        assert parsed.name == name
