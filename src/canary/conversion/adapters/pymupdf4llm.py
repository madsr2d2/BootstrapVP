"""pymupdf4llm raw output (one Markdown string per page) -> elements."""

from __future__ import annotations

import json
from pathlib import Path

from canary.conversion.adapters.markdown import elements_from_markdown
from canary.conversion.records import Element

# File name of pymupdf4llm's raw output (one Markdown string per page).
PYMUPDF4LLM_JSON = "pages.json"


def load_elements(workdir: Path) -> list[Element]:
    pages = json.loads((workdir / PYMUPDF4LLM_JSON).read_text())
    return [
        element
        for page in pages
        for element in elements_from_markdown(page["markdown"], page["page"], image_root=workdir)
    ]
