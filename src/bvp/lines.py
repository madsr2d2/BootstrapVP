"""What a citation such as ``p12-7:9`` points at: the lines of a Specification PDF, their text, and
where they stand on the page. It is all a Requirement from ``bvp draft`` needs to be reviewed."""

from __future__ import annotations

import hashlib
import re
from functools import cached_property
from pathlib import Path

import pymupdf
from pydantic import ValidationError

from bvp.mining.requirements import (
    DerivedRequirement,
    GroundedRequirement,
    RequirementsFile,
    Source,
    describe,
)
from bvp.reader import Line, read_lines

_CONTENTS = re.compile(r"[._]{4,}\s*\d+$")
_CITATION = re.compile(r"(p\d+)-(\d+)(?::(\d+))?")


def cited(citation: str) -> list[str]:
    """The IDs of the lines in ``p12-7`` or ``p12-7:9``; none if it is no citation."""
    found = _CITATION.fullmatch(citation.strip())
    if not found:
        return []
    page, first, last = found.groups()
    return [f"{page}-{n}" for n in range(int(first), int(last or first) + 1)]


def source_of(pdf: Path, pages: list[int]) -> Source:
    return Source(pdf=str(pdf), sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(), pages=pages)


class Lines:
    """The lines of the pages a set was derived from."""

    def __init__(self, source: Source) -> None:
        pdf = Path(source.pdf)
        if not pdf.exists():
            raise ValueError(f"The Specification PDF is not at {pdf}")
        if source_of(pdf, []).sha256 != source.sha256:
            raise ValueError(f"{pdf} is not the PDF the Requirements were derived from: its lines may differ")
        self.source = source
        self.pdf = pdf

    @cached_property
    def _read(self) -> tuple[dict[str, Line], dict[int, tuple[float, float]]]:
        with pymupdf.open(self.pdf) as document:
            pages = [document[n - 1] for n in self.source.pages]
            lines = {line.id: line for page in pages for line in read_lines(page)}
            return lines, {n: (p.rect.width, p.rect.height) for n, p in zip(self.source.pages, pages, strict=True)}

    @cached_property
    def page_count(self) -> int:
        with pymupdf.open(self.pdf) as document:
            return len(document)

    @cached_property
    def _all(self) -> list[tuple[Line, int, tuple[float, float]]]:
        """Every line of the PDF with its page and that page's size, also of pages nothing was derived from."""
        with pymupdf.open(self.pdf) as document:
            pages = [document[n] for n in range(len(document))]
            return [(line, n, (p.rect.width, p.rect.height)) for n, p in enumerate(pages, 1) for line in read_lines(p)]

    def find(self, query: str) -> list[dict]:
        """The lines that hold ``query`` as it is written. Capitals count only if it has any. A line that
        begins with it ``explains`` it, as lists of abbreviations, signals and services do."""
        query = query.strip()
        if not query:
            return []
        wanted = re.compile(re.escape(query), 0 if query != query.lower() else re.IGNORECASE)
        explains = re.compile(rf"(?:[\d.]+\s+)?{re.escape(query)}(?!\w)")
        return [
            _shown(line.id, page, [line], size) | {
                "boxes": [_part((_x(line, m.start()), line.box[1], _x(line, m.end()), line.box[3]), size) for m in matches],
                "explains": bool(explains.match(line.text)) and not _CONTENTS.search(line.text),
            }
            for line, page, size in self._all
            if (matches := list(wanted.finditer(line.text)))
        ]  # fmt: skip

    def why_not(self, citation: str) -> str | None:
        """Why ``citation`` cannot be cited; None if it can."""
        lines = cited(citation)
        return None if lines and all(i in self._read[0] for i in lines) else "there is no such line"

    def card(self, citation: str) -> dict:
        """The citation as the review page shows it, with a box on each of its lines, as fractions of the page."""
        lines, sizes = self._read
        found = [lines[i] for i in cited(citation) if i in lines]
        page = page_of(citation)
        return _shown(citation, page, found, sizes.get(page, (1, 1)))

    def cards(self, file: RequirementsFile) -> dict[str, dict]:
        """Every citation in ``file`` as the review page shows it."""
        return {i: self.card(i) for item in (*file.requirement, *file.permission, *file.question) for i in item.cites}

    def ground(self, key: str, derived: dict[str, object]) -> GroundedRequirement:
        """The Requirement ``derived`` is; ``ValueError`` if a field or a cited line is wrong."""
        try:
            requirement = DerivedRequirement.model_validate(derived)
        except ValidationError as error:
            raise ValueError(f"Invalid Requirement fields of {key}: {describe(error)}") from error
        if not requirement.cites:
            raise ValueError(f"{key} cites nothing")
        if bad := [f"{i}: {why}" for i in requirement.cites if (why := self.why_not(i))]:
            raise ValueError(f"{key} cannot cite {'; '.join(bad)}")
        pages = sorted({page_of(i) for i in requirement.cites})
        return GroundedRequirement(key=key, pages=pages, requirement=requirement, source_fingerprints=None)


def page_of(citation: str) -> int:
    found = _CITATION.fullmatch(citation.strip())
    return int(found[1][1:]) if found else 1


def _x(line: Line, place: int) -> float:
    """Where the letter at ``place`` of the line's text begins, judged by the widths letters have in a common font."""
    x = line.box[0]
    for text, x0, x1 in line.words:
        if place <= len(text):
            return x0 + (x1 - x0) * pymupdf.get_text_length(text[:place]) / (pymupdf.get_text_length(text) or 1)
        place -= len(text) + 1
        x = x1
    return x


def _part(box: tuple[float, float, float, float], size: tuple[float, float]) -> list[float]:
    """``box`` as fractions of the page."""
    return [round(v / of, 4) for v, of in zip(box, size * 2, strict=True)]


def _shown(citation: str, page: int, lines: list[Line], size: tuple[float, float]) -> dict:
    return {
        "id": citation, "kind": "lines", "page": page, "text": "\n".join(i.text for i in lines),
        "boxes": [_part(i.box, size) for i in lines],
    }  # fmt: skip
