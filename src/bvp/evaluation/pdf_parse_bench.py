"""Benchmark ``bvp`` Table and formula rebuild rules on ``piushorn/pdf-parse-bench``.

Downloads and caches PDFs + ground-truth JSONL from HuggingFace under
``out/bench/pdf-parse-bench/`` (gitignored), runs docling to locate each Table and display
formula box (as in the real ``bvp`` pipeline), and scores ``bvp_rules``, ``pymupdf``, and
``docling`` on ``right`` / ``refused`` / ``wrong``.
"""

from __future__ import annotations

import argparse
import json
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from bvp.conversion.adapters import docling as docling_adapter
from bvp.conversion.grid import Grid, SPAN_LEFT, SPAN_UP
from bvp.conversion.profiles import DEFAULT_PROFILE, profile_named
from bvp.conversion.rebuild_formulas import rebuilt_latex
from bvp.conversion.rebuild_tables import rebuilt_grid, same_grid
from bvp.conversion.records import BBox, Element
from bvp.conversion.runner import run_docling
from bvp.conversion.specification_profile import (
    DEFAULT_SPECIFICATION_PROFILE,
    load_specification_profile,
)
from bvp.conversion.text_layer import load_text_layer, normalise
from bvp.evaluation.rebuild_bench import BenchReport, Outcome, _pymupdf_grid, same_formula

HF_BASE = "https://huggingface.co/datasets/piushorn/pdf-parse-bench/resolve/main"
DEFAULT_CACHE = Path("out/bench/pdf-parse-bench")
DEFAULT_OUT = Path("metrics/pdf-parse-bench.json")


# ── LaTeX tabular -> Grid parser ─────────────────────────────────────────────────────

_TABULAR_BODY = re.compile(
    r"\\begin\{tabular\*?\}(?:\{[^}]*\})?\{[^}]*\}(.*?)\\end\{tabular\*?\}",
    re.DOTALL,
)
_RULE_CMD = re.compile(
    r"\\(?:hline|toprule|midrule|bottomrule|cline\{[^}]*\}|cmidrule(?:\([^)]*\))?\{[^}]*\}|addlinespace(?:\[[^\]]*\])?)"
)
_MULTICOL = re.compile(r"\\multicolumn\{(\d+)\}\{[^}]*\}\{(.*)\}\s*$", re.DOTALL)
_MULTIROW = re.compile(r"\\multirow(?:\[[^\]]*\])?\{(\d+)\}\{[^}]*\}\{(.*)\}\s*$", re.DOTALL)
_WRAP_CMD = re.compile(
    r"\\(?:textbf|textit|textrm|texttt|textsc|mathbf|mathrm|mathit|text|emph|underline|mbox|hbox)\{([^{}]*)\}"
)
_SIZE_CMD = re.compile(r"\\(?:rm|bf|it|sf|tt|tiny|small|normalsize|large|centering)\b")


def _clean_latex_cell(raw: str) -> str:
    s = raw.strip()
    s = _RULE_CMD.sub("", s).strip()
    prev = None
    while prev != s:
        prev = s
        s = _WRAP_CMD.sub(r"\1", s)
    s = _SIZE_CMD.sub("", s)
    s = (
        s.replace(r"\&", "&")
        .replace(r"\%", "%")
        .replace(r"\_", "_")
        .replace(r"\$", "$")
        .replace(r"\#", "#")
        .replace(r"\pm", "±")
        .replace(r"\times", "×")
        .replace(r"\cdot", "·")
        .replace(r"\leq", "≤")
        .replace(r"\geq", "≥")
        .replace(r"\neq", "≠")
        .replace(r"\uparrow", "↑")
        .replace(r"\downarrow", "↓")
        .replace("$", "")
    )
    s = re.sub(r"[{}]", "", s)
    return " ".join(s.split())


def _split_unescaped(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    i = 0
    while i < len(text):
        if depth == 0 and text.startswith(sep, i):
            parts.append(text[start:i])
            i += len(sep)
            start = i
            continue
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        i += 1
    parts.append(text[start:])
    return parts


def parse_latex_tabular(latex: str) -> Grid | None:
    """Parse a standard LaTeX ``tabular`` environment into a ``Grid``; None if unsupported."""
    match = _TABULAR_BODY.search(latex)
    if not match:
        return None
    body = match.group(1)
    # Strip % comments
    body = re.sub(r"(?m)(?<!\\)%.*$", "", body)
    raw_rows = _split_unescaped(body, r"\\")

    parsed_rows: list[list[tuple[str, int, int]]] = []
    for raw_row in raw_rows:
        # Drop optional \\[...pt] spacing argument at start of next row
        cleaned = re.sub(r"^\s*\[[^\]]*\]", "", raw_row)
        cleaned = _RULE_CMD.sub("", cleaned).strip()
        if not cleaned:
            continue
        cells: list[tuple[str, int, int]] = []
        for raw_cell in _split_unescaped(cleaned, "&"):
            cell = _RULE_CMD.sub("", raw_cell).strip()
            colspan = 1
            rowspan = 1
            mc = _MULTICOL.match(cell)
            if mc:
                colspan = max(1, int(mc.group(1)))
                cell = mc.group(2).strip()
            mr = _MULTIROW.match(cell)
            if mr:
                rowspan = max(1, int(mr.group(1)))
                cell = mr.group(2).strip()
            cells.append((_clean_latex_cell(cell), rowspan, colspan))
        if cells:
            parsed_rows.append(cells)

    if not parsed_rows:
        return None

    # Expand into rectangular Grid with SPAN_LEFT / SPAN_UP markers.
    n_rows = len(parsed_rows)
    n_cols = max(sum(cs for _, _, cs in row) for row in parsed_rows)
    grid: Grid = [["" for _ in range(n_cols)] for _ in range(n_rows)]
    occupied: set[tuple[int, int]] = set()
    for r, row in enumerate(parsed_rows):
        c = 0
        for text, rowspan, colspan in row:
            if c < n_cols and (r, c) in occupied and text == "":
                c += colspan
                continue
            while (r, c) in occupied and c < n_cols:
                c += 1
            if c >= n_cols:
                break
            for rr in range(r, min(n_rows, r + rowspan)):
                for cc in range(c, min(n_cols, c + colspan)):
                    occupied.add((rr, cc))
                    if rr == r and cc == c:
                        grid[rr][cc] = text
                    elif cc > c:
                        grid[rr][cc] = SPAN_LEFT
                    else:
                        grid[rr][cc] = SPAN_UP
            c += colspan
    return grid


# ── Download & cache ─────────────────────────────────────────────────────────────────


def _download(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    urllib.request.urlretrieve(url, tmp)
    tmp.replace(dest)
    return dest


def load_split_entries(config: str, cache: Path, limit: int) -> list[tuple[Path, list[dict]]]:
    """Download ``test.jsonl`` and the first ``limit`` PDFs for ``config``."""
    jsonl_path = _download(f"{HF_BASE}/{config}/test.jsonl", cache / config / "test.jsonl")
    entries: list[tuple[Path, list[dict]]] = []
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        if len(entries) >= limit:
            break
        if not line.strip():
            continue
        row = json.loads(line)
        rel_pdf = row["pdf"]
        pdf_path = _download(f"{HF_BASE}/{config}/{rel_pdf}", cache / config / rel_pdf)
        entries.append((pdf_path, row["ground_truth"]))
    return entries


# ── Alignment & scoring ──────────────────────────────────────────────────────────────


def _grid_tokens(grid: Grid) -> set[str]:
    text = " ".join(cell for row in grid for cell in row if cell not in (SPAN_LEFT, SPAN_UP))
    return set(re.findall(r"[A-Za-z0-9]+", normalise(text)[0]))


def _best_gt_table(
    docling_grid: Grid, candidates: list[tuple[int, str, Grid]], used: set[int]
) -> tuple[int, str, Grid] | None:
    d_toks = _grid_tokens(docling_grid)
    best: tuple[float, int, str, Grid] | None = None
    for idx, complexity, gt_grid in candidates:
        if idx in used:
            continue
        g_toks = _grid_tokens(gt_grid)
        union = len(d_toks | g_toks)
        score = len(d_toks & g_toks) / union if union else 0.0
        if best is None or score > best[0]:
            best = (score, idx, complexity, gt_grid)
    if best is None or best[0] < 0.25:
        return None
    return (best[1], best[2], best[3])


def _formula_tokens(latex: str) -> set[str]:
    return set(re.findall(r"[A-Za-z0-9]+", latex))


def _best_gt_formula(
    text: str, candidates: list[tuple[int, str]], used: set[int]
) -> tuple[int, str] | None:
    d_toks = _formula_tokens(text)
    best: tuple[float, int, str] | None = None
    for idx, gt_latex in candidates:
        if idx in used:
            continue
        g_toks = _formula_tokens(gt_latex)
        union = len(d_toks | g_toks)
        score = len(d_toks & g_toks) / union if union else 0.0
        if best is None or score > best[0]:
            best = (score, idx, gt_latex)
    if best is None or best[0] < 0.15:
        return None
    return (best[1], best[2])


def _score_grid(found: Grid | None, expected: Grid) -> Outcome:
    if found is None:
        return "refused"
    return "right" if same_grid(found, expected) else "wrong"


def _score_formula(found: str | None, expected: str) -> Outcome:
    if found is None:
        return "refused"
    return "right" if same_formula(found, expected) else "wrong"


@dataclass
class ExternalBenchResult:
    tables: BenchReport
    formulas: BenchReport
    tables_matched: int
    tables_gt_total: int
    formulas_matched: int
    formulas_gt_total: int
    wrong_examples: list[dict]


def run_pdf_parse_bench(
    *,
    docs: int = 10,
    table_docs: int | None = None,
    formula_docs: int | None = None,
    cache: Path = DEFAULT_CACHE,
) -> dict:
    """Download a slice of ``piushorn/pdf-parse-bench`` and score Tables & formulas."""
    n_table_docs = docs if table_docs is None else table_docs
    n_formula_docs = docs if formula_docs is None else formula_docs
    spec_profile = load_specification_profile(DEFAULT_SPECIFICATION_PROFILE)
    profile = profile_named(DEFAULT_PROFILE).profile

    table_report = BenchReport()
    tables_gt_total = 0
    tables_matched = 0
    wrong_examples: list[dict] = []

    for pdf_path, gt_items in load_split_entries("2026-q1-tables-only", cache, n_table_docs):
        gt_tables: list[tuple[int, str, Grid]] = []
        for idx, item in enumerate(gt_items):
            if item.get("type") != "table":
                continue
            grid = parse_latex_tabular(item.get("data", ""))
            if grid is not None:
                gt_tables.append((idx, str(item.get("complexity", "unknown")), grid))
        tables_gt_total += len(gt_tables)

        workdir = cache / "docling" / "tables" / pdf_path.stem
        run_docling(pdf_path, workdir, profile)
        elements = docling_adapter.load_elements(workdir, spec_profile)
        layer = load_text_layer(pdf_path)

        used: set[int] = set()
        with pymupdf.open(pdf_path) as doc:
            for el in elements:
                if el.kind != "table" or not el.grid or not el.provenance:
                    continue
                matched = _best_gt_table(el.grid, gt_tables, used)
                if matched is None:
                    continue
                gt_idx, complexity, gt_grid = matched
                used.add(gt_idx)
                tables_matched += 1
                box: BBox = el.provenance[0].bbox

                rebuilt = rebuilt_grid(layer, el.page, box)
                bvp_out = _score_grid(rebuilt[0] if rebuilt else None, gt_grid)
                table_report.record("bvp_rules", complexity, bvp_out)
                if bvp_out == "wrong" and len(wrong_examples) < 10:
                    wrong_examples.append(
                        {
                            "kind": "table",
                            "pdf": pdf_path.name,
                            "page": el.page,
                            "complexity": complexity,
                            "got_shape": [len(rebuilt[0]), len(rebuilt[0][0])] if rebuilt else None,
                            "exp_shape": [len(gt_grid), len(gt_grid[0])],
                        }
                    )

                mupdf_found = _pymupdf_grid(doc[el.page - 1], box)
                table_report.record("pymupdf", complexity, _score_grid(mupdf_found, gt_grid))
                table_report.record("docling", complexity, _score_grid(el.grid, gt_grid))

    formula_report = BenchReport()
    formulas_gt_total = 0
    formulas_matched = 0

    for pdf_path, gt_items in load_split_entries("2026-q1-formulas-only", cache, n_formula_docs):
        gt_formulas: list[tuple[int, str]] = [
            (idx, item["data"])
            for idx, item in enumerate(gt_items)
            if item.get("type") == "display-formula" and item.get("data")
        ]
        formulas_gt_total += len(gt_formulas)

        workdir = cache / "docling" / "formulas" / pdf_path.stem
        run_docling(pdf_path, workdir, profile)
        elements = docling_adapter.load_elements(workdir, spec_profile)
        layer = load_text_layer(pdf_path)

        used_f: set[int] = set()
        for el in elements:
            if el.kind != "formula" or not el.provenance:
                continue
            box = el.provenance[0].bbox
            printed = layer.text_in(el.page, box)
            matched_f = _best_gt_formula(f"{el.text} {printed}", gt_formulas, used_f)
            if matched_f is None:
                continue
            gt_idx, gt_latex = matched_f
            used_f.add(gt_idx)
            formulas_matched += 1

            rebuilt = rebuilt_latex(layer, el.page, box)
            bvp_out = _score_formula(rebuilt, gt_latex)
            formula_report.record("bvp_rules", "display_formula", bvp_out)
            if bvp_out == "wrong" and len(wrong_examples) < 20:
                wrong_examples.append(
                    {
                        "kind": "formula",
                        "pdf": pdf_path.name,
                        "page": el.page,
                        "got": rebuilt,
                        "expected": gt_latex,
                    }
                )
            formula_report.record(
                "docling", "display_formula", _score_formula(el.text or None, gt_latex)
            )

    return {
        "dataset": "piushorn/pdf-parse-bench",
        "table_docs": n_table_docs,
        "formula_docs": n_formula_docs,
        "tables": {
            "gt_parsed": tables_gt_total,
            "matched": tables_matched,
            "results": table_report.to_dict(),
        },
        "formulas": {
            "gt_display": formulas_gt_total,
            "matched": formulas_matched,
            "results": formula_report.to_dict(),
        },
        "bvp_wrong_examples": wrong_examples,
    }


def _print_report(data: dict) -> None:
    print(
        f"\n=== pdf-parse-bench (table_docs={data['table_docs']}, formula_docs={data['formula_docs']}) ==="
    )
    for kind, label in (("tables", "TABLES"), ("formulas", "FORMULAS")):
        sec = data[kind]
        print(f"\n[{label}] matched={sec['matched']}")
        for ext, stats in sec["results"].items():
            t = stats["total"]
            print(
                f"  {ext:12s}  TOTAL: right={t['right']:3d}  refused={t['refused']:3d}  wrong={t['wrong']:3d}"
            )
            for feat, c in stats["by_feature"].items():
                print(
                    f"    {feat:18s}  right={c['right']:3d}  refused={c['refused']:3d}  wrong={c['wrong']:3d}"
                )
    if data["bvp_wrong_examples"]:
        print(f"\nbvp_rules wrong examples ({len(data['bvp_wrong_examples'])} shown):")
        for ex in data["bvp_wrong_examples"]:
            print(" ", ex)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bvp bench --pdf-parse-bench",
        description="Benchmark bvp rebuild rules on piushorn/pdf-parse-bench.",
    )
    parser.add_argument("--docs", type=int, default=10, help="PDFs per split (default: 10)")
    parser.add_argument("--table-docs", type=int, default=None, help="Override table PDFs count")
    parser.add_argument("--formula-docs", type=int, default=None, help="Override formula PDFs count")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    data = run_pdf_parse_bench(
        docs=args.docs,
        table_docs=args.table_docs,
        formula_docs=args.formula_docs,
        cache=args.cache,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    _print_report(data)
    print(f"\nWrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
