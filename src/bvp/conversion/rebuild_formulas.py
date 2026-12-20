"""Formula LaTeX rebuilt from the PDF itself: where each character stands, and the lines.

A fraction is what stands above and below its bar, a subscript or superscript is smaller
print, a tall bracket is a stack of bracket pieces. No model is involved, and nothing is
guessed: a formula with anything these rules do not cover is not rebuilt (ADR 0010).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from bvp.conversion.records import BBox
from bvp.conversion.text_layer import Glyph, Rule, TextLayer, is_script_size

# The number printed at the right of a formula, e.g. "(3)" or "(A.1)".
FORMULA_NUMBER = re.compile(r"^\((?P<number>(?:[A-Z]\.)?\d+)\)$")

_NUMBER_GAP = 30.0
"""Least blank, in points, between a formula and its number."""
_LEVEL = 1.0
"""Characters on one line of a formula differ in baseline by no more than this."""
_OPERATORS = {
    "×": r"\times", "·": r"\cdot", "≤": r"\leq", "≥": r"\geq", "≠": r"\neq", "±": r"\pm",
    "\N{MINUS SIGN}": "-", **{c: c for c in "+-=<>/*(),.[]|"},
}  # fmt: skip
# Pieces the Symbol font or Unicode math fonts build tall brackets from, top to bottom.
_TALL = {
    "\uf8eb\uf8ec\uf8ed": r"\left(",
    "\uf8f6\uf8f7\uf8f8": r"\right)",
    "\uf8ee\uf8ef\uf8f0": r"\left[",
    "\uf8f9\uf8fa\uf8fb": r"\right]",
    "\u239b\u239c\u239d": r"\left(",
    "\u239e\u239f\u23a0": r"\right)",
    "\u23a1\u23a2\u23a3": r"\left[",
    "\u23a4\u23a5\u23a6": r"\right]",
}
_PIECES = {piece: pieces for pieces in _TALL for piece in pieces}
_FUNCTIONS = {"min": r"\min", "max": r"\max"}


_MARKUP = re.compile(r"\\tag\{[^}]*\}|\\(?:mathit|mathrm|text|operatorname|left|right)(?![A-Za-z])|\\[,;!]")


def same_latex(a: str, b: str) -> bool:
    """Whether two LaTeX readings of a formula print the same symbols in the same order.

    Only markup is ignored: fonts, braces, script marks, spacing, ``\\left``/``\\right``
    and the number's ``\\tag``. A symbol read differently, or missing, is a disagreement.
    """

    def symbols(latex: str) -> str:
        latex = _MARKUP.sub("", latex.strip().removeprefix("$$").removesuffix("$$"))
        return re.sub(r"[\s{}_^]", "", latex.replace("\\_", "_"))

    return symbols(a) == symbols(b)


class _Unknown(Exception):
    """Something in the formula that no rule covers."""


def rebuilt_latex(layer: TextLayer, page: int, box: BBox) -> str | None:
    """The formula printed at ``box``, with its number as ``\\tag``; None where unsure."""
    x0, y0, x1, y1 = (box[0] - 2, box[1] - 2, box[2] + 2, box[3] + 2)
    glyphs = sorted(
        (
            g
            for g in layer.glyphs(page)
            if not g.char.isspace()
            and x0 <= (g.bbox[0] + g.bbox[2]) / 2 <= x1
            and y0 <= g.baseline - g.size / 4 <= y1
        ),
        key=lambda g: g.bbox[0],
    )
    bars = [
        r
        for r in layer.rules.get(page, [])
        if x0 <= r.x0 and r.x1 <= x1 and y0 <= r.y0 and r.y1 <= y1
    ]
    body, number = _without_number(glyphs)
    if not body or not all(bar.across for bar in bars):
        return None
    try:
        latex = _tidy(_layout(body, bars))
    except _Unknown:
        return None
    if latex.count(r"\left") != latex.count(r"\right"):
        return None
    return f"{latex} \\tag{{{number}}}" if number else latex


def _without_number(glyphs: list[Glyph]) -> tuple[list[Glyph], str]:
    for i in range(len(glyphs) - 1, 0, -1):
        if glyphs[i].bbox[0] - glyphs[i - 1].bbox[2] > _NUMBER_GAP:
            match = FORMULA_NUMBER.match("".join(g.char for g in glyphs[i:]))
            return (glyphs[:i], match["number"]) if match else (glyphs, "")
    return glyphs, ""


def _middle(glyph: Glyph) -> float:
    return (glyph.bbox[0] + glyph.bbox[2]) / 2


def _layout(glyphs: list[Glyph], bars: list[Rule]) -> str:
    """One part of a formula: its widest fraction, and what stands left and right of it."""
    if not glyphs:
        raise _Unknown("an empty part")
    if not bars:
        return _line(glyphs)
    bar = max(bars, key=lambda r: r.x1 - r.x0)

    def part(left: float, right: float, up: bool | None = None) -> str:
        inside = [
            g for g in glyphs
            if left <= _middle(g) < right and (up is None or (g.baseline < bar.y0) == up)
        ]  # fmt: skip
        within = [
            b for b in bars
            if b is not bar and left <= (b.x0 + b.x1) / 2 < right
            and (up is None or (b.y0 < bar.y0) == up)
        ]  # fmt: skip
        return _layout(inside, within) if inside or within or up is not None else ""

    far = float("inf")
    fraction = r"\frac{%s}{%s}" % (part(bar.x0, bar.x1, True), part(bar.x0, bar.x1, False))
    return f"{part(-far, bar.x0)} {fraction} {part(bar.x1, far)}"


@dataclass
class _Tall:
    """A tall bracket being read, piece by piece."""

    pieces: set[str]
    x: float


def _line(glyphs: list[Glyph]) -> str:
    """A part with no fraction: characters on one baseline, with their scripts."""
    tall = [g for g in glyphs if g.char in _PIECES]
    print_ = [g for g in glyphs if g.char not in _PIECES]
    if not print_ and not tall:
        raise _Unknown("brackets around nothing")

    parts: list[tuple[float, str]] = []
    # Each tall bracket stands at one x: its pieces are all there, or it is not one.
    stacks: list[_Tall] = []
    for glyph in tall:
        if stacks and abs(glyph.bbox[0] - stacks[-1].x) < _LEVEL:
            stacks[-1].pieces.add(glyph.char)
        else:
            stacks.append(_Tall({glyph.char}, glyph.bbox[0]))
    for stack in stacks:
        whole = next((p for p in _TALL if set(p) == stack.pieces), None)
        if whole is None:
            raise _Unknown("a bracket with pieces missing")
        parts.append((stack.x, _TALL[whole]))
    if not print_:
        parts.sort(key=lambda item: item[0])
        return " ".join(text for _, text in parts)

    largest = max(
        (g.size for g in print_ if g.char.isalnum()),
        default=max(g.size for g in print_),
    )
    full = [g for g in print_ if not is_script_size(g.size, largest)]
    base = max((g.baseline for g in full if g.char.isalnum()), default=full[0].baseline)
    # Brackets taller than the print around them hang lower than its baseline.
    if any(abs(g.baseline - base) > _LEVEL for g in full if g.char not in "()[]"):
        raise _Unknown("characters on several lines with no bar between them")

    def parted(a: Glyph, b: Glyph) -> bool:
        """Whether a tall bracket stands between two characters."""
        return any(a.bbox[0] < stack.x < b.bbox[0] for stack in stacks)

    at = 0
    while at < len(print_):
        glyph, end = print_[at], at + 1
        small = is_script_size(glyph.size, largest)
        if small:
            while end < len(print_) and is_script_size(print_[end].size, largest):
                end += 1
            script = print_[at:end]
            raised = {g.baseline < base - _LEVEL for g in script}
            if at == 0 or len(raised) > 1:
                raise _Unknown("a script on nothing, or both raised and lowered")
            # Small print on the line itself is taken for a subscript: ISO sets t_bit so.
            text = "".join(g.char for g in script)
            if not re.fullmatch(r"[\w.,+\-]+", text):
                raise _Unknown("a script that is no name or number")
            parts.append((glyph.bbox[0], ("^" if raised.pop() else "_") + _script(text)))
        elif glyph.char.isascii() and glyph.char.isalpha():
            while (
                end < len(print_)
                and _in_name(print_[end], largest)
                and not parted(print_[end - 1], print_[end])
            ):
                end += 1
            parts.append((glyph.bbox[0], _name("".join(g.char for g in print_[at:end]))))
        elif glyph.char.isascii() and glyph.char.isdigit():
            while (
                end < len(print_)
                and print_[end].char.isdigit()
                and print_[end].size == glyph.size
                and not parted(print_[end - 1], print_[end])
            ):
                end += 1
            parts.append((glyph.bbox[0], "".join(g.char for g in print_[at:end])))
        elif glyph.char in _OPERATORS:
            parts.append((glyph.bbox[0], _OPERATORS[glyph.char]))
        else:
            raise _Unknown(f"no rule for {glyph.char!r}")
        at = end
    return " ".join(text for _, text in sorted(parts, key=lambda p: p[0]))


def _in_name(glyph: Glyph, largest: float) -> bool:
    return not is_script_size(glyph.size, largest) and bool(re.match(r"[A-Za-z0-9_]", glyph.char))


def _script(text: str) -> str:
    return "{%s}" % (text if text.isdigit() else r"\text{%s}" % text.replace("_", r"\_"))


def _name(word: str) -> str:
    if len(word) == 1 or word == "df":  # the frequency tolerance: d and f, not a name
        return word
    return _FUNCTIONS.get(word) or r"\mathit{%s}" % word.replace("_", r"\_")


def _tidy(latex: str) -> str:
    latex = re.sub(r"\s+", " ", latex).strip()
    latex = re.sub(r" (?=[_^(),\]}])", "", latex)
    latex = re.sub(r"(?<=[(\[{]) ", "", latex)
    return re.sub(r"(?<=[+\-=<>*])(?=\()", " ", re.sub(r"(times|left\[|leq|geq)(?=[(\[])", r"\1 ", latex))
