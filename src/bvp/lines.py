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

# What reads as an abbreviation or the name of a signal: LLC, DAT_O, L_Data.Request.
_TERM = re.compile(r"(?<![\w.])(?:[A-Za-z]+(?:_[A-Za-z]+)+(?:\.\w+)*|[A-Z][A-Z0-9]+)(?!\w)")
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
    def _explained(self) -> dict[str, dict]:
        """For each term that begins a line, the first such line: where lists of abbreviations,
        signals and services explain it. All pages count, also those nothing was derived from."""
        found: dict[str, dict] = {}
        with pymupdf.open(self.pdf) as document:
            for number in range(1, len(document) + 1):
                page = document[number - 1]
                for line in read_lines(page):
                    term = _TERM.match(re.sub(r"^[\d.]+\s+", "", line.text))
                    if term and term[0] not in found and not _CONTENTS.search(line.text):
                        found[term[0]] = _shown(line.id, number, [line], (page.rect.width, page.rect.height))
        return found

    def terms(self, card: dict) -> dict[str, dict]:
        """The terms in the texts of a review card that the Specification explains, each with where."""
        texts = [card.get(n) or "" for n in ("rule", "trigger", "answer", "alternative", "context")]
        texts += [t for n in ("monitor", "white_box_signals", "coverage") for t in card.get(n) or ()]
        words = {word for text in texts for word in _TERM.findall(text)}
        return {word: self._explained[word] for word in sorted(words) if word in self._explained}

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


def _shown(citation: str, page: int, lines: list[Line], size: tuple[float, float]) -> dict:
    return {
        "id": citation, "kind": "lines", "page": page, "text": "\n".join(i.text for i in lines),
        "boxes": [[round(v / of, 4) for v, of in zip(i.box, size * 2, strict=True)] for i in lines],
    }  # fmt: skip
