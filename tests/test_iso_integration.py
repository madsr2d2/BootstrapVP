"""Integration checks against the licensed ISO 11898-1 PDF.

Skipped when the PDF is absent (ADR 0001): CI never has it. Assertions use counts
and Clause IDs only, never ISO text.
"""

from pathlib import Path

import pytest

from canary.bakeoff.cli import CANDIDATES, DEFAULT_OUT, DEFAULT_PDF
from canary.bakeoff.reference import load_figure_regions, load_reference
from canary.bakeoff.runners import recorded_wall_seconds, run_pymupdf4llm
from canary.bakeoff.scoring import clause_structure
from canary.conversion.adapters import pymupdf4llm
from canary.conversion.clauses import build_clause_records

REPO = Path(__file__).resolve().parents[1]
PDF = REPO / DEFAULT_PDF

pytestmark = pytest.mark.skipif(not PDF.exists(), reason="licensed ISO PDF not present")


def test_reference_reads_the_contents_captions_and_informative_blocks():
    reference = load_reference(PDF)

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

    reference = load_reference(PDF)

    assert {e.clause_id: e.page for e in reference.toc} == {
        e.clause_id: outline[e.clause_id] for e in reference.toc
    }


def test_every_figure_is_located_and_none_has_labels_in_the_text_layer():
    regions = load_figure_regions(PDF)

    assert sorted(regions) == list(range(1, 44))
    assert sum(len(r.label_words) for r in regions.values()) == 0


def test_pymupdf4llm_converts_into_clause_records_end_to_end(tmp_path):
    run_pymupdf4llm(PDF, tmp_path)

    records = build_clause_records(pymupdf4llm.load_elements(tmp_path))

    assert clause_structure(records, load_reference(PDF).toc).id_recall > 0.9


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
        pytest.skip(f"{candidate.name} not converted yet; run `uv run canary-bakeoff`")

    records = build_clause_records(candidate.load(workdir))

    # Checks the adapter works end to end; judging parser quality is the bake-off's job.
    assert clause_structure(records, load_reference(PDF).toc).id_recall > 0.5
    assert max(r.page_end for r in records) >= 85
