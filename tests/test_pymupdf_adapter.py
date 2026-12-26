"""Tests for the pure-PyMuPDF PDF -> Elements adapter (zero Docling/ML dependency)."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from bvp.conversion.adapters import pymupdf as pymupdf_adapter
from bvp.conversion.clause_numbering import check_numbering
from bvp.conversion.cli import main as convert_main
from bvp.conversion.figure_registry import build_registry
from bvp.conversion.figure_regions import load_figure_regions
from bvp.conversion.formula_review import build_formula_registry
from bvp.conversion.informative import informative_warnings
from bvp.conversion.rebuild import rebuild_counts, rebuilt_records
from bvp.conversion.repairs import repair_misses, without_running_lines
from bvp.conversion.specification_profile import load_specification_profile
from bvp.conversion.table_registry import attach_table_captions, build_table_registry
from bvp.conversion.text_layer import load_text_layer
from bvp.conversion.traceability import check_traceability, printed_captions, with_formula_text

ISO = load_specification_profile(Path("specs/profiles/iso-11898-1.toml"))


def _make_synthetic_spec(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    # Clause 1 heading + prose
    page.insert_text((42, 80), "1 Scope", fontsize=12, fontname="hebo")
    page.insert_text((42, 105), "The controller shall support frames as specified in Table 1.", fontsize=10, fontname="helv")

    # Clause 2 heading + ruled Table 1
    page.insert_text((42, 145), "2 Frame fields", fontsize=12, fontname="hebo")
    page.insert_text((42, 170), "Table 1 - Field sizes", fontsize=10, fontname="hebo")
    xs = [42, 200, 360]
    ys = [180, 202, 224, 246]
    shape = page.new_shape()
    for y in ys:
        shape.draw_line((xs[0], y), (xs[-1], y))
    for x in xs:
        shape.draw_line((x, ys[0]), (x, ys[-1]))
    shape.finish(color=(0, 0, 0), width=0.8)
    shape.commit()
    rows = [("Field", "Bits"), ("ID", "11"), ("DLC", "4")]
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            page.insert_text((xs[c_idx] + 6, ys[r_idx] + 15), val, fontsize=10, fontname="helv")

    # Numbered display formula (1)
    page.insert_text((62, 290), "t = a + b", fontsize=10, fontname="helv")
    page.insert_text((515, 290), "(1)", fontsize=10, fontname="helv")

    doc.save(path)
    doc.close()
    return path


def test_pymupdf_adapter_converts_synthetic_spec_without_docling(tmp_path: Path):
    pdf = _make_synthetic_spec(tmp_path / "spec.pdf")
    layer = load_text_layer(pdf)
    els = pymupdf_adapter.load_elements(pdf, layer, ISO)
    records = attach_table_captions(rebuilt_records(els, layer, ISO), layer, ISO)
    tables = build_table_registry(records, layer, ISO)
    formulas = build_formula_registry(with_formula_text(records, layer), layer)

    clause_ids = [r.clause_id for r in records]
    assert "1" in clause_ids and "2" in clause_ids
    assert len(tables) == 1
    assert tables[0].key == "Table 1"
    assert tables[0].grid == [["Field", "Bits"], ["ID", "11"], ["DLC", "4"]]
    assert tables[0].agreed is False
    assert len(formulas) == 1
    assert "a+b" in formulas[0].latex.replace(" ", "")
    assert formulas[0].agreed is False


def test_pymupdf_adapter_handles_horizontal_only_table_and_non_bold_headings(tmp_path: Path):
    pdf = tmp_path / "rfc_style.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    # Non-bold RFC-style headings + body prose (same font size, no bold anywhere)
    page.insert_text((42, 80), "1. Introduction", fontsize=10, fontname="cour")
    page.insert_text((42, 100), "Nodes MUST obey the limits in Table 1.", fontsize=10, fontname="cour")
    page.insert_text((42, 130), "2. Parameters", fontsize=10, fontname="cour")
    page.insert_text((42, 155), "Table 1 - Timing limits", fontsize=10, fontname="cour")
    # Horizontal-only (booktabs) table: top, header separator, and bottom rules only
    shape = page.new_shape()
    for y in (165, 187, 231):
        shape.draw_line((42, y), (360, y))
    shape.finish(color=(0, 0, 0), width=0.8)
    shape.commit()
    for y, left, right in ((180, "Name", "Value"), (204, "T_min", "10 ns"), (224, "T_max", "50 ns")):
        page.insert_text((48, y), left, fontsize=10, fontname="helv")
        page.insert_text((210, y), right, fontsize=10, fontname="helv")
    doc.save(pdf)
    doc.close()

    layer = load_text_layer(pdf)
    els = pymupdf_adapter.load_elements(pdf, layer, ISO)
    records = attach_table_captions(rebuilt_records(els, layer, ISO), layer, ISO)
    tables = build_table_registry(records, layer, ISO)

    clause_ids = [r.clause_id for r in records]
    assert "1" in clause_ids and "2" in clause_ids
    assert len(tables) == 1
    assert tables[0].grid == [["Name", "Value"], ["T_min", "10 ns"], ["T_max", "50 ns"]]
    assert tables[0].agreed is False


def test_a_note_and_an_annex_status_printed_apart_keep_their_marks(tmp_path: Path):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((42, 80), "1 Frames", fontsize=12, fontname="hebo")
    page.insert_text((42, 105), "The controller shall send frames.", fontsize=10, fontname="helv")
    page.insert_text((42, 130), "NOTE 1", fontsize=10, fontname="helv")
    page.insert_text((91, 130), "This explains the sending of frames", fontsize=10, fontname="helv")
    page.insert_text((42, 142), "and goes on over a second line.", fontsize=10, fontname="helv")
    page.insert_text((42, 170), "The controller shall stop.", fontsize=10, fontname="helv")
    page = doc.new_page(width=595, height=842)
    page.insert_text((260, 80), "Annex A", fontsize=16, fontname="hebo")
    page.insert_text((250, 100), "(informative)", fontsize=16, fontname="helv")
    page.insert_text((230, 135), "More on frames", fontsize=16, fontname="hebo")
    page.insert_text((42, 170), "Frames are useful.", fontsize=10, fontname="helv")
    pdf = tmp_path / "spec.pdf"
    doc.save(pdf)
    layer = load_text_layer(pdf)

    records = rebuilt_records(pymupdf_adapter.load_elements(pdf, layer, ISO), layer, ISO)

    assert [(b.markdown, b.informative) for b in records[0].blocks] == [
        ("The controller shall send frames.", False),
        ("NOTE 1 This explains the sending of frames and goes on over a second line.", True),
        ("The controller shall stop.", False),
    ]
    assert (records[1].clause_id, records[1].title) == ("Annex A", "(informative) More on frames")
    assert [b.markdown for b in records[1].blocks] == ["Frames are useful."]


def test_a_number_wrapped_to_the_next_line_stays_in_its_sentence_and_a_list_stays_a_list(tmp_path: Path):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((42, 80), "1 Counters", fontsize=12, fontname="hebo")
    for y, text in (
        (105, "The node is idle when the counter reaches the value"),
        (117, "11. After that it shall count again."),
        (145, "The steps are"),
        (157, "1. count"),
        (169, "2. stop"),
    ):
        page.insert_text((42, y), text, fontsize=10, fontname="helv")
    pdf = tmp_path / "spec.pdf"
    doc.save(pdf)
    layer = load_text_layer(pdf)

    records = rebuilt_records(pymupdf_adapter.load_elements(pdf, layer, ISO), layer, ISO)

    assert [b.markdown for b in records[0].blocks] == [
        "The node is idle when the counter reaches the value 11. After that it shall count again.",
        "The steps are", "1. count", "2. stop",
    ]  # fmt: skip


def test_bvp_convert_default_pymupdf_backend_runs_end_to_end(tmp_path: Path):
    pdf = _make_synthetic_spec(tmp_path / "spec.pdf")
    out = tmp_path / "conversion"
    profile_path = Path("specs/profiles/iso-11898-1.toml")
    rc = convert_main(
        [
            "--pdf",
            str(pdf),
            "--specification-profile",
            str(profile_path),
            "--out",
            str(out),
            "--verdicts",
            str(tmp_path / "fig.json"),
            "--table-verdicts",
            str(tmp_path / "tbl.json"),
            "--formula-verdicts",
            str(tmp_path / "frm.json"),
            "--explanations",
            str(tmp_path / "txt.json"),
        ]
    )
    assert rc == 0
    assert (out / "records" / "clauses.json").exists()
    assert (out / "tables.json").exists()
    assert (out / "formulas.json").exists()


ISO_PDF = Path("specs/local/ISO_11898_1_CAN_bus_link.pdf")


@pytest.mark.skipif(not ISO_PDF.exists(), reason="Local ISO 11898-1 PDF not present (ADR 0001)")
def test_pymupdf_adapter_matches_iso_11898_1_structure():
    prof = load_specification_profile(Path("specs/profiles/iso-11898-1.toml"))
    layer = load_text_layer(ISO_PDF)
    els = pymupdf_adapter.load_elements(ISO_PDF, layer, prof)
    records = attach_table_captions(rebuilt_records(els, layer, prof), layer, prof)
    regions = load_figure_regions(ISO_PDF, prof)
    registry = build_registry(regions, records)
    captions = printed_captions(regions)
    own, _ = without_running_lines(records, layer, prof)
    repaired = repair_misses(own, layer, captions, prof)
    tables = build_table_registry(repaired, layer, prof)
    repaired = with_formula_text(repaired, layer)
    formulas = build_formula_registry(repaired, layer)
    report = check_traceability(repaired, layer, prof, figure_captions=captions)
    faults = check_numbering(repaired, layer)

    assert len(repaired) == 312
    titles = {r.clause_id: r.title for r in repaired if r.clause_id.startswith("Annex")}
    assert [t.split()[0] for t in titles.values()] == ["(normative)", "(informative)", "(informative)"]
    assert not [w for w in informative_warnings(repaired, prof) if "read as binding" in w]
    assert sum(b.informative for r in repaired for b in r.blocks) == 65  # and one inside Table A.1
    assert len(registry) == 43
    assert len(tables) == 27
    assert len(formulas) == 14
    assert len(faults) == 0
    assert sum(m.kind == "lost" for m in report.misses) == 0
    rebuilt = rebuild_counts(records)
    assert rebuilt["tables_rebuilt"] == rebuilt["tables"]
    assert rebuilt["formulas_rebuilt"] == 14
    assert all(not t.agreed for t in tables)
    assert all(not f.agreed for f in formulas)
