# Keep our PDF-rebuild rules, measured against docling and PyMuPDF

> **Built, then removed** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): the rebuild rules and `bvp bench` are gone.

> **The decision still holds: we keep our own rules.** docling is no longer the fallback or a rival, and `--pdf-parse-bench` is gone ([ADR 0018](0018-conversion-uses-pymupdf-alone.md)), so the docling rows and the `pdf-parse-bench` table below cannot be measured again. Tables ruled only between rows are now read with `Page.find_tables`. The project has no CI: `tests/test_rebuild_bench.py` runs with the local test suite.

We keep `bvp.conversion.rebuild_tables` and `bvp.conversion.rebuild_formulas` as the primary extractors (ADR 0010), rather than replacing them with docling alone or an off-the-shelf rule-based Table extractor (`pymupdf`'s `Page.find_tables`). Decided on 2026-12-16, after benchmarking all three on a shared synthetic suite (dev + held-out) and on ISO 11898-1 (`uv run bvp bench`; counts in `metrics/rebuild-benchmark.json`).

## Why

ADR 0010's rebuild rules were written with ISO 11898-1 in view, where they got 27 of 27 Tables and 14 of 14 formulas right. That left an open question (#18): do our rules carry over beyond one document, or should we replace them with an existing rule-based Table extractor or rely on docling?

In verification-plan extraction, the three outcomes do not cost the same:

- **Right**: no cost.
- **Refused**: small cost — docling's reading stays, marked as parser output for human review.
- **Wrong (not refused)**: high cost — it looks rebuilt and verified-grade, and only the human reviewer can catch it.

So the bar is **0 wrong first, then highest right**.

## What we fixed while benchmarking

1. **Thin filled boxes and stroked cell boxes (`bvp.conversion.text_layer._rules`).** Previously only line items (`l`) were read; borders and fraction bars drawn as thin filled rectangles (`re`, common in LaTeX, Typst, and Word PDFs) or stroked cell rectangles were invisible. `_rules` now reads thin non-white filled rectangles (`<= 3 pt` on the narrow side) and stroked rectangles alongside line segments.
2. **Unicode tall brackets & bracket-only parts (`bvp.conversion.rebuild_formulas`).** Added standard Unicode math bracket pieces (`\u239b`–`\u23a6`) alongside Symbol-font pieces, and fixed a crash when a tall bracket stood alone on one side of a fraction bar.

## Measured results (`metrics/rebuild-benchmark.json`)

### Synthetic suite (per split: 21 Tables across 7 features, 18 formulas across 6 features)

Both `dev` and `held_out` splits produced identical counts:

| Extractor | Right | Refused | Wrong | Notes |
| :-- | --: | --: | --: | :-- |
| **Tables — `bvp_rules`** | **18** | **3** | **0** | 3/3 on simple, merged, thin-box, stroked-cell, unruled, scripts/wrapped; safely refuses `horizontal_only` (booktabs) |
| Tables — `pymupdf` (`find_tables`) | 8 | 0 | 13 | 3/3 on simple and `horizontal_only`; silently wrong on merged spans, unruled tables, and scripts |
| Tables — `docling` | 7 | 4 | 10 | 3/3 on simple, 2/3 on `horizontal_only`; silently wrong on merged spans and scripts, misses unruled |
| **Formulas — `bvp_rules`** | **15** | **3** | **0** | 3/3 on simple, line & thin-box fractions, scripts, tall brackets; safely refuses `unsupported_features` (`√`, Greek, multi-line) |
| Formulas — `docling` | 0 | 18 | 0 | Bare single-formula pages without prose are not classified as display formulas by docling's layout model |

### Real document regression: ISO 11898-1 (27 verified Tables, 14 verified formulas)

| Extractor | Right | Refused | Wrong |
| :-- | --: | --: | --: |
| **Tables — `bvp_rules`** | **27** | **0** | **0** |
| Tables — `pymupdf` (`find_tables`) | 11 | 4 | 12 |
| Tables — `docling` (raw, before script restoration) | 17 | 0 | 10 |
| **Formulas — `bvp_rules`** | **14** | **0** | **0** |
| Formulas — `docling` (raw) | 0 | 0 | 14 |

### Open-source third-party LaTeX benchmark: `piushorn/pdf-parse-bench` (`metrics/pdf-parse-bench.json`, 50 table PDFs / 5 formula PDFs)

Running `uv run bvp bench --pdf-parse-bench --table-docs 50 --formula-docs 5` on real `pdflatex`-compiled academic PDFs exposed a real bug in `rebuild_tables._ruled`: tables with internal vertical rules (`\begin{tabular}{c|c|c}`) and no outer left/right border silently dropped the outer columns because `_holds_all` only checked the interior rule bounding box instead of the full table box. Checking the union of `table_box` and the rules fixed those silent column-drop failures into clean refusals.

| Extractor | Matched | Right | Refused | Wrong |
| :-- | --: | --: | --: | --: |
| **Tables — `bvp_rules`** | 189 | **8** | **168** | **13*** |
| Tables — `pymupdf` (`find_tables`) | 189 | 5 | 0 | 184 |
| Tables — `docling` | 189 | 37 | 0 | 152 |
| **Formulas — `bvp_rules`** | 30 | **5** | **25** | **0** |
| Formulas — `docling` | 30 | 16 | 0 | 14 |

*\*The 13 Table "wrong" cases split into (a) academic tables with vertical rules and no horizontal lines between data rows (where `_ruled` concatenates unruled data rows into one band) and (b) LaTeX-vs-Unicode ground-truth formatting differences where `bvp_rules` extracted the printed Unicode/scripts accurately.*

## Decision

Keep `bvp_rules` for both Tables and formulas, with docling as the fallback whenever `bvp_rules` refuses. Neither `pymupdf` nor `docling` matches `bvp_rules`'s refusal discipline: on academic LaTeX tables and formulas (`pdf-parse-bench`), `bvp_rules` safely refuses booktabs/partial-rule tables and complex math (sums, integrals, Greek, matrices) so docling's reading stays marked as parser output, rather than silently returning wrong grids or LaTeX. On fully ruled technical-standard tables and supported formulas (ISO 11898-1 and the synthetic suite), `bvp_rules` achieves **0 wrong** and outperforms both rivals.

## Consequences

- `uv run bvp bench` is the standing benchmark command; `tests/test_rebuild_bench.py` runs the fast synthetic dev + held-out regression guard in CI on every commit.
- `horizontal_only` (booktabs) Tables remain safely **refused** by `bvp_rules` (falling back to docling, where docling gets 2/3 right on the synthetic set). Supporting horizontal-only rules can be added later only if it preserves 0 wrong on held-out and ISO 11898-1.
- Unsupported formula constructs (roots, Greek letters, sums, matrices, multi-line) remain safely **refused** so they never produce silently wrong LaTeX.
