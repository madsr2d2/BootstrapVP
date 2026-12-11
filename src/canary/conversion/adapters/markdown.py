"""Split one page of parser Markdown into elements."""

from __future__ import annotations

import re
from pathlib import Path

from canary.conversion.records import Element

_IMAGE = re.compile(r"^!\[[^\]]*\]\((?P<path>[^)]+)\)$")


def elements_from_markdown(markdown: str, page: int, *, image_root: Path) -> list[Element]:
    """Paragraphs become text, ``#`` lines headings, pipe-table runs tables, images pictures.

    Image links are resolved against ``image_root``; a link to a missing file is kept
    as a picture with no crop.
    """
    elements: list[Element] = []
    paragraph: list[str] = []
    table: list[str] = []

    def flush() -> None:
        if paragraph:
            elements.append(Element(kind="text", text="\n".join(paragraph), page=page))
            paragraph.clear()
        if table:
            elements.append(Element(kind="table", text="\n".join(table), page=page))
            table.clear()

    for raw in markdown.split("\n"):
        line = raw.strip()
        if line.startswith("|"):
            if paragraph:
                flush()
            table.append(line)
            continue
        if table:
            flush()
        if not line:
            flush()
        elif image := _IMAGE.match(line):
            flush()
            path = (image_root / image["path"]).resolve()
            elements.append(
                Element(
                    kind="picture",
                    page=page,
                    crop_path=str(path) if path.is_file() else None,
                )
            )
        elif line.startswith("#"):
            flush()
            elements.append(Element(kind="heading", text=line, page=page))
        else:
            paragraph.append(line)
    flush()
    return elements
