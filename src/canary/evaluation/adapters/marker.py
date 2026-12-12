"""marker raw output (paginated Markdown plus images) -> elements."""

from __future__ import annotations

import re
from pathlib import Path

from canary.evaluation.adapters.markdown import elements_from_markdown
from canary.conversion.records import Element

# Directory of marker's raw output in a work directory.
MARKER_DIR = "marker"

# With --paginate_output marker opens each page with "{<0-based index>}" and 48 dashes.
_PAGE_BREAK = re.compile(r"^\{(\d+)\}-{48}\s*$", re.M)


def load_elements(workdir: Path) -> list[Element]:
    markdown_file = next((workdir / MARKER_DIR).rglob("*.md"))
    text = markdown_file.read_text()
    parts = _PAGE_BREAK.split(text)
    # parts = [preamble, index0, page0, index1, page1, ...]
    elements: list[Element] = []
    for index, page_markdown in zip(parts[1::2], parts[2::2]):
        elements.extend(
            elements_from_markdown(
                page_markdown, int(index) + 1, image_root=markdown_file.parent
            )
        )
    return elements
