"""Run the alternative candidate parsers over a PDF, leaving raw output in a work directory.

These serve only the scoring harness (``canary-score``): docling, the production
parser, runs through ``canary.conversion.runner``. Each runner is skipped when its
output already exists, so rescoring does not reconvert.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from canary.conversion.runner import timed
from canary.evaluation.adapters.marker import MARKER_DIR
from canary.evaluation.adapters.pymupdf4llm import PYMUPDF4LLM_JSON

# marker runs in its own uvx environment: its pins clash with docling's.
MARKER_COMMAND = ["uvx", "--python", "3.12", "--from", "marker-pdf==2.2.1", "marker_single"]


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

    timed(workdir, convert)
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

    timed(workdir, convert)
    return out
