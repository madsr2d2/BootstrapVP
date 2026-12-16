"""``bvp bench``: benchmark Table and formula PDF-rebuild rules beyond ISO 11898-1.

Generates deterministic synthetic PDFs (dev and held-out splits) across Table and formula
features and drawing styles (stroked lines, thin filled boxes, stroked cell boxes, unruled,
horizontal-only/booktabs, scripts, tall brackets, and unsupported formula constructs).

Scores three outcomes per item — ``right``, ``refused``, ``wrong`` — across:
- Tables: ``bvp_rules`` (``rebuild_tables``), ``pymupdf`` (``Page.find_tables``), and ``docling``
- Formulas: ``bvp_rules`` (``rebuild_formulas``) and ``docling``

Also runs the ISO 11898-1 regression check (27 Tables, 14 formulas) when the local PDF and
gold verdicts are present, writing only counts to ``metrics/rebuild-benchmark.json`` (ADR 0001).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import pymupdf

from bvp.conversion.adapters import docling as docling_adapter
from bvp.conversion.grid import Grid, SPAN_LEFT, SPAN_UP
from bvp.conversion.profiles import DEFAULT_PROFILE, profile_named
from bvp.conversion.rebuild_formulas import rebuilt_latex
from bvp.conversion.rebuild_tables import rebuilt_grid, same_grid
from bvp.conversion.records import BBox, Element
from bvp.conversion.runner import CONVERSION_CACHE, recorded_wall_seconds, run_docling
from bvp.conversion.specification_profile import (
    DEFAULT_SPECIFICATION_PROFILE,
    load_specification_profile,
)
from bvp.conversion.table_registry import build_table_registry
from bvp.conversion.table_review import load_table_verdicts, verified_grid
from bvp.conversion.formula_review import build_formula_registry, load_formula_verdicts
from bvp.conversion.rebuild import rebuilt_records
from bvp.conversion.text_layer import TextLayer, load_text_layer

Outcome = Literal["right", "refused", "wrong"]
Split = Literal["dev", "held_out"]

DEFAULT_METRICS = Path("metrics/rebuild-benchmark.json")
ISO_PDF = Path("specs/local/ISO_11898_1_CAN_bus_link.pdf")
ISO_TABLE_VERDICTS = Path("specs/local/gold/table-review.json")
ISO_FORMULA_VERDICTS = Path("specs/local/gold/formula-review.json")

_DEV_SEED = 1801
_HELD_OUT_SEED = 1802

_TABLE_FEATURES = (
    "ruled_simple",
    "ruled_merged",
    "thin_box_borders",
    "stroked_cell_boxes",
    "unruled",
    "horizontal_only",
    "scripts_and_wrapped",
)

_FORMULA_FEATURES = (
    "simple_expr",
    "fraction_line",
    "fraction_thin_box",
    "scripts",
    "tall_brackets",
    "unsupported_features",
)

_WORDS = (
    "ACK", "CRC", "DLC", "EOF", "SOF", "IDE", "RTR", "SRR", "FD", "XL",
    "Mode", "Rate", "Flag", "Node", "Slot", "Sync", "Bit", "Bus", "Rx", "Tx",
    "Frame", "Error", "State", "Field", "Width", "Delay", "Clock", "Reset",
)


@dataclass
class OutcomeCounts:
    right: int = 0
    refused: int = 0
    wrong: int = 0

    def record(self, outcome: Outcome) -> None:
        setattr(self, outcome, getattr(self, outcome) + 1)

    @property
    def total(self) -> int:
        return self.right + self.refused + self.wrong

    def to_dict(self) -> dict[str, int]:
        return {"right": self.right, "refused": self.refused, "wrong": self.wrong}


@dataclass(frozen=True)
class TableCase:
    case_id: str
    feature: str
    split: Split
    box: BBox
    expected: Grid


@dataclass(frozen=True)
class FormulaCase:
    case_id: str
    feature: str
    split: Split
    box: BBox
    expected: str


@dataclass
class BenchReport:
    counts: dict[str, dict[str, OutcomeCounts]] = field(default_factory=dict)

    def record(self, extractor: str, feature: str, outcome: Outcome) -> None:
        by_feature = self.counts.setdefault(extractor, {})
        by_feature.setdefault(feature, OutcomeCounts()).record(outcome)

    def to_dict(self) -> dict[str, dict[str, dict[str, int]]]:
        out: dict[str, dict[str, dict[str, int]]] = {}
        for extractor, by_feature in self.counts.items():
            total = OutcomeCounts()
            feat_map: dict[str, dict[str, int]] = {}
            for feature, c in by_feature.items():
                feat_map[feature] = c.to_dict()
                total.right += c.right
                total.refused += c.refused
                total.wrong += c.wrong
            out[extractor] = {"total": total.to_dict(), "by_feature": feat_map}  # type: ignore[assignment]
        return out


# ── Deterministic LaTeX structural comparator ────────────────────────────────────────

_FONT_CMD = re.compile(
    r"\\(?:text|mathrm|mathit|mathbf|mathfrak|mathcal|mathbb|operatorname)\s*\{([^{}]*)\}"
)
_SPACING_CMD = re.compile(r"\\(?:left|right|displaystyle|textstyle|quad|qquad|[,;! ])")
_SINGLE_SCRIPT_BRACE = re.compile(r"([_^])\{([A-Za-z0-9])\}")


def canonical_latex(latex: str) -> str:
    """Normalise spacing and font wrappers for deterministic formula comparison."""
    s = latex.strip()
    if s.startswith("$$") and s.endswith("$$"):
        s = s[2:-2]
    elif s.startswith("$") and s.endswith("$"):
        s = s[1:-1]
    prev = None
    while prev != s:
        prev = s
        s = _FONT_CMD.sub(r"\1", s)
        # Strip redundant braces around a single token or \frac{...}{...}
        s = re.sub(r"\{\s*([A-Za-z0-9])\s*\}", r"\1", s)
    s = _SPACING_CMD.sub("", s)
    s = (
        s.replace(r"\le ", r"\leq ")
        .replace(r"\ge ", r"\geq ")
        .replace(r"\ne ", r"\neq ")
        .replace(r"\ast", "*")
        .replace("−", "-")
        .replace("×", r"\times")
        .replace("≤", r"\leq")
        .replace("≥", r"\geq")
        .replace("≠", r"\neq")
    )
    s = re.sub(r"\s+", "", s)
    s = _SINGLE_SCRIPT_BRACE.sub(r"\1\2", s)
    # Strip redundant outer braces around \frac{...}{...}, e.g. {\frac{a}{b}} -> \frac{a}{b}
    s = re.sub(r"\{\\frac(\{[^{}]*\}\{[^{}]*\})\}", r"\\frac\1", s)
    return s


def same_formula(a: str, b: str) -> bool:
    """Whether two LaTeX strings express the same formula, ignoring spacing and font wrappers."""
    return canonical_latex(a) == canonical_latex(b)


# ── Synthetic Table PDF generator ────────────────────────────────────────────────────


def _draw_rule(
    page: pymupdf.Page,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    style: Literal["line", "thin_box"],
    thickness: float = 0.8,
) -> None:
    if style == "line":
        page.draw_line((x0, y0), (x1, y1), color=(0, 0, 0), width=thickness)
    else:
        if abs(y0 - y1) < 0.1:
            rect = pymupdf.Rect(x0, y0 - thickness / 2, x1, y0 + thickness / 2)
        else:
            rect = pymupdf.Rect(x0 - thickness / 2, y0, x0 + thickness / 2, y1)
        page.draw_rect(rect, color=None, fill=(0, 0, 0))


def _pick_token(rng: random.Random) -> str:
    return rng.choice(_WORDS) if rng.random() < 0.7 else str(rng.randint(1, 64))


def _draw_grid_table(
    page: pymupdf.Page,
    rng: random.Random,
    *,
    merged: bool,
    style: Literal["line", "thin_box", "stroked_cells"],
    scripts_wrapped: bool = False,
) -> tuple[BBox, Grid]:
    rows = 3
    cols = 3
    x_start, y_start = 72.0, 100.0
    col_w = [110.0, 110.0, 110.0]
    row_h = 34.0 if scripts_wrapped else 24.0
    xs = [x_start]
    for w in col_w:
        xs.append(xs[-1] + w)
    ys = [y_start + i * row_h for i in range(rows + 1)]

    grid: Grid = [[_pick_token(rng) for _ in range(cols)] for _ in range(rows)]
    if merged:
        # Row-span at (0,0)-(1,0) and col-span at (0,1)-(0,2)
        grid[1][0] = SPAN_UP
        grid[0][2] = SPAN_LEFT
    elif not scripts_wrapped:
        # Leave one empty cell in simple grids to exercise empty-cell handling.
        grid[rows - 1][cols - 1] = ""

    # Determine cell rectangles for drawing
    drawn: set[tuple[int, int]] = set()
    cell_rects: list[tuple[int, int, int, int]] = []
    for r in range(rows):
        for c in range(cols):
            if (r, c) in drawn:
                continue
            r2, c2 = r + 1, c + 1
            while c2 < cols and grid[r][c2] == SPAN_LEFT:
                c2 += 1
            while r2 < rows and grid[r2][c] == SPAN_UP:
                r2 += 1
            for rr in range(r, r2):
                for cc in range(c, c2):
                    drawn.add((rr, cc))
            cell_rects.append((r, c, r2, c2))

    if style == "stroked_cells":
        for r, c, r2, c2 in cell_rects:
            page.draw_rect(
                pymupdf.Rect(xs[c], ys[r], xs[c2], ys[r2]),
                color=(0, 0, 0),
                fill=None,
                width=0.8,
            )
    else:
        # Outer border + internal borders except inside merged cells
        for r in range(rows + 1):
            for c in range(cols):
                if 0 < r < rows and grid[r][c] == SPAN_UP:
                    continue
                _draw_rule(page, xs[c], ys[r], xs[c + 1], ys[r], style)
        for c in range(cols + 1):
            for r in range(rows):
                if 0 < c < cols and grid[r][c] == SPAN_LEFT:
                    continue
                _draw_rule(page, xs[c], ys[r], xs[c], ys[r + 1], style)

    # Place text inside each cell
    for r, c, r2, c2 in cell_rects:
        x_text = xs[c] + 6.0
        y_text = ys[r] + 15.0
        if scripts_wrapped and r == 1 and c == 1:
            base = rng.choice(("t", "f", "v"))
            sub = rng.choice(("q", "b", "s"))
            page.insert_text((x_text, y_text), base, fontsize=10)
            page.insert_text((x_text + 5.0, y_text + 3.0), sub, fontsize=7)
            grid[r][c] = f"{base}<sub>{sub}</sub>"
        elif scripts_wrapped and r == 2 and c == 2:
            w1, w2 = rng.choice(_WORDS), rng.choice(_WORDS)
            page.insert_text((x_text, y_text - 2.0), w1, fontsize=10)
            page.insert_text((x_text, y_text + 11.0), w2, fontsize=10)
            grid[r][c] = f"{w1} {w2}"
        elif scripts_wrapped and r == 0 and c == 2:
            base = rng.choice(("x", "n", "k"))
            sup = str(rng.randint(2, 9))
            page.insert_text((x_text, y_text), base, fontsize=10)
            page.insert_text((x_text + 6.0, y_text - 4.0), sup, fontsize=7)
            grid[r][c] = f"{base}<sup>{sup}</sup>"
        else:
            text = grid[r][c]
            if text:
                page.insert_text((x_text, y_text), text, fontsize=10)

    box: BBox = (xs[0] - 4.0, ys[0] - 4.0, xs[-1] + 4.0, ys[-1] + 4.0)
    return box, grid


def _draw_unruled_table(page: pymupdf.Page, rng: random.Random) -> tuple[BBox, Grid]:
    col_xs = [80.0, 200.0, 340.0]
    row_ys = [110.0, 134.0, 168.0]
    w00, w01, w02 = _pick_token(rng), _pick_token(rng), _pick_token(rng)
    w10 = _pick_token(rng)
    w11a, w11b = rng.choice(_WORDS), rng.choice(_WORDS)
    w21, w22 = _pick_token(rng), _pick_token(rng)

    page.insert_text((col_xs[0], row_ys[0]), w00, fontsize=10)
    page.insert_text((col_xs[1], row_ys[0]), w01, fontsize=10)
    page.insert_text((col_xs[2], row_ys[0]), w02, fontsize=10)

    page.insert_text((col_xs[0], row_ys[1]), w10, fontsize=10)
    page.insert_text((col_xs[1], row_ys[1]), w11a, fontsize=10)
    page.insert_text((col_xs[1], row_ys[1] + 13.0), w11b, fontsize=10)

    page.insert_text((col_xs[1], row_ys[2]), w21, fontsize=10)
    page.insert_text((col_xs[2], row_ys[2]), w22, fontsize=10)

    grid: Grid = [
        [w00, w01, w02],
        [w10, f"{w11a} {w11b}", ""],
        ["", w21, w22],
    ]
    box: BBox = (70.0, 95.0, 440.0, 185.0)
    return box, grid


def _draw_horizontal_only_table(page: pymupdf.Page, rng: random.Random) -> tuple[BBox, Grid]:
    """Booktabs-style table: horizontal rules only, no vertical rules."""
    col_xs = [80.0, 195.0, 310.0]
    row_ys = [115.0, 137.0, 159.0]
    grid: Grid = [[_pick_token(rng) for _ in range(3)] for _ in range(3)]
    for y_rule in (100.0, 122.0, 166.0):
        page.draw_line((75.0, y_rule), (390.0, y_rule), color=(0, 0, 0), width=0.8)
    for r, y in enumerate(row_ys):
        for c, x in enumerate(col_xs):
            page.insert_text((x, y), grid[r][c], fontsize=10)
    box: BBox = (70.0, 95.0, 395.0, 172.0)
    return box, grid


def build_table_suite(
    split: Split, per_feature: int = 3
) -> tuple[bytes, list[TableCase]]:
    """Build a multi-page PDF with one Table per page and its ground-truth cases."""
    rng = random.Random(_DEV_SEED if split == "dev" else _HELD_OUT_SEED)
    doc = pymupdf.open()
    cases: list[TableCase] = []
    for feature in _TABLE_FEATURES:
        for i in range(per_feature):
            page = doc.new_page(width=595, height=842)
            page_no = len(doc)
            if feature == "ruled_simple":
                box, grid = _draw_grid_table(page, rng, merged=False, style="line")
            elif feature == "ruled_merged":
                box, grid = _draw_grid_table(page, rng, merged=True, style="line")
            elif feature == "thin_box_borders":
                box, grid = _draw_grid_table(page, rng, merged=(i > 0), style="thin_box")
            elif feature == "stroked_cell_boxes":
                box, grid = _draw_grid_table(page, rng, merged=(i > 0), style="stroked_cells")
            elif feature == "unruled":
                box, grid = _draw_unruled_table(page, rng)
            elif feature == "horizontal_only":
                box, grid = _draw_horizontal_only_table(page, rng)
            elif feature == "scripts_and_wrapped":
                box, grid = _draw_grid_table(
                    page, rng, merged=False, style="line", scripts_wrapped=True
                )
            else:
                raise AssertionError(feature)
            cases.append(TableCase(f"{split}:{feature}:{i+1}", feature, split, box, grid))
            assert page_no == len(cases)
    return doc.tobytes(), cases


# ── Synthetic Formula PDF generator ──────────────────────────────────────────────────


_UNICODE_FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def _insert_unicode(page: pymupdf.Page, point: tuple[float, float], text: str, fontsize: float) -> None:
    if _UNICODE_FONT.exists():
        page.insert_text(point, text, fontfile=str(_UNICODE_FONT), fontname="dejavu", fontsize=fontsize)
    else:
        page.insert_text(point, text, fontsize=fontsize)


def _draw_formula_case(
    page: pymupdf.Page, feature: str, index: int, rng: random.Random
) -> tuple[BBox, str]:
    box: BBox = (70.0, 90.0, 480.0, 165.0)
    a = rng.choice(("a", "b", "c", "x", "y"))
    b = rng.choice(("d", "k", "m", "n", "p"))
    k = str(rng.randint(2, 9))
    tag = str(index + 1)

    if feature == "simple_expr":
        page.insert_text((80, 125), a, fontsize=11)
        page.insert_text((94, 125), "+", fontsize=11)
        page.insert_text((108, 125), k, fontsize=11)
        page.insert_text((122, 125), "=", fontsize=11)
        page.insert_text((136, 125), b, fontsize=11)
        page.insert_text((440, 125), f"({tag})", fontsize=11)
        return box, rf"{a} + {k} = {b} \tag{{{tag}}}"

    if feature in ("fraction_line", "fraction_thin_box"):
        bar_style: Literal["line", "thin_box"] = (
            "line" if feature == "fraction_line" else "thin_box"
        )
        if index == 2:
            # Nested fraction: a / (b + c / k)
            page.insert_text((104, 110), a, fontsize=11)
            _draw_rule(page, 88, 116, 134, 116, bar_style)
            page.insert_text((92, 133), b, fontsize=11)
            page.insert_text((102, 133), "+", fontsize=11)
            page.insert_text((117, 125), "c", fontsize=10)
            _draw_rule(page, 113, 129, 128, 129, bar_style)
            page.insert_text((117, 141), k, fontsize=10)
            return box, rf"\frac{{{a}}}{{{b} + \frac{{c}}{{{k}}}}}"
        page.insert_text((80, 122), a, fontsize=11)
        page.insert_text((94, 122), "=", fontsize=11)
        page.insert_text((116, 113), b, fontsize=11)
        _draw_rule(page, 108, 118, 140, 118, bar_style)
        page.insert_text((112, 132), k, fontsize=11)
        page.insert_text((122, 132), "+", fontsize=11)
        page.insert_text((132, 132), "1", fontsize=11)
        return box, rf"{a} = \frac{{{b}}}{{{k} + 1}}"

    if feature == "scripts":
        page.insert_text((80, 125), "t", fontsize=11)
        page.insert_text((85, 128), "bit", fontsize=7.5)
        page.insert_text((102, 125), "=", fontsize=11)
        page.insert_text((116, 125), a, fontsize=11)
        page.insert_text((123, 120), k, fontsize=7.5)
        return box, rf"t_{{\text{{bit}}}} = {a}^{{{k}}}"

    if feature == "tall_brackets":
        # Unicode math tall bracket pieces around a fraction (e.g. modern LaTeX/Typst/Unicode).
        for y_piece, ch_l, ch_r in (
            (110, "\u239b", "\u239e"),
            (122, "\u239c", "\u239f"),
            (134, "\u239d", "\u23a0"),
        ):
            _insert_unicode(page, (92, y_piece), ch_l, 11)
            _insert_unicode(page, (146, y_piece), ch_r, 11)
        page.insert_text((116, 114), a, fontsize=11)
        _draw_rule(page, 106, 120, 138, 120, "line")
        page.insert_text((116, 134), k, fontsize=11)
        return box, rf"\left( \frac{{{a}}}{{{k}}} \right)"

    if feature == "unsupported_features":
        if index == 0:
            # Square root symbol
            _insert_unicode(page, (80, 125), f"√{a}", 11)
            return box, rf"\sqrt{{{a}}}"
        if index == 1:
            # Greek letter
            _insert_unicode(page, (80, 125), f"α + {k}", 11)
            return box, rf"\alpha + {k}"
        # Multi-line stacked expression without a fraction bar
        page.insert_text((80, 112), f"{a} = {k}", fontsize=11)
        page.insert_text((80, 134), f"{b} = 1", fontsize=11)
        return box, rf"{a} = {k} \\ {b} = 1"

    raise AssertionError(feature)


def build_formula_suite(
    split: Split, per_feature: int = 3
) -> tuple[bytes, list[FormulaCase]]:
    """Build a multi-page PDF with one formula per page and its ground-truth cases."""
    rng = random.Random((_DEV_SEED if split == "dev" else _HELD_OUT_SEED) + 100)
    doc = pymupdf.open()
    cases: list[FormulaCase] = []
    for feature in _FORMULA_FEATURES:
        for i in range(per_feature):
            page = doc.new_page(width=595, height=842)
            box, expected = _draw_formula_case(page, feature, i, rng)
            cases.append(FormulaCase(f"{split}:{feature}:{i+1}", feature, split, box, expected))
    return doc.tobytes(), cases


# ── Extractors ───────────────────────────────────────────────────────────────────────


def _pymupdf_grid(page: pymupdf.Page, box: BBox) -> Grid | None:
    finder = page.find_tables(clip=pymupdf.Rect(box))
    if not finder or not finder.tables:
        return None
    raw = finder.tables[0].extract()
    if not raw:
        return None
    return [
        [" ".join((cell or "").split()) for cell in row]
        for row in raw
    ]


def _score_grid(found: Grid | None, expected: Grid) -> Outcome:
    if found is None:
        return "refused"
    return "right" if same_grid(found, expected) else "wrong"


def _score_formula(found: str | None, expected: str) -> Outcome:
    if found is None:
        return "refused"
    return "right" if same_formula(found, expected) else "wrong"


def _docling_elements_by_page(pdf_path: Path, workdir: Path) -> dict[int, list[Element]]:
    spec_profile = load_specification_profile(DEFAULT_SPECIFICATION_PROFILE)
    profile = profile_named(DEFAULT_PROFILE).profile
    run_docling(pdf_path, workdir, profile)
    elements = docling_adapter.load_elements(workdir, spec_profile)
    by_page: dict[int, list[Element]] = {}
    for el in elements:
        by_page.setdefault(el.page, []).append(el)
    return by_page


def evaluate_tables(
    pdf_bytes: bytes,
    cases: list[TableCase],
    *,
    include_docling: bool = False,
    docling_cache: Path | None = None,
) -> BenchReport:
    report = BenchReport()
    with tempfile.TemporaryDirectory(prefix="bvp-bench-tbl-") as tmp:
        pdf_path = Path(tmp) / "tables.pdf"
        pdf_path.write_bytes(pdf_bytes)
        layer = load_text_layer(pdf_path)

        docling_by_page: dict[int, list[Element]] = {}
        if include_docling:
            work = docling_cache or (Path(tmp) / "docling")
            docling_by_page = _docling_elements_by_page(pdf_path, work)

        with pymupdf.open(pdf_path) as doc:
            for idx, case in enumerate(cases, start=1):
                rebuilt = rebuilt_grid(layer, idx, case.box)
                report.record(
                    "bvp_rules",
                    case.feature,
                    _score_grid(rebuilt[0] if rebuilt else None, case.expected),
                )
                mupdf_found = _pymupdf_grid(doc[idx - 1], case.box)
                report.record("pymupdf", case.feature, _score_grid(mupdf_found, case.expected))

                if include_docling:
                    tables = [
                        e for e in docling_by_page.get(idx, []) if e.kind == "table" and e.grid
                    ]
                    docling_grid = tables[0].grid if tables else None
                    report.record("docling", case.feature, _score_grid(docling_grid, case.expected))
    return report


def evaluate_formulas(
    pdf_bytes: bytes,
    cases: list[FormulaCase],
    *,
    include_docling: bool = False,
    docling_cache: Path | None = None,
) -> BenchReport:
    report = BenchReport()
    with tempfile.TemporaryDirectory(prefix="bvp-bench-frm-") as tmp:
        pdf_path = Path(tmp) / "formulas.pdf"
        pdf_path.write_bytes(pdf_bytes)
        layer = load_text_layer(pdf_path)

        docling_by_page: dict[int, list[Element]] = {}
        if include_docling:
            work = docling_cache or (Path(tmp) / "docling")
            docling_by_page = _docling_elements_by_page(pdf_path, work)

        for idx, case in enumerate(cases, start=1):
            found = rebuilt_latex(layer, idx, case.box)
            report.record("bvp_rules", case.feature, _score_formula(found, case.expected))

            if include_docling:
                formulas = [
                    e for e in docling_by_page.get(idx, []) if e.kind == "formula" and e.text
                ]
                docling_latex = formulas[0].text if formulas else None
                report.record(
                    "docling", case.feature, _score_formula(docling_latex, case.expected)
                )
    return report


def evaluate_iso_regression() -> dict | None:
    """Score bvp_rules, pymupdf, and docling on ISO 11898-1 (27 Tables, 14 formulas)."""
    workdir = CONVERSION_CACHE / DEFAULT_PROFILE
    if (
        not ISO_PDF.exists()
        or not ISO_TABLE_VERDICTS.exists()
        or recorded_wall_seconds(workdir) is None
    ):
        return None

    spec_profile = load_specification_profile(DEFAULT_SPECIFICATION_PROFILE)
    layer = load_text_layer(ISO_PDF)
    raw_elements = docling_adapter.load_elements(workdir, spec_profile)
    records = rebuilt_records(raw_elements, layer, spec_profile)
    table_verdicts = load_table_verdicts(ISO_TABLE_VERDICTS)

    table_counts = {
        "bvp_rules": OutcomeCounts(),
        "pymupdf": OutcomeCounts(),
        "docling": OutcomeCounts(),
    }
    raw_tables_by_box = {
        (e.page, e.provenance[0].bbox): e.grid
        for e in raw_elements
        if e.kind == "table" and e.provenance and e.grid
    }
    with pymupdf.open(ISO_PDF) as doc:
        for table in build_table_registry(records, layer, spec_profile):
            gold = verified_grid(table, table_verdicts)
            if gold is None or table.box is None:
                continue
            found = rebuilt_grid(layer, table.page, table.box)
            table_counts["bvp_rules"].record(_score_grid(found[0] if found else None, gold))

            mupdf_found = _pymupdf_grid(doc[table.page - 1], table.box)
            table_counts["pymupdf"].record(_score_grid(mupdf_found, gold))

            raw_grid = raw_tables_by_box.get((table.page, table.box))
            table_counts["docling"].record(_score_grid(raw_grid, gold))

    formula_counts = {
        "bvp_rules": OutcomeCounts(),
        "docling": OutcomeCounts(),
    }
    if ISO_FORMULA_VERDICTS.exists():
        formula_verdicts = load_formula_verdicts(ISO_FORMULA_VERDICTS)
        raw_formulas_by_box = {
            (e.page, e.provenance[0].bbox): e.text
            for e in raw_elements
            if e.kind == "formula" and e.provenance
        }
        for formula in build_formula_registry(records, layer):
            verdict = formula_verdicts.get(formula.key)
            gold_latex = (
                verdict.latex
                if verdict and verdict.latex
                else formula.latex
            )
            rebuilt = rebuilt_latex(layer, formula.page, formula.box)
            formula_counts["bvp_rules"].record(_score_formula(rebuilt, gold_latex))
            raw_latex = raw_formulas_by_box.get((formula.page, formula.box))
            formula_counts["docling"].record(_score_formula(raw_latex, gold_latex))

    return {
        "tables": {k: v.to_dict() for k, v in table_counts.items()},
        "formulas": {k: v.to_dict() for k, v in formula_counts.items()},
    }


def run_benchmark(
    *,
    per_feature: int = 3,
    include_docling: bool = True,
    include_iso: bool = True,
) -> dict:
    """Run the full dev + held-out synthetic benchmark (and optional ISO regression)."""
    result: dict = {
        "per_feature": per_feature,
        "tables": {},
        "formulas": {},
    }
    for split in ("dev", "held_out"):
        t_pdf, t_cases = build_table_suite(split, per_feature=per_feature)
        result["tables"][split] = evaluate_tables(
            t_pdf, t_cases, include_docling=include_docling
        ).to_dict()

        f_pdf, f_cases = build_formula_suite(split, per_feature=per_feature)
        result["formulas"][split] = evaluate_formulas(
            f_pdf, f_cases, include_docling=include_docling
        ).to_dict()

    if include_iso:
        iso = evaluate_iso_regression()
        if iso is not None:
            result["iso_11898_1"] = iso
    return result


def _print_summary(metrics: dict) -> None:
    for kind in ("tables", "formulas"):
        print(f"\n=== {kind.upper()} ===")
        for split, extractors in metrics[kind].items():
            print(f"\n[{split}]")
            for ext, data in extractors.items():
                t = data["total"]
                print(f"  {ext:12s}  TOTAL: right={t['right']:2d}  refused={t['refused']:2d}  wrong={t['wrong']:2d}")
                for feat, c in data["by_feature"].items():
                    print(
                        f"    {feat:22s}  right={c['right']:2d}  refused={c['refused']:2d}  wrong={c['wrong']:2d}"
                    )
    if "iso_11898_1" in metrics:
        print("\n=== ISO 11898-1 REGRESSION ===")
        for kind, extractors in metrics["iso_11898_1"].items():
            print(f"  {kind}:")
            for ext, c in extractors.items():
                print(
                    f"    {ext:12s}  right={c['right']:2d}  refused={c['refused']:2d}  wrong={c['wrong']:2d}"
                )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bvp bench",
        description="Benchmark Table and formula rebuild rules against rivals and docling.",
    )
    parser.add_argument(
        "--pdf-parse-bench",
        action="store_true",
        help="Download and benchmark on piushorn/pdf-parse-bench instead of the synthetic suite",
    )
    parser.add_argument("--docs", type=int, default=10, help="PDFs per split for --pdf-parse-bench")
    parser.add_argument("--table-docs", type=int, default=None, help="Table PDFs for --pdf-parse-bench")
    parser.add_argument("--formula-docs", type=int, default=None, help="Formula PDFs for --pdf-parse-bench")
    parser.add_argument("--per-feature", type=int, default=3)
    parser.add_argument("--skip-docling", action="store_true", help="Skip docling (fast mode)")
    parser.add_argument("--skip-iso", action="store_true", help="Skip local ISO 11898-1 check")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.pdf_parse_bench:
        from bvp.evaluation.pdf_parse_bench import DEFAULT_OUT, main as external_main

        ext_args = ["--docs", str(args.docs)]
        if args.table_docs is not None:
            ext_args += ["--table-docs", str(args.table_docs)]
        if args.formula_docs is not None:
            ext_args += ["--formula-docs", str(args.formula_docs)]
        if args.out is not None:
            ext_args += ["--out", str(args.out)]
        else:
            ext_args += ["--out", str(DEFAULT_OUT)]
        return external_main(ext_args)

    out_path = args.out or DEFAULT_METRICS
    metrics = run_benchmark(
        per_feature=args.per_feature,
        include_docling=not args.skip_docling,
        include_iso=not args.skip_iso,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    _print_summary(metrics)
    print(f"\nWrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
