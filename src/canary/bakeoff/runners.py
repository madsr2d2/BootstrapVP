"""Run each candidate parser over a PDF and leave its raw output in a work directory.

Runners are the slow, model-heavy part of the bake-off. Each writes its raw output
under ``workdir`` and is skipped when that output already exists, so rescoring does
not reconvert. Adapters in ``canary.conversion.adapters`` read the raw output back.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

from canary.conversion.adapters.docling import DOCLING_JSON, DOCLING_MARKDOWN
from canary.conversion.adapters.marker import MARKER_DIR
from canary.conversion.adapters.pymupdf4llm import PYMUPDF4LLM_JSON
from canary.conversion.profiles import ConversionProfile

TIMING_JSON = "timing.json"
PROFILE_JSON = "profile.json"
PROFILING_JSON = "profiling.json"

# marker runs in its own uvx environment: its pins clash with docling's.
MARKER_COMMAND = ["uvx", "--python", "3.12", "--from", "marker-pdf==2.2.1", "marker_single"]


def _timed(workdir: Path, run) -> float:
    """Run ``run()`` once, record its wall time in ``workdir``, and return it."""
    workdir.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    run()
    seconds = time.perf_counter() - start
    (workdir / TIMING_JSON).write_text(json.dumps({"wall_seconds": seconds}))
    return seconds


class StaleConversion(Exception):
    """A cached conversion was made under a different Conversion profile."""


def recorded_wall_seconds(workdir: Path) -> float | None:
    path = workdir / TIMING_JSON
    if not path.exists():
        return None
    return json.loads(path.read_text())["wall_seconds"]


def recorded_profiling(workdir: Path) -> dict[str, dict] | None:
    """docling's per-stage timings for a run: count and total seconds, largest first."""
    path = workdir / PROFILING_JSON
    if not path.exists():
        return None
    stages = {
        stage: {"count": item["count"], "total_seconds": sum(item["times"])}
        for stage, item in json.loads(path.read_text()).items()
    }
    return dict(sorted(stages.items(), key=lambda kv: kv[1]["total_seconds"], reverse=True))


def run_docling(pdf: Path, workdir: Path, profile: ConversionProfile) -> Path:
    """Convert with docling under a Conversion profile, with profiling on.

    Keeps the full DoclingDocument JSON (structure, page numbers, bounding boxes) and
    docling's own Markdown export beside it, with the profile and docling's per-stage
    timings. The JSON is the cache: it is reused, never deleted, and the Markdown is
    regenerated from it if missing.
    """
    out = workdir / DOCLING_JSON
    if out.exists():
        recorded = workdir / PROFILE_JSON
        if recorded.exists():
            levers = profile.levers_changed_from(
                ConversionProfile.model_validate_json(recorded.read_text())
            )
            if levers:
                raise StaleConversion(
                    f"{workdir} was converted under another profile (differs in "
                    f"{', '.join(sorted(levers))}); delete it to reconvert"
                )
        _docling_markdown(workdir)
        return out

    def convert() -> None:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.settings import settings
        from docling.document_converter import DocumentConverter, PdfFormatOption
        from docling.utils.profiling import ProfilingItem
        from docling_core.types.doc.base import ImageRefMode
        from pydantic import TypeAdapter

        settings.debug.profile_pipeline_timings = True
        converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=profile.pipeline_options())
            }
        )
        result = converter.convert(pdf)
        result.document.save_as_json(
            out, artifacts_dir=(workdir / "pictures").resolve(), image_mode=ImageRefMode.REFERENCED
        )
        (workdir / PROFILING_JSON).write_bytes(
            TypeAdapter(dict[str, ProfilingItem]).dump_json(result.timings, indent=2)
        )

    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / PROFILE_JSON).write_text(profile.model_dump_json(indent=2))
    _timed(workdir, convert)
    _docling_markdown(workdir)
    return out


def _docling_markdown(workdir: Path) -> None:
    markdown = workdir / DOCLING_MARKDOWN
    if markdown.exists():
        return
    from docling_core.types.doc import DoclingDocument  # pyright: ignore[reportPrivateImportUsage]
    from docling_core.types.doc.base import ImageRefMode

    # Our own output, so its local picture files are trusted.
    document = DoclingDocument.load_from_json(workdir / DOCLING_JSON, allow_local_images=True)
    document.save_as_markdown(markdown, image_mode=ImageRefMode.REFERENCED)


def run_pymupdf4llm(pdf: Path, workdir: Path) -> Path:
    """Convert with pymupdf4llm, page by page, writing figure images to disk.

    This is the no-ML baseline: pymupdf4llm 2.x defaults to the pymupdf-layout model
    and OCR, so the legacy rule-based path is forced, which never runs OCR.
    """
    out = workdir / PYMUPDF4LLM_JSON
    if out.exists():
        return out

    def convert() -> None:
        import pymupdf4llm

        pymupdf4llm.use_layout(False)
        image_dir = workdir / "pictures"
        image_dir.mkdir(parents=True, exist_ok=True)
        chunks: list[dict] = pymupdf4llm.to_markdown(  # type: ignore[assignment]
            str(pdf),
            page_chunks=True,
            write_images=True,
            image_path=str(image_dir.resolve()),
            image_format="png",
            dpi=150,
            show_progress=False,
        )
        pages = [
            {"page": number, "markdown": chunk["text"]}
            for number, chunk in enumerate(chunks, start=1)
        ]
        out.write_text(json.dumps(pages))

    _timed(workdir, convert)
    return out


def run_marker(pdf: Path, workdir: Path) -> Path:
    """Convert with marker in ``no_ocr`` mode: PDF text layer plus its ONNX layout model."""
    out = workdir / MARKER_DIR
    if out.exists() and any(out.rglob("*.md")):
        return out

    def convert() -> None:
        if out.exists():
            shutil.rmtree(out)
        subprocess.run(
            [
                *MARKER_COMMAND,
                str(pdf),
                "--output_dir",
                str(out),
                "--output_format",
                "markdown",
                "--paginate_output",
                "--mode",
                "no_ocr",
            ],
            check=True,
        )

    _timed(workdir, convert)
    return out
