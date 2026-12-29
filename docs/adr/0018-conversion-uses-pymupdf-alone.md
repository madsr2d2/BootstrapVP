# Conversion uses PyMuPDF alone; docling is gone

> **Conversion is gone** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): what still holds is that PyMuPDF is the only PDF library, and that no local model runs.

`bvp convert` reads a Specification with PyMuPDF and our own fixed rules, with no machine-learning model. docling, PyTorch and RapidOCR are no longer dependencies. Decided and built on 2026-12-24. This replaces ADRs 0002 and 0003, and the parts of later ADRs that rely on docling; each of them says so at its top.

## Why

By then the rules read everything that matters from the PDF itself: Table grids and formulas (ADR 0010), Clause headings (ADR 0011), and Figure regions (ADR 0005). On ISO 11898-1 the rules got 27 of 27 Tables and 14 of 14 formulas right, against 17 and 0 for docling's raw output (ADR 0014). docling was left with one job, saying where a Table or formula is, at the price of a large PyTorch install and minutes of run time. ADR 0010 had rejected doing that job without docling. That turned out to be wrong for born-digital PDFs.

## What holds now

- **One converter, no settings.** `bvp.conversion.adapters.pymupdf` finds Figures from their captions, Tables from their ruled lines or aligned columns, and numbered formulas, and puts the remaining lines into headings and paragraphs. There are no Conversion profiles any more. A Specification profile still describes each document's house style.
- **`bvp.conversion.rebuild` still says what a Table or formula holds.** Tables ruled only between rows, which the rules refuse, are read with PyMuPDF's `Page.find_tables` instead and marked as the parser's.
- **What the rules refuse has no second reader.** There is no docling reading to fall back on. A formula the rules cannot rebuild is not marked as a formula: its lines stay in the text.
- **`bvp score` and the docling benchmarks are gone.** `bvp bench` compares our rules with PyMuPDF's own Table finder. `metrics/conversion-scores.json` and `metrics/pdf-parse-bench.json` are kept as records of the old measurements and cannot be produced again from this code.

- **Marks that say what binds must survive the cut into lines.** PyMuPDF gives "NOTE" and its text, or "Annex B" and "(informative)", as separate pieces. Conversion joins them again. `bvp convert` warns where it could not, and where text left out as Informative has binding words (`conversion/informative.py`).

## Consequence: agreement no longer clears sources

ADR 0017 trusts a source without a human when two independent readings agree. docling was the second reading. With one reader there is nothing to agree with, so on ISO 11898-1 a fresh conversion with no verdicts trusts **0 of 84** sources, where docling and the rules agreed on 64.

The rest of ADR 0017 stands: a source is checked on the cards that cite it, and an uncited one never. In practice this means a human checks **every cited** Figure, Table and formula once. The code for agreement stays, since conversions made with docling still carry it.

## Consequence: old and new conversions do not mix

The new converter cuts text into other blocks than docling did. For Requirements derived from an older conversion, converting again changes many of the source fingerprints they store (ADR 0015), and `bvp ground` then reopens them. It also lapses Table and formula verdicts whose box or content changed. Keep a set of Requirements together with the conversion, bundles and Chunks it was derived from, and convert again only when you mean to derive or review again.

## Not settled yet

- Whether cited sources need a new second reading, so that fewer of them need a human.
