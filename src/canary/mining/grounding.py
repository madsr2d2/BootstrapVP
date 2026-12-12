"""Grounding: a Requirement's quote must occur exactly in its own Clause (ADR 0009).

The quote is looked up in the Clause bundle the miner read, under ADR 0006's
normalisation and with no similarity threshold. What is never mined does not ground a
quote: Informative blocks, Tables (a later Grounding rule) and the bundle's context.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Callable
from itertools import groupby
from pathlib import Path

from canary.conversion.text_layer import normalise, normalise_spaced
from canary.mining.bundles import BundleBlock, BundleClause, ClauseBundle
from canary.mining.references import clause_label


class NotGrounded(Exception):
    """Why a quote is not grounded, worded for the miner that has to correct it."""


def load_bundles(directory: Path) -> dict[str, ClauseBundle]:
    """Each bundle ``canary-bundle`` wrote, by the Clause to mine."""
    bundles = (
        ClauseBundle.model_validate_json(path.read_text()) for path in sorted(directory.glob("*.json"))
    )
    return {bundle.clause.clause_id: bundle for bundle in bundles}


def ground(quote: str, clause_id: str, bundles: dict[str, ClauseBundle]) -> int:
    """The page ``quote`` starts on in the Clause's normative prose; ``NotGrounded`` if nowhere."""
    if clause_id not in bundles:
        raise NotGrounded(f"there is no Clause bundle for {clause_id}")
    bundle = bundles[clause_id]
    if not normalise(quote, markdown=True)[0]:
        raise NotGrounded("the quote is empty")
    page = _find(quote, bundle.clause, is_mined)
    if page is None:
        raise NotGrounded(_why_not(quote, bundle))
    return page


def is_mined(block: BundleBlock) -> bool:
    """Whether Requirements are mined from the block, when it is the Clause's own."""
    return not block.informative and block.kind != "table"


def _why_not(quote: str, bundle: ClauseBundle) -> str:
    own = bundle.clause
    if _find(quote, own, is_mined, whole_words=False) is not None:
        return "the quote starts or ends inside a word or number: quote it whole"
    if _find(quote, own, lambda block: block.informative) is not None:
        return "the quote occurs only in an Informative block, which imposes no obligation"
    if _find(quote, own, lambda block: block.kind == "table") is not None:
        return "the quote occurs only in a Table, and Requirements come from prose only"
    for clause in bundle.clauses:
        if _find(quote, clause, lambda _: True) is not None:
            return f"the quote occurs in {clause_label(clause.clause_id)}, not in {own.clause_id}"
    return f"the quote does not occur exactly in the text of {clause_label(own.clause_id)}"


def _find(
    quote: str,
    clause: BundleClause,
    searched: Callable[[BundleBlock], bool],
    whole_words: bool = True,
) -> int | None:
    """The page of the first block holding ``quote``, which may run on into the next blocks.

    It never runs over a block that is not ``searched``: that is not how it is printed.
    """
    pattern = _pattern(quote, whole_words)
    for wanted, blocks in groupby(clause.blocks, searched):
        if not wanted:
            continue
        text, starts, pages = "", [], []
        for block in blocks:
            starts.append(len(text))
            pages.append(block.page)
            text += normalise_spaced(block.markdown, markdown=True)[0] + "\n\n"
        if match := pattern.search(text):
            return pages[bisect_right(starts, match.start()) - 1]
    return None


def _pattern(quote: str, whole_words: bool) -> re.Pattern[str]:
    """``quote`` with whitespace ignored, as ``normalise`` does.

    With ``whole_words``, it may not be cut out of a longer word or number: "be 1" does not
    occur in "be 15", "be 1,5", "be 1 000" or "be 1<sup>5</sup>", nor "recessive" in "non-recessive".
    """
    characters = normalise(quote, markdown=True)[0]
    body = r"\s*".join(map(re.escape, characters))
    if not whole_words:
        return re.compile(body)
    before = after = ""
    if re.match(r"\w", characters):
        before = r"(?<![\w\-−+±])(?<!\d[.,/])(?<!<su[bp]>)"
        if re.match(r"\d{3}(?!\d)", characters):
            before += r"(?<!\d\s)"
    elif characters[0] in ".,/":
        before = r"(?<!\d)"
    if re.search(r"\w$", characters):
        after = r"(?!-?\w|[.,/]\d|</?su[bp]>)"
        if characters[-1].isdigit():
            after += r"(?!\s\d{3}(?!\d))"
    elif characters[-1] in ".,/-−+±":
        after = r"(?!\d)"
    return re.compile(before + body + after)
