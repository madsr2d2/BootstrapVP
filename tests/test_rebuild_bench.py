"""Generated Table and formula rebuild benchmark tests (CI regression guard)."""

from __future__ import annotations

import json

from bvp.evaluation.rebuild_bench import (
    build_formula_suite,
    build_table_suite,
    canonical_latex,
    evaluate_formulas,
    evaluate_tables,
    main,
    same_formula,
)


def test_same_formula_ignores_spacing_and_font_wrappers():
    assert same_formula(
        r"t_{\text{bit}} < \frac{\mathit{SJW}(N)}{2 \times 10} - x^{2} \tag{3}",
        r"t_{bit}<\frac{SJW(N)}{2\times10}-x^2\tag{3}",
    )
    assert same_formula(r"\left( \frac{a}{b} \right)", r"(\frac{a}{b})")
    assert not same_formula(r"\frac{a}{b}", r"\frac{b}{a}")
    assert canonical_latex(r"$x \le 2$") == r"x\leq2"


def test_generated_table_benchmark_has_zero_wrong_on_dev_and_held_out():
    for split in ("dev", "held_out"):
        pdf_bytes, cases = build_table_suite(split, per_feature=2)
        report = evaluate_tables(pdf_bytes, cases, include_docling=False).to_dict()

        bvp = report["bvp_rules"]
        assert bvp["total"]["wrong"] == 0
        assert bvp["by_feature"]["thin_box_borders"] == {"right": 2, "refused": 0, "wrong": 0}
        assert bvp["by_feature"]["stroked_cell_boxes"] == {"right": 2, "refused": 0, "wrong": 0}
        assert bvp["by_feature"]["ruled_merged"] == {"right": 2, "refused": 0, "wrong": 0}
        assert bvp["by_feature"]["unruled"] == {"right": 2, "refused": 0, "wrong": 0}
        assert bvp["by_feature"]["horizontal_only"] == {"right": 0, "refused": 2, "wrong": 0}

        # Rival rule-based extractor is scored on the same suite.
        assert report["pymupdf"]["total"]["right"] >= 2


def test_generated_formula_benchmark_has_zero_wrong_on_dev_and_held_out():
    for split in ("dev", "held_out"):
        pdf_bytes, cases = build_formula_suite(split, per_feature=2)
        report = evaluate_formulas(pdf_bytes, cases, include_docling=False).to_dict()

        bvp = report["bvp_rules"]
        assert bvp["total"]["wrong"] == 0
        assert bvp["by_feature"]["fraction_line"] == {"right": 2, "refused": 0, "wrong": 0}
        assert bvp["by_feature"]["fraction_thin_box"] == {"right": 2, "refused": 0, "wrong": 0}
        assert bvp["by_feature"]["scripts"] == {"right": 2, "refused": 0, "wrong": 0}
        assert bvp["by_feature"]["unsupported_features"] == {"right": 0, "refused": 2, "wrong": 0}


def test_bench_cli_writes_metrics_json(tmp_path):
    out = tmp_path / "rebuild-benchmark.json"
    assert main(["--per-feature", "1", "--skip-docling", "--skip-iso", "--out", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert set(data["tables"]) == {"dev", "held_out"}
    assert set(data["formulas"]) == {"dev", "held_out"}
    assert data["tables"]["held_out"]["bvp_rules"]["total"]["wrong"] == 0
    assert data["formulas"]["held_out"]["bvp_rules"]["total"]["wrong"] == 0


def test_parse_latex_tabular_handles_spans_and_rules():
    from bvp.evaluation.pdf_parse_bench import parse_latex_tabular

    latex = r"""
    \begin{tabular}{|l|c|c|}
    \hline
    \textbf{Class} & \multicolumn{2}{c|}{Metrics} \\
    \hline
    \multirow{2}{*}{A} & 0.89 & 0.87 \\
    \cline{2-3}
    & 0.91 & 0.92 \\
    \hline
    \end{tabular}
    """
    assert parse_latex_tabular(latex) == [
        ["Class", "Metrics", "<"],
        ["A", "0.89", "0.87"],
        ["^", "0.91", "0.92"],
    ]
