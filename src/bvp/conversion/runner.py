"""Run docling over a Specification under a Conversion profile, caching its raw output.

This is the slow, model-heavy step of Conversion. The raw output is cached in a work
directory per profile and reused, so ``bvp-convert``, ``bvp-review`` and
``bvp-score`` reconvert only when the cache is deleted. The docling adapter reads
it back.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from bvp.conversion.adapters.docling import DOCLING_JSON, DOCLING_MARKDOWN, PICTURES
from bvp.conversion.profiles import ConversionProfile

CONVERSION_CACHE = Path("out/cache")
"""Raw parser output, one work directory per Conversion profile or candidate parser."""

TIMING_JSON = "timing.json"
PROFILE_JSON = "profile.json"
PROFILING_JSON = "profiling.json"
SOURCE_JSON = "source.json"


def _pdf_sha256(pdf: Path) -> str:
    digest = hashlib.sha256()
    with pdf.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def timed(workdir: Path, run) -> float:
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
        source = workdir / SOURCE_JSON
        if source.exists() and pdf.exists():
            recorded_source = json.loads(source.read_text())
            if recorded_source.get("pdf_sha256") != _pdf_sha256(pdf):
                other = recorded_source.get("name", "another PDF")
                raise StaleConversion(
                    f"{workdir} was converted from {other}, not {pdf.name}; "
                    f"delete it or pass a different --docling cache to reconvert"
                )
        _docling_markdown(workdir)
        return out

    def convert() -> None:
        try:
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.settings import settings
            from docling.document_converter import DocumentConverter, PdfFormatOption
            from docling.utils.profiling import ProfilingItem
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "Docling conversion requires the optional `convert` extra. "
                "Install it with `uv sync --extra convert` (or `uv tool install --python 3.12 --force --editable \".[convert]\"`)."
            ) from exc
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
            out, artifacts_dir=(workdir / PICTURES).resolve(), image_mode=ImageRefMode.REFERENCED
        )
        (workdir / PROFILING_JSON).write_bytes(
            TypeAdapter(dict[str, ProfilingItem]).dump_json(result.timings, indent=2)
        )

    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / PROFILE_JSON).write_text(profile.model_dump_json(indent=2))
    (workdir / SOURCE_JSON).write_text(
        json.dumps({"name": pdf.name, "pdf_sha256": _pdf_sha256(pdf)}, indent=2) + "\n"
    )
    timed(workdir, convert)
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
