"""What a conversion run records beside its output: profile and profiling breakdown."""

import json

import pytest

from canary.conversion.runner import (
    PROFILE_JSON,
    PROFILING_JSON,
    SOURCE_JSON,
    StaleConversion,
    recorded_profiling,
    run_docling,
)
from canary.conversion.adapters.docling import DOCLING_JSON
from canary.conversion.profiles import ConversionProfile


def test_profiling_folds_docling_timings_into_per_stage_totals_largest_first(tmp_path):
    # The shape docling's --save-profiling writes: one entry per stage.
    (tmp_path / PROFILING_JSON).write_text(
        json.dumps(
            {
                "layout": {"scope": "page", "count": 3, "times": [1.0, 2.0, 1.5]},
                "pipeline_total": {"scope": "document", "count": 1, "times": [20.0]},
                "table_structure": {"scope": "page", "count": 2, "times": [0.25, 0.25]},
            }
        )
    )

    assert recorded_profiling(tmp_path) == {
        "pipeline_total": {"count": 1, "total_seconds": 20.0},
        "layout": {"count": 3, "total_seconds": 4.5},
        "table_structure": {"count": 2, "total_seconds": 0.5},
    }


def test_no_profiling_recorded_reads_as_none(tmp_path):
    assert recorded_profiling(tmp_path) is None


def test_a_cached_conversion_made_under_another_profile_is_refused(tmp_path):
    (tmp_path / DOCLING_JSON).write_text("{}")
    (tmp_path / PROFILE_JSON).write_text(ConversionProfile().model_dump_json())

    with pytest.raises(StaleConversion, match="table_images"):
        run_docling(tmp_path / "spec.pdf", tmp_path, ConversionProfile(table_images=True))


def test_a_cached_conversion_made_from_another_pdf_is_refused(tmp_path):
    pdf_a = tmp_path / "spec-a.pdf"
    pdf_b = tmp_path / "spec-b.pdf"
    pdf_a.write_bytes(b"%PDF-1.4 spec A")
    pdf_b.write_bytes(b"%PDF-1.4 spec B")
    (tmp_path / DOCLING_JSON).write_text("{}")
    (tmp_path / PROFILE_JSON).write_text(ConversionProfile().model_dump_json())
    (tmp_path / SOURCE_JSON).write_text(json.dumps({"name": "spec-a.pdf", "pdf_sha256": "deadbeef"}))

    with pytest.raises(StaleConversion, match="spec-a.pdf"):
        run_docling(pdf_b, tmp_path, ConversionProfile())
